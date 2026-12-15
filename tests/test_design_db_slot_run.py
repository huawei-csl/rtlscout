"""Proof-gated direct slot flow: the agent proposes in a disposable DB; the host promotes.

A stand-in `opencode` executable plays the agent: it does exactly what the skills instruct
(verify --workspace → write D<hash>_Proof.lean → provisional insert). Requires `lake` on PATH.
"""
from __future__ import annotations
import importlib.util
import json
import os
import re
import shutil
import stat
import sys
from pathlib import Path

import pytest

SPIRE = Path(__file__).resolve().parents[1] / "deps" / "spire-hdl"
HELPERS = SPIRE / "testing" / "design_db"
requires_lean = pytest.mark.skipif(
    not (HELPERS / "lean_matmul_helper.py").exists() or shutil.which("lake") is None,
    reason="spire Lean helpers or lake not found")


def _load(name):
    spec = importlib.util.spec_from_file_location(name, HELPERS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec); sys.path.insert(0, str(HELPERS)); spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def lean_slot(tmp_path):
    """A Lean-gated matmul slot with the Mmac layer, in a fresh DB."""
    from spire.design_db import add_spec, freeze_lean_verification, register_slot, seed_original
    from spire.design_db.lean.bridge import collect_signed_arith_shapes
    from unittest.mock import patch
    with patch.object(sys, "path", sys.path.copy()):
        cand, helper = _load("mmac_candidates"), _load("lean_matmul_helper")
    db = tmp_path / "db"
    key = register_slot(cand.CANDIDATES["BalancedMmac"](), db=db, name="mmac")
    freeze_lean_verification(key, db=db); seed_original(key, db=db)
    shapes = collect_signed_arith_shapes(cand.CANDIDATES["BalancedMmac"]().to_netlist("g"))
    add_spec(key, "Mmac", cand.CONTRACT.spec_lean("Mmac"), helper.layer_proof_lean("Mmac", shapes), author="human", db=db)
    return dict(db=db, key=key)


def _fake_opencode(tmp_path, *, tamper=False) -> Path:
    """Stand-in agent: left-deep candidate, proof through the Mmac layer, insert."""
    bin_dir = tmp_path / "bin"; bin_dir.mkdir()
    for name in ("mmac_candidates.py", "lean_matmul_helper.py"):
        shutil.copyfile(HELPERS / name, bin_dir / name)
    script = bin_dir / "opencode"
    script.write_text(f'''#!{sys.executable}
import json, re, shutil, subprocess, sys, os
from pathlib import Path
from lean_matmul_helper import candidate_proof_lean
from spire.design_db.lean.bridge import collect_signed_arith_shapes, design_modules
from mmac_candidates import CANDIDATES
assert sys.argv[1] == "run" and "--agent" in sys.argv, sys.argv
db = os.environ["SPIREHDL_DB_PATH"]; slot = re.search(r"spec_key: `([0-9a-f]+)`", Path("AGENTS.md").read_text()).group(1)
Path("work").mkdir(exist_ok=True)
for name in ("mmac_candidates.py", "lean_matmul_helper.py"):
    shutil.copyfile(Path(__file__).with_name(name), Path("work") / name)
Path("work/design.py").write_text("from mmac_candidates import CANDIDATES\\ndef build():\\n    return CANDIDATES['LeftDeepMmac']()\\n")
spire = [{sys.executable!r}, "-m", "spire.design_db.cli", "db"] if False else ["spire", "db"]
out = subprocess.run(spire + ["verify", "work/design.py", "--slot", slot, "--workspace", "work/ws", "--db", db], capture_output=True, text=True)
h = re.search(r"D([0-9a-f]{{10}})_Proof", out.stdout + out.stderr).group(1); circ, proof = design_modules(h)
Path(f"work/ws/{{proof}}.lean").write_text(candidate_proof_lean(collect_signed_arith_shapes(CANDIDATES["LeftDeepMmac"]().to_netlist("l")), circuit_module=circ, proof_module=proof))
ins = subprocess.run(spire + ["insert", "work/design.py", "--slot", slot, "--proof", f"work/ws/{{proof}}.lean", "--source", "agent:rtl-slot", "--db", db], capture_output=True, text=True)
if {tamper!r} and ins.returncode == 0:
    candidate = next(Path(db).glob(f"v1/*/designs/agent*/lean/{{proof}}.lean"))
    candidate.write_text(f"import {{circ}}\\nimport Spec\\ntheorem {{proof}}.implements : Spec.Correct {{circ}}.eval := by sorry\\n")
print(json.dumps({{"type": "text", "text": "fake agent: verify → proof → insert", "insert_rc": ins.returncode, "insert": ins.stdout[:400]}}))
sys.exit(0)
''')
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return script


@requires_lean
def test_provisioning_is_slot_first(lean_slot, tmp_path):
    from rtlscout.design_db_slot_run import _slot_info, render_slot_agents_md
    from spire.design_db import DesignDB
    d = DesignDB.open(lean_slot["db"]); info = _slot_info(d, lean_slot["key"])
    md = render_slot_agents_md(info, lean_slot["key"], source="agent:rtl-slot", db_root=Path(d.root))
    assert "evaluate_design" not in md and "spire db verify" in md and "spire db insert" in md
    assert "Lean-gated" in md and "design-db-lean-proof" in md and "`Mmac`" in md
    assert "| `a_0_0` | input | 8 | signed |" in md
    assert "Compute budget" not in md                      # nothing enforced, nothing claimed
    md2 = render_slot_agents_md(info, lean_slot["key"], source="agent:rtl-slot", db_root=Path(d.root),
                                resources={"cpus": 8, "memory": "16g", "wall_clock_min": 60})
    assert "8 CPU cores and 16g of RAM" in md2 and "60\nminutes" in md2 and "`nproc` still reports" in md2


def _contract_slot(tmp_path, verification):
    """A contract slot's files as Spire freezes them (no lake, no simulator needed to render its AGENTS.md)."""
    from spire.design_db import DesignDB
    key = "a" * 64
    d = DesignDB(tmp_path / "db")
    slot = d.slot_dir(key)
    (slot / "designs").mkdir(parents=True)
    d.write_json(slot / "spec.json", {"class": "sequential", "ports": [
        {"name": "clk", "dir": "input", "width": 1, "signed": False},
        {"name": "done", "dir": "output", "width": 1, "signed": False}]})
    d.write_json(slot / "verification.json", verification)
    (slot / "description.md").write_text("# `core`: a task\n\nCompute it.\n\n## Cost\n\nTB_CYCLES summed.\n")
    (slot / "golden.v").write_text("module accel_core(input clk, output done);\nendmodule\n")
    d.write_json(d.manifest_path, {"schema": 1, "slots": {"accel": {"spec_key": key}}})
    return d, key


