"""The ``Sandbox`` seam (handover doc §3.1, §5.1b): *where* work runs.

Two sandbox configurations share this abstraction:
  - **Agent role** — runs the backend (for OpenCode, a shell). One per run.
  - **Judge** — runs evaluation offline. For Lean promotion the host also uses
    this configuration for separate elaborator and builder containers.

Two implementations, selected by ``--mode``:
  - ``LocalSandbox`` (this module) — run the work in the current process/container
    (``single-container`` mode). No new container.
  - ``ContainerSandbox`` (added in Phase 3) — ``docker run --rm`` a fresh container
    (``orchestrated`` mode).

Assurance is a property of the *mode*, not this code (see §3.1): ``single-container +
opencode`` is the convenience/lower-assurance path; ``orchestrated`` is the
adversarial-agent guarantee.
"""
from __future__ import annotations

import atexit
import os
import re
import signal
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, List, Optional, Protocol, Sequence

from rtlscout import paths

if TYPE_CHECKING:
    from rtlscout.agent_backend import RunLimits


@dataclass
class SandboxSpec:
    """Where + how a unit of work runs."""
    workdir: Path                                   # dir the work runs in (bind-mounted in container mode)
    mounts_ro: Sequence[Path] = field(default_factory=tuple)  # read-only inputs (repo/deps in container mode)
    network: str = "none"                           # "none" | provider-allowlist | ...
    limits: Optional["RunLimits"] = None
    env: Optional[dict] = None                       # extra env (e.g. provider key) for command runs
    mounts_rw: Sequence[Path] = field(default_factory=tuple)  # extra writable identity mounts
    #   (container mode only; e.g. a shared $SPIREHDL_DB_PATH design DB — LocalSandbox ignores)
    read_only_work_root: bool = False                # expose only workdir, read-only
    stdout_file: Optional[Path] = None                # stream large proof exports directly to disk
    container_role: Optional[str] = None              # override the name and label only


@dataclass
class CommandResult:
    returncode: int
    stdout: str = ""
    stderr: str = ""
    timed_out: bool = False


class Sandbox(Protocol):
    name: str

    def run_callable(self, fn: Callable[[], Any], spec: SandboxSpec) -> Any:
        """Run a Python callable (used by the judge: evaluate)."""
        ...

    def run_command(self, argv: List[str], spec: SandboxSpec) -> CommandResult:
        """Run a subprocess (used by OpenCode / the eval shim)."""
        ...


class LocalSandbox:
    """Run the work in the current process/container (single-container mode).

    ``run_callable`` executes ``fn`` in-process. Note (§3.1): with the OpenCode
    backend this shares the container with the agent, so it carries the lower
    assurance caveat — ``reeval`` still rebuilds from the benchmark's own inputs in a
    fresh workdir (defending against accidental tampering / nondeterminism), but it is
    not the adversarial-agent guarantee. For that, use ``ContainerSandbox``.
    """
    name = "local"
    runs_in_process = True  # reeval can hand it a Python callable directly

    def run_callable(self, fn: Callable[[], Any], spec: SandboxSpec) -> Any:
        return fn()

    #: grace between SIGTERM and SIGKILL on wall-clock expiry — long enough for opencode to
    #: flush its session store, short enough not to distort budgets.
    TERM_GRACE_S = 10

    def run_command(self, argv: List[str], spec: SandboxSpec) -> CommandResult:
        timeout = None
        if spec.limits is not None and spec.limits.wall_clock_s:
            timeout = spec.limits.wall_clock_s
        env = None
        if spec.env is not None:
            env = {**os.environ, **spec.env}
        # start_new_session: the child leads its own process GROUP, so the deadline kill below
        # reaches the whole tree (opencode → bash → eval shim → yosys …). Signaling only the
        # direct child orphans in-flight grandchildren, which then outlive the deadline (K8:
        # an evaluate_design kept running and wrote an eval snapshot 9 s after the kill).
        proc = subprocess.Popen(argv, cwd=str(spec.workdir), env=env,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                start_new_session=True)

        def _signal_group(sig: int) -> None:
            try:
                os.killpg(proc.pid, sig)         # pid == pgid under start_new_session
            except ProcessLookupError:
                pass                             # group already gone

        try:
            try:
                out, err = proc.communicate(timeout=timeout)
                return CommandResult(proc.returncode, out, err, timed_out=False)
            except subprocess.TimeoutExpired:
                _signal_group(signal.SIGTERM)
                try:
                    out, err = proc.communicate(timeout=self.TERM_GRACE_S)
                except subprocess.TimeoutExpired:
                    _signal_group(signal.SIGKILL)
                    out, err = proc.communicate()
                return CommandResult(124, out or "", err or "", timed_out=True)
        finally:
            # Also covers normal exit and KeyboardInterrupt: no detached tool may outlive us.
            _signal_group(signal.SIGKILL)
            try:
                proc.wait(timeout=1)
            except subprocess.TimeoutExpired:
                pass


