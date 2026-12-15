"""CEC must cover the same unnamed design that was simulated and measured."""

from types import SimpleNamespace

import pytest

from rtlscout import equivalence, evaluation
from rtlscout.correctness import CorrectnessResult
from rtlscout.cost import CostResult
from rtlscout.equivalence import CECResult
from tests.conftest import requires_verilator, requires_yosys, requires_yosys_abc
from tests.test_equivalence import ADDER_PLUS, _make_workspace


@requires_verilator
@requires_yosys
@requires_yosys_abc
@pytest.mark.parametrize("split", [False, True], ids=["single", "split"])
@pytest.mark.parametrize("correct", [True, False], ids=["equal", "different"])
def test_unnamed_cec(tmp_path, split, correct):
    ws = _make_workspace(tmp_path)
    golden = tmp_path / "golden.v"
    golden.write_text(ADDER_PLUS)
    # The three simple_adder vectors never set both high bits.
    rtl = ADDER_PLUS if correct else ADDER_PLUS.replace("a + b", "a + b + ((a & b) >> 7)")
    if split:
        (ws / "design.sv").write_text(rtl.replace("adder", "add_core"))
        (ws / "top.v").write_text(ADDER_PLUS.replace("assign sum = a + b;", "add_core core(.*);"))
    else:
        (ws / "design.sv").write_text(rtl)

    result = evaluation.evaluate(ws, "adder", cec_reference=golden)
    assert result.correctness.passed and result.pass_rate == 1.0
    assert result.cost.ok
    assert result.passed is correct
    assert result.cec is not None and result.cec.ran and result.cec.tool_ok
    assert result.cec.equivalent is correct, result.cec.log


@requires_yosys
@requires_yosys_abc
@pytest.mark.parametrize("named", [False, True])
def test_cec_only(tmp_path, named):
    ws = _make_workspace(tmp_path)
    (ws / "tb.v").write_text("not design RTL")
    golden = (ws if named else tmp_path) / "golden.v"
    golden.write_text(ADDER_PLUS)
    result = evaluation.evaluate(ws, "adder", design_file="design.sv" if named else None,
                                 run_rtl_sim=False, cec_reference=golden)
    assert result.correctness is None and result.pass_rate is None
    assert result.passed and result.cost.ok
    assert result.cec.ran and result.cec.tool_ok and result.cec.equivalent is True


@pytest.fixture
def metric():
    def measure(workdir, top_module, design_file, sim_stats):
        assert design_file in (None, workdir / "design.sv")  # Never pass a list to a custom metric.
        return CostResult(True, 1, {})
    return SimpleNamespace(metric_name="test", evaluate=measure)


@pytest.mark.parametrize("in_workspace", [False, True], ids=["empty", "includes-golden"])
def test_no_unambiguous_design(tmp_path, metric, in_workspace):
    ws = tmp_path / "workspace"
    ws.mkdir()
    (ws / "tb.sv").touch()
    golden = (ws if in_workspace else tmp_path) / "golden.v"
    golden.write_text(ADDER_PLUS)
    if in_workspace:
        (ws / "other.v").write_text("module other; endmodule")
    result = evaluation.evaluate(ws, "adder", metric, run_rtl_sim=False, cec_reference=golden)
    assert not result.passed
    assert result.cec is not None and not result.cec.ran and not result.cec.tool_ok
    assert ("golden" if in_workspace else "design") in result.cec.error.lower()
    assert "CEC: ERROR" in result.summary_str()


@pytest.mark.parametrize("simulate", [True, False])
@pytest.mark.parametrize("proof", [
    None, CECResult(False, True, True, "skipped"), CECResult(True, True, False, "failed"),
    CECResult(True, None, True, "unknown"),
])
def test_required_proof_unavailable(tmp_path, metric, monkeypatch, simulate, proof):
    sim = CorrectnessResult(True, True, True, "", "", "", "", 0)
    monkeypatch.setattr(evaluation, "evaluate_correctness", lambda *a, **kw: sim)
    monkeypatch.setattr(equivalence, "run_cec", lambda **kw: proof)
    result = evaluation.evaluate(_make_workspace(tmp_path), "adder", metric, design_file="design.sv",
                                 run_rtl_sim=simulate, cec_reference=tmp_path / "golden.v")
    assert not result.passed
    assert "CEC: ERROR" in result.summary_str()
    error = result.to_dict()["cec"]["error"]
    assert error and (proof is None or error == proof.error)


@pytest.mark.parametrize("sim_passed,enabled,reference,expected", [
    (False, True, True, False), (True, False, True, True), (True, True, False, True),
    (None, False, True, False), (None, True, False, False),
])
def test_cec_skipped(tmp_path, metric, monkeypatch, sim_passed, enabled, reference, expected):
    sim = CorrectnessResult(bool(sim_passed), True, bool(sim_passed), "", "", "", "", 0)
    monkeypatch.setattr(evaluation, "evaluate_correctness", lambda *a, **kw: sim)
    monkeypatch.setattr(equivalence, "run_cec", lambda **kw: pytest.fail("unexpected proof"))
    result = evaluation.evaluate(tmp_path, "adder", metric, run_rtl_sim=sim_passed is not None,
                                 run_cec=enabled, cec_reference=tmp_path / "golden.v" if reference else None)
    assert result.cec is None and result.passed is expected


def test_abc_process_failure_is_not_a_proof(tmp_path, monkeypatch):
    monkeypatch.setattr(equivalence.shutil, "which", lambda _: "present")
    monkeypatch.setattr(equivalence, "_synth_to_blif", lambda *a: (True, ""))
    proc = SimpleNamespace(returncode=1, stdout="Networks are equivalent.", stderr="")
    monkeypatch.setattr(equivalence.subprocess, "run", lambda *a, **kw: proc)
    src = tmp_path / "design.v"
    src.touch()
    result = equivalence.run_cec(src, src, tmp_path)
    assert result.ran and not result.tool_ok and result.equivalent is None and result.error
