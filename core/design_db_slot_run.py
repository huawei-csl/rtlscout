"""Slot-first OpenCode run: an agent proposes in a disposable DB; the trusted host promotes.

The agent sees a slot-only copy of the design DB and may verify/insert candidates there. It never
needs write access to the real DB. After the sandbox stops, the host sends each proposed
``design.py`` and ``Proof.lean`` through Spire's real insert gate. Failed candidates leave no state
to repair, and the gate regenerates every derived artifact from the submitted source.

Direction note: RTLScout imports Spire (`spire.design_db`); Spire never imports RTLScout back.
"""
from __future__ import annotations

import json
import os
import shlex
import shutil
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Optional

from spire.design_db import DesignDB, DesignDBError, insert_design
from spire.design_db.verify import VerificationError

from core.design_db_skills import provision_design_db_skills
from core.opencode_backend import _PROVIDER_ENV, _permissions, write_remaining_time_wrapper


@dataclass
class SlotRunReport:
    spec_key: str
    name: Optional[str]
    method: Optional[str]
    model: str
    workdir: str
    returncode: int = 0
    timed_out: bool = False
    duration_s: float = 0.0
    admitted: List[str] = field(default_factory=list)          # IDs promoted into the real DB
    audit: Dict[str, Dict[str, str]] = field(default_factory=dict)  # promotion verdicts

    def to_dict(self) -> Dict[str, Any]:
        return dict(self.__dict__)

    @property
    def ok(self) -> bool:
        return bool(self.admitted) and all(a["verdict"] == "PASS" for a in self.audit.values())


def _slot_info(d: DesignDB, spec_key: str) -> Dict[str, Any]:
    slot = d.slot_dir(spec_key)
    spec = d.read_json(slot / "spec.json", None)
    if spec is None:
        raise DesignDBError(f"unknown slot {spec_key[:12]}…")
    ver = d.read_json(slot / "verification.json", None)
    if ver is None:
        raise DesignDBError("slot has no frozen verification — run `spire db set-verification` first")
    manifest = d.read_json(d.manifest_path, {"slots": {}}).get("slots", {})
    names = [n for n, e in manifest.items() if e.get("spec_key") == spec_key]
    layers = sorted(p.stem for p in (slot / "lean" / "specs").glob("*.json")) if (slot / "lean").is_dir() else []
    return {"slot_dir": slot, "spec": spec, "verification": ver, "name": names[0] if names else None, "layers": layers}