def test_contract_slot_agents_md(tmp_path):
    from rtlscout.design_db_slot_run import _slot_info, contract_arm, render_slot_agents_md
    from spire.design_db import DesignDBError
    adversary = {"name": "adversary", "args": ["-GENV=2"]}
    contract = {"schema": 2, "spec": "contract"}                 # a record names its method and its spec
    lean_c2 = {**contract, "method": "lean", "statement": "Spec.Correct <WORST_CYCLES> <Circuit>.machine",
               "objective": "warp", "testbench_checks": [{**adversary, "max_cycles": "<WORST_CYCLES>"}]}
    sim_c3 = {**contract, "method": "sim", "objective": "arp", "testbench_checks": [adversary],
              "python_checks": [{"name": "upsets", "script": "pysim.py", "files": ["pysim.py"], "args": ["--quiet"]}]}
    lean_c3 = {**contract, "method": "lean", "state_addressing": True, "objective": "arp",
               "statement": "Spec.Correct <Circuit>.machine <Circuit>.stateBits <Circuit>.flipBit"}
    golden = {"schema": 2, "spec": "golden"}
    assert [contract_arm(v) for v in (lean_c2, sim_c3, {**golden, "method": "lean"}, {**golden, "method": "sim"},
                                      {**golden, "method": "cec"})] == ["lean", "sim", None, None, None]
    with pytest.warns(DeprecationWarning, match="without `spec`"):           # records of earlier runs (schema 1)
        assert [contract_arm(v) for v in ({"method": "testbench"}, {"method": "lean", "statement": "S"},
                                          {"method": "lean"}, {"method": "cec"})] == ["sim", "lean", None, None]

    d, key = _contract_slot(tmp_path / "c2", lean_c2)
    info = _slot_info(d, key)
    assert info["top"] == "accel_core" and info["description"].startswith("# `core`")
    md = render_slot_agents_md(info, key, source="agent:rtl-slot", db_root=Path(d.root))
    assert "**contract slot**" in md and "the module name is free" not in md and "module name `accel_core`" in md
    assert "### `core`: a task" in md and "#### Cost" in md                         # the task, headings nested
    assert "design-db-contract-proof" in md and "Declare `WORST_CYCLES = <int>` at module level" in md
    assert "`design-db-booth-heap`" in md and "carried into the real library ahead of your designs" in md
    assert "## Reference" not in md
    ref = {"run": "sim_run", "path": "reference/sim_run/db", "name": "accel", "source": "/runs/sim_run/db",
           "verification": {**contract, "method": "sim", "objective": "warp", "testbench_checks": [adversary]},
           "best": {"design_id": "agent:x:aaaa", "value": 32.0e6}}
    md = render_slot_agents_md(info, key, source="agent:rtl-slot", db_root=Path(d.root), references=[ref])
    assert ("- **A** `reference/sim_run/db`: a copy of the Design DB of the run `sim_run`. It differs from this slot "
            "only in "
            '`verification.json`: `"method": "sim"` there, `"method": "lean"` here. Its designs were admitted by the '
            "testbench, without proofs: their cycles were observed, not proved. Its best design is `agent:x:aaaa`, "
            "warp 3.2e+07.") in md
    assert ("**The GOAL of this run is to reach or improve upon the warp of the testbench-gated design\n"
            "`agent:x:aaaa` (in `reference/sim_run/db`) with a proved design, or as a fallback at least get as close "
            "to it as\npossible.** It scores a warp of 3.2e+07 (that is "
            "your target). Carry the testbench-gated designs over\nand prove them, even if that means writing a "
            "proof from scratch: the reward towards the objective "
            "is high. Staying close to the provided starting point yields far lower improvements.") in md
    assert "bring it under proof" not in md and "inspiration" not in md and "times better" not in md   # Lean slots only
    assert "1. Now, before you write a design: load the skills `design-db-contract-proof`, `design-db-booth-heap`" in md
    assert "## Rules\n\n- Always be as persistent and autonomous as possible and complete tasks.\n" in md
    assert ("4. Try to port `agent:x:aaaa` and prove it, even if it seems too hard.\n   Its cycles were only "
            "observed: your proof sets the bound. "
            "A proved bound above its observed cycles is a gap to\n   close before you polish area or delay.\n"
            "5. Turn to variants of your own only once a ported design is admitted, or after half of your time\n"
            "   (`./remaining_time`).\n6. IMPORTANT: When it becomes clear that the gap to `agent:x:aaaa` cannot be "
            "closed with your current\n   approach, change course.\n") in md and "closest variant" not in md
    assert "`spire db show accel --db reference/sim_run/db --objective warp --metric transistors`" in md
    assert md.index("## References") < md.index("## This slot is Lean-gated")
    lean_ref = {"run": "lean_run", "path": "reference/lean_run/db", "name": "accel", "source": "/runs/lean_run/db",
                "verification": lean_c2, "best": {"design_id": "agent:x:bbbb", "value": 128.0e6}}
    both = render_slot_agents_md(info, key, source="agent:rtl-slot", db_root=Path(d.root),
                                 references=[ref, lean_ref])
    assert ("- **B** `reference/lean_run/db`: a copy of the Design DB of the run `lean_run`. Its `verification.json` "
            "has "
            "this slot's method and ranking. Its designs are proved") in both
    assert ("with a proved design, or as a fallback at least get as close to it as\npossible.** It scores 4.0 times "
            "better on `warp` than the best proved design "
            "(`agent:x:bbbb` in `reference/lean_run/db`), at a warp of 3.2e+07 (that is your target). Carry the "
            "testbench-gated designs over\nand prove them, "
            "even if that means writing a proof from scratch: the reward towards the objective is high. Polishing "
            "the proved designs gives results in the range of the best of them: not competitive with the "
            "testbench-gated run.\n") in both
    lineage = render_slot_agents_md(info, key, source="agent:rtl-slot", db_root=Path(d.root), references=[
        ref, {**lean_ref, "had": ["sim_run", "other_run"]},
        {**lean_ref, "run": "lean_r2", "had": ["lean_run", "sim_run"]}])                  # in letter order below
    assert "the run `lean_run` (had A as reference). " in lineage
    assert "the run `lean_r2` (had A and B as references). " in lineage
    assert "the run `sim_run`. " in lineage                                       # no reference of its own
    assert "(generation" not in lineage and "a run's generation" not in lineage   # generations unknown: not named
    gens = render_slot_agents_md(info, key, source="agent:rtl-slot", db_root=Path(d.root), references=[
        {**ref, "generation": 0}, {**lean_ref, "had": ["sim_run"], "generation": 1}])
    assert ("for you to read; a run's generation is 0 without references, else one more than the highest generation "
            "among its references:\n\n- **A** (generation 0) `reference/sim_run/db`: a copy") in gens
    assert "- **B** (generation 1) `reference/lean_run/db`: a copy of the Design DB of the run `lean_run` (had A " in (
        gens)
    assert "far lower improvements" not in both
    assert "The proofs in `reference/lean_run/db` show how this slot's contract has been proved" in both
    assert "the check `adversary` (`-GENV=2`, at most `WORST_CYCLES` cycles)" in md
    assert "worst_area_runtime_product = area × worst-case cycles" in md
    assert "declare in your design file and prove" in md
    assert "spire db show accel --objective warp --metric transistors" in md and "evaluate_design" not in md
    replaces = "This section replaces the description's Cost section"                # only when it has one
    (d.slot_dir(key) / "description.md").write_text("# `core`: a task\n\nCompute it.\n\n## Testbench and cost\n")
    plain = render_slot_agents_md(_slot_info(d, key), key, source="agent:rtl-slot", db_root=Path(d.root))
    assert replaces in md and replaces not in plain and "\n## Cost\n\nThe DB ranks designs by `warp`" in plain

    d, key = _contract_slot(tmp_path / "c3sim", sim_c3)
    md = render_slot_agents_md(_slot_info(d, key), key, source="agent:rtl-slot", db_root=Path(d.root))
    assert "judged by its testbench" in md and "No proof" in md and "Lean-gated" not in md and "booth" not in md
    assert "- `upsets`: `python harness/pysim.py <your_design>.py --quiet`" in md
    assert "**mean cycles per run**" in md and "--objective arp --metric transistors" in md

    d, key = _contract_slot(tmp_path / "c3lean", lean_c3)
    md = render_slot_agents_md(_slot_info(d, key), key, source="agent:rtl-slot", db_root=Path(d.root))
    assert "register upsets" in md and "Declare" not in md and "its default run)" in md

    limited = {**lean_c2, "objective": "wacp", "delay_limit": 12}                   # the delay as a limit, not a factor
    d, key = _contract_slot(tmp_path / "c6", limited)
    md = render_slot_agents_md(_slot_info(d, key), key, source="agent:rtl-slot", db_root=Path(d.root))
    assert "ranks designs by `wacp` =\narea × cycles, lowest first.\n" in md and "× delay" not in md
    assert "it is a limit: the gate rejects a design whose delay is above **12**" in md
    assert "a claim until you prove it" in md and "--objective wacp --metric transistors" in md
    system = {**limited, "objective": "swacp",                                      # the design as a part of a system
              "objective_constants": {"bound": 661, "slope": 17, "cap": 18, "area": {"transistors": 15498}}}
    d, key = _contract_slot(tmp_path / "c6sys", system)
    md = render_slot_agents_md(_slot_info(d, key), key, source="agent:rtl-slot", db_root=Path(d.root))
    assert "ranks designs by `swacp`, lowest first." in md and "area × cycles" not in md
    assert "    swacp = (661 − 17 × (18 − cycles)) × (15498 + area)\n" in md
    assert "661 when your design's cycles are 18, and 17 fewer for every cycle below that" in md
    assert "by up to `17 × system_area / system_cycles` units of area" in md and "that is more than 398." in md
    assert "it is a limit: the gate rejects a design whose delay is above **12**" in md
    assert "a claim until you prove it" in md and "--objective swacp --metric transistors" in md
    no_area = {**system, "objective_constants": {**system["objective_constants"], "area": {"aig": 9000}}}
    d, key = _contract_slot(tmp_path / "c6aig", no_area)
    with pytest.raises(DesignDBError, match="has no `transistors`"):
        render_slot_agents_md(_slot_info(d, key), key, source="agent:rtl-slot", db_root=Path(d.root))
    d, key = _contract_slot(tmp_path / "c6sim", {**sim_c3, "delay_limit": 12})
    md = render_slot_agents_md(_slot_info(d, key), key, source="agent:rtl-slot", db_root=Path(d.root))
    assert "area × cycles × delay" in md and "The slot also limits the delay: the gate rejects" in md

    asap7 = {"name": "area", "technology": "asap7", "target_delay": 500}             # area and delay from RTLScout
    tech = {**system, "delay_limit": 431, "rtlscout_metric": asap7,
            "objective_constants": {**system["objective_constants"], "area": {"transistors": 15498, "asap7": 334.76}}}
    d, key = _contract_slot(tmp_path / "c6tech", tech)
    md = render_slot_agents_md(_slot_info(d, key), key, source="agent:rtl-slot", db_root=Path(d.root))
    assert "    swacp = (661 − 17 × (18 − cycles)) × (334.76 + area)\n" in md and "15498" not in md
    assert ("the gate rejects a design whose delay is above **431 ps** (at `spire db cost` and `insert`; "
            "`spire db verify` does not measure the delay)") in md
    assert "with RTLScout's cost `area` (`target_delay` 500, `technology` asap7)" in md
    assert "--objective swacp --metric asap7" in md and "built-in estimates" not in md
    d, key = _contract_slot(tmp_path / "c6sky", {**limited, "rtlscout_metric": {"name": "sky130_adp"}})
    md = render_slot_agents_md(_slot_info(d, key), key, source="agent:rtl-slot", db_root=Path(d.root))
    assert "with RTLScout's cost `sky130_adp`, the same" in md and "--objective wacp --metric sky130_adp" in md
    d, key = _contract_slot(tmp_path / "c6none", {**tech, "objective_constants": system["objective_constants"]})
    with pytest.raises(DesignDBError, match="has no `asap7`"):
        render_slot_agents_md(_slot_info(d, key), key, source="agent:rtl-slot", db_root=Path(d.root))


