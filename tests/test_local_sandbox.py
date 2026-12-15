"""LocalSandbox must not return from run_command while anything it started can still write.

Regression for the slot-run audit race: an in-flight `spire db insert` (detached stdio, survived
the deadline SIGTERM by a few seconds) wrote a design into the DB *after* run_command returned
and the post-run audit had already scanned the slot.
"""
import time

import pytest

from rtlscout.agent_backend import RunLimits
from rtlscout.sandbox import LocalSandbox, SandboxSpec

# The straggler: detached stdio (does not hold our stdout/stderr pipes, like an opencode tool
# subprocess), shrugs off SIGTERM, and writes its marker only after run_command's deadline.
_STRAGGLER = '( trap "" TERM; sleep 2; echo late > marker.txt ) >/dev/null 2>&1 & '


def test_timeout_kill_reaps_the_whole_group(tmp_path):
    res = LocalSandbox().run_command(["bash", "-c", _STRAGGLER + "sleep 60"],
                                     SandboxSpec(workdir=tmp_path, limits=RunLimits(wall_clock_s=1)))
    assert res.timed_out and res.returncode == 124
    assert not (tmp_path / "marker.txt").exists()          # the audit's view at return time
    time.sleep(3)
    assert not (tmp_path / "marker.txt").exists()          # and nothing lands afterwards


def test_normal_exit_reaps_stragglers_too(tmp_path):
    res = LocalSandbox().run_command(["bash", "-c", _STRAGGLER + "true"],
                                     SandboxSpec(workdir=tmp_path, limits=RunLimits(wall_clock_s=30)))
    assert not res.timed_out and res.returncode == 0
    time.sleep(3)
    assert not (tmp_path / "marker.txt").exists()


def test_interrupt_still_kills_process_group(tmp_path, monkeypatch):
    """Cleanup is a finally invariant, not limited to normal/timeout returns."""
    import rtlscout.sandbox as sandbox_module
    killed = []

    class InterruptedProcess:
        pid = 1234

        def communicate(self, timeout=None):
            raise KeyboardInterrupt

        def wait(self, timeout=None):
            return 0

    monkeypatch.setattr(sandbox_module.subprocess, "Popen", lambda *a, **k: InterruptedProcess())
    monkeypatch.setattr(sandbox_module.os, "killpg", lambda pid, sig: killed.append((pid, sig)))
    with pytest.raises(KeyboardInterrupt):
        LocalSandbox().run_command(["ignored"], SandboxSpec(workdir=tmp_path))
    assert killed and killed[-1][0] == 1234


def test_isolated_worker_mounts_only_its_inputs(tmp_path, monkeypatch):
    """The work root contains private judge state alongside the worker's input."""
    import subprocess
    from rtlscout.sandbox import ContainerSandbox

    repo, stage = tmp_path / "repo", tmp_path / "promotion"
    solution = stage / "solution"
    launcher = repo / ".devcontainer/entrypoint_agent.sh"
    sandbox = ContainerSandbox("judge", "unit", stage, repo, bootstrap=launcher)
    calls = []

    def capture(argv, **kwargs):
        calls.append(argv)
        kwargs["stdout"].write(b"export")
        return subprocess.CompletedProcess(argv, 0, stderr="")

    monkeypatch.setattr(subprocess, "run", capture)
    out = tmp_path / "export"
    sandbox.run_command(["build"], SandboxSpec(workdir=solution, container_role="builder",
                                               read_only_work_root=True, stdout_file=out))
    cmd, = calls
    assert cmd[cmd.index("--name") + 1].startswith("rtlscout-builder-")
    assert "rtlscout.role=builder" in cmd
    mounts = [cmd[i + 1] for i, x in enumerate(cmd) if x == "-v"]
    assert set(mounts) == {f"{p}:{p}:ro" for p in (solution, launcher, repo / "rtlscout", repo / "deps/spire-hdl/src")}
    assert cmd[cmd.index("--network") + 1] == "none"
    assert out.read_bytes() == b"export"
