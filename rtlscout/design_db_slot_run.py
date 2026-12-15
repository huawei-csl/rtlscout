"""Slot-first OpenCode run: an agent proposes in a disposable DB; Spire judges the proposal.

The agent sees a slot-only copy of the design DB and may verify/insert candidates there. It never
needs write access to the real DB. After the sandbox stops, the host sends each proposed
``design.py`` and ``Proof.lean`` through Spire's real insert gate. Failed candidates leave no state
to repair, and the gate regenerates every derived artifact from the submitted source.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Optional, Sequence

from spire.design_db import DesignDB, DesignDBError, add_lean_module, insert_design
from spire.design_db.verify import VerificationError, current_record, read_verification
from spire.design_db.verify_sim import _top_module_name

from rtlscout import paths
from rtlscout.design_db_skills import provision_design_db_skills
from rtlscout.lean_judge import run_judge
from rtlscout.opencode_backend import (NUDGE_MIN_REMAINING_S, SUMMARY_TURN_TIMEOUT_S, _PROVIDER_ENV,
                                   _extract_session_id, _permissions, _preserve_session_store,
                                   write_remaining_time_wrapper)
from rtlscout.reference_check import _best_ranked, reference_check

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
    modules: Dict[str, Dict[str, str]] = field(default_factory=dict)  # Lean library modules, promoted before designs
    reference_db: Optional[List[str]] = None                    # other runs' DBs copied into the workspace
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
    ver = read_verification(d, spec_key)                              # in the current form: method and spec
    if ver is None:
        raise DesignDBError("slot has no frozen verification — run `spire db set-verification` first")
    manifest = d.read_json(d.manifest_path, {"slots": {}}).get("slots", {})
    names = [n for n, e in manifest.items() if e.get("spec_key") == spec_key]
    layers = sorted(p.stem for p in (slot / "lean" / "specs").glob("*.json")) if (slot / "lean").is_dir() else []
    desc, golden = slot / "description.md", slot / "golden.v"
    return {"slot_dir": slot, "spec": spec, "verification": ver, "name": names[0] if names else None, "layers": layers,
            "description": desc.read_text() if desc.is_file() else None,
            "top": _top_module_name(golden.read_text()) if golden.is_file() else None}


def render_slot_agents_md(info: Dict[str, Any], spec_key: str, *, source: str, db_root: Path,
                          resources: Optional[Dict[str, Any]] = None,
                          references: Sequence[Dict[str, Any]] = ()) -> str:
    """`resources` = the enforced envelope ({cpus, memory, wall_clock_min}); None when nothing is enforced.
    `references` = other runs' DBs copied into the workspace (`_copy_reference_db`); contract slots only."""
    spec, ver = info["spec"], info["verification"]
    if contract_arm(ver):
        return render_contract_agents_md(info, spec_key, source=source, db_root=db_root, resources=resources,
                                         references=references)
    if references:
        raise DesignDBError("a reference DB is supported for contract slots only")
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

1. `spire db verify <workdir>/<your_design>.py --slot {slot_ref} --workspace <workdir>/ws` — with no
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
4. `spire db insert <workdir>/<your_design>.py --slot {slot_ref} --proof <workdir>/ws/D<hash>_Proof.lean
   --source {source}`

The gate regenerates the circuit model itself and audits the axioms: no `sorry`, no `axiom`, the
statement unchanged. A proof that does not check is rejected with the Lean log — fix the design or
the proof, never the frozen files. A nicer spec formulation can be added with `add-spec` (skill
`design-db-lean-spec`) — it must be proven equivalent to `Spec.Correct` and helps every later proof.
"""
    compute_block = _compute_block(resources)
    cost_block = _golden_cost_section(ver, slot_ref)
    if ver.get("objective"):                                 # the slot ranks by one number: see its Cost section
        goal = (f"Goal: propose structurally *different*, correct implementations with a lower cost. The slot ranks\n"
                f"its designs by `{ver['objective']}` (see Cost below): a design is worth submitting if it costs less "
                f"than the best\nadmitted one.")
        inspect = (f"`spire db show {slot_ref} --objective {ver['objective']}` — the admitted designs ranked by the "
                   f"slot's cost —")
    else:
        measures = ("Area (transistors, AIG nodes) and delay (AIG depth)" if not ver.get("rtlscout_metric") else
                    "Area and delay (as the gate measures them, see Cost below)")
        goal = (f"Goal: propose structurally *different*, correct implementations that improve the slot's\n"
                f"area/delay Pareto front. {measures} count equally: a design\n"
                f"is worth submitting if it beats every admitted design on one of the two without losing on the "
                f"other,\n"
                f"or opens a new trade-off between them.")
        inspect = (f"`spire db show {slot_ref} --pareto` — the non-dominated designs over area and delay, listed by "
                   f"area only\nfor readability, no priority implied —")
    return f"""# Optimize design-DB slot `{slot_ref}`

You optimize ONE slot of the Spire design DB — a library of verified implementations of the same
subcircuit. {goal} This is a disposable candidate DB; after you stop, the
trusted host independently gates your submissions into the real library.

- spec_key: `{spec_key}`
- slot directory: `{db_root}/v1/{spec_key}/` — `golden.v` (the reference), `spec.json` (port
  contract), `starting_point.py` (the current implementation as spire source, when captured),
  `designs/` (admitted implementations with `metrics.json`)
- circuit class: {spec.get('class')} · oracle: {oracle}
- `$SPIREHDL_DB_PATH` is set to the disposable candidate DB.
{cost_block}
## Interface (must match exactly; the module name is free)

| port | dir | width | signedness |
|---|---|---|---|
{ports}

## Workflow