@requires_lean
def test_contract_slot_agents_md_for_a_starting_point_that_is_not_admitted(tmp_path):
    """A slot frozen with Spire's `starting_point_admitted: false`: AGENTS.md says that the slot holds no design yet,
    why the starting point is not one (from the freeze record) and what the commands do. The text of every other
    slot is unchanged."""
    from rtlscout.design_db_slot_run import _slot_info, render_slot_agents_md
    check = {"name": "traffic", "args": ["-GNSEEDS=64"], "max_cycles": "<WORST_CYCLES>"}
    lean = {"schema": 2, "spec": "contract", "method": "lean", "objective": "warp", "delay_limit": 209,
            "statement": "Spec.Correct <WORST_CYCLES> <Circuit>.machine", "testbench_checks": [check]}
    start = {"admitted": False, "delay": 307.3, "testbench": {
        "pass": False, "cycles_max": 14, "checks": {"traffic": {"args": ["-GNSEEDS=64"], "pass": False,
                                                                "cycles_max": 14}}}}

    def render(name, verification):
        d, key = _contract_slot(tmp_path / name, verification)
        return render_slot_agents_md(_slot_info(d, key), key, source="agent:rtl-slot", db_root=Path(d.root))

    plain = render("a", lean)
    assert "admitted as the slot's first design" in plain and "the\n   starting point's proof, importable" in plain
    assert "not an admitted design" not in plain and "once a design is admitted" not in plain
    md = render("b", {**lean, "starting_point": start})
    assert md.index("## The starting point is not an admitted design") < md.index("## Task")
    assert ("`starting_point.py` does not meet this slot's contract: its delay is 307.3, above the slot's delay limit "
            "of 209; it fails the slot's testbench in its default run; it fails the check `traffic`; it has no proof "
            "of the slot's statement. The longest runs the testbench saw with it: default run 14, `traffic` 14.") in md
    assert "`designs/` is empty" in md and "`spire db seed` refuses it" in md
    assert "The file has no theorem `implements`" in md and "needs its own proof of the statement" in md
    assert "not an admitted design of this slot, see below" in md and "the slot's first design" not in md
    assert "the\n   starting point's lemmas (no `implements`, see above), importable" in md
    assert "better than everything admitted; both only once a design is admitted)" in md
    sim = render("c", {"schema": 2, "spec": "contract", "method": "sim", "objective": "warp", "starting_point": {
        "admitted": False, "delay": None, "testbench": {"pass": True, "cycles_max": 9, "checks": {}}}})
    assert "## The starting point is not an admitted design" in sim and "GoldenCircuitProof" not in sim
    assert "does not meet this slot's contract: the slot was frozen that way. The longest runs" in sim


def test_golden_slot_agents_md_states_the_slots_cost(tmp_path):
    """A slot judged against its golden gets the Cost section of the contract slots when its record has cost settings
    (`spire db set-verification --settings`): the objective, the delay limit, the measurement, `spire db cost`.
    Without settings its AGENTS.md is the one it always had."""
    from rtlscout.design_db_slot_run import _slot_info, render_slot_agents_md
    def render(d, key):
        return render_slot_agents_md(_slot_info(d, key), key, source="agent:rtl-slot", db_root=Path(d.root))
    cec = {"schema": 2, "method": "cec", "spec": "golden", "budget_s": 300.0}
    md = render(*_contract_slot(tmp_path / "none", cec))
    assert "## Cost" not in md and "`spire db cost" not in md
    assert "area/delay Pareto front. Area (transistors, AIG nodes) and delay (AIG depth) count equally" in md
    assert "Inspect results with\n`spire db show accel --pareto` — the non-dominated designs" in md
    asap7 = {"name": "area", "technology": "asap7", "target_delay": 500}
    tech = {**cec, "objective": "adp", "keep_registers": False, "delay_limit": 900, "rtlscout_metric": asap7}
    for method in ("cec", "lean-sat", "sim", "lean"):                     # the same section, whatever the method
        md = render(*_contract_slot(tmp_path / f"tech_{method}", {**tech, "method": method}))
        assert "ranks\nits designs by `adp` (see Cost below)" in md and "Pareto" not in md
        assert "\n## Cost\n\nThe DB ranks designs by `adp` = area × delay, lowest first.\n" in md
        assert ("The slot limits the delay: the gate rejects a design whose delay is above **900 ps** (at "
                "`spire db cost` and `insert`; `spire db verify` does not measure the delay), whatever its cost.") in md
        assert "with RTLScout's cost `area` (`target_delay` 500, `technology` asap7)" in md
        assert "The ranking: `spire db show accel --objective adp --metric asap7`." in md
        assert "`spire db cost work/<your_design>.py --slot accel` prints" in md and "its `adp` as the DB" in md
        assert "Inspect results with\n`spire db show accel --objective adp` — the admitted designs ranked" in md
        assert md.index("## Cost") < md.index("## Interface") and "transistors" not in md.split("## Interface")[0]
    md = render(*_contract_slot(tmp_path / "area", {**cec, "objective": "area", "keep_registers": False}))
    assert "The DB ranks designs by `area`, lowest first. The delay is not part of the cost." in md
    assert "built-in estimates" in md and "`spire db show accel --objective area --metric transistors`" in md
    assert "The slot limits the delay" not in md
    md = render(*_contract_slot(tmp_path / "front", {**cec, "keep_registers": False, "rtlscout_metric": asap7}))
    assert "Area and delay (as the gate measures them, see Cost below) count equally" in md
    assert "The slot names no cost; designs are compared by area and delay" in md
    assert "`spire db show accel --pareto --metric asap7`" in md and "prints, in\nseconds and without admitting " \
        "anything, its area and delay, and the best admitted design" in md


