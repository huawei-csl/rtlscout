"""Fill the Spire design DB with RTLScout — the non-agentic campaign filler (R1).

``fill_slot`` turns a DB slot into an **ephemeral RTLScout benchmark** (auto description/metadata;
the slot's golden as the CEC reference; an advisory data-driven ``tb.sv`` — the slot's frozen sim tb
when present, else golden-simulated random/corner vectors), runs a normal campaign
(``run_multirun`` with ``BackendConfig(reeval=True)``), and pushes **every verification-passing
candidate through Spire's
insert gate** — the gate re-verifies each design against the slot's frozen verification, so the
campaign's own numbers never decide admission. The slot's own golden is **seeded first**
(``seed_original``) as the selection floor / report baseline.

``rtlscout_fill`` / ``make_rtlscout_fill`` adapt this as the decorator's ``fill=`` hook.
The per-technology PPA scorer ("db-score", backing the ``design-db-score`` skill) lives in
``rtlscout.design_db_score``.

Direction note: RTLScout imports Spire (this module imports ``spire.design_db``); Spire never
imports RTLScout back.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from spire.design_db import DesignDB, DesignDBError, insert_design, seed_original
from spire.design_db.verify import VerificationError, read_verification
# Reuse the S3 harness internals for the advisory tb (same-family repos, deliberate reuse).
from spire.design_db.verify_sim import (_ports_split, _run_verilator, _tb_text, _top_module_name,
                                        generate_auto_stimulus)

#: objective (selection vocabulary) -> RTLScout cost metric driving the campaign. PPA metrics need
#: the tech_eval/OpenROAD stack per eval — 'transistors' is the fast, always-available default.
#: The cycle objectives of contract slots: Spire's `arp` (mean cycles per run) ranks like `area_runtime_product`
#: (cycles summed over the runs), `warp` is the worst-case product.
OBJECTIVE_TO_COST = {"area": "transistors", "delay": "delay", "adp": "area_delay_product",
                     "arp": "area_runtime_product", "warp": "worst_area_runtime_product"}

FILL_MODEL_ENV = "RTLSCOUT_FILL_MODEL"


@dataclass
class FillReport:
    spec_key: str
    seeded: Optional[str] = None
    attempted: int = 0
    admitted: List[str] = field(default_factory=list)
    deduped: int = 0
    rejected: int = 0
    errors: List[str] = field(default_factory=list)
    runs_root: Optional[str] = None
    backend: str = "react"
    flow: str = "eval"
    audit: Dict[str, Dict[str, str]] = field(default_factory=dict)   # direct flow: trusted promotion verdicts

    def to_dict(self) -> Dict[str, Any]:
        return dict(self.__dict__)

    @property
    def ok(self) -> bool:
        if self.flow == "direct":
            return bool(self.admitted) and all(a["verdict"] == "PASS" for a in self.audit.values())
        return bool(self.admitted or self.deduped or self.seeded)


def _load_slot(db: Optional[Any], spec_key: str):
    d = DesignDB.open(db)
    slot = d.slot_dir(spec_key)
    spec = d.read_json(slot / "spec.json", None)
    if spec is None:
        raise DesignDBError(f"unknown slot {spec_key[:12]}… — register it first")
    return d, slot, spec


def _sanitize(name: str) -> str:
    out = re.sub(r"\W+", "_", name).strip("_") or "design"
    return out if out[0].isalpha() else "m_" + out


def _describe(spec: Dict[str, Any], module_name: str) -> str:
    lines = [f"Optimize this combinational/sequential block. Write a Verilog module named "
             f"`{module_name}` with exactly these ports:", ""]
    for p in spec["ports"]:
        lines.append(f"  - {p['dir']:6s} {p['name']}  ({p['width']} bit"
                     f"{'s' if p['width'] != 1 else ''}{', signed' if p['signed'] else ''})")
    lines += ["", "The module must be functionally equivalent to the reference behavior checked by "
              "the testbench; it is additionally verified against a golden reference. Minimize the "
              "cost metric."]
    return "\n".join(lines) + "\n"


def _materialize_benchmark(slot: Path, spec: Dict[str, Any], verification: Dict[str, Any],
                           bench_dir: Path, module_name: str, n_advisory_vectors: int,
                           sim_budget_s: float) -> None:
    """Write an ephemeral RTLScout benchmark dir for one slot."""
    bench_dir.mkdir(parents=True)
    golden_text = (slot / "golden.v").read_text()
    golden_top = _top_module_name(golden_text)
    if golden_top != module_name:      # rtlscout synthesizes the reference with the design's top name
        golden_text = re.sub(rf"\bmodule\s+{re.escape(golden_top)}\b",
                             f"module {module_name}", golden_text, count=1)
    (bench_dir / "golden.v").write_text(golden_text)
    (bench_dir / "description.txt").write_text(_describe(spec, module_name))
    (bench_dir / "metadata.json").write_text(json.dumps({
        "name": bench_dir.name, "module_name": module_name,
        "golden_reference": "golden.v", "golden_reference_language": "verilog",
        "generator": {"tool": "design_db_fill", "spec_key": slot.name,
                      "at": time.strftime("%Y-%m-%dT%H:%M:%S")},
    }, indent=2) + "\n")

    if (slot / "tb.sv").exists() and (slot / "vectors.dat").exists():
        # A frozen sim verification exists — its tb doubles as the benchmark tb (contract-compatible).
        tb_text = (slot / "tb.sv").read_text().replace("`DUT", module_name)
        (bench_dir / "tb.sv").write_text(tb_text)
        shutil.copyfile(slot / "vectors.dat", bench_dir / "vectors.dat")
        return

    # Tier-0 slot: build an advisory golden-simulated vector tb (CEC stays the authority).
    ins, outs, clk, rst = _ports_split(spec)
    vectors = generate_auto_stimulus(ins, n_advisory_vectors, seed=0, sequential=clk is not None)
    with tempfile.TemporaryDirectory(prefix="fill_advtb_") as td:
        w = Path(td)
        (w / "golden.v").write_text(golden_text)
        (w / "inputs.dat").write_text(
            "\n".join(" ".join(str(v[p["name"]]) for p in ins) for v in vectors) + "\n")
        (w / "tb_gen.sv").write_text(_tb_text("gen", ins, outs, clk, rst))
        _run_verilator([w / "tb_gen.sv", w / "golden.v"], w, module_name, sim_budget_s)
        shutil.copyfile(w / "vectors.dat", bench_dir / "vectors.dat")
    (bench_dir / "tb.sv").write_text(
        _tb_text("check", ins, outs, clk, rst).replace("`DUT", module_name))


def _harvest_candidates(runs_root: Path) -> List[Path]:
    """All verification-passing candidate design files across a campaign's eval snapshots."""
    files: List[Path] = []
    for top in sorted(runs_root.glob("run_*/**/result.json")):
        if "/eval_" in str(top):
            continue
        workdir = top.parent
        for eval_dir in sorted(workdir.glob("eval_*"),
                               key=lambda p: int(p.name.split("_")[1])):
            rj = eval_dir / "result.json"
            try:
                res = json.loads(rj.read_text())
            except (OSError, json.JSONDecodeError):
                continue
            if not res.get("passed"):
                continue
            ws = eval_dir / "workspace"
            named = res.get("design_file")
            cands = ([ws / named] if named else []) + [ws / "design.v", ws / "design.sv"]
            for c in cands:
                if c.exists():
                    files.append(c)
                    break
    return files