def render_slot_agents_md(info: Dict[str, Any], spec_key: str, *, source: str, db_root: Path) -> str:
    spec, ver = info["spec"], info["verification"]
    slot_ref = info["name"] or spec_key
    ports = "\n".join(f"| `{p['name']}` | {p['dir']} | {p['width']} | {'signed' if p['signed'] else 'unsigned'} |"
                      for p in spec["ports"])
    method = ver.get("method")
    oracle = {"cec": "combinational equivalence against `golden.v` (yosys/abc)",
              "sim": "cycle-accurate trace equality on the frozen `tb.sv` + `vectors.dat`",
              "lean": "a kernel-checked Lean 4 proof that your design equals the golden "
                      f"({'trace equivalence over all input sequences' if spec.get('class') == 'sequential' else 'on every input'})"}.get(method, method)
    lean_block = ""
    if method == "lean":
        layers = ", ".join(f"`{l}`" for l in info["layers"]) or "none yet"
        lean_block = f"""
## This slot is Lean-gated — every insert needs a proof

Load the `design-db-lean-proof` skill before your first submission. In short:

1. `spire db verify <workdir>/design.py --slot {slot_ref} --workspace <workdir>/ws` — with no
   proof yet this exits 2 on purpose: it writes the Lean workspace (frozen `Spec.lean`,
   `Interface.lean`, `GoldenCircuit.lean`, the spec layers, every admitted design's modules, and
   your `D<hash>_Circuit.lean`) and names the proof file to write.
2. Write `<workdir>/ws/D<hash>_Proof.lean` ending in `theorem implements : <statement>` exactly as
   the message says. Proof shapes, in order of preference: through a spec layer
   (`(Layer.equiv _).mp (by …)`), as a delta against an admitted design
   (`fun i => (step i).trans (D<other>_Proof.implements i)`), or by `bv_decide` on the whole
   design for small bitwise/control logic. Sequential slot: a simulation relation and
   `Machine.trace_eq_of_rel`. Available spec layers: {layers}.
3. `cd <workdir>/ws && lake build` until it passes; read Lean's first error each time.
4. `spire db insert <workdir>/design.py --slot {slot_ref} --proof <workdir>/ws/D<hash>_Proof.lean --source {source}`

The gate regenerates the circuit model itself and audits the axioms: no `sorry`, no `axiom`, the
statement unchanged. A proof that does not check is rejected with the Lean log — fix the design or
the proof, never the frozen files. A nicer spec formulation can be added with `add-spec` (skill
`design-db-lean-spec`) — it must be proven equivalent to `Spec.Correct` and helps every later proof.
"""
    return f"""# Optimize design-DB slot `{slot_ref}`

You optimize ONE slot of the Spire design DB — a library of verified implementations of the same
subcircuit. Goal: propose structurally *different*, correct implementations that are cheaper (fewer
transistors / AIG nodes, lower AIG depth) than what the slot holds. This is a disposable candidate
DB; after you stop, the trusted host independently gates your submissions into the real library.

- spec_key: `{spec_key}`
- slot directory: `{db_root}/v1/{spec_key}/` — `golden.v` (the reference), `spec.json` (port
  contract), `starting_point.py` (the current implementation as spire source, when captured),
  `designs/` (admitted implementations with `metrics.json`)
- circuit class: {spec.get('class')} · oracle: {oracle}
- `$SPIREHDL_DB_PATH` is set to the disposable candidate DB.

## Interface (must match exactly; the module name is free)

| port | dir | width | signedness |
|---|---|---|---|
{ports}

## Workflow

Author in **spire** (this ecosystem's design language; Verilog is only the intermediate form):
`work/design.py` defining `build() -> Component/Netlist`. Start from `starting_point.py` or from the
best admitted design's `design.py`. Iterate with
`spire db verify work/design.py --slot {slot_ref}` (advisory PASS/FAIL, writes nothing), then submit
with `spire db insert work/design.py --slot {slot_ref} --source {source}`. Inspect results with
`spire db show {slot_ref} --pareto` — judge by what the DB reports, never by your own estimate.
Skills are in `.opencode/skills/` (`design-db-inspect`, `design-db-eval`, `design-db-insert`, …).
{lean_block}
## Rules

- Work only under `work/` (create it). **Never write into the candidate DB by hand** — use
  `spire db insert`; the trusted host regenerates and verifies every submitted design afterward.
- Do not fabricate metrics; the gate stamps them.
- `./remaining_time` shows the budget left. Do not stop early; when little time remains, the last
  useful act is one final `spire db insert` of your best passing design.
- Finish with one short paragraph: the slot and the candidate design_ids you submitted.
"""


def _dotenv_value(name: str) -> Optional[str]:
    dotenv = Path(__file__).resolve().parent.parent / ".env"
    if not dotenv.exists():
        return None
    for line in dotenv.read_text().splitlines():
        if line.startswith(f"{name}=") and "your-" not in line:
            return line.split("=", 1)[1].strip().strip('"').strip("'") or None
    return None


def render_slot_opencode_config(model_arg: str, yolo: bool) -> Dict[str, Any]:
    perms = _permissions(yolo)
    return {"$schema": "https://opencode.ai/config.json", "model": model_arg, "instructions": ["AGENTS.md"],
            "permission": perms,
            "agent": {"rtl": {"description": "Design-DB slot optimization agent (non-interactive).", "mode": "primary",
                              "model": model_arg, "permission": perms,
                              "tools": {"write": True, "edit": True, "bash": True, "read": True}}}}