# --- Crash-safety registry (handover §5.5 layer 1): stop exactly the containers we
# launched on normal exit / SIGINT / SIGTERM. The label-based `rtlscout --cleanup` orphan
# sweep (layer 3) backstops the uncatchable-SIGKILL gap.
_ACTIVE_CONTAINERS: set = set()
_HANDLERS_INSTALLED = False


def _reap_active_containers(*_a):
    for name in list(_ACTIVE_CONTAINERS):
        subprocess.run(["docker", "rm", "-f", name], capture_output=True, text=True)
        _ACTIVE_CONTAINERS.discard(name)


def _install_crash_handlers():
    global _HANDLERS_INSTALLED
    if _HANDLERS_INSTALLED:
        return
    atexit.register(_reap_active_containers)
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            prev = signal.getsignal(sig)

            def _handler(signum, frame, _prev=prev):
                _reap_active_containers()
                if callable(_prev) and _prev not in (signal.SIG_DFL, signal.SIG_IGN):
                    _prev(signum, frame)
                else:
                    raise SystemExit(128 + signum)
            signal.signal(sig, _handler)
        except (ValueError, OSError):
            pass  # not in main thread (e.g. some pool workers) — atexit still covers normal exit
    _HANDLERS_INSTALLED = True


class ContainerSandbox:
    """Run work in a fresh ``docker run`` container (orchestrated mode, handover §3.1/§5.5).

    Uses **identity mounts** (host path == container path) for the run work-root and the
    repo, so paths in generated wrappers/configs are valid both in the harness and in the
    launched container (the docker-in-docker path-translation trap). Every container is
    stamped with the ``rtlscout.*`` labels and a human-readable name, runs as the host
    uid/gid (so the bind-mounted, host-owned work-root is writable), and is network/cpu/
    memory limited. ``--rm`` reaps on exit; the crash-safety registry + the label sweep
    cover the harness-died-mid-run gaps.
    """
    runs_in_process = False  # work runs via run_command (a CLI), not in-process callables

    def __init__(self, role: str, session_id: str, work_root: Path, host_repo: Path,
                 run_index: int = 0, image: str = "rtlscout-opencode:latest",
                 network: str = "none", cpus: Optional[float] = None,
                 memory: Optional[str] = None, stop_timeout: int = 120,
                 bootstrap: Optional[Path] = None):
        self.role = role
        self.session_id = session_id
        self.work_root = Path(work_root).resolve()
        self.host_repo = Path(host_repo).resolve()
        self.run_index = run_index
        self.image = image
        self.network = network
        self.cpus = cpus
        self.memory = memory
        self.stop_timeout = stop_timeout
        #: optional bootstrap script (a path valid inside the container, i.e. on a mount) that
        #: prepares the environment — PYTHONPATH to the repo-pinned spire, tool PATHs — and
        #: exec-s the command (see .devcontainer/entrypoint_agent.sh). Runs as the host uid
        #: like everything else. None = run the command directly (used by the eval flow).
        self.bootstrap = Path(bootstrap).resolve() if bootstrap else None
        self.name = "container"
        self._seq = 0
        _install_crash_handlers()

    def _container_name(self, role: str) -> str:
        self._seq += 1
        tag = re.sub(r"[^A-Za-z0-9_.-]", "-", self.session_id)[:40]   # whole id: concurrent runs must not collide
        return f"rtlscout-{role}-{tag}-{self.run_index:03d}-{self._seq:02d}"

    def run_callable(self, fn: Callable[[], Any], spec: SandboxSpec) -> Any:
        raise NotImplementedError(
            "ContainerSandbox runs work via run_command (a CLI), not in-process callables; "
            "reeval uses `python -m rtlscout.reeval` inside the judge container.")

    def run_command(self, argv: List[str], spec: SandboxSpec) -> CommandResult:
        role = spec.container_role or self.role
        name = self._container_name(role)
        labels = [
            "--label", "rtlscout.managed=true",
            "--label", f"rtlscout.session={self.session_id}",
            "--label", f"rtlscout.role={role}",
            "--label", f"rtlscout.run={self.run_index}",
            "--label", f"rtlscout.started={int(time.time())}",
        ]
        docker = [
            "docker", "run", "--rm", "--name", name,
            *labels,
            "--user", f"{os.getuid()}:{os.getgid()}",
            "--network", self.network,
            "--stop-timeout", str(self.stop_timeout),
            # identity mounts: host path == container path (no translation needed)
            "-v", (f"{spec.workdir}:{spec.workdir}:ro" if spec.read_only_work_root
                   else f"{self.work_root}:{self.work_root}"),
            "-w", str(Path(spec.workdir).resolve()),
        ]
        # Slot runs need the packages and launcher, never the checkout's .env,
        # prior runs, private research files or real DB.
        if self.bootstrap:
            for path in (self.bootstrap, self.host_repo / "rtlscout", self.host_repo / "deps/spire-hdl/src"):
                docker += ["-v", f"{path}:{path}:ro"]
        else:
            docker += ["-v", f"{self.host_repo}:{self.host_repo}:ro"]
        for extra in spec.mounts_rw:            # e.g. a shared design DB — writable identity mount
            p = Path(extra).resolve()
            docker += ["-v", f"{p}:{p}"]
        for extra in spec.mounts_ro:
            p = Path(extra).resolve()
            docker += ["-v", f"{p}:{p}:ro"]
        if self.cpus:
            docker += ["--cpus", str(self.cpus)]
        if self.memory:
            docker += ["--memory", str(self.memory)]
        for k, v in (spec.env or {}).items():
            docker += ["-e", f"{k}={v}"]
        if self.bootstrap is not None:
            docker += [self.image, "bash", str(self.bootstrap), *argv]
        else:
            docker += [self.image, *argv]

        timeout = None
        if spec.limits is not None and spec.limits.wall_clock_s:
            timeout = spec.limits.wall_clock_s + 60  # grace over the in-container budget

        _ACTIVE_CONTAINERS.add(name)
        try:
            if spec.stdout_file:
                with spec.stdout_file.open("xb") as stream:
                    proc = subprocess.run(docker, stdout=stream, stderr=subprocess.PIPE, text=True, timeout=timeout)
            else:
                proc = subprocess.run(docker, capture_output=True, text=True, timeout=timeout)
            return CommandResult(proc.returncode, proc.stdout or "", proc.stderr, timed_out=False)
        except subprocess.TimeoutExpired as e:
            # graceful stop (SIGTERM + grace) so in-container state flushes, then force-remove
            subprocess.run(["docker", "stop", "-t", "10", name], capture_output=True, text=True)
            subprocess.run(["docker", "rm", "-f", name], capture_output=True, text=True)
            return CommandResult(
                returncode=124,
                stdout=e.stdout.decode() if isinstance(e.stdout, bytes) else (e.stdout or ""),
                stderr=e.stderr.decode() if isinstance(e.stderr, bytes) else (e.stderr or ""),
                timed_out=True,
            )
        finally:
            _ACTIVE_CONTAINERS.discard(name)