def fill_slot(spec_key: str, *, model: str, db: Optional[Any] = None, backend: str = "react", flow: str = "eval",
              wall_clock_min: float = 10.0, source: str = "agent:rtl-slot", work_root: Optional[Path] = None,
              opencode_bin: str = "opencode", mode: str = "single-container",
              objective: str = "area", cost_metric: Optional[str] = None,
              module_name: Optional[str] = None, total_runs: int = 1, max_steps: int = 12,
              max_concurrent: int = 1, language: str = "spirehdl",
              n_advisory_vectors: int = 64, sim_budget_s: float = 300.0,
              keep_runs: bool = False, seed_baseline: bool = True, agent_cpus: Optional[float] = None,
              agent_memory: Optional[str] = None, reference_db: Optional[Any] = None,
              agent_proof_check: str = "basic") -> FillReport:
    """Run an RTLScout campaign against one slot and admit every passing candidate.

    Raises ``DesignDBError`` for unusable slots (unknown / unverified — freeze a verification
    first: ``spire db set-verification --slot <key> …``).
    """
    if flow == "direct":
        if backend != "opencode":
            raise DesignDBError("flow 'direct' needs backend 'opencode' (the react agent has no shell for spire db)")
        return _fill_slot_direct(spec_key, model=model, db=db, wall_clock_min=wall_clock_min, source=source,
                                 work_root=work_root, opencode_bin=opencode_bin, mode=mode, agent_cpus=agent_cpus,
                                 agent_memory=agent_memory, reference_db=reference_db,
                                 agent_proof_check=agent_proof_check)
    if agent_proof_check != "basic":
        raise DesignDBError("--agent-proof-check requires flow 'direct'")
    if reference_db is not None:
        raise DesignDBError("a reference DB needs flow 'direct'")
    if backend != "react":
        raise DesignDBError("backend 'opencode' with flow 'eval' is not implemented yet; use flow 'direct'")

    d, slot, spec = _load_slot(db, spec_key)
    verification = read_verification(d, spec_key)
    if verification is None:
        raise DesignDBError(
            "slot has no frozen verification — freeze one first: "
            "spire db set-verification --slot <key> [--cec | --auto | --stimulus <file>]")

    report = FillReport(spec_key=spec_key)
    if seed_baseline and (verification.get("starting_point") or {}).get("admitted", True) is not False:
        report.seeded = seed_original(spec_key, db=db).design_id     # not a starting point frozen as not admitted

    module = module_name or _sanitize(spec.get("name", "design"))
    from rtlscout.cost import COST_METRICS  # rtlscout-side import, deliberately local
    cost = cost_metric or OBJECTIVE_TO_COST.get(str(objective), "transistors")
    if cost not in COST_METRICS:
        cost = "transistors"

    tmp_ctx = None
    if keep_runs:
        root = Path(tempfile.mkdtemp(prefix="rtlscout_fill_"))
    else:
        tmp_ctx = tempfile.TemporaryDirectory(prefix="rtlscout_fill_")
        root = Path(tmp_ctx.name)
    try:
        bench_root = root / "benchmarks"
        _materialize_benchmark(slot, spec, verification, bench_root / module, module,
                               n_advisory_vectors, sim_budget_s)
        from rtlscout.agent_backend import BackendConfig
        from rtlscout.multirun import run_multirun
        run_multirun(
            benchmark_name=module, model=model, total_runs=total_runs,
            max_concurrent=max_concurrent, max_steps=max_steps, cost_metric=cost,
            language=language, benchmarks_root=bench_root, runs_root=root / "runs",
            skip_cec=(verification.get("method") != "cec"),
            backend_cfg=BackendConfig(name="react", reeval=True))

        for cand in _harvest_candidates(root / "runs"):
            report.attempted += 1
            source = f"rtlscout:{model.split(':', 1)[-1]}:{cand.parent.parent.name}"
            try:
                res = insert_design(spec_key, cand, source=source, db=db)
            except VerificationError as exc:
                report.rejected += 1
                report.errors.append(f"{cand.parent.parent.name}: {type(exc).__name__}: "
                                     f"{str(exc).splitlines()[0][:160]}")
                continue
            if res.deduped:
                report.deduped += 1
            else:
                report.admitted.append(res.design_id)
        if keep_runs:
            report.runs_root = str(root)
    finally:
        if tmp_ctx is not None:
            tmp_ctx.cleanup()
    return report