def _copy_slot_db(real: DesignDB, spec_key: str, root: Path) -> DesignDB:
    """Make the disposable, slot-only DB exposed to the agent."""
    shadow = DesignDB(root / "candidate_db")
    if shadow.root.exists():
        raise DesignDBError(f"candidate DB already exists: {shadow.root}")
    shadow.v1.mkdir(parents=True)
    shutil.copytree(real.slot_dir(spec_key), shadow.slot_dir(spec_key))
    manifest = real.read_json(real.manifest_path, {"schema": 1, "slots": {}})
    manifest["slots"] = {n: e for n, e in manifest.get("slots", {}).items()
                         if e.get("spec_key") == spec_key}
    shadow.write_json(shadow.manifest_path, manifest)
    return shadow


def _stage_candidate_source(entry: Path, tmp: Path) -> Path:
    """Reconstruct the candidate's source layout for the target gate: ``design.py`` plus its stored
    import closure (``provenance.python_source.local_modules``, vendored by insert under
    ``entry/source/``), staged in their original layout relative to the design's directory — the
    loader puts that directory on ``sys.path``, so sibling imports resolve exactly as they did at
    submission. Returns ``(design.py path, staged top-level module names)`` — the entry's own file
    and an empty set when there is no closure. Closure paths must stay inside ``entry/source``, and
    no staged top-level module may shadow an installed or stdlib module (that would let a hostile
    helper hijack the gate's own imports)."""
    import importlib.util
    design = entry / "design.py"
    src_root = (entry / "source").resolve()
    prov = json.loads((entry / "provenance.json").read_text()) if (entry / "provenance.json").is_file() else {}
    rels = [r for r in (prov.get("python_source") or {}).get("local_modules", [])
            if (src_root / r).is_file()]
    if not rels:
        return design, set()
    for r in rels:
        if Path(r).is_absolute() or not (src_root / r).resolve().is_relative_to(src_root):
            raise DesignDBError(f"candidate helper module escapes its source store: {r!r}")
    base = os.path.commonpath([str(Path(r).parent) for r in rels])
    staged = tmp / "design"
    staged.mkdir(parents=True)
    names = set()
    for r in rels:
        dest = staged / Path(r).relative_to(base)
        top = dest.relative_to(staged).parts[0]
        name = top[:-3] if top.endswith(".py") else top
        # Probe with the name popped from sys.modules: an earlier candidate's helper of the same
        # name is cached there after its in-process gating and must not read as "installed".
        saved = sys.modules.pop(name, None)
        try:
            shadows = name in sys.stdlib_module_names or importlib.util.find_spec(name) is not None
        finally:
            if saved is not None:
                sys.modules[name] = saved
        if shadows:
            raise DesignDBError(f"candidate helper module {name!r} shadows an installed module")
        names.add(name)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes((src_root / r).read_bytes())
    (staged / "design.py").write_bytes(design.read_bytes())
    return staged / "design.py", names


