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

from rtlscout.design_db_skills import provision_design_db_skills
from rtlscout.opencode_backend import (NUDGE_MIN_REMAINING_S, SUMMARY_TURN_TIMEOUT_S, _PROVIDER_ENV,
                                   _extract_session_id, _permissions, _preserve_session_store,
                                   write_remaining_time_wrapper)

# The agent handed back before the wall clock ran out: continue its session until the budget is used up.
NUDGE_MAX_ROUNDS = 40                                        # runaway guard only; the wall clock is the real limit
SLOT_NUDGE_PROMPT = (
    "You still have time left and there is likely more to gain — do NOT stop yet, and do not hand back again "
    "before the deadline. Try a genuinely different implementation, or a further optimization of your best so far, "
    "verify it with `spire db verify` and submit it with `spire db insert`. You will be terminated automatically "
    "when the budget runs out; keep going until then."
)
SLOT_SUMMARY_PROMPT = (
    "The optimization session is over. Write `summary.md` in the current directory: what you submitted (design ids, "
    "structure, metrics), what the gate rejected and why, what you tried but could not verify or prove, and what you "
    "would try next. Do not modify designs and do not submit anything."
)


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
    resources: Optional[Dict[str, Any]] = None                  # enforced agent envelope (orchestrated mode)
    nudge_rounds: int = 0                                       # continuation turns after an early hand-back
    stop_reason: Optional[str] = None                           # timeout | completed | error (agent phase)
    agent_s: float = 0.0                                        # agent phase incl. nudges; duration_s adds promotion
    summary_turn: bool = False                                  # workspace/summary.md written by the agent
    session_json_saved: bool = False                            # opencode_session.json (prompts + responses)
    usage: Optional[Dict[str, Any]] = None                      # tokens and cost summed over the session's steps

    def to_dict(self) -> Dict[str, Any]:
        return dict(self.__dict__)

    @property
    def ok(self) -> bool:
        return bool(self.admitted) and all(a["verdict"] == "PASS" for a in self.audit.values())


def _usage_from_events(text: str) -> Dict[str, Any]:
    """Sum tokens and cost over the `step_finish` events of an `opencode run --format json` transcript."""
    u = {"input": 0, "output": 0, "reasoning": 0, "cache_write": 0, "cache_read": 0, "cost_usd": 0.0, "steps": 0}
    for line in text.splitlines():
        if '"step_finish"' not in line:
            continue
        try:
            part = json.loads(line).get("part", {})
        except (json.JSONDecodeError, ValueError):
            continue
        tok = part.get("tokens") or {}
        u["input"] += int(tok.get("input") or 0); u["output"] += int(tok.get("output") or 0)
        u["reasoning"] += int(tok.get("reasoning") or 0)
        u["cache_write"] += int((tok.get("cache") or {}).get("write") or 0)
        u["cache_read"] += int((tok.get("cache") or {}).get("read") or 0)
        u["cost_usd"] += float(part.get("cost") or 0); u["steps"] += 1
    u["cost_usd"] = round(u["cost_usd"], 4)
    return u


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