# --- Deployment-mode factories: map --mode to the Sandbox impl for each role ----------------

_REPO_ROOT = paths.workspace_root()


def _agent_image() -> str:
    return os.environ.get("RTLSCOUT_AGENT_IMAGE", "rtlscout-opencode:latest")


def make_judge_sandbox(mode: str, *, session_id: str = "", work_root: Optional[Path] = None,
                       run_index: int = 0, bootstrap: Optional[Path] = None, cpus: float = 4,
                       memory: str = "8g") -> Sandbox:
    """Build the judge-role Sandbox for the deployment mode (handover §3.1). The judge re-runs the gate the
    agent passed, so it needs the agent's envelope: a Lean build that fits 16 GB can be OOM-killed at 8 GB."""
    if mode == "single-container":
        return LocalSandbox()
    if mode == "orchestrated":
        return ContainerSandbox(role="judge", session_id=session_id, work_root=work_root,
                                host_repo=_REPO_ROOT, run_index=run_index,
                                image=_agent_image(), network="none", cpus=cpus, memory=memory,
                                bootstrap=bootstrap)
    raise ValueError(f"Unknown mode: {mode!r}. Use 'single-container' or 'orchestrated'.")


def make_agent_sandbox(mode: str, *, session_id: str, work_root: Path, run_index: int,
                       bootstrap: Optional[Path] = None, cpus: float = 4, memory: str = "8g") -> Optional[Sandbox]:
    """Build the agent-role Sandbox, or None in single-container mode (the backend then
    uses an in-process LocalSandbox). Orchestrated agents need egress to the model
    provider, so they use the default bridge network (judge stays network=none)."""
    if mode == "orchestrated":
        return ContainerSandbox(role="agent", session_id=session_id, work_root=work_root,
                                host_repo=_REPO_ROOT, run_index=run_index,
                                image=_agent_image(), network="bridge", cpus=cpus, memory=memory,
                                bootstrap=bootstrap)
    if mode == "single-container":
        return None
    raise ValueError(f"Unknown mode: {mode!r}. Use 'single-container' or 'orchestrated'.")