def _judge_insert(judge: Any, spec_key: str, staged: Path, proof: Optional[Path], *,
                  target_db: DesignDB, provenance: str, judge_env: Optional[Dict[str, str]],
                  judge_mounts_ro: tuple):
    """Run the authoritative gate inside a judge container via spire's own CLI — one container
    per candidate, so agent-authored design.py never executes in the host process and cannot
    contaminate the process judging the next candidate. Contract: rc 0 + result JSON on stdout;
    rc 2 + `REJECTED (...)` on stderr for gate failures."""
    from core.agent_backend import RunLimits
    from core.sandbox import SandboxSpec
    argv = ["spire", "db", "insert", str(staged), "--slot", spec_key,
            "--source", provenance, "--db", str(Path(target_db.root).resolve())]
    if proof is not None:
        argv += ["--proof", str(proof)]
    res = judge.run_command(argv, SandboxSpec(
        workdir=staged.parent, network="none", limits=RunLimits(wall_clock_s=1800),
        env=dict(judge_env or {}), mounts_rw=(Path(target_db.root).resolve(),),
        mounts_ro=tuple(judge_mounts_ro)))
    if res.returncode == 0:
        out = json.loads(res.stdout[res.stdout.index("{"):])
        return SimpleNamespace(design_id=out["design_id"], deduped=out["deduped"],
                               metrics=out.get("metrics", {}))
    tail = (res.stderr or res.stdout or "").strip().splitlines()
    msg = tail[-1][:300] if tail else f"judge container exited {res.returncode}"
    if res.returncode == 2:
        raise VerificationError(msg)
    raise DesignDBError(msg)


def submit_candidate(spec_key: str, design_id: str, *, source_db: DesignDB,
                     target_db: DesignDB, provenance: str, judge: Any = None,
                     judge_env: Optional[Dict[str, str]] = None, judge_mounts_ro: tuple = (),
                     stage_root: Optional[Path] = None):
    """Submit one untrusted DB entry to the target DB's authoritative gate.

    With `judge` (a containerized Sandbox), the gate — the only step that executes the
    candidate's Python — runs inside a fresh judge container; staging then happens under
    `stage_root`, which must live inside the judge's work-root mount. Without it, the gate
    runs in-process (single-container mode)."""
    if Path(design_id).name != design_id:
        raise DesignDBError(f"invalid candidate design ID: {design_id!r}")
    entry = source_db.slot_dir(spec_key) / "designs" / design_id
    # The submitted *source* is what gets re-gated: design.py for spire/python entries (their
    # design.v is a derived artifact and never trusted), design.v for pure-Verilog submissions
    # (the gate accepts both; provenance records python_source only for the former).
    prov = json.loads((entry / "provenance.json").read_text()) if (entry / "provenance.json").is_file() else {}
    is_python = bool(prov.get("python_source")) or (entry / "design.py").is_file()
    design = entry / ("design.py" if is_python else "design.v")
    proofs = list((entry / "lean").glob("D*_Proof.lean"))
    method = target_db.read_json(target_db.slot_dir(spec_key) / "verification.json", {}).get("method")
    if not design.is_file():
        raise DesignDBError(f"candidate has no {design.name} source")
    if any(p.is_symlink() for p in entry.rglob("*")):
        raise DesignDBError("candidate entries may not contain symlinks")
    if method == "lean" and len(proofs) != 1:
        raise DesignDBError("Lean candidate must contain exactly one Proof.lean file")
    containerized = judge is not None and not getattr(judge, "runs_in_process", True)
    if not is_python:                        # Verilog source: nothing to stage, nothing executes
        if containerized:
            return _judge_insert(judge, spec_key, design, proofs[0] if proofs else None,
                                 target_db=target_db, provenance=provenance,
                                 judge_env=judge_env, judge_mounts_ro=judge_mounts_ro)
        return insert_design(spec_key, design, source=provenance, db=target_db.root,
                             proof=proofs[0] if proofs else None)
    import tempfile
    with tempfile.TemporaryDirectory(prefix="promote_",
                                     dir=str(stage_root) if containerized else None) as td:
        staged, names = _stage_candidate_source(entry, Path(td))
        if containerized:
            return _judge_insert(judge, spec_key, staged, proofs[0] if proofs else None,
                                 target_db=target_db, provenance=provenance,
                                 judge_env=judge_env, judge_mounts_ro=judge_mounts_ro)
        try:
            return insert_design(spec_key, staged, source=provenance, db=target_db.root,
                                 proof=proofs[0] if proofs else None)
        finally:
            for n in names:                  # a later candidate's same-named helper must reimport,
                sys.modules.pop(n, None)     # not silently reuse this one from the module cache