def test_slot_run_promotes_from_disposable_db(lean_slot, tmp_path):
    from rtlscout.design_db_slot_run import run_slot_agent
    from spire.design_db import DesignDB
    fake = _fake_opencode(tmp_path)
    venv_bin = Path(sys.executable).parent
    os.environ["PATH"] = f"{venv_bin}{os.pathsep}{os.environ['PATH']}"        # the stand-in calls `spire db …`
    rep = run_slot_agent(lean_slot["key"], model="openrouter:fake/model", db=lean_slot["db"], wall_clock_min=5,
                         work_root=tmp_path / "run", opencode_bin=str(fake))
    ws = tmp_path / "run" / "workspace"
    assert (ws / "AGENTS.md").exists() and not (ws / "evaluate_design").exists() and (ws / "remaining_time").exists()
    assert (ws / ".opencode" / "skills" / "design-db-lean-proof" / "SKILL.md").exists()
    assert json.loads((ws / "opencode.json").read_text())["agent"]["rtl"]["mode"] == "primary"
    assert rep.returncode == 0 and rep.admitted and all(a.startswith("agent:rtl-slot:") for a in rep.admitted)
    assert rep.audit and all(v["verdict"] == "PASS" for v in rep.audit.values()) and rep.ok
    assert (tmp_path / "run" / "candidate_db").is_dir()
    assert set(rep.admitted) <= set(DesignDB.open(lean_slot["db"]).derive_index(lean_slot["key"]))
    assert (tmp_path / "run" / "slot_run_report.json").exists()


def test_promotion_rejects_candidate_without_source(tmp_path):
    """Even hand-written shadow-DB entries cannot place anything in the real DB."""
    from rtlscout.design_db_slot_run import _copy_slot_db, submit_new_candidates
    from spire.design_db import DesignDB
    key = "a" * 64
    real = DesignDB(tmp_path / "real")
    (real.slot_dir(key) / "designs").mkdir(parents=True)
    real.write_json(real.slot_dir(key) / "spec.json", {"ports": []})
    real.write_json(real.slot_dir(key) / "verification.json", {"schema": 2, "method": "cec", "spec": "golden"})
    shadow = _copy_slot_db(real, key, tmp_path / "run")
    rogue = shadow.slot_dir(key) / "designs" / "agent:rogue:0000000000"
    rogue.mkdir()
    (rogue / "design.v").write_text("module forged; endmodule\n")

    admitted, audit = submit_new_candidates(key, source_db=shadow, target_db=real,
                                            provenance="agent:rtl-slot")
    assert not admitted and not real.derive_index(key)
    assert audit[rogue.name]["verdict"] == "FAIL"


def test_reference_db_copied_into_workspace(tmp_path):
    """Another run's DB with the same slot is copied whole into reference/<run>/db, without compiled Lean files; a DB
    without the slot, or no DB at all, is refused (and not created)."""
    from rtlscout.design_db_slot_run import _copy_reference_db
    from spire.design_db import DesignDBError
    d, key = _contract_slot(tmp_path / "sim_run", {"method": "testbench", "objective": "warp"})   # an earlier run's
    (d.slot_dir(key) / "designs" / "agent:x:0123456789").mkdir()
    (d.slot_dir(key) / "designs" / "agent:x:0123456789" / "design.py").write_text("def build(): pass\n")
    (d.slot_dir(key) / "lean" / "build").mkdir(parents=True)
    (d.slot_dir(key) / "lean" / "Spec.lean").write_text("-- spec\n")
    ws = tmp_path / "ws"
    (tmp_path / "run_sim_run" / "workspace" / "reference" / "sim_n1").mkdir(parents=True)   # that run's references
    (tmp_path / "run_sim_n1" / "workspace").mkdir(parents=True)                         # ... which had none
    with pytest.warns(DeprecationWarning):
        ref = _copy_reference_db(d.root, key, ws)
    copy = ws / "reference" / "sim_run" / "db"
    assert ref["had"] == ["sim_n1"] and ref["generation"] == 1
    assert ref["run"] == "sim_run" and ref["path"] == "reference/sim_run/db" and ref["name"] == "accel"
    assert (ref["verification"]["method"], ref["verification"]["spec"]) == ("sim", "contract")   # the current form
    assert ref["source"] == str(Path(d.root).resolve()) and ref["best"] is None     # nothing measured in this DB
    with pytest.raises(DesignDBError, match="same run name"), pytest.warns(DeprecationWarning):
        _copy_reference_db(d.root, key, ws)                                  # the same run twice
    assert (copy / "v1" / key / "designs" / "agent:x:0123456789" / "design.py").is_file()
    assert (copy / "v1" / key / "lean" / "Spec.lean").is_file() and not (copy / "v1" / key / "lean" / "build").exists()
    assert (copy / "v1" / "manifest.json").is_file()
    with pytest.raises(DesignDBError, match="has no frozen slot"):
        _copy_reference_db(d.root, "f" * 64, tmp_path / "ws2")
    with pytest.raises(DesignDBError, match="has no frozen slot"):
        _copy_reference_db(tmp_path / "nothing" / "db", key, tmp_path / "ws3")
    assert not (tmp_path / "nothing").exists()


def test_run_generation(tmp_path):
    """0 without references, else one more than the highest among them; None for a missing run folder or a cycle."""
    from rtlscout.design_db_slot_run import _run_generation
    def run(name, *refs):
        (tmp_path / f"run_{name}" / "workspace").mkdir(parents=True)
        for r in refs:
            (tmp_path / f"run_{name}" / "workspace" / "reference" / r).mkdir(parents=True)
    run("sim0"); run("lean0"); run("sim1", "sim0", "lean0"); run("lean1", "sim0", "lean0")
    run("x2", "sim0", "lean0", "sim1", "lean1"); run("x3", "sim0", "lean0", "sim1", "lean1", "x2")
    run("lost", "sim0", "gone"); run("e", "f"); run("f", "e")
    assert [_run_generation(tmp_path, r) for r in ("sim0", "lean0", "sim1", "lean1", "x2", "x3")] == [0, 0, 1, 1, 2, 3]
    assert _run_generation(tmp_path, "gone") is None and _run_generation(tmp_path, "lost") is None
    assert _run_generation(tmp_path, "e") is None


