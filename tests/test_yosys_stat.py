"""Post-synthesis checks for the Yosys stat metrics."""
import pytest

from rtlscout import correctness
from rtlscout.cost import YosysCellsCost, make_cost_metric
from tests.conftest import requires_verilator, requires_yosys


DESIGN = "module dut(input a, b, output y); assign y = a & b; endmodule\n"


@requires_yosys
@requires_verilator
@pytest.mark.parametrize("op, ok", [("&", True), ("|", False)])
def test_netlist_checks_with_zero_exit(tmp_path, op, ok):
    """The testbench expects AND and exits normally even on a mismatch."""
    (tmp_path / "design.sv").write_text(DESIGN.replace("&", op))
    (tmp_path / "tb.sv").write_text("""\
module tb;
  wire y;
  dut d(1'b0, 1'b1, y);
  initial begin
    #1;
    $display("TB_SUMMARY total=1 errors=%0d", y !== 1'b0);
    $finish;
  end
endmodule
""")
    result = YosysCellsCost().evaluate(tmp_path, "dut")
    assert result.ok is ok, result
    assert {"wires", "cells", "transistors"} <= result.stats.keys()
    if ok:
        assert result.value == result.stats["cells"]
        assert result.stats["netlist_sim"] == "pass"
    else:
        assert result.value is None
        assert "netlist_sim" not in result.stats
        assert "1/1 checks failed" in result.error


@pytest.mark.parametrize("rc, output, expected", [
    (0, "TB_SUMMARY total=3 errors=2", "2/3 checks failed"),
    (1, "TB_SUMMARY total=3 errors=2", "2/3 checks failed"),
    (1, "TB_SUMMARY total=3 errors=0", "0/3 checks failed"),
    (1, "build error", "build error"),
    (0, "PASS", None),
    (0, "TB_SUMMARY total=3 errors=unknown", None),
])
def test_netlist_gate_summary_on_stderr(tmp_path, monkeypatch, rc, output, expected):
    (tmp_path / "tb.sv").touch()
    sim = correctness.SimResult(rc == 0, "", output, rc)
    monkeypatch.setattr(correctness, "simulate", lambda *args: sim)
    error = YosysCellsCost._netlist_gate(str(tmp_path / "check"), tmp_path / "net.v", tmp_path)
    if expected is None:
        assert error is None
    else:
        assert error is not None and expected in error


@requires_yosys
@pytest.mark.parametrize("enabled", [False, True])
def test_netlist_sim_skipped(tmp_path, enabled):
    (tmp_path / "design.sv").write_text(DESIGN)
    if not enabled:
        (tmp_path / "tb.sv").write_text("must not be simulated")
    result = make_cost_metric("yosys_cells", run_netlist_sim=enabled).evaluate(tmp_path, "dut")
    assert result.ok, result.error
    assert result.stats.get("netlist_sim") == ("skipped (no tb.sv)" if enabled else None)