def submit_new_candidates(spec_key: str, *, source_db: DesignDB, target_db: DesignDB,
                          provenance: str, judge: Any = None,
                          judge_env: Optional[Dict[str, str]] = None, judge_mounts_ro: tuple = (),
                          stage_root: Optional[Path] = None) -> tuple[List[str], Dict[str, Dict[str, str]]]:
    """Submit new entries in creation order, retrying proofs unlocked by admissions."""
    admitted: List[str] = []
    audit: Dict[str, Dict[str, str]] = {}
    source_index = source_db.derive_index(spec_key)
    target_ids = set(target_db.derive_index(spec_key))

    def order(candidate_id):
        created = source_index[candidate_id].get("created")
        return (created if isinstance(created, (int, float)) else float("inf"), candidate_id)

    pending = sorted(set(source_index) - target_ids, key=order)
    while pending:
        retry, made_progress = [], False
        for candidate_id in pending:
            try:
                result = submit_candidate(spec_key, candidate_id, source_db=source_db,
                                          target_db=target_db, provenance=provenance,
                                          judge=judge, judge_env=judge_env,
                                          judge_mounts_ro=judge_mounts_ro, stage_root=stage_root)
            except (VerificationError, DesignDBError, OSError) as exc:
                audit[candidate_id] = {"verdict": "FAIL", "reason": str(exc).splitlines()[0][:300]}
                retry.append(candidate_id)
            else:
                audit.pop(candidate_id, None)
                audit[result.design_id] = {"verdict": "PASS", "reason": ""}
                if not result.deduped:
                    admitted.append(result.design_id)
                    made_progress = True
        if not made_progress:
            break
        pending = retry
    return admitted, audit