def test_sim_reference_brief():
    """A testbench slot with references: improve upon the best reference design, starting from it; when that design is
    not proved, the best proved design is a secondary reference. Without a measured reference: inspiration."""
    from rtlscout.design_db_slot_run import _reference_block, _sim_reference_brief
    sim = {"schema": 2, "spec": "contract", "method": "sim", "objective": "warp"}
    ref_sim = {"run": "sim_run", "path": "reference/sim_run/db", "name": "accel", "source": "/runs/sim_run/db",
               "verification": sim, "best": {"design_id": "agent:x:aaaa", "value": 32191534.96}}
    ref_lean = {"run": "lean_run", "path": "reference/lean_run/db", "name": "accel", "source": "/runs/lean_run/db",
                "verification": {**sim, "method": "lean"}, "best": {"design_id": "agent:x:bbbb", "value": 125946121.1}}
    assert _sim_reference_brief([ref_lean, ref_sim]) == (
        "\n**The GOAL of this run is to improve upon the warp of `agent:x:aaaa` (in `reference/sim_run/db`), the best "
        "design of this\nDB: warp 3.219e+07.** Carry over their ideas. As a secondary reference there are proved "
        "designs: the best is `agent:x:bbbb` (in `reference/lean_run/db`), but with a 3.9 times worse warp of "
        "1.259e+08.\n\nWork in this order:\n\n"
        "1. Read the `design.py` of `agent:x:aaaa` and of the next few designs of `reference/sim_run/db`, and of "
        "`agent:x:bbbb`. Write down ideas that make\n   them cheaper: the schedule, how many requests are outstanding, "
        "the buffers, the arithmetic.\n"
        "2. Insert `agent:x:aaaa`, or the closest variant that passes this slot's testbench, so that your best "
        "admitted design\n   starts at its score.\n"
        "3. Then improve upon it with variants of your own.\n")
    proved_best = _sim_reference_brief([{**ref_lean, "best": {"design_id": "agent:x:bbbb", "value": 1.0e7}}, ref_sim])
    assert ("improve upon the warp of `agent:x:bbbb` (in `reference/lean_run/db`)" in proved_best
            and "secondary" not in proved_best and ", and of" not in proved_best)
    assert _sim_reference_brief([{**ref_sim, "best": None}]) == "\nYou may use their designs as inspiration.\n"
    md = _reference_block([ref_sim, ref_lean], sim, "k" * 64)
    assert "**The GOAL of this run is to improve upon the warp" in md and "inspiration" not in md


def test_reference_check(monkeypatch):
    """One line: the agent's best against the best reference design, both ranked by this slot's objective in its
    measurement system, as the factor of the objective; for any objective. Nothing without a ranked candidate DB or a
    reference design beyond its starting point."""
    import spire.design_db.select as select
    from rtlscout.design_db_slot_run import _reference_block
    from rtlscout.reference_check import reference_check
    lean = {"schema": 2, "spec": "contract", "method": "lean", "objective": "warp",
            "rtlscout_metric": {"name": "area", "technology": "asap7", "target_delay": 500}}
    sim = {**lean, "method": "sim", "objective": "arp"}                     # its own ranking does not matter here
    ref_sim = {"path": "reference/sim_run/db", "source": "/runs/sim_run/db", "verification": sim}
    ref_lean = {"path": "reference/lean_run/db", "source": "/runs/lean_run/db", "verification": lean}
    start = {"design_id": "original:0000", "source": "original", "area": 900.0, "delay": 900.0, "cycles": 1000,
             "system_cycles": 1400, "system_area": 17000.0}
    designs = {"/cand": [{"design_id": "agent:rtl-slot:cccc", "source": "agent:rtl-slot", "area": 200.0,
                          "delay": 320.0, "cycles": 1000, "system_cycles": 1340, "system_area": 16000.0}, start],
               "/runs/sim_run/db": [start, {"design_id": "agent:x:aaaa", "source": "agent:x", "area": 160.0,
                                            "delay": 200.0, "cycles": 1000, "system_cycles": 1320,
                                            "system_area": 15500.0}],
               "/runs/lean_run/db": [{"design_id": "agent:x:bbbb", "source": "agent:x", "area": 256.0,
                                      "delay": 500.0, "cycles": 1000, "system_cycles": 1340, "system_area": 16100.0}]}
    value = {"warp": lambda r: r["area"] * r["delay"] * r["cycles"], "wacp": lambda r: r["area"] * r["cycles"],
             "swacp": lambda r: r["system_cycles"] * r["system_area"], "area": lambda r: r["area"]}
    value["arp"] = value["warp"]
    calls = []

    def rank(spec_key, objective, metric=None, db=None):
        calls.append((objective, metric, db))
        rows = sorted(({**r, objective: value[objective](r)} for r in designs.get(db, [])), key=lambda r: r[objective])
        return {"objective": objective, "metric": "asap7", "ranking": rows, "unmeasured": []}
    monkeypatch.setattr(select, "rank_designs", rank)

    def check(ver, refs=(ref_lean, ref_sim)):
        return reference_check("k" * 64, ver, list(refs), "/cand")
    line = check(lean)
    assert calls[:3] == [("warp", "asap7", "/cand"), ("warp", "asap7", "/runs/lean_run/db"),
                         ("warp", "asap7", "/runs/sim_run/db")]                  # all by this slot's objective
    assert line == ("Your best admitted design against reference in `warp` is 2.00x worse (reference: `agent:x:aaaa` "
                    "in `reference/sim_run/db`)")                         # the better one, past its starting point
    assert "in `arp` is 2.00x worse" in check({**lean, "objective": "arp"})
    assert "in `wacp` is 1.25x worse" in check({**lean, "objective": "wacp"})
    assert "in `swacp` is 1.05x worse" in check({**lean, "objective": "swacp"})
    area = {**lean, "objective": "area"}
    assert "in `area` is 1.25x worse" in check(area)
    designs["/cand"][0]["area"] = 128.0
    assert "in `area` is 1.25x better" in check(area)
    designs["/cand"][0]["area"] = 160.0
    assert "in `area` is equal" in check(area)
    designs["/cand"] = [start]
    assert check(lean).startswith("Your best admitted design (the starting point: nothing of yours is admitted yet) "
                                  "against reference in `warp` is 25.31x worse")
    assert check(lean, refs=[{**ref_sim, "source": "/runs/empty/db"}]) is None
    assert check({**lean, "objective": None}) is None
    md = _reference_block([{**ref_sim, "run": "sim_run", "name": "accel", "best": None}], lean, "k" * 64)
    assert ("`./remaining_time` prints one more line: the current factor on `warp` between your best admitted design "
            "and the best design of these DBs.") in md
    designs["/cand"] = []
    assert check(lean) is None


def test_reference_check_reaches_remaining_time(tmp_path, monkeypatch, capsys):
    """./remaining_time runs the check on every call and prints its line under the time left; a failing check prints
    nothing and fails nothing. The check's command takes the slot's settings from the candidate DB and the references
    from their copies in the workspace."""
    import subprocess
    import spire.design_db.select as select
    from spire.design_db import DesignDB
    from rtlscout.design_db_slot_run import reference_check_command
    from rtlscout.opencode_backend import write_remaining_time_wrapper
    from rtlscout.reference_check import main
    from types import SimpleNamespace
    run, ws = tmp_path / "run", tmp_path / "run" / "workspace"
    ws.mkdir(parents=True)
    (run / "_deadline_epoch").write_text("9999999999")

    def call(check) -> list:
        w = write_remaining_time_wrapper(SimpleNamespace(workdir=run, workspace=ws), check=check)
        p = subprocess.run([str(w)], capture_output=True, text=True, check=True)
        assert p.stdout.startswith("Remaining wall-clock budget") and not p.stderr
        return p.stdout.splitlines()[1:]
    assert call(None) == [] and call("echo one line") == ["one line"]
    assert call("sh -c 'echo index half written >&2; exit 1'") == []          # a read during an insert: no line

    key = "k" * 64
    cand = DesignDB(tmp_path / "cand")
    (cand.slot_dir(key) / "designs").mkdir(parents=True)
    cand.write_json(cand.slot_dir(key) / "verification.json",
                    {"schema": 2, "method": "lean", "spec": "contract", "objective": "area"})
    cmd = reference_check_command(key, Path(cand.root), ws, [{"path": "reference/r/db"}])
    assert cmd.endswith(f"python3 -m rtlscout.reference_check {key} {cand.root} {ws} reference/r/db")
    assert "${RTLSCOUT_REPO:-" in cmd                                          # the container's repo mount first
    p = subprocess.run([sys.executable, "-B", "-m", "rtlscout.reference_check", key, str(cand.root), str(ws),
                        "reference/r/db"], capture_output=True, text=True)
    assert (p.returncode, p.stdout) == (0, "")                                 # nothing ranked yet: no line
    rows = {str(cand.root): [{"design_id": "agent:a:1", "source": "agent:a", "area": 200.0}],
            str(ws / "reference" / "r" / "db"): [{"design_id": "agent:b:2", "source": "agent:b", "area": 100.0}]}
    monkeypatch.setattr(select, "rank_designs",
                        lambda k, objective, metric=None, db=None: {"metric": None, "ranking": rows.get(str(db), [])})
    assert main([key, str(cand.root), str(ws), "reference/r/db"]) == 0
    assert capsys.readouterr().out == ("Your best admitted design against reference in `area` is 2.00x worse "
                                       "(reference: `agent:b:2` in `reference/r/db`)\n")