def render_slot_agents_md(info: Dict[str, Any], spec_key: str, *, source: str, db_root: Path,
                          resources: Optional[Dict[str, Any]] = None) -> str:
    """`resources` = the enforced envelope ({cpus, memory, wall_clock_min}); None when nothing is enforced."""
    spec, ver = info["spec"], info["verification"]
    slot_ref = info["name"] or spec_key
    ports = "\n".join(f"| `{p['name']}` | {p['dir']} | {p['width']} | {'signed' if p['signed'] else 'unsigned'} |"
                      for p in spec["ports"])
    method = ver.get("method")
    oracle = {"cec": "combinational equivalence against `golden.v` (yosys/abc)",
              "sim": "cycle-accurate trace equality on the frozen `tb.sv` + `vectors.dat`",
              "lean": "a kernel-checked Lean 4 proof that your design equals the golden "
                      f"({'trace equivalence over all input sequences' if spec.get('class') == 'sequential' else 'on every input'})",
              "lean-sat": "kernel-checked whole-design SAT equivalence (Lean `bv_decide`), generated "
                          "automatically — `verify` is advisory PASS/FAIL, `insert` gates; you write no proof"}.get(method, method)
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
    compute_block = ""
    if resources:
        compute_block = f"""
## Compute budget

This run is confined to **{resources['cpus']:g} CPU cores and {resources['memory']} of RAM** (a container quota;
`nproc` still reports the host's cores, so do not size parallel work from it) for **{resources['wall_clock_min']:g}
minutes** of wall clock (`./remaining_time`). Gate checks (`spire db verify`/`insert`, `lake build`) are
single-threaded; independent builds, simulations or evaluations may run in parallel within this budget.
"""
    return f"""# Optimize design-DB slot `{slot_ref}`

You optimize ONE slot of the Spire design DB — a library of verified implementations of the same
subcircuit. Goal: propose structurally *different*, correct implementations that improve the slot's
area/delay Pareto front. Area (transistors, AIG nodes) and delay (AIG depth) count equally: a design
is worth submitting if it beats every admitted design on one of the two without losing on the other,
or opens a new trade-off between them. This is a disposable candidate DB; after you stop, the
trusted host independently gates your submissions into the real library.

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
`spire db show {slot_ref} --pareto` — the non-dominated designs over area and delay, listed by area only
for readability, no priority implied — and judge by what the DB reports, never by your own estimate.
Skills are in `.opencode/skills/` (`design-db-inspect`, `design-db-eval`, `design-db-insert`, …).
{lean_block}{compute_block}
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


def _stage_candidate_source(entry: Path, tmp: Path) -> tuple:
    """Copy the candidate's source for the target gate: ``design.py`` plus its vendored import
    closure (``entry/source/``, stored by insert at the modules' entry-relative locations, so this
    is a verbatim copy — the loader puts the design's directory on ``sys.path`` and sibling imports
    resolve as they did at submission). Returns ``(staged design.py, staged top-level names)``; the
    entry's own file and an empty set when there is no closure. Guards: closure paths must stay
    inside ``entry/source``, and no staged top-level module may shadow an installed or stdlib
    module (a hostile helper could otherwise hijack the gate's own imports)."""
    import importlib.util
    design = entry / "design.py"
    src_root = (entry / "source").resolve()
    prov = json.loads((entry / "provenance.json").read_text()) if (entry / "provenance.json").is_file() else {}
    rels = [r for r in (prov.get("python_source") or {}).get("local_modules", [])
            if (src_root / r).is_file()]
    if not rels:
        return design, set()
    staged = tmp / "design"
    staged.mkdir(parents=True)
    names = set()
    for r in rels:
        rp = Path(r)
        if rp.is_absolute() or not (src_root / rp).resolve().is_relative_to(src_root):
            raise DesignDBError(f"candidate helper module escapes its source store: {r!r}")
        top = rp.parts[0]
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
        dest = staged / rp
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes((src_root / r).read_bytes())
    (staged / "design.py").write_bytes(design.read_bytes())
    return staged / "design.py", names


@dataclass
class JudgeContext:
    """A containerized promotion judge: the sandbox plus what its containers need — env for the
    bootstrap (RTLSCOUT_REPO / ELAN_HOME / HOME), extra read-only mounts (the Lean toolchain), and
    a staging root that lives inside the judge's work-root mount."""
    sandbox: Any
    env: Dict[str, str] = field(default_factory=dict)
    mounts_ro: tuple = ()
    stage_root: Optional[Path] = None


def _judge_insert(judge: JudgeContext, spec_key: str, staged: Path, proof: Optional[Path], *,
                  target_db: DesignDB, provenance: str):
    """Run the authoritative gate inside a judge container via spire's own CLI — one container
    per candidate, so agent-authored design.py never executes in the host process and cannot
    contaminate the process judging the next candidate. Contract: rc 0 + result JSON on stdout;
    rc 2 + `REJECTED (...)` on stderr for gate failures."""
    from rtlscout.agent_backend import RunLimits
    from rtlscout.sandbox import SandboxSpec
    argv = ["spire", "db", "insert", str(staged), "--slot", spec_key,
            "--source", provenance, "--db", str(Path(target_db.root).resolve())]
    if proof is not None:
        argv += ["--proof", str(proof)]
    res = judge.sandbox.run_command(argv, SandboxSpec(
        workdir=staged.parent, network="none", limits=RunLimits(wall_clock_s=1800),
        env=dict(judge.env), mounts_rw=(Path(target_db.root).resolve(),),
        mounts_ro=tuple(judge.mounts_ro)))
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
                     target_db: DesignDB, provenance: str,
                     judge: Optional[JudgeContext] = None):
    """Submit one untrusted DB entry to the target DB's authoritative gate.

    With a `judge`, the gate — the only step that executes the candidate's Python — runs
    inside a fresh judge container, staged under the judge's stage_root. Without it, the
    gate runs in-process (single-container mode)."""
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
    proof = proofs[0] if method == "lean" and proofs else None   # lean-sat stores its generated proof as evidence only
    if not is_python:                        # Verilog source: nothing to stage, nothing executes
        if judge is not None:
            return _judge_insert(judge, spec_key, design, proof,
                                 target_db=target_db, provenance=provenance)
        return insert_design(spec_key, design, source=provenance, db=target_db.root,
                             proof=proof)
    import tempfile
    with tempfile.TemporaryDirectory(prefix="promote_",
                                     dir=str(judge.stage_root) if judge else None) as td:
        staged, names = _stage_candidate_source(entry, Path(td))
        if judge is not None:
            return _judge_insert(judge, spec_key, staged, proof,
                                 target_db=target_db, provenance=provenance)
        try:
            return insert_design(spec_key, staged, source=provenance, db=target_db.root,
                                 proof=proof)
        finally:
            for n in names:                  # a later candidate's same-named helper must reimport,
                sys.modules.pop(n, None)     # not silently reuse this one from the module cache