def make_rtlscout_fill(**cfg):
    """A configured ``fill=`` hook for ``@from_design_db`` — e.g.
    ``fill=make_rtlscout_fill(model="openrouter:z-ai/glm-5.2", total_runs=2)``."""
    def _fill(spec_key: str, db_root: Optional[Any] = None, objective: str = "area",
              metric: Optional[str] = None, **_ignored) -> None:
        fill_slot(spec_key, db=db_root, objective=objective, **cfg)
    return _fill


def rtlscout_fill(spec_key: str, db_root: Optional[Any] = None, objective: str = "area",
                  metric: Optional[str] = None, **overrides) -> None:
    """The default ``fill=`` hook. The model comes from ``$RTLSCOUT_FILL_MODEL`` (no silent
    default — generation spends budget, so the choice must be explicit)."""
    model = overrides.pop("model", None) or os.environ.get(FILL_MODEL_ENV)
    if not model:
        raise DesignDBError(f"rtlscout_fill needs a model: set ${FILL_MODEL_ENV} or use "
                            f"make_rtlscout_fill(model=...)")
    fill_slot(spec_key, db=db_root, objective=objective, model=model, **overrides)


# --- db score: per-technology PPA enrichment ---------------------------------------------------


def _fill_slot_direct(spec_key: str, *, model: str, db: Optional[Any], wall_clock_min: float, source: str,
                      work_root: Optional[Path], opencode_bin: str, mode: str, agent_cpus: Optional[float] = None,
                      agent_memory: Optional[str] = None, reference_db: Optional[Any] = None,
                      agent_proof_check: str = "basic") -> FillReport:
    """`--flow direct`: one OpenCode agent works on the slot itself (no benchmark, no ./evaluate_design);
    it proposes in a disposable DB, then the trusted host promotes through Spire's gate."""
    from rtlscout.design_db_slot_run import run_slot_agent
    r = run_slot_agent(spec_key, model=model, db=db, wall_clock_min=wall_clock_min, source=source,
                       work_root=work_root, opencode_bin=opencode_bin, mode=mode, agent_cpus=agent_cpus,
                       agent_memory=agent_memory, reference_db=reference_db,
                       agent_proof_check=agent_proof_check)
    errors = [] if r.returncode in (0, 124) else [f"opencode exited {r.returncode}"]
    if r.timed_out:
        errors.append("wall clock reached (agent terminated; submitted candidates still gated)")
    rejected = sum(v["verdict"] == "FAIL" for v in r.audit.values())
    return FillReport(spec_key=spec_key, admitted=list(r.admitted), attempted=len(r.audit), rejected=rejected, errors=errors,
                      runs_root=r.workdir, backend="opencode", flow="direct", audit=dict(r.audit))