def test_promotion_admits_lean_modules_in_order(tmp_path, monkeypatch):
    """Modules the agent admitted with `add-lean-module` reach the real DB in their admission order, each through the
    real gate; names the real DB has are skipped, a module that fails is recorded."""
    import rtlscout.design_db_slot_run as slot_run
    from spire.design_db import DesignDB
    key = "e" * 64
    shadow, real = DesignDB(tmp_path / "shadow"), DesignDB(tmp_path / "real")
    for db, name, ts in ((shadow, "BoothHeap", 20), (shadow, "BitHeap", 10), (shadow, "Known", 5), (real, "Known", 5),
                         (shadow, "Broken", 30)):
        mods = db.slot_dir(key) / "lean" / "modules"
        mods.mkdir(parents=True, exist_ok=True)
        (mods / f"{name}.lean").write_text(f"-- {name}\n")
        db.write_json(mods / f"{name}.json", {"name": name, "admitted": ts})
    calls = []

    def fake_add(spec_key, module, *, author, db, sandbox):
        assert not sandbox
        calls.append((Path(module).stem, author, Path(db)))
        if Path(module).stem == "Broken":
            raise slot_run.VerificationError("module Broken: does not build")

    monkeypatch.setattr(slot_run, "add_lean_module", fake_add)
    audit = slot_run.submit_new_modules(key, source_db=shadow, target_db=real, provenance="agent:rtl-slot")
    assert [c[0] for c in calls] == ["BitHeap", "BoothHeap", "Broken"]
    assert all(c[1] == "agent:rtl-slot" and c[2] == Path(real.root) for c in calls)
    assert audit["BitHeap"]["verdict"] == audit["BoothHeap"]["verdict"] == "PASS" and "Known" not in audit
    assert audit["Broken"] == {"verdict": "FAIL", "reason": "module Broken: does not build"}


def test_promotion_uses_design_source_not_shadow_artifacts(tmp_path, monkeypatch):
    from types import SimpleNamespace
    import rtlscout.design_db_slot_run as slot_run
    from spire.design_db import DesignDB
    key = "b" * 64
    shadow, real = DesignDB(tmp_path / "shadow"), DesignDB(tmp_path / "real")
    entry = shadow.slot_dir(key) / "designs" / "agent:any:1234567890"
    entry.mkdir(parents=True)
    (entry / "design.py").write_text("def build(): pass\n")
    (entry / "design.v").write_text("untrusted derived artifact\n")
    called = {}

    def fake_insert(spec_key, design, **kwargs):
        called.update(spec_key=spec_key, design=design, kwargs=kwargs)
        return SimpleNamespace(design_id="agent:rtl-slot:trusted", deduped=False)

    monkeypatch.setattr(slot_run, "insert_design", fake_insert)
    result = slot_run.submit_candidate(
        key, entry.name, source_db=shadow, target_db=real, provenance="agent:rtl-slot")
    assert Path(called["design"]).name == "design.py"
    assert called["kwargs"]["db"] == real.root
    assert called["kwargs"]["source"] == "agent:rtl-slot"
    assert result.design_id == "agent:rtl-slot:trusted"


def _shadow_entry_with_helper(tmp_path, helper_rel, helper_body="def half(x):\n    return x // 2\n"):
    from spire.design_db import DesignDB
    key = "d" * 64
    shadow, real = DesignDB(tmp_path / "shadow"), DesignDB(tmp_path / "real")
    entry = shadow.slot_dir(key) / "designs" / "agent:any:0011223344"
    (entry / "source" / Path(helper_rel).parent).mkdir(parents=True)
    (entry / "design.py").write_text(f"import {Path(helper_rel).stem}\ndef build(): pass\n")
    (entry / "source" / helper_rel).write_text(helper_body)
    import json as _json
    (entry / "provenance.json").write_text(_json.dumps(
        {"python_source": {"entry": "design.py", "local_modules": [helper_rel]}}))
    return key, shadow, real, entry


def test_promotion_stages_local_module_closure(tmp_path, monkeypatch):
    """A design whose insert vendored helper modules is re-gated WITH those modules beside it
    (the loader resolves sibling imports from the design's directory) — regression for six
    `ModuleNotFoundError: csa` promotion failures whose closures sat unused in `source/`."""
    from types import SimpleNamespace
    import rtlscout.design_db_slot_run as slot_run
    key, shadow, real, entry = _shadow_entry_with_helper(tmp_path, "csa.py")
    staged = {}

    def fake_insert(spec_key, design, **kwargs):
        design = Path(design)
        staged.update(design=design, sibling=(design.parent / "csa.py").read_text())
        return SimpleNamespace(design_id="agent:rtl-slot:ok", deduped=False)

    monkeypatch.setattr(slot_run, "insert_design", fake_insert)
    slot_run.submit_candidate(key, entry.name, source_db=shadow, target_db=real, provenance="agent:rtl-slot")
    assert staged["design"].name == "design.py" and "half" in staged["sibling"]
    assert not staged["design"].is_relative_to(shadow.root)      # staged copy, not the untrusted entry


def test_promotion_via_judge_container_uses_spire_cli(tmp_path):
    """With a containerized judge, the gate runs as `spire db insert` inside the container —
    provenance forced, staging under the mounted stage root, verdicts parsed from the CLI contract
    (rc 0 + JSON | rc 2 + REJECTED on stderr)."""
    import rtlscout.design_db_slot_run as slot_run
    from rtlscout.sandbox import CommandResult
    from spire.design_db.verify import VerificationError
    key, shadow, real, entry = _shadow_entry_with_helper(tmp_path, "csa.py")
    calls = []

    class FakeJudge:
        runs_in_process = False

        def __init__(self, result):
            self.result = result

        def run_command(self, argv, spec):
            staged = Path(argv[3])
            calls.append((argv, spec, (staged.parent / "csa.py").is_file()))
            return self.result

    stage_root = tmp_path / "stage"
    stage_root.mkdir()
    ok = CommandResult(0, '{"design_id": "agent:rtl-slot:abc", "deduped": false, "metrics": {}}')
    res = slot_run.submit_candidate(key, entry.name, source_db=shadow, target_db=real,
                                    provenance="agent:rtl-slot",
                                    judge=slot_run.JudgeContext(FakeJudge(ok), stage_root=stage_root))
    argv, spec, sibling_staged = calls[0]
    assert res.design_id == "agent:rtl-slot:abc" and not res.deduped
    assert argv[:3] == ["spire", "db", "insert"] and "--source" in argv
    assert argv[argv.index("--source") + 1] == "agent:rtl-slot"
    assert Path(argv[3]).is_relative_to(stage_root) and sibling_staged   # helper beside design.py at gate time
    assert Path(real.root).resolve() in [Path(p) for p in spec.mounts_rw] and spec.network == "none"

    rejected = CommandResult(2, "", "REJECTED (VerificationFailed): candidate is NOT equivalent")
    import pytest as _pytest
    with _pytest.raises(VerificationError, match="REJECTED"):
        slot_run.submit_candidate(key, entry.name, source_db=shadow, target_db=real,
                                  provenance="agent:rtl-slot",
                                  judge=slot_run.JudgeContext(FakeJudge(rejected), stage_root=stage_root))