def submit_new_candidates(spec_key: str, *, source_db: DesignDB, target_db: DesignDB,
                          provenance: str,
                          judge: Optional[JudgeContext] = None) -> tuple[List[str], Dict[str, Dict[str, str]]]:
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
                                          target_db=target_db, provenance=provenance, judge=judge)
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
                   mode: str = "single-container", agent_cpus: Optional[float] = None,
                   agent_memory: Optional[str] = None) -> SlotRunReport:
    """Run one agent against a disposable slot DB, then promote candidates through the real gate.
    `agent_cpus` / `agent_memory` set the Docker quota of the agent container and of the judge containers that
    re-run the gate at promotion (orchestrated mode; defaults 4 / 8g); the enforced envelope is written into the
    agent's AGENTS.md and the run report."""
    from rtlscout.agent_backend import RunLimits
    from rtlscout.sandbox import LocalSandbox, SandboxSpec, make_agent_sandbox, make_judge_sandbox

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
    limits = {k: v for k, v in (("cpus", agent_cpus), ("memory", agent_memory)) if v is not None}
    resources = None
    if mode == "orchestrated":
        resources = {"cpus": 4, "memory": "8g", **limits, "wall_clock_min": wall_clock_min}
    elif limits:
        print(f"warning: --agent-cpus/--agent-memory are enforced only in orchestrated mode; ignored ({limits})",
              file=sys.stderr)
    (workspace / "AGENTS.md").write_text(render_slot_agents_md(
        info, spec_key, source=source, db_root=candidate_db.root, resources=resources))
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
    session_id = f"{workdir.parent.name}-{workdir.name}-{os.getpid()}"   # container names must not collide across
    sandbox = make_agent_sandbox(mode, session_id=session_id, work_root=workdir, run_index=0,
                                 bootstrap=bootstrap, **limits) or LocalSandbox()  # concurrent runs (docker 125)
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
    transcript = [res.stdout or ""]
    oc_session = _extract_session_id(res.stdout or "")
    deadline = t0 + wall_s if wall_s else None
    def _continue(prompt: str, timeout_s: int, network: str = "provider"):
        cont = (f'exec {shlex.quote(opencode_bin)} run --session {shlex.quote(oc_session)}{skip_perm} --format json '
                f'-m {model_arg} --agent rtl "$1"')
        return sandbox.run_command(["bash", "-c", cont, "opencode-rtl-slot", prompt],
                                   SandboxSpec(workdir=workspace, network=network,
                                               limits=RunLimits(wall_clock_s=max(1, timeout_s)),
                                               env={**env, **orch_env}, mounts_ro=orch_mounts_ro))

    nudges = 0                                           # nudge until the deadline; a quiet round is not "done"
    while (oc_session and deadline is not None and not res.timed_out and nudges < NUDGE_MAX_ROUNDS
           and deadline - time.time() > NUDGE_MIN_REMAINING_S):
        res = _continue(SLOT_NUDGE_PROMPT, int(deadline - time.time()))
        transcript.append(res.stdout or ""); nudges += 1
    agent_s = round(time.time() - t0, 1)
    stop_reason = "timeout" if res.timed_out else ("completed" if res.returncode == 0 else "error")
    summary_ok = False
    if oc_session:                                       # summary turn, outside the budget
        sr = _continue(SLOT_SUMMARY_PROMPT, SUMMARY_TURN_TIMEOUT_S)
        transcript.append(sr.stdout or ""); summary_ok = sr.returncode == 0 and (workspace / "summary.md").is_file()
    (workdir / "opencode_stdout.jsonl").write_text("\n".join(transcript))
    (workdir / "opencode_stderr.txt").write_text(res.stderr or "")
    session_saved = bool(oc_session) and _export_session(sandbox, workspace, {**env, **orch_env}, opencode_bin,
                                                          oc_session, workdir / "opencode_session.json")

    judge = None
    if mode == "orchestrated":
        stage_root = workdir / "_promote"
        stage_root.mkdir(exist_ok=True)
        judge = JudgeContext(
            sandbox=make_judge_sandbox(mode, session_id=session_id, work_root=workdir, run_index=0,
                                       bootstrap=bootstrap, **limits),
            env={**orch_env, "HOME": env["HOME"]}, mounts_ro=orch_mounts_ro, stage_root=stage_root)
    admitted, audit = submit_new_candidates(spec_key, source_db=candidate_db, target_db=d,
                                            provenance=source, judge=judge)
    _preserve_session_store(Path(env["HOME"]), workdir)  # keep the small session store, drop the ~100 MB HOME
    shutil.rmtree(env["HOME"], ignore_errors=True)
    report = SlotRunReport(spec_key=spec_key, name=info["name"], method=info["verification"].get("method"), model=model,
                           workdir=str(workdir), returncode=res.returncode, timed_out=res.timed_out,
                           duration_s=round(time.time() - t0, 1), admitted=admitted, audit=audit, resources=resources,
                           nudge_rounds=nudges, stop_reason=stop_reason, agent_s=agent_s, summary_turn=summary_ok,
                           session_json_saved=session_saved, usage=_usage_from_events("\n".join(transcript)))
    (workdir / "slot_run_report.json").write_text(json.dumps(report.to_dict(), indent=2))
    return report


def _export_session(sandbox, workspace: Path, env: Dict[str, str], opencode_bin: str, sid: str, dest: Path) -> bool:
    """`opencode export` of the whole session (prompts + responses) into `dest`; best effort, two attempts."""
    from rtlscout.agent_backend import RunLimits
    from rtlscout.sandbox import SandboxSpec
    tmp = workspace / f"_export_{sid}.json"                    # a file, not a pipe: opencode's stdout truncates
    for attempt in (1, 2):
        try:
            exp = sandbox.run_command(
                ["bash", "-c", f"exec {shlex.quote(opencode_bin)} export {shlex.quote(sid)} > {shlex.quote(tmp.name)}",
                 "opencode-export"],
                SandboxSpec(workdir=workspace, network="none", limits=RunLimits(wall_clock_s=60), env=env))
            out = tmp.read_text() if tmp.exists() else ""
            brace = out.find("{")
            if exp.returncode == 0 and brace != -1:
                json.loads(out[brace:]); dest.write_text(out[brace:]); tmp.unlink(missing_ok=True)
                return True
        except (json.JSONDecodeError, ValueError, OSError):
            pass
        if attempt == 1:
            time.sleep(2)
    tmp.unlink(missing_ok=True)
    return False