def run_slot_agent(spec_key: str, *, model: str, db: Optional[Any] = None, wall_clock_min: float = 10,
                   source: str = "agent:rtl-slot", work_root: Optional[Path] = None,
                   opencode_bin: str = "opencode", kickoff: Optional[str] = None,
                   mode: str = "single-container") -> SlotRunReport:
    """Run one agent against a disposable slot DB, then promote candidates through the real gate."""
    from core.agent_backend import RunLimits
    from core.sandbox import LocalSandbox, SandboxSpec, make_agent_sandbox, make_judge_sandbox

    d = DesignDB.open(db)
    info = _slot_info(d, spec_key)
    db_root = Path(d.root).resolve()
    provider, _, model_name = model.partition(":")
    if not model_name:
        raise DesignDBError("model must be provider:model, e.g. openrouter:z-ai/glm-5.2")
    model_arg = f"{provider}/{model_name}"

    workdir = Path(work_root or Path("runs") / f"slot_{spec_key[:10]}_{time.strftime('%Y%m%d-%H%M%S')}").resolve()
    if workdir.is_relative_to(db_root) or db_root.is_relative_to(workdir):
        raise DesignDBError("work root and real design DB must not contain one another")
    candidate_db = _copy_slot_db(d, spec_key, workdir)
    workspace = workdir / "workspace"
    (workspace / "work").mkdir(parents=True, exist_ok=True)
    (workspace / "AGENTS.md").write_text(render_slot_agents_md(
        info, spec_key, source=source, db_root=candidate_db.root))
    # Orchestrated containers self-provision from the mounted repo (entrypoint_agent.sh installs
    # the submodule-pinned spire into the image venv at start); the Lean toolchain rides in as a
    # read-only mount of the host's ELAN_HOME until the image bakes it (handover stage 5).
    repo_root = Path(__file__).resolve().parent.parent
    bootstrap = repo_root / ".devcontainer" / "entrypoint_agent.sh" if mode == "orchestrated" else None
    orch_env: Dict[str, str] = {}
    orch_mounts_ro: tuple = ()
    if mode == "orchestrated":
        orch_env["RTLSCOUT_REPO"] = str(repo_root)
        lake = shutil.which("lake")
        if lake:
            elan_root = Path(lake).resolve().parent.parent
            orch_env["ELAN_HOME"] = str(elan_root)
            orch_mounts_ro = (elan_root,)
        elif info["verification"].get("method") == "lean":
            raise DesignDBError("orchestrated Lean slot needs `lake` on the host PATH "
                                "(its ELAN_HOME is mounted into the containers)")
    session_id = f"{workdir.name}-{os.getpid()}"        # container names must not collide across
    sandbox = make_agent_sandbox(mode, session_id=session_id, work_root=workdir, run_index=0,
                                 bootstrap=bootstrap) or LocalSandbox()  # concurrent runs (docker 125)
    yolo = os.environ.get("RTLSCOUT_OPENCODE_YOLO") == "1" or not getattr(sandbox, "runs_in_process", True)
    (workspace / "opencode.json").write_text(json.dumps(render_slot_opencode_config(model_arg, yolo), indent=2))
    provision_design_db_skills(workspace)
    write_remaining_time_wrapper(SimpleNamespace(workdir=workdir, workspace=workspace))

    env: Dict[str, str] = {"SPIREHDL_DB_PATH": str(candidate_db.root), "HOME": str((workdir / "_ochome").resolve())}
    Path(env["HOME"]).mkdir(exist_ok=True)
    keyvar = _PROVIDER_ENV.get(provider)
    key = os.environ.get(keyvar) if keyvar else None
    if keyvar and not key:                                   # RTLScout convention: keys live in <repo>/.env
        key = _dotenv_value(keyvar)
    if keyvar and key:
        env[keyvar] = key

    slot_ref = info["name"] or spec_key
    kickoff = kickoff or (f"Optimize design-DB slot {slot_ref} as described in AGENTS.md: read the slot, produce "
                          f"structurally different correct implementations in spire, verify each with `spire db verify`, "
                          f"and submit each through `spire db insert --source {source}`"
                          + (" with its Lean proof" if info["verification"].get("method") == "lean" else "")
                          + ". Keep going until the time budget runs out.")
    skip_perm = " --dangerously-skip-permissions" if yolo else ""
    inner = f'exec {shlex.quote(opencode_bin)} run{skip_perm} --format json -m {model_arg} --agent rtl "$1"'
    wall_s = int(wall_clock_min * 60)
    (workdir / "_deadline_epoch").write_text(str(int(time.time() + wall_s)) if wall_s else "0")
    t0 = time.time()
    res = sandbox.run_command(["bash", "-c", inner, "opencode-rtl-slot", kickoff],
                              SandboxSpec(workdir=workspace, network="provider",
                                          limits=RunLimits(wall_clock_s=wall_s),
                                          env={**env, **orch_env}, mounts_ro=orch_mounts_ro))
    (workdir / "opencode_stdout.jsonl").write_text(res.stdout or "")
    (workdir / "opencode_stderr.txt").write_text(res.stderr or "")

    judge = None
    stage_root = None
    if mode == "orchestrated":
        judge = make_judge_sandbox(mode, session_id=session_id, work_root=workdir, run_index=0,
                                   bootstrap=bootstrap)
        stage_root = workdir / "_promote"
        stage_root.mkdir(exist_ok=True)
    admitted, audit = submit_new_candidates(spec_key, source_db=candidate_db, target_db=d,
                                            provenance=source, judge=judge,
                                            judge_env={**orch_env, "HOME": env["HOME"]},
                                            judge_mounts_ro=orch_mounts_ro, stage_root=stage_root)
    report = SlotRunReport(spec_key=spec_key, name=info["name"], method=info["verification"].get("method"), model=model,
                           workdir=str(workdir), returncode=res.returncode, timed_out=res.timed_out,
                           duration_s=round(time.time() - t0, 1), admitted=admitted, audit=audit)
    (workdir / "slot_run_report.json").write_text(json.dumps(report.to_dict(), indent=2))
    return report