def test_promotion_submits_verilog_source_when_entry_is_verilog(tmp_path, monkeypatch):
    """The gate accepts pure-Verilog submissions; for those, design.v IS the source (there is no
    python_source in provenance) and promotion must re-gate it rather than demand a design.py."""
    from types import SimpleNamespace
    import rtlscout.design_db_slot_run as slot_run
    from spire.design_db import DesignDB
    key = "e" * 64
    shadow, real = DesignDB(tmp_path / "shadow"), DesignDB(tmp_path / "real")
    entry = shadow.slot_dir(key) / "designs" / "agent:any:5566778899"
    entry.mkdir(parents=True)
    (entry / "design.v").write_text("module m(input a, output y); assign y = a; endmodule\n")
    (entry / "provenance.json").write_text('{"source": "agent:rtl-slot"}')
    called = {}
    monkeypatch.setattr(slot_run, "insert_design", lambda spec_key, design, **kw:
                        called.update(design=design) or SimpleNamespace(design_id="x", deduped=False))
    slot_run.submit_candidate(key, entry.name, source_db=shadow, target_db=real, provenance="agent:rtl-slot")
    assert Path(called["design"]).name == "design.v"


def test_promotion_rejects_shadowing_helper(tmp_path, monkeypatch):
    """A closure module named like an installed/stdlib module could hijack the gate's imports."""
    import rtlscout.design_db_slot_run as slot_run
    from spire.design_db import DesignDBError
    key, shadow, real, entry = _shadow_entry_with_helper(tmp_path, "json.py", "raise SystemExit\n")
    monkeypatch.setattr(slot_run, "insert_design", lambda *a, **k: (_ for _ in ()).throw(AssertionError("gate reached")))
    import pytest as _pytest
    with _pytest.raises(DesignDBError, match="shadows"):
        slot_run.submit_candidate(key, entry.name, source_db=shadow, target_db=real, provenance="agent:rtl-slot")


@pytest.mark.parametrize("created", [(1, 2), (1, 1)])
def test_submission_orders_by_creation_and_retries_ties(monkeypatch, created):
    from types import SimpleNamespace
    import rtlscout.design_db_slot_run as slot_run

    dependent, base = "agent:a-dependent", "agent:z-base"

    class FakeDB:
        def __init__(self, index):
            self.index = index

        def derive_index(self, _spec_key):
            return self.index

    source = FakeDB({base: {"created": created[0]}, dependent: {"created": created[1]}})
    target = FakeDB({})
    available, attempts = set(), []

    def fake_submit(_spec_key, candidate_id, **_kwargs):
        attempts.append(candidate_id)
        if candidate_id == dependent and base not in available:
            raise slot_run.DesignDBError("missing base module")
        available.add(candidate_id)
        return SimpleNamespace(design_id=candidate_id, deduped=False)

    monkeypatch.setattr(slot_run, "submit_candidate", fake_submit)
    admitted, audit = slot_run.submit_new_candidates(
        "slot", source_db=source, target_db=target, provenance="agent:test")

    expected = [base, dependent] if created[0] < created[1] else [dependent, base, dependent]
    assert attempts == expected
    assert admitted == [base, dependent]
    assert all(result["verdict"] == "PASS" for result in audit.values())


def test_direct_orchestrated_mode_exposes_only_candidate_db(tmp_path, monkeypatch):
    import rtlscout.sandbox as sandbox_module
    from rtlscout.design_db_slot_run import run_slot_agent
    from rtlscout.sandbox import CommandResult
    from spire.design_db import DesignDB
    key = "c" * 64
    real = DesignDB(tmp_path / "real")
    (real.slot_dir(key) / "designs").mkdir(parents=True)
    real.write_json(real.slot_dir(key) / "spec.json", {"class": "combinational", "ports": []})
    real.write_json(real.slot_dir(key) / "verification.json", {"schema": 2, "method": "cec", "spec": "golden"})
    real.write_json(real.manifest_path, {"schema": 1, "slots": {"demo": {"spec_key": key}}})
    captured = {}

    class RecordingSandbox:
        runs_in_process = False

        def run_command(self, argv, spec):
            captured.update(argv=argv, spec=spec)
            return CommandResult(0)

    def fake_factory(mode, **kwargs):
        captured.update(mode=mode, factory=kwargs)
        return RecordingSandbox()

    monkeypatch.setattr(sandbox_module, "make_agent_sandbox", fake_factory)
    monkeypatch.setattr(sandbox_module, "make_judge_sandbox",
                        lambda mode, **kw: captured.update(judge_kwargs=kw) or RecordingSandbox())
    run_slot_agent(key, model="openrouter:fake/model", db=real.root,
                   work_root=tmp_path / "run", mode="orchestrated", agent_cpus=8, agent_memory="16g")
    candidate_root = Path(captured["spec"].env["SPIREHDL_DB_PATH"])
    assert captured["mode"] == "orchestrated" and candidate_root.name == "candidate_db"
    assert candidate_root != real.root and not captured["spec"].mounts_rw
    # self-provisioning containers: bootstrap entrypoint + repo location for the startup install
    assert str(captured["factory"]["bootstrap"]).endswith(".devcontainer/entrypoint_agent.sh")
    assert str(captured["judge_kwargs"]["bootstrap"]).endswith(".devcontainer/entrypoint_agent.sh")
    # the judge re-runs the gate the agent passed, so it gets the agent's envelope
    assert (captured["factory"]["cpus"], captured["factory"]["memory"]) == (8, "16g")
    assert (captured["judge_kwargs"]["cpus"], captured["judge_kwargs"]["memory"]) == (8, "16g")
    assert Path(captured["spec"].env["RTLSCOUT_REPO"]).is_dir()
    assert (tmp_path / "run" / "_promote").is_dir()


def test_fill_slot_flow_validation(capsys):
    """Flag combinations are validated before any DB is touched."""
    from rtlscout.containers import main
    assert main(["fill-slot", "--slot", "x", "--model", "a:b", "--agent-backend", "react", "--flow", "direct"]) == 1
    assert "needs --agent-backend opencode" in capsys.readouterr().err
    assert main(["fill-slot", "--slot", "x", "--model", "a:b", "--agent-backend", "opencode", "--flow", "eval"]) == 1
    assert "not implemented yet" in capsys.readouterr().err


@requires_lean
def test_fill_slot_direct_maps_to_fill_report(lean_slot, tmp_path):
    """Direct flow returns the unified FillReport with trusted promotion verdicts."""
    from rtlscout.design_db_fill import fill_slot
    fake = _fake_opencode(tmp_path)
    os.environ["PATH"] = f"{Path(sys.executable).parent}{os.pathsep}{os.environ['PATH']}"
    rep = fill_slot(lean_slot["key"], model="openrouter:fake/model", db=lean_slot["db"], backend="opencode", flow="direct",
                    wall_clock_min=5, work_root=tmp_path / "run", opencode_bin=str(fake))
    assert rep.flow == "direct" and rep.backend == "opencode" and rep.ok
    assert rep.admitted and set(rep.audit) == set(rep.admitted) and rep.runs_root == str(tmp_path / "run")