Author in **spire** (this ecosystem's design language; Verilog is only the intermediate form): one
file per design in `work/`, any name: every command takes its path (shown as `work/<your_design>.py`). It defines
`build() -> Component/Netlist`. Start from `starting_point.py` or from the best admitted design's `design.py`.
Iterate with `spire db verify work/<your_design>.py --slot {slot_ref}` (advisory PASS/FAIL, writes nothing), then
submit with `spire db insert work/<your_design>.py --slot {slot_ref} --source {source}`. Inspect results with
{inspect} and judge by what the DB reports, never by your own estimate.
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


def _compute_block(resources: Optional[Dict[str, Any]]) -> str:
    if not resources:
        return ""
    return f"""
## Compute budget

This run is confined to **{resources['cpus']:g} CPU cores and {resources['memory']} of RAM** (a container quota;
`nproc` still reports the host's cores, so do not size parallel work from it) for **{resources['wall_clock_min']:g}
minutes** of wall clock (`./remaining_time`). A Lean build (`lake build`, and the proof check inside
`spire db verify`/`insert`) is multi-threaded and can use the whole quota, while simulations and evaluations use one
core each.
"""


def contract_arm(ver: Dict[str, Any]) -> Optional[str]:
    """The arm of a contract slot, one judged against the task in its `description.md` instead of the golden (the
    record's `spec` is `contract`): its method, `lean` (a proof of the slot's statement) or `sim` (the slot's own
    testbench); None for any other slot."""
    ver = current_record(ver)
    return ver.get("method") if ver.get("spec") == "contract" else None


def _demote(md: str, levels: int) -> str:
    """The Markdown text with every heading `levels` deeper (fenced code untouched)."""
    out, fenced = [], False
    for line in md.splitlines():
        if line.startswith("```"):
            fenced = not fenced
        elif not fenced and re.match(r"#{1,6} ", line):
            line = "#" * levels + line
        out.append(line)
    return "\n".join(out)


def _tb_checks(ver: Dict[str, Any]) -> str:
    """The slot's extra testbench runs, e.g. "the check `adversary` (`-GENV=2`, at most `WORST_CYCLES` cycles)"."""
    parts = []
    for c in ver.get("testbench_checks") or []:
        limit = c.get("max_cycles")
        limit = "" if limit is None else f", at most `{str(limit).strip('<>')}` cycles"
        parts.append(f"`{c['name']}` (`{' '.join(c.get('args') or [])}`{limit})")
    if not parts:
        return ""
    return ("the check " if len(parts) == 1 else "the checks ") + ", ".join(parts)


def _delay_rule(ver: Dict[str, Any]) -> str:
    """ "the gate rejects a design whose delay is above …" for a slot with a delay limit, else "". """
    limit, setting = ver.get("delay_limit"), ver.get("rtlscout_metric")
    checked = ("at `spire db cost` and `insert`; `spire db verify` does not measure the delay" if setting else
               "at `spire db verify`, `insert` and `cost`")
    return ("" if limit is None else f"the gate rejects a design whose delay is above **{limit}"
            f"{' ps' if setting else ''}** ({checked})")


def _measured_by(ver: Dict[str, Any], slot_ref: str, ranking: str) -> str:
    """Where a slot's area and delay come from, the gate's built-in `transistors` system or the slot's
    `rtlscout_metric`, and the command that shows the ranking (`ranking`: its arguments but the system)."""
    from spire.design_db.annotate import rtlscout_system
    setting = ver.get("rtlscout_metric")
    if setting:
        system = rtlscout_system(setting)
        args = ", ".join(f"`{k}` {v}" for k, v in setting.items() if k != "name")
        return (f"Area and delay are measured by the gate with RTLScout's cost `{setting['name']}`"
                f"{f' ({args})' if args else ''}, the same for every design: synthesis to the technology's cells, "
                f"the delay in ps on the longest path between registers and ports. They are the `{system}` "
                f"measurement system. The ranking: "
                f"`spire db show {slot_ref} {ranking} --metric {system}`.")
    return (f"Area and delay are the gate's built-in estimates, the same for every design: the transistor count "
            f"and the AIG depth (the logic levels of the longest path between registers and ports), the "
            f"`transistors` measurement system. The ranking: "
            f"`spire db show {slot_ref} {ranking} --metric transistors`.")


def _golden_cost_section(ver: Dict[str, Any], slot_ref: str) -> str:
    """The Cost section of a slot judged against its golden, "" when its record has no cost settings (`spire db
    set-verification --settings`): the slot's objective, its delay limit, where area and delay come from
    (`_measured_by`, the text a contract slot gets) and `spire db cost`."""
    objective, rejects = ver.get("objective"), _delay_rule(ver)
    if objective is None and not rejects and not ver.get("rtlscout_metric"):
        return ""
    if objective is None:
        ranks = "The slot names no cost; designs are compared by area and delay, lowest first on either."
        where = _measured_by(ver, slot_ref, "--pareto")
        shown = "its area and delay"
    else:
        formula = {"adp": " = area × delay", "edap": " = energy × delay × area"}.get(objective, "")
        other = {"area": " The delay is not part of the cost.", "delay": " The area is not part of the cost."}
        ranks = f"The DB ranks designs by `{objective}`{formula}, lowest first.{other.get(objective, '')}"
        where = _measured_by(ver, slot_ref, f"--objective {objective}")
        shown = f"its area and delay, its `{objective}` as the DB would compute it"
    delay = f"\nThe slot limits the delay: {rejects}, whatever its cost.\n" if rejects else ""
    return f"""
## Cost

{ranks}
{delay}
{where} Designs the objective cannot be computed for are listed under `unmeasured`.

**The cost of a design before you submit it:** `spire db cost work/<your_design>.py --slot {slot_ref}` prints, in
seconds and without admitting anything, {shown}, and the best admitted design with `ratio_to_best` (below 1: better
than everything admitted). It only measures: whether the design is correct is the gate's check (`spire db verify`).
"""


def _start_admitted(ver: Dict[str, Any]) -> bool:
    """False for a contract slot frozen with a starting point that does not meet its contract (Spire's
    `starting_point_admitted: false`; the record's `starting_point.admitted`): the slot starts without a design."""
    return (ver.get("starting_point") or {}).get("admitted", True) is not False


def _unadmitted_start_section(ver: Dict[str, Any], arm: str, slot_ref: str) -> str:
    """The section of a contract slot's AGENTS.md for a starting point that is not an admitted design: that it is
    so, why (from what the freeze measured and recorded), and what follows for the commands. "" for every other
    slot."""
    if _start_admitted(ver):
        return ""
    sp = ver["starting_point"]
    reasons = []
    limit, delay = ver.get("delay_limit"), sp.get("delay")
    if limit is not None and delay is not None and delay > limit:
        reasons.append(f"its delay is {delay:g}, above the slot's delay limit of {limit:g}")
    tb = sp.get("testbench") or {}
    if tb.get("pass") is False:
        reasons.append("it fails the slot's testbench in its default run")
    failed = [n for n, c in (tb.get("checks") or {}).items() if c.get("pass") is False]
    if failed:
        reasons.append("it fails the check" + ("s " if len(failed) > 1 else " ") + ", ".join(f"`{n}`" for n in failed))
    if arm == "lean":
        reasons.append("it has no proof of the slot's statement")
    runs = [f"`{n}` {c['cycles_max']}" for n, c in (tb.get("checks") or {}).items() if c.get("cycles_max") is not None]
    observed = (f" The longest runs the testbench saw with it: default run {tb.get('cycles_max')}"
                + "".join(f", {r}" for r in runs) + "." if tb.get("cycles_max") is not None else "")
    lean = (f"""
- `GoldenCircuitProof.lean` in the workspace holds lemmas about the starting point. They compile against this slot's
  `Spec.lean` and you can import them. The file has no theorem `implements`: no design of this slot is proved yet,
  so there is nothing to transfer the contract from (Route 1 of `design-db-contract-proof`) until a design of yours
  is admitted, and your first design needs its own proof of the statement."""
            if arm == "lean" else "")
    why = "; ".join(reasons) or "the slot was frozen that way"
    return f"""
## The starting point is not an admitted design

`starting_point.py` does not meet this slot's contract: {why}.{observed}
The slot was set up with it all the same, on purpose: it gives the module name, the ports and a design to start
from. So the slot holds no design yet, `designs/` is empty, and this run has no result until a design of yours is
admitted. Getting a first design admitted is your first goal.

- `spire db cost` and `spire db verify` judge the starting point like any design and reject it as it stands;
  `spire db seed` refuses it.
- Until your first design is admitted, `spire db show {slot_ref}` ranks nothing and `spire db cost` prints no
  `best_admitted` and no `ratio_to_best`.{lean}
"""


def _cost_section(ver: Dict[str, Any], arm: str, slot_ref: str, description: str) -> str:
    """How the slot ranks designs: its objective (in RTLScout's cost wording where it has one), the cycles per arm, the
    slot's delay limit, and area and delay from the gate's built-in `transistors` system, or from the slot's
    `rtlscout_metric` when it has one (the gate then measures every design with that RTLScout cost). For `swacp` the
    formula with the slot's constants, and what a cycle is worth in area. When the slot's description has a Cost
    section of its own, this one says that it replaces it."""
    from spire.design_db.annotate import rtlscout_system
    from spire.design_db.select import (CYCLE_OBJECTIVES, MEAN_CYCLE_OBJECTIVES, NO_DELAY_OBJECTIVES,
                                        SYSTEM_OBJECTIVES)
    from rtlscout.cost import COST_METRICS
    from rtlscout.design_db_fill import OBJECTIVE_TO_COST
    objective, setting = ver.get("objective"), ver.get("rtlscout_metric")
    system = rtlscout_system(setting) if setting else "transistors"
    rejects = _delay_rule(ver)
    if objective not in CYCLE_OBJECTIVES and objective not in OBJECTIVE_TO_COST:
        limited = f" The slot limits the delay: {rejects}." if rejects else ""
        return f"""
## Cost

The slot names no cost; designs are compared by area and delay (`spire db show {slot_ref} --pareto`).{limited}
"""
    no_delay = objective in NO_DELAY_OBJECTIVES
    if objective in SYSTEM_OBJECTIVES:
        k = ver["objective_constants"]
        rest = k["area"].get(system)
        if rest is None:
            raise DesignDBError(f"slot objective {objective!r}: `objective_constants.area` has no `{system}`, the "
                                "measurement system the slot's runs rank by")
        ranks = (f"The DB ranks designs by `{objective}`, lowest first. Your design is one part of a fixed system, "
                 f"and `{objective}` is the cost of that system:\n\n"
                 f"    {objective} = ({k['bound']} − {k['slope']} × ({k['cap']} − cycles)) × ({rest} + area)\n\n"
                 f"The first factor is the system's worst-case cycles: {k['bound']} when your design's cycles are "
                 f"{k['cap']}, and {k['slope']} fewer for every cycle below that. The second is the system's area: "
                 f"{rest} for the rest of the system plus your design's. `spire db cost` and the ranking print the "
                 f"two factors as `system_cycles` and `system_area`.\n\n"
                 f"So a cycle is worth area. A design with one cycle less costs less even when it is larger, by up "
                 f"to `{k['slope']} × system_area / system_cycles` units of area (the two factors of the design you "
                 f"{'start from' if _start_admitted(ver) else 'compare it with'}). For every design with at most "
                 f"{k['cap']} cycles that is more than "
                 f"{int(k['slope'] * rest // k['bound'])}.")
    else:
        ranks = (f"The DB ranks designs by `{objective}` =\narea × cycles{'' if no_delay else ' × delay'}, lowest "
                 f"first.")
    wording = ("" if objective not in OBJECTIVE_TO_COST else
               " In the words of RTLScout's task-level metric (there with OpenROAD's area and\nachieved delay; here "
               f"see below): {COST_METRICS[OBJECTIVE_TO_COST[objective]].cost_description}")
    if objective in MEAN_CYCLE_OBJECTIVES:
        cycles = ("the testbench's **mean cycles per run** (its `TB_RUNSTATS mean`, stored as "
                  "`testbench.cycles_mean`). A total over the runs (`TB_CYCLES` summed) ranks the same: it is the mean "
                  "times the number of runs.")
    elif arm == "lean":
        cycles = ("the `WORST_CYCLES` you declare in your design file and prove as part of the statement, not a "
                  "measurement; the testbench's longest run only has to stay within it. Declare the smallest bound you "
                  "can prove.")
    else:
        runs = _tb_checks(ver)
        cycles = ("the **longest run** the gate observes over the testbench's default run"
                  + (f" and {runs}" if runs else "") + ", stored as `worst_cycles.value`.")
    if no_delay and rejects:
        delay = (f"\nThe delay is not part of the cost, it is a limit: {rejects}, whatever its area and cycles. At or "
                 f"below the limit a shorter delay gains nothing.\n")
    elif no_delay:
        delay = "\nThe delay is not part of the cost.\n"
    else:
        delay = f"\nThe slot also limits the delay: {rejects}, whatever its cost.\n" if rejects else ""
    where = _measured_by(ver, slot_ref, f"--objective {objective}")
    unchecked = ("no proof" if arm == "lean" else "not the gate's other checks")
    claim = (" Its cycles are the `WORST_CYCLES` your design file declares, a claim until you prove it: a cost from a "
             "bound you cannot prove is worth nothing."
             if arm == "lean" and objective not in MEAN_CYCLE_OBJECTIVES else "")
    once = "; both only once a design is admitted"
    preview = (f"**The cost of a design before you submit it:** "
               f"`spire db cost work/<your_design>.py --slot {slot_ref}` prints, in seconds and without admitting anything, the design's area, delay and cycles, its "
               f"`{objective}` as the DB would compute it, and the best admitted design with `ratio_to_best` (below 1: "
               f"better than everything admitted{'' if _start_admitted(ver) else once}). It runs the slot's testbench, "
               f"since a design that fails it has no "
               f"cost, and {unchecked}.{claim}")
    replaces = ("This section replaces the description's Cost section for this slot. "
                if re.search(r"^#+ *Cost *$", description, re.M) else "")
    return f"""
## Cost

{replaces}{ranks}{wording}

The cycles are {cycles}
{delay}
{where} Designs the objective cannot be computed for are listed under `unmeasured`.

{preview}
"""


def _reference_entry(reference: Dict[str, Any], ver: Dict[str, Any], spec_key: str, letter: str = "",
                     had: Sequence[str] = ()) -> str:
    """One reference DB: its letter and generation, where it is, which of the other references its run had, which
    settings of its slot differ from this one (the gate's method and what ranks designs; the rest of verification.json
    follows from the method), its best design, and how to read it."""
    from spire.design_db.annotate import rtlscout_system
    theirs, path = reference["verification"], reference["path"]
    diff = [k for k in REFERENCE_SETTINGS if theirs.get(k) != ver.get(k)]
    differs = ("It differs from this slot only in `verification.json`: " + "; ".join(
        f'`"{k}": {json.dumps(theirs.get(k))}` there, `"{k}": {json.dumps(ver.get(k))}` here' for k in diff) + "."
        if diff else "Its `verification.json` has this slot's method and ranking.")
    gated = ("Its designs were admitted by the testbench, without proofs: their cycles were observed, not proved."
             if contract_arm(theirs) == "sim" else
             "Its designs are proved; each proof is in its design's folder.")
    top = reference.get("best")
    best = f" Its best design is `{top['design_id']}`, {theirs.get('objective')} {top['value']:.4g}." if top else ""
    setting = theirs.get("rtlscout_metric")
    show = (f"spire db show {reference['name'] or spec_key} --db {path} --objective {theirs.get('objective')} "
            f"--metric {rtlscout_system(setting) if setting else 'transistors'}")
    lineage = (f" (had {' and '.join([', '.join(had[:-1]), had[-1]] if len(had) > 1 else had)} as "
               f"reference{'s' if len(had) > 1 else ''})" if had else "")
    gen = reference.get("generation")
    head = "".join(f"{x} " for x in (f"**{letter}**" if letter else "",
                                     f"(generation {gen})" if gen is not None else "") if x)
    return (f"- {head}`{path}`: a copy of the Design DB of the run `{reference['run']}`"
            f"{lineage}. {differs} {gated}{best} Inspect it with `{show}`; each design's files are under "
            f"`{path}/v1/{spec_key}/designs/<id>/`.\n")


def _reference_brief(references: Sequence[Dict[str, Any]]) -> str:
    """What a Lean slot's agent is asked to do with the reference DBs. With a testbench-gated reference: bring its
    best design under proof, in a fixed order; a proved reference gives the score that the starting point's line
    reaches. With proved references only: carry their ideas over."""
    def score(r: Dict[str, Any]) -> Optional[float]:
        return (r.get("best") or {}).get("value")
    sims = sorted((r for r in references if contract_arm(r["verification"]) == "sim" and score(r) is not None),
                  key=score)
    leans = sorted((r for r in references if contract_arm(r["verification"]) == "lean" and score(r) is not None),
                   key=score)
    if not sims:
        return ("\nThe proved designs show how this slot's contract has been proved; import or adapt their proofs, and "
                "carry their ideas over.\n")
    sim, objective = sims[0], sims[0]["verification"].get("objective")
    target = f"{objective} of {score(sim):.4g} (that is your target)."
    better = (f" It scores {score(leans[0]) / score(sim):.1f} times better on `{objective}` than the best proved "
              f"design (`{leans[0]['best']['design_id']}` in `{leans[0]['path']}`), at a {target}" if leans
              else f" It scores a {target}")
    stay = ("Polishing the proved designs gives results in the range of the best of them: not competitive with the "
            "testbench-gated run." if leans else
            "Staying close to the provided starting point yields far lower improvements.")
    proofs = (f" The proofs in `{leans[0]['path']}` show how this slot's contract has been proved; take from them what "
              "fits." if leans else "")
    return f"""
**The GOAL of this run is to reach or improve upon the {objective} of the testbench-gated design
`{sim['best']['design_id']}` (in `{sim['path']}`) with a proved design, or as a fallback at least get as close to it as
possible.**{better} Carry the testbench-gated designs over
and prove them, even if that means writing a proof from scratch: the reward towards the objective is high. {stay}

Work in this order:

1. Now, before you write a design: load the skills `design-db-contract-proof`, `design-db-booth-heap` and
   `design-db-structured-fold`, and read each in full. They are how this slot's contract and the arithmetic of a
   cheaper datapath get proved, with proof text that does not grow with the width.
2. Read the `design.py` of `{sim['best']['design_id']}` and of the next few designs of `{sim['path']}`. Write down
   the ideas that make them cheaper: the schedule, how many requests are outstanding, the buffers, the arithmetic.
3. You may bank one quick design of your own first (see "Explore by cost, then prove"); spend at most a fifth of your
   time on it.
4. Try to port `{sim['best']['design_id']}` and prove it, even if it seems too hard.{proofs}
   Its cycles were only observed: your proof sets the bound. A proved bound above its observed cycles is a gap to
   close before you polish area or delay.
5. Turn to variants of your own only once a ported design is admitted, or after half of your time
   (`./remaining_time`).
6. IMPORTANT: When it becomes clear that the gap to `{sim['best']['design_id']}` cannot be closed with your current
   approach, change course.
"""


def _sim_reference_brief(references: Sequence[Dict[str, Any]]) -> str:
    """What a testbench slot's agent is asked to do with the reference DBs: improve upon their best design, starting
    from it. When that design is not proved, the best proved design is named as a secondary reference."""
    def score(r: Dict[str, Any]) -> Optional[float]:
        return (r.get("best") or {}).get("value")
    scored = sorted((r for r in references if score(r) is not None), key=score)
    if not scored:
        return "\nYou may use their designs as inspiration.\n"
    top, objective = scored[0], scored[0]["verification"].get("objective")
    design = top["best"]["design_id"]
    proved = ([r for r in scored[1:] if contract_arm(r["verification"]) == "lean"]
              if contract_arm(top["verification"]) != "lean" and score(top) else [])
    second = (f" As a secondary reference there are proved designs: the best is `{proved[0]['best']['design_id']}` (in "
              f"`{proved[0]['path']}`), but with a {score(proved[0]) / score(top):.1f} times worse {objective} of "
              f"{score(proved[0]):.4g}." if proved else "")
    also = f", and of `{proved[0]['best']['design_id']}`" if proved else ""
    return f"""
**The GOAL of this run is to improve upon the {objective} of `{design}` (in `{top['path']}`), the best design of this
DB: {objective} {score(top):.4g}.** Carry over their ideas.{second}

Work in this order:

1. Read the `design.py` of `{design}` and of the next few designs of `{top['path']}`{also}. Write down ideas that make
   them cheaper: the schedule, how many requests are outstanding, the buffers, the arithmetic.
2. Insert `{design}`, or the closest variant that passes this slot's testbench, so that your best admitted design
   starts at its score.
3. Then improve upon it with variants of your own.
"""


def _reference_block(references: Sequence[Dict[str, Any]], ver: Dict[str, Any], spec_key: str) -> str:
    """The section on other runs' Design DBs in the workspace: one entry per DB, then what to do with them (a Lean
    slot: `_reference_brief`; a testbench slot: `_sim_reference_brief`)."""
    if not references:
        return ""
    letters = {r["run"]: chr(ord("A") + i) for i, r in enumerate(references)}
    entries = "".join(_reference_entry(r, ver, spec_key, letters[r["run"]],
                                       sorted(letters[h] for h in r.get("had", ()) if h in letters))
                      for r in references)
    use = _reference_brief(references) if contract_arm(ver) == "lean" else _sim_reference_brief(references)
    objective = ver.get("objective")
    from spire.design_db.annotate import rtlscout_system
    setting = ver.get("rtlscout_metric")
    checked = bool(objective) and any(_best_ranked(spec_key, objective, rtlscout_system(setting) if setting else None,
                                                   r["source"], original=False) for r in references)
    checks = (f"\n`./remaining_time` prints one more line: the current factor on `{objective}` between your best "
              f"admitted design and the best design of these DBs.\n" if checked else "")
    generations = ("; a run's generation is 0 without references, else one more than the highest generation among its "
                   "references" if any(r.get("generation") is not None for r in references) else "")
    return f"""
## References: Design DBs of other runs on this slot

Copies of other runs' Design DBs on this slot, for you to read{generations}:

{entries}{checks}{use}"""


def render_contract_agents_md(info: Dict[str, Any], spec_key: str, *, source: str, db_root: Path,
                              resources: Optional[Dict[str, Any]] = None,
                              references: Sequence[Dict[str, Any]] = ()) -> str:
    """AGENTS.md for a contract slot: the task word for word from the slot's `description.md`, the slot's cost, and
    the arm's gate (a proof of the statement, or the slot's own testbench and checks)."""
    spec, ver = info["spec"], info["verification"]
    arm = contract_arm(ver)
    slot_ref = info["name"] or spec_key
    ports = "\n".join(f"| `{p['name']}` | {p['dir']} | {p['width']} | {'signed' if p['signed'] else 'unsigned'} |"
                      for p in spec["ports"])
    checks = _tb_checks(ver)
    tb_runs = "its default run" + (f" and {checks}" if checks else "")
    py_checks = ver.get("python_checks") or []
    sp_file = "proof" if _start_admitted(ver) else "lemmas (no `implements`, see above)"
    start_role = ("admitted as the slot's first design" if _start_admitted(ver) else
                  "not an admitted design of this slot, see below")
    if arm == "lean":
        statement = ver["statement"]
        constants = re.findall(r"<([A-Z][A-Z0-9_]*)>", statement)
        oracle = (f"a kernel-checked Lean 4 proof of the slot's contract `{statement}` (`Spec.lean`), then the slot's "
                  f"testbench `tb.sv` ({tb_runs})")
        declare = (f"Declare {', '.join(f'`{c} = <int>`' for c in constants)} at module level in your design file; the "
                   "gate puts the value into the statement. " if constants else "")
        upsets = ("\n\nThe slot covers register upsets: the gate adds `stateBits` and `flipBit` to your circuit "
                  "model, so the statement speaks about every register bit your design has."
                  if ver.get("state_addressing") else "")
        gate_block = f"""
## This slot is Lean-gated with a contract: every insert needs a proof

Load the `design-db-contract-proof` skill before your first submission (`design-db-lean-proof` has the general Lean
workflow). In short:

1. {declare}`spire db verify work/<your_design>.py --slot {slot_ref} --workspace work/ws`: with no proof yet this
   exits 2 on purpose. It writes the Lean workspace (`Spec.lean`: the contract; `GoldenCircuitProof.lean`: the
   starting point's {sp_file}, importable; your `D<hash>_Circuit.lean`) and prints the statement to prove. It also runs
   the slot's testbench on your design, in seconds: prove only a design that passes it, and rerun this step after
   every design change.
2. Write `work/ws/D<hash>_Proof.lean` ending in `theorem implements : <statement>` exactly as printed.
3. `cd work/ws && lake build` until it passes; read Lean's first error each time.
4. `spire db insert work/<your_design>.py --slot {slot_ref} --proof work/ws/D<hash>_Proof.lean --source {source}`

The gate translates your circuit itself and audits the axioms: no `sorry`, no `axiom`, the statement unchanged. After
the proof it runs the slot's testbench ({tb_runs}). A proven design that fails it is rejected as "proof and testbench
disagree": that points to a bug in the spec, the translation or the testbench; report it in your summary.{upsets}

### Explore by cost, then prove

A proof takes minutes to hours; `spire db cost` and the testbench in step 1 take seconds. Get one design of your own
admitted early, so that a valid result is banked. From then on you can explore for a while without proving anything:
try several designs, compare them with `spire db cost` (see Cost), drop those that fail the testbench or do not
beat the best admitted design, and start a proof only for a candidate whose cost is clearly lower and whose
invariant you can state. Several rounds of exploration between two proofs are normal. Keep enough time for the
proof of the candidate you choose: an unproved design counts for nothing.

### Arithmetic skills

For the datapath, three skills have recipes for designing and proving arithmetic whose proof text does not grow with
the width: `design-db-structured-fold` (compressor trees and any step repeated along a schedule, written as a `Fold`
or `Scan`; its Part C covers a fold in a design with registers), `design-db-booth-heap` (radix-4 Booth rows, half the
rows of a signed product) and `design-db-prefix-adder` (carry chains and prefix adders). Admit their lemma files
(`BitHeap.lean`, `BoothHeap.lean`, `PrefixAdder.lean`) with `spire db add-lean-module` as the skills say; your proofs
can then import them, and the modules are carried into the real library ahead of your designs.
"""
    else:
        oracle = f"the slot's own testbench `tb.sv` ({tb_runs})" + (
            " and Python checks in Spire's simulator" if py_checks else "")
        py_lines = "".join(f"\n- `{c['name']}`: `" + " ".join(["python", f"harness/{c['script']}", "<your_design>.py",
                                                              *(c.get("args") or [])]) + "`" for c in py_checks)
        py_block = ("\n\nPython checks, each must print PASS (they run your design file in Spire's simulator, so "
                    "submit the `.py` file, not Verilog; their scripts are in the slot's `harness/`):" + py_lines + "\n"
                    if py_checks else "")
        gate_block = f"""
## This slot is judged by its testbench

No proof: a design is admitted when the slot's `tb.sv` prints `PASS` with no errors in {tb_runs}.{py_block}
`spire db verify work/<your_design>.py --slot {slot_ref}` runs the same checks as an advisory PASS/FAIL. The description
asks for correctness in every environment the protocol allows; the testbench samples some of them.

To compare designs before submitting, `spire db cost` (see Cost) is the quick loop: testbench and cost in one call.
"""
    task = _demote(info["description"], 2) if info.get("description") else "(the slot has no `description.md`)"
    top = info.get("top")
    return f"""# Optimize design-DB slot `{slot_ref}`

You optimize ONE slot of the Spire design DB — a library of verified implementations of the same task. This is a
**contract slot**: a design is admitted when it meets the task below, not when it equals the starting point, so any
schedule, structure or microarchitecture the task allows is welcome. Goal: correct designs that lower the slot's
cost (see Cost). This is a disposable candidate DB; after you stop, the trusted host independently gates
your submissions into the real library.

- spec_key: `{spec_key}`
- slot directory: `{db_root}/v1/{spec_key}/` — `description.md` (the task, below), `tb.sv` + `vectors.dat` (the
  testbench), `starting_point.py` (the starting point as spire source, {start_role}),
  `golden.v` (the same as Verilog), `spec.json` (port contract), `designs/` (admitted implementations with
  `metrics.json`)
- circuit class: {spec.get('class')} · oracle: {oracle}
- `$SPIREHDL_DB_PATH` is set to the disposable candidate DB.
{_unadmitted_start_section(ver, arm, slot_ref)}
## Task (the slot's `description.md`, word for word)

{task}
{_cost_section(ver, arm, slot_ref, info.get("description") or "")}
## Interface (must match exactly, the module name `{top}` too: the testbench instantiates it)

| port | dir | width | signedness |
|---|---|---|---|
{ports}

## Workflow

Author in **spire** (this ecosystem's design language; Verilog is only the intermediate form): one file per design
in `work/`, any name: every command takes its path (shown as `work/<your_design>.py`). It defines
`build() -> Component/Netlist`. Start from `starting_point.py` or from an admitted design's `design.py`. Iterate with
`spire db verify work/<your_design>.py --slot {slot_ref}` (advisory, writes nothing), then submit with
`spire db insert work/<your_design>.py --slot {slot_ref} --source {source}`. Judge by what the DB reports
(`spire db show {slot_ref} --objective …`), never by your own estimate. Skills are in `.opencode/skills/`
(`design-db-contract-proof`, `design-db-inspect`, …).
{_reference_block(references, ver, spec_key)}{gate_block}{_compute_block(resources)}
## Rules

- Always be as persistent and autonomous as possible and complete tasks.
- Work only under `work/` (create it). **Never write into the candidate DB by hand** — use
  `spire db insert`; the trusted host regenerates and verifies every submitted design afterward.
- Do not fabricate metrics; the gate stamps them.
- `./remaining_time` shows the budget left. Do not stop early; when little time remains, the last
  useful act is one final `spire db insert` of your best passing design.
- Finish with one short paragraph: the slot and the candidate design_ids you submitted.
"""


def _dotenv_value(name: str) -> Optional[str]:
    dotenv = paths.env_file()
    if dotenv is None:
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


REFERENCE_SETTINGS = ("method", "spec", "objective", "objective_constants", "delay_limit", "rtlscout_metric",
                      "keep_registers")


def _copy_reference_db(root: Any, spec_key: str, workspace: Path) -> Dict[str, Any]:
    """Copy another run's Design DB that has this slot into `workspace/reference/<run>/db`, for the agent to read
    (a slot's compiled Lean files, `lean/build/`, are left out). Returns what the prompt says about it, with its best
    admitted design under its own objective (`best`: design_id and value; None when nothing is measurable), the
    references of that run (`had`: their run names, from `run_<run>/workspace/reference/` beside its DB folder) and
    its generation (`_run_generation`; None when unknown)."""
    from spire.design_db.select import rank_designs
    src = Path(root).resolve()
    ref = DesignDB(src)
    ver = read_verification(ref, spec_key) if src.is_dir() else None
    if ver is None:
        raise DesignDBError(f"reference DB {src} has no frozen slot {spec_key[:12]}…")
    run = src.parent.name if src.name == "db" else src.name
    rel = Path("reference") / run / "db"
    if (workspace / rel).exists():
        raise DesignDBError(f"two reference DBs of the same run name {run!r}")
    shutil.copytree(src, workspace / rel,
                    ignore=lambda d, names: ["build"] if Path(d).name == "lean" and "build" in names else [])
    names = [n for n, e in ref.read_json(ref.manifest_path, {"slots": {}}).get("slots", {}).items()
             if e.get("spec_key") == spec_key]
    index = ref.read_index(spec_key)
    try:
        ranking = rank_designs(spec_key, ver["objective"], db=src)["ranking"] if ver.get("objective") else []
    except DesignDBError:                                                   # no design measured yet
        ranking = []
    rows = [r for r in ranking if (index.get(r["design_id"]) or {}).get("source") != "original"]
    best = {"design_id": rows[0]["design_id"], "value": rows[0][ver["objective"]]} if rows else None
    theirs = src.parent.parent / f"run_{run}" / "workspace" / "reference"    # the references of that run, if any
    had = sorted(p.name for p in theirs.iterdir() if p.is_dir()) if src.name == "db" and theirs.is_dir() else []
    return {"run": run, "path": str(rel), "verification": ver, "name": names[0] if names else None, "source": str(src),
            "best": best, "had": had,
            "generation": _run_generation(src.parent.parent, run) if src.name == "db" else None}


def _run_generation(runs: Path, run: str, seen: Sequence[str] = ()) -> Optional[int]:
    """The generation of the run `run` in the runs folder `runs`: 0 when it had no reference DBs, else one more than the
    highest generation among them (each reference's own run folder, `run_<name>/workspace/reference/`, beside it).
    None when a run folder of the chain is missing or the chain has a cycle."""
    workspace = runs / f"run_{run}" / "workspace"
    if run in seen or not workspace.is_dir():
        return None
    refs = workspace / "reference"
    had = [p.name for p in refs.iterdir() if p.is_dir()] if refs.is_dir() else []
    gens = [_run_generation(runs, h, (*seen, run)) for h in had]
    return None if None in gens else 1 + max(gens, default=-1)


def reference_check_command(spec_key: str, candidate_root: Path, workspace: Path,
                            references: Sequence[Dict[str, Any]]) -> str:
    """The shell command `./remaining_time` runs on every call to print the reference check (rtlscout.reference_check)
    in the agent's container: RTLScout on the path as the container's `spire` command puts it (`$RTLSCOUT_REPO`),
    else this checkout."""
    here = Path(__file__).resolve().parent.parent
    return (f'PYTHONPATH="${{PYTHONPATH:+$PYTHONPATH:}}${{RTLSCOUT_REPO:-{here}}}" python3 -m rtlscout.reference_check '
            + shlex.join([spec_key, str(candidate_root), str(workspace), *(r["path"] for r in references)]))


def _copy_slot_db(real: DesignDB, spec_key: str, root: Path, *, agent_proof_check: str = "basic") -> DesignDB:
    """Make the disposable, slot-only DB exposed to the agent."""
    shadow = DesignDB(root / "candidate_db")
    if shadow.root.exists():
        raise DesignDBError(f"candidate DB already exists: {shadow.root}")
    record = read_verification(real, spec_key, {})
    if record.get("method") == "lean":
        from spire.design_db.verify_lean import proof_check
        record.pop("judge", None)  # the disposable copy uses the current schema
        record["proof_check"] = agent_proof_check
        proof_check(record)  # validate the requested policy against the frozen toolchain
    shadow.v1.mkdir(parents=True)
    shutil.copytree(real.slot_dir(spec_key), shadow.slot_dir(spec_key))
    if record.get("method") == "lean":
        shadow.write_json(shadow.slot_dir(spec_key) / "verification.json", record)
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
    staged entry and an empty set when there is no closure. Guards: closure paths must stay
    inside ``entry/source``, and no staged top-level module may shadow an installed or stdlib
    module (`spire.design_db.insert.shadows_installed_module`, the check insert itself makes)."""
    from spire.design_db.insert import shadows_installed_module
    design = entry / "design.py"
    src_root = (entry / "source").resolve()
    prov = json.loads((entry / "provenance.json").read_text()) if (entry / "provenance.json").is_file() else {}
    rels = [r for r in (prov.get("python_source") or {}).get("local_modules", [])
            if (src_root / r).is_file()]
    staged = tmp / "design"
    staged.mkdir(parents=True)
    names = set()
    for r in rels:
        rp = Path(r)
        if rp.is_absolute() or ".." in rp.parts or not (src_root / rp).resolve().is_relative_to(src_root):
            raise DesignDBError(f"candidate helper module escapes its source store: {r!r}")
        top = rp.parts[0]
        name = top[:-3] if top.endswith(".py") else top
        if shadows_installed_module(name):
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


def _judge_lean(judge: JudgeContext, spec_key: str, staged: Path, proof: Optional[Path], *,
                target_db: DesignDB, provenance: str):
    """Elaboration sees only the staged Python. Its sole output is Spire IR."""
    from rtlscout.agent_backend import RunLimits
    from rtlscout.sandbox import SandboxSpec

    result = judge.sandbox.run_command(
        ["python3", "-P", "-m", "spire.design_db.lean.ir_json", str(staged)],
        SandboxSpec(workdir=staged.parent, container_role="elaborator", network="none", read_only_work_root=True,
                    env={"RTLSCOUT_REPO": judge.env["RTLSCOUT_REPO"], "HOME": "/tmp/home"},
                    limits=RunLimits(wall_clock_s=1800)))
    if result.returncode:
        reason = result.stderr.strip().splitlines() or [f"exit {result.returncode}"]
        raise DesignDBError(f"isolated elaboration failed: {reason[-1]}")
    stage = staged.parent.parent
    (stage / "graph.json").write_text(result.stdout)
    if proof is not None:
        shutil.copyfile(proof, stage / "Proof.lean")
    return run_judge(judge, stage, spec_key, target_db, provenance)


def _judge_insert(judge: JudgeContext, spec_key: str, staged: Path, proof: Optional[Path], *,
                  target_db: DesignDB, provenance: str):
    """Run a non-Lean gate inside a judge container via spire's own CLI — one container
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

    In orchestrated mode a fresh judge container executes the Python. For Lean
    slots a separate judge rebuilds both outputs from the graph and checks the proof.
    Single-container mode runs in process."""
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
    method = read_verification(target_db, spec_key, {}).get("method")
    if not design.is_file():
        raise DesignDBError(f"candidate has no {design.name} source")
    if any(p.is_symlink() for p in entry.rglob("*")):
        raise DesignDBError("candidate entries may not contain symlinks")
    if method == "lean" and len(proofs) != 1:
        raise DesignDBError("Lean candidate must contain exactly one Proof.lean file")
    proof = proofs[0] if method == "lean" and proofs else None   # lean-sat stores its generated proof as evidence only
    if method in ("lean", "lean-sat") and not is_python:
        raise DesignDBError("Lean candidates require a Python source")
    if not is_python:                        # Verilog source: nothing to stage, nothing executes
        if judge is not None:
            return _judge_insert(judge, spec_key, design, proof,
                                 target_db=target_db, provenance=provenance)
        return insert_design(spec_key, design, source=provenance, db=target_db.root,
                             proof=proof)
    with tempfile.TemporaryDirectory(prefix="promote_",
                                     dir=str(judge.stage_root) if judge else None) as td:
        staged, names = _stage_candidate_source(entry, Path(td))
        if judge is not None:
            if method in ("lean", "lean-sat"):
                return _judge_lean(judge, spec_key, staged, proof, target_db=target_db, provenance=provenance)
            return _judge_insert(judge, spec_key, staged, proof,
                                 target_db=target_db, provenance=provenance)
        try:
            return insert_design(spec_key, staged, source=provenance, db=target_db.root,
                                 proof=proof)
        finally:
            for n in names:                  # a later candidate's same-named helper must reimport,
                sys.modules.pop(n, None)     # not silently reuse this one from the module cache



def submit_new_modules(spec_key: str, *, source_db: DesignDB, target_db: DesignDB, provenance: str,
                       judge: Optional[JudgeContext] = None) -> Dict[str, Dict[str, str]]:
    """Admit the Lean library modules the agent added with `add-lean-module` (a skill's lemma file, say) into the
    target DB before its designs, so that a proof importing one checks there too. Each is built again by the target's
    gate, in the order the agent admitted them (after the modules it imports); names the target has are skipped."""
    src, dst = (db.slot_dir(spec_key) / "lean" / "modules" for db in (source_db, target_db))
    have = {p.stem for p in dst.glob("*.json")}

    def admitted_at(record: Path) -> float:
        try:
            ts = json.loads(record.read_text()).get("admitted")
        except (OSError, ValueError, AttributeError):
            ts = None
        return ts if isinstance(ts, (int, float)) else float("inf")

    audit: Dict[str, Dict[str, str]] = {}
    for record in sorted((p for p in src.glob("*.json") if p.stem not in have), key=lambda p: (admitted_at(p), p.stem)):
        module = src / f"{record.stem}.lean"
        try:
            if not module.is_file() or module.is_symlink():
                raise DesignDBError(f"module {record.stem} has no regular {module.name}")
            if judge is None:
                add_lean_module(spec_key, module, author=provenance, db=target_db.root, sandbox=False)
            else:
                with tempfile.TemporaryDirectory(dir=judge.stage_root) as td:
                    shutil.copyfile(module, Path(td) / module.name)
                    run_judge(judge, Path(td), spec_key, target_db, provenance, module.name)
        except (VerificationError, DesignDBError, OSError) as exc:
            audit[record.stem] = {"verdict": "FAIL", "reason": str(exc).splitlines()[0][:300]}
        else:
            audit[record.stem] = {"verdict": "PASS", "reason": ""}
    return audit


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
                   agent_memory: Optional[str] = None, reference_db: Optional[Any] = None,
                   agent_proof_check: str = "basic") -> SlotRunReport:
    """Run one agent against a disposable slot DB, then promote candidates through the real gate.
    `agent_proof_check` applies only to provisional Lean submissions. The target slot controls promotion.
    `agent_cpus` / `agent_memory` set Docker quotas for the agent and judge containers (defaults 4 / 8g).
    Each Lean container has its own quota. The enforced envelope is written into the
    agent's AGENTS.md and the run report. `reference_db`: other runs' Design DBs with the same slot (one path or a
    list), each copied into the workspace as `reference/<run>/db` and named in AGENTS.md."""
    from rtlscout.agent_backend import RunLimits
    from rtlscout.sandbox import LocalSandbox, SandboxSpec, make_agent_sandbox, make_judge_sandbox

    d = DesignDB.open(db)
    info = _slot_info(d, spec_key)
    verification = info["verification"]
    lean = verification.get("method") in ("lean", "lean-sat")
    if lean and mode != "orchestrated":
        from spire.design_db.verify_lean import proof_check
        from spire.design_db.lean.proof_check import require_sandbox
        if proof_check(verification) == "strict":
            require_sandbox()
    db_root = Path(d.root).resolve()
    provider, _, model_name = model.partition(":")
    if not model_name:
        raise DesignDBError("model must be provider:model, e.g. openrouter:z-ai/glm-5.2")
    model_arg = f"{provider}/{model_name}"

    workdir = Path(work_root or Path("runs") / f"slot_{spec_key[:10]}_{time.strftime('%Y%m%d-%H%M%S')}").resolve()
    if workdir.is_relative_to(db_root) or db_root.is_relative_to(workdir):
        raise DesignDBError("work root and real design DB must not contain one another")
    candidate_db = _copy_slot_db(d, spec_key, workdir, agent_proof_check=agent_proof_check)
    workspace = workdir / "workspace"
    (workspace / "work").mkdir(parents=True, exist_ok=True)
    limits = {k: v for k, v in (("cpus", agent_cpus), ("memory", agent_memory)) if v is not None}
    resources = None
    if mode == "orchestrated":
        resources = {"cpus": 4, "memory": "8g", **limits, "wall_clock_min": wall_clock_min}
    elif limits:
        print(f"warning: --agent-cpus/--agent-memory are enforced only in orchestrated mode; ignored ({limits})",
              file=sys.stderr)
    if isinstance(reference_db, (str, os.PathLike)):
        reference_db = [reference_db]
    references = [_copy_reference_db(r, spec_key, workspace) for r in reference_db or ()]
    (workspace / "AGENTS.md").write_text(render_slot_agents_md(
        info, spec_key, source=source, db_root=candidate_db.root, resources=resources, references=references))
    # The package sources are read-only. Toolchain mounts are optional.
    repo_root = paths.workspace_root()
    bootstrap = repo_root / ".devcontainer" / "entrypoint_agent.sh" if mode == "orchestrated" else None
    orch_env: Dict[str, str] = {}
    orch_mounts_ro: tuple = ()
    if mode == "orchestrated":
        orch_env["RTLSCOUT_REPO"] = str(repo_root)
        elan = os.environ.get("ELAN_HOME")
        if not elan and not os.environ.get("RTLSCOUT_AGENT_IMAGE") and (lake := shutil.which("lake")):
            elan = Path(lake).resolve().parent.parent   # legacy image without Lean
        if lean and elan:
            elan_root = Path(elan).resolve()
            orch_env["ELAN_HOME"] = str(elan_root)
            orch_mounts_ro = (elan_root,)
        judge_env = dict(orch_env)
        judge_mounts = orch_mounts_ro
        oc_home = os.environ.get("RTLSCOUT_OPENCODE_HOME")   # a pinned opencode instead of the image's, no rebuild
        if oc_home:
            oc_root = Path(oc_home).resolve()
            if not (oc_root / "bin" / "opencode").is_file():
                raise DesignDBError(f"RTLSCOUT_OPENCODE_HOME={oc_home} has no bin/opencode")
            orch_env["OPENCODE_HOME"] = str(oc_root)
            orch_mounts_ro += (oc_root,)
    session_id = f"{workdir.parent.name}-{workdir.name}-{os.getpid()}"   # container names must not collide across
    sandbox = make_agent_sandbox(mode, session_id=session_id, work_root=workdir, run_index=0,
                                 bootstrap=bootstrap, **limits) or LocalSandbox()  # concurrent runs (docker 125)
    yolo = os.environ.get("RTLSCOUT_OPENCODE_YOLO") == "1" or not getattr(sandbox, "runs_in_process", True)
    (workspace / "opencode.json").write_text(json.dumps(render_slot_opencode_config(model_arg, yolo), indent=2))
    provision_design_db_skills(workspace)
    write_remaining_time_wrapper(SimpleNamespace(workdir=workdir, workspace=workspace), check=reference_check_command(
        spec_key, Path(candidate_db.root).resolve(), workspace, references) if references else None)

    env: Dict[str, str] = {"SPIREHDL_DB_PATH": str(candidate_db.root), "HOME": str((workdir / "_ochome").resolve())}
    if lean and mode == "orchestrated":
        env["SPIRE_PROOF_SANDBOX"] = "0"  # disposable agent CLI only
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

    def check() -> Optional[str]:
        return reference_check(spec_key, info["verification"], references, candidate_db.root)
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

    def nudge_prompt() -> str:                           # with references: the nudge carries a fresh check
        try:
            out = check() if references else None
        except Exception as exc:                                            # noqa: BLE001 - never stop the run
            print(f"reference check for a nudge failed: {exc}", file=sys.stderr)
            out = None
        return SLOT_NUDGE_PROMPT + (f"\n\n{out}" if out else "")

    nudges = 0                                           # nudge until the deadline; a quiet round is not "done"
    while (oc_session and deadline is not None and not res.timed_out and nudges < NUDGE_MAX_ROUNDS
           and deadline - time.time() > NUDGE_MIN_REMAINING_S):
        res = _continue(nudge_prompt(), int(deadline - time.time()))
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
        stage_root.mkdir()
        judge = JudgeContext(
            sandbox=make_judge_sandbox(mode, session_id=session_id, run_index=0, bootstrap=bootstrap,
                                       work_root=stage_root if lean else workdir, **limits),
            env={**judge_env, "HOME": "/tmp/home"}, mounts_ro=judge_mounts, stage_root=stage_root)
    modules = submit_new_modules(spec_key, source_db=candidate_db, target_db=d, provenance=source, judge=judge)
    admitted, audit = submit_new_candidates(spec_key, source_db=candidate_db, target_db=d,
                                            provenance=source, judge=judge)
    _preserve_session_store(Path(env["HOME"]), workdir)  # keep the small session store, drop the ~100 MB HOME
    shutil.rmtree(env["HOME"], ignore_errors=True)
    report = SlotRunReport(spec_key=spec_key, name=info["name"], method=info["verification"].get("method"), model=model,
                           workdir=str(workdir), returncode=res.returncode, timed_out=res.timed_out,
                           duration_s=round(time.time() - t0, 1), admitted=admitted, audit=audit, modules=modules,
                           reference_db=[r["source"] for r in references] or None, resources=resources,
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