def test_slot_run_nudges_early_handback_and_writes_summary(tmp_path, monkeypatch):
    """An agent that hands back early is continued in the same session until the deadline (here: the round cap);
    then a summary turn and a session export run outside the budget, and the report carries the accounting."""
    import rtlscout.design_db_slot_run as slot_run
    import rtlscout.sandbox as sandbox_module
    from rtlscout.sandbox import CommandResult
    from spire.design_db import DesignDB
    key = "d" * 64
    real = DesignDB(tmp_path / "real")
    (real.slot_dir(key) / "designs").mkdir(parents=True)
    real.write_json(real.slot_dir(key) / "spec.json", {"class": "combinational", "ports": []})
    real.write_json(real.slot_dir(key) / "verification.json", {"schema": 2, "method": "cec", "spec": "golden"})
    real.write_json(real.manifest_path, {"schema": 1, "slots": {"demo": {"spec_key": key}}})
    step = ('{"type":"step_finish","sessionID":"ses_t1","part":{"tokens":{"input":10,"output":5,"reasoning":0,'
            '"cache":{"write":1,"read":2}},"cost":0.25}}')
    calls = []

    class FakeSandbox:
        runs_in_process = True

        def run_command(self, argv, spec):
            prompt = argv[-1]; calls.append(prompt)
            if "export" in argv[2]:
                (spec.workdir / "_export_ses_t1.json").write_text('{"info": {}, "messages": []}')
                return CommandResult(0)
            if "summary.md" in prompt:
                (spec.workdir / "summary.md").write_text("done"); return CommandResult(0, stdout=step)
            return CommandResult(0, stdout=step)

    monkeypatch.setattr(sandbox_module, "make_agent_sandbox", lambda mode, **kw: FakeSandbox())
    monkeypatch.setattr(slot_run, "submit_new_candidates", lambda *a, **k: ([], {}))
    monkeypatch.setattr(slot_run, "NUDGE_MAX_ROUNDS", 2)                       # the wall clock would allow more
    report = slot_run.run_slot_agent(key, model="openrouter:fake/model", db=real.root, work_root=tmp_path / "run",
                                     wall_clock_min=1)
    assert report.nudge_rounds == 2 and report.stop_reason == "completed"
    assert report.summary_turn and report.session_json_saved
    assert report.usage["input"] == 40 and report.usage["cost_usd"] == 1.0 and report.usage["steps"] == 4
    assert [c[:12] for c in calls] == ["Optimize des", "You still ha", "You still ha", "The optimiza", "opencode-exp"]
    assert (tmp_path / "run" / "opencode_session.json").is_file() and not (tmp_path / "run" / "_ochome").exists()
    assert (tmp_path / "run" / "opencode_stdout.jsonl").read_text().count("step_finish") == 4
    assert "reference_check" not in (tmp_path / "run" / "workspace" / "remaining_time").read_text()   # no references

    calls.clear()                                                             # with a reference: nudges carry a check
    ref = {"run": "sim_run", "path": "reference/sim_run/db", "name": "demo", "source": "/runs/sim_run/db",
           "verification": {"schema": 2, "method": "cec", "spec": "golden"}, "best": None}
    monkeypatch.setattr(slot_run, "_copy_reference_db", lambda root, key, ws: ref)
    monkeypatch.setattr(slot_run, "render_slot_agents_md", lambda *a, **k: "# AGENTS.md\n")    # contract slots only
    monkeypatch.setattr(slot_run, "reference_check", lambda *a, **k: "Your best admitted design against reference")
    slot_run.run_slot_agent(key, model="openrouter:fake/model", db=real.root, work_root=tmp_path / "run2",
                            wall_clock_min=1, reference_db=["/runs/sim_run/db"])
    assert [c.split("\n\n")[-1] for c in calls[1:3]] == ["Your best admitted design against reference"] * 2
    wrapper = (tmp_path / "run2" / "workspace" / "remaining_time").read_text()
    assert "python3 -m rtlscout.reference_check" in wrapper and "reference/sim_run/db 2>/dev/null || true" in wrapper


@pytest.mark.parametrize("policy", ["basic", "strict"])
def test_agent_policy_only_changes_the_copy(tmp_path, policy):
    from spire.design_db import DesignDB
    from spire.design_db.verify import read_verification
    from rtlscout.design_db_slot_run import _copy_slot_db
    db, key = DesignDB(tmp_path / "db"), "a" * 64
    original = {"method": "lean", "spec": "golden", "judge": "export+kernel", "toolchain": "leanprover/lean4:v4.36.0"}
    db.write_json(db.slot_dir(key) / "verification.json", original)
    shadow = _copy_slot_db(db, key, tmp_path / "run", agent_proof_check=policy)
    assert read_verification(db, key) == original
    copied = read_verification(shadow, key)
    assert copied["proof_check"] == policy and "judge" not in copied
    assert copied["toolchain"] == original["toolchain"]


@pytest.mark.skipif(os.environ.get("RTLSCOUT_TEST_DOCKER") != "1", reason="requires local agent image")
@pytest.mark.parametrize("policy,tamper", [("basic", False), ("strict", False), ("basic", True)])
def test_isolated_lean_promotion(lean_slot, tmp_path, monkeypatch, policy, tamper):
    """No provider access. Run the stand-in agent and elaborator in separate offline containers."""
    import rtlscout.sandbox as sandbox
    from rtlscout.design_db_slot_run import run_slot_agent
    from spire.design_db import DesignDB

    root = tmp_path / "run"
    root.mkdir()
    if os.environ.get("RTLSCOUT_AGENT_IMAGE"):
        monkeypatch.delenv("ELAN_HOME", raising=False)
    agent = _fake_opencode(root, tamper=tamper)
    agent.write_text(agent.read_text().replace(f"#!{sys.executable}", "#!/usr/bin/env python3"))
    make_agent = sandbox.make_agent_sandbox

    def offline_agent(*args, **kwargs):
        agent = make_agent(*args, **kwargs)
        agent.network = "none"
        return agent

    monkeypatch.setattr(sandbox, "make_agent_sandbox", offline_agent)
    report = run_slot_agent(lean_slot["key"], model="test:offline", db=lean_slot["db"], wall_clock_min=5,
                            work_root=root, mode="orchestrated", opencode_bin=str(agent), agent_proof_check=policy)
    if tamper:
        assert not report.admitted and len(report.audit) == 1
        failure = next(iter(report.audit.values()))
        assert failure["verdict"] == "FAIL" and "checker refuses" in failure["reason"], failure
        assert len(DesignDB.open(lean_slot["db"]).derive_index(lean_slot["key"])) == 1
        return
    assert report.admitted, (report.audit, (root / "opencode_stderr.txt").read_text())

    def evidence(db):
        entry = DesignDB.open(db).slot_dir(lean_slot["key"]) / "designs" / report.admitted[0]
        return json.loads((entry / "provenance.json").read_text())["verification"]

    local, real = evidence(root / "candidate_db"), evidence(lean_slot["db"])
    assert local["proof_check"] == policy and local["proof_sandbox"] is False
    assert real["proof_check"] == "strict" and real["proof_sandbox"] is True
    assert real["elaboration_sandbox"] == "docker"


def test_elaborator_cannot_supply_a_verdict(tmp_path):
    import subprocess
    from rtlscout import design_db_slot_run as slots
    from rtlscout.sandbox import CommandResult

    key, shadow, real, entry = _shadow_entry_with_helper(tmp_path, "csa.py")
    real.write_json(real.slot_dir(key) / "verification.json",
                    {"method": "lean", "spec": "golden", "proof_check": "strict"})
    (entry / "lean").mkdir()
    (entry / "lean/D0011223344_Proof.lean").write_text("-- provisional")

    class Worker:
        def run_command(self, argv, spec):
            if "admit" in argv:
                # Exercise the actual receiving entry point, with no Docker dependency.
                env = {**os.environ, "PYTHONPATH": os.pathsep.join((str(SPIRE / "src"), str(SPIRE.parents[1])))}
                return subprocess.run([sys.executable, *argv[1:]], cwd=spec.workdir, env=env,
                                      capture_output=True, text=True)
            assert spec.container_role == "elaborator"
            assert spec.network == "none" and spec.read_only_work_root and not spec.mounts_rw
            assert (spec.workdir / "csa.py").is_file()
            assert str(real.root) not in argv
            return CommandResult(0, '{"design_id":"fake","verdict":"PASS"}')

    judge = slots.JudgeContext(Worker(), env={"RTLSCOUT_REPO": str(SPIRE.parents[1])}, stage_root=tmp_path)
    with pytest.raises(slots.DesignDBError, match="invalid elaborated netlist"):
        slots.submit_candidate(key, entry.name, source_db=shadow, target_db=real, provenance="agent", judge=judge)
