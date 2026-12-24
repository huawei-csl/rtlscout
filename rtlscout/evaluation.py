"""Evaluation module combining correctness and cost."""

# Output filename written by Spire/Amaranth scripts.
# Used in evaluation.py (compile step) and prompts.py (canonical pattern).
SPIREHDL_VERILOG_OUTPUT = "design.v"
DB_SELECTIONS_FILE = "db_selections.jsonl"   # per-compile splice log (written by spire when asked)
AMARANTH_VERILOG_OUTPUT = "design.v"

import os
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from rtlscout import paths
paths.load_env()

# Timeout (seconds) for Spire/Amaranth compilation subprocesses.
# Override with SPIREHDL_TIMEOUT env var (e.g. for long flowy optimizations).
COMPILE_TIMEOUT = int(os.environ.get("SPIREHDL_TIMEOUT", "60"))

from rtlscout.correctness import CorrectnessResult, evaluate_correctness
from rtlscout.cost import COST_METRICS, CostMetric, CostResult, YosysTransistorCost
from rtlscout.equivalence import CECResult


def _is_scalar(v: Any) -> bool:
    """True if *v* is a plain int/float (not bool, not None, not dict/list/str)."""
    if v is None or isinstance(v, bool):
        return False
    return isinstance(v, (int, float))


def _metric_keys(cost_metric_name: str) -> tuple[Optional[str], Optional[str]]:
    """Return (primary_key, tiebreaker_key) for a metric name, or (None, None)."""
    cls = COST_METRICS.get(cost_metric_name)
    if cls is None:
        return None, None
    return getattr(cls, "primary_key", None), getattr(cls, "tiebreaker_key", None)


def _truncate(text: str, limit: int) -> str:
    """Truncate text to *limit* chars, keeping first and last portions."""
    if len(text) <= limit:
        return text
    sep = " .. "
    side = (limit - len(sep)) // 2
    return text[:side] + sep + text[-side:]


@dataclass
class EvaluationResult:
    correctness: Optional[CorrectnessResult]   # None -> RTL correctness sim was skipped
    cost: CostResult
    passed: bool
    cost_value: Optional[float]
    cost_metric_name: str
    pass_rate: Optional[float]                 # None -> sim skipped: no check fraction was measured

    python_run_output: str = ""
    cec: Optional[CECResult] = None

    MAX_OUTPUT_CHARS: int = 400
    MAX_JSON_CHARS: int = 1_000
    MAX_TIMING_PATH_CHARS: int = 4_500  # ~75-90 lines of OpenROAD report_checks; middle-elided by _truncate (keeps startpoint + endpoint/slack)

    def metrics(self) -> Dict[str, float]:
        """Return the flat scalar bag (``int``/``float`` only) from ``cost.stats``.

        Non-scalar entries (e.g. ``worst_timing_path``) are surfaced via
        dedicated top-level fields in ``to_dict`` / ``summary_str`` instead.
        """
        return {k: v for k, v in self.cost.stats.items() if _is_scalar(v)}

    def _sorted_metric_items(self) -> list[tuple[str, float]]:
        """Metric items ordered: primary first, tiebreaker second, rest alpha."""
        primary_key, tiebreaker_key = _metric_keys(self.cost_metric_name)
        items = self.metrics()
        head: list[tuple[str, float]] = []
        if primary_key and primary_key in items:
            head.append((primary_key, items[primary_key]))
        if tiebreaker_key and tiebreaker_key in items and tiebreaker_key != primary_key:
            head.append((tiebreaker_key, items[tiebreaker_key]))
        used = {k for k, _ in head}
        return head + sorted((k, v) for k, v in items.items() if k not in used)

    def summary_str(self) -> str:
        limit = self.MAX_OUTPUT_CHARS
        lines = []
        lines.append("=== Evaluation Result ===")
        if self.correctness is None:
            lines.append("Correctness: SKIPPED (RTL sim not run)")
        else:
            lines.append(f"Correctness: {'PASS' if self.correctness.passed else 'FAIL'}")
            lines.append(f"  Lint: {'OK' if self.correctness.lint_ok else 'FAIL'}")
            lines.append(f"  Sim:  {'OK' if self.correctness.sim_ok else 'FAIL'}")
            lines.append(f"  Checks (fails/tot): {self.correctness.total_checks - self.correctness.passed_checks}/{self.correctness.total_checks}")
            if not self.correctness.lint_ok:
                lines.append(f"  Lint errors: {_truncate(self.correctness.lint_stderr, limit)}")
            if not self.correctness.sim_ok:
                sim_err = _truncate(self.correctness.sim_stderr, limit)
                sim_out = _truncate(self.correctness.sim_stdout, limit)
                lines.append(f"  Sim output: {sim_out}")
                if sim_err:
                    lines.append(f"  Sim errors: {sim_err}")
        lines.append(f"Cost: {'OK' if self.cost.ok else 'FAIL'}")
        if self.cost.ok:
            lines.append(f"  {self.cost_metric_name}: {self.cost_value}")
            items = self._sorted_metric_items()
            if items:
                lines.append("  Metrics:")
                for k, v in items:
                    lines.append(f"    {k}: {v}")
            worst_slack = self.cost.stats.get("worst_slack")
            if worst_slack is not None and not _is_scalar(worst_slack):
                # Non-numeric slack (unlikely but guard anyway)
                lines.append(f"  Worst slack: {worst_slack}")
            worst_path = self.cost.stats.get("worst_timing_path")
            if worst_path:
                lines.append("  Worst timing path:")
                for path_line in _truncate(worst_path, self.MAX_TIMING_PATH_CHARS).splitlines():
                    lines.append(f"    {path_line}")
        else:
            lines.append(f"  Cost error: {self.cost.error}")
        if self.cec is not None:
            if not self.cec.ran or not self.cec.tool_ok or self.cec.equivalent is None:
                lines.append(f"CEC: ERROR ({_truncate(self.cec.error or 'no verdict', limit)})")
            elif self.cec.equivalent is True:
                lines.append("CEC: EQUIVALENT")
            else:
                lines.append("CEC: NOT EQUIVALENT (design differs from golden reference)")
        return "\n".join(lines)

    def to_dict(self) -> Dict[str, Any]:
        lim = self.MAX_JSON_CHARS
        metrics = self.metrics()
        primary_key, tiebreaker_key = _metric_keys(self.cost_metric_name)
        tiebreaker_value = metrics.get(tiebreaker_key) if tiebreaker_key else None
        worst_path = _truncate(self.cost.stats.get("worst_timing_path") or "", self.MAX_TIMING_PATH_CHARS) or None
        return {
            "passed": self.passed,
            "pass_rate": self.pass_rate,
            "cost_value": self.cost_value,
            "cost_metric": self.cost_metric_name,
            "cost_tiebreaker_metric": tiebreaker_key,
            "cost_tiebreaker_value": tiebreaker_value,
            "metrics": metrics,
            "cost_extra": self.cost.extra or None,
            "worst_slack": self.cost.stats.get("worst_slack"),
            "worst_timing_path": worst_path,
            "python_run_output": _truncate(self.python_run_output, lim) if self.python_run_output else None,
            "correctness": None if self.correctness is None else {
                "passed": self.correctness.passed,
                "lint_ok": self.correctness.lint_ok,
                "sim_ok": self.correctness.sim_ok,
                "total_checks": self.correctness.total_checks,
                "passed_checks": self.correctness.passed_checks,
                "pass_rate": self.correctness.pass_rate,
                "sim_stdout": _truncate(self.correctness.sim_stdout, lim),
                "sim_stderr": _truncate(self.correctness.sim_stderr, lim),
                "lint_stderr": _truncate(self.correctness.lint_stderr, lim),
            },
            "cost": {"ok": self.cost.ok, "value": self.cost.value, "error": self.cost.error},
            "cec": (None if self.cec is None else {
                "ran": self.cec.ran,
                "equivalent": self.cec.equivalent,
                "tool_ok": self.cec.tool_ok,
                "error": _truncate(self.cec.error, lim),
                "log": _truncate(self.cec.log, lim),
            }),
        }


def _compile_spirehdl(workdir: Path, design_file: Optional[str] = None) -> tuple:
    """Run .py design files that write Verilog directly via m.to_verilog_file().

    Returns (error: str, output: str) where output combines stdout and stderr.
    On success error is "".

    Args:
        workdir: Working directory containing .py design files.
        design_file: If given, run only this file. Otherwise run all non-tb .py files.
    """
    if design_file:
        py_file = workdir / design_file
        if not py_file.exists():
            return f"Design file not found: {design_file}", ""
        design_pys = [py_file]
    else:
        py_files = sorted(workdir.glob("*.py"))
        design_pys = [f for f in py_files if not f.name.startswith("tb")]
    if not design_pys:
        return ('No Python design files found. Create a .py file that uses Spire '
                f'and writes Verilog via Component().to_verilog_file("{SPIREHDL_VERILOG_OUTPUT}", name="...").'), ""

    # Remove stale design.v so a script that runs but doesn't produce
    # output fails instead of silently reusing the old file.
    stale_v = workdir / SPIREHDL_VERILOG_OUTPUT
    if stale_v.exists():
        stale_v.unlink()

    # Compile-scoped selection log (spire appends one JSON line per @from_design_db splice):
    # a fresh file per evaluation, so each eval snapshot carries exactly what IT spliced —
    # selections are a property of the compiled artifact, not the library.
    selection_log = workdir / DB_SELECTIONS_FILE
    if selection_log.exists():
        selection_log.unlink()
    compile_env = {**os.environ, "SPIREHDL_DB_SELECTION_LOG": str(selection_log.resolve())}

    verbose = bool(os.environ.get("SPIREHDL_VERBOSE"))
    all_output = []
    for py_file in design_pys:
        try:
            if verbose:
                # Stream output in real time
                proc = subprocess.Popen(
                    [sys.executable, "-u", py_file.name],
                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    text=True, cwd=str(workdir.resolve()), env=compile_env,
                )
                chunks = []
                for line in proc.stdout:
                    print(line, end="", flush=True)
                    chunks.append(line)
                proc.wait(timeout=COMPILE_TIMEOUT)
                output = "".join(chunks)
                all_output.append(output)
                if proc.returncode != 0:
                    return (f"Spire compilation failed ({py_file.name}):\n{output}",
                            "\n".join(all_output))
            else:
                result = subprocess.run(
                    [sys.executable, py_file.name],
                    capture_output=True, text=True, timeout=COMPILE_TIMEOUT,
                    cwd=str(workdir.resolve()), env=compile_env,
                )
                if result.stdout:
                    all_output.append(result.stdout)
                if result.stderr:
                    all_output.append(result.stderr)
                if result.returncode != 0:
                    return (f"Spire compilation failed ({py_file.name}):\n{result.stderr}",
                            "\n".join(all_output))
        except (subprocess.TimeoutExpired, TimeoutError):
            # subprocess.TimeoutExpired — what subprocess.run raises on --timeout.
            # Builtin TimeoutError — used by some stdlib code paths and
            # third-party libs (e.g. asyncio). Note: `subprocess.TimeoutError`
            # does NOT exist; referencing it raises AttributeError at lookup
            # time when an exception is actually raised, silently swallowing
            # real timeouts.
            if verbose:
                proc.kill()
            return f"Spire compilation timed out ({py_file.name})", "\n".join(all_output)
    return "", "\n".join(all_output)


def _compile_amaranth(workdir: Path, design_file: Optional[str] = None) -> tuple:
    """Run .py design files that write Verilog via amaranth.back.verilog.convert().

    Returns (error: str, output: str) where output combines stdout and stderr.
    On success error is "".

    Args:
        workdir: Working directory containing .py design files.
        design_file: If given, run only this file. Otherwise run all non-tb .py files.
    """
    if design_file:
        py_file = workdir / design_file
        if not py_file.exists():
            return f"Design file not found: {design_file}", ""
        design_pys = [py_file]
    else:
        py_files = sorted(workdir.glob("*.py"))
        design_pys = [f for f in py_files if not f.name.startswith("tb")]
    if not design_pys:
        return ('No Python design files found. Create a .py file that uses Amaranth HDL '
                f'and writes Verilog to "{AMARANTH_VERILOG_OUTPUT}".'), ""

    # Remove stale design.v so a script that runs but doesn't produce
    # output fails instead of silently reusing the old file.
    stale_v = workdir / AMARANTH_VERILOG_OUTPUT
    if stale_v.exists():
        stale_v.unlink()

    all_output = []
    for py_file in design_pys:
        try:
            result = subprocess.run(
                [sys.executable, py_file.name],
                capture_output=True, text=True, timeout=COMPILE_TIMEOUT,
                cwd=str(workdir.resolve()),
            )
        except subprocess.TimeoutExpired:
            return f"Amaranth compilation timed out ({py_file.name})", "\n".join(all_output)
        if result.stdout:
            all_output.append(result.stdout)
        if result.stderr:
            all_output.append(result.stderr)
        if result.returncode != 0:
            return (f"Amaranth compilation failed ({py_file.name}):\n{result.stderr}",
                    "\n".join(all_output))
    return "", "\n".join(all_output)


def evaluate(
    workdir: Path,
    design_top_module: Optional[str] = None,
    cost_metric: Optional[CostMetric] = None,
    language: str = "verilog",
    design_file: Optional[str] = None,
    run_cec: bool = True,
    cec_reference: Optional[Path] = None,
    run_rtl_sim: bool = True,
) -> EvaluationResult:
    """Run full evaluation: correctness (verilator) + cost (pluggable metric).

    Args:
        workdir: Directory containing design .sv/.v files and testbench (tb.sv).
        design_top_module: Top module of the design (for cost extraction).
                          If None, cost extraction will auto-detect.
        cost_metric: Cost metric to use. Defaults to YosysTransistorCost.
        language: Design language ('verilog', 'spirehdl' or 'amaranth').
        design_file: If given, use only this design file. Otherwise discover
                     flat .sv/.v sources or run the Python generators. Spire
                     and Amaranth always use the generated design.v.
        run_cec: With a reference, require a successful equivalence proof
                 unless explicitly disabled. A failed RTL simulation skips CEC.
        cec_reference: Absolute path to the golden reference Verilog (.v/.sv).
        run_rtl_sim: If True (the default) run the verilator RTL correctness simulation.
                     Pass False to skip it — cost still runs, and CEC still runs if a
                     cec_reference is given (a formal check without simulation). The
                     spire/amaranth compile always runs (cost needs the generated Verilog).
                     With the sim skipped, ``correctness`` and ``pass_rate`` are None —
                     a CEC-proven pass must not report a 0.0 check fraction.
    """
    if cost_metric is None:
        cost_metric = YosysTransistorCost()

    python_run_output = ""

    # Spire: run .py -> writes Verilog file(s) directly
    if language == "spirehdl":
        compile_err, python_run_output = _compile_spirehdl(workdir, design_file)
        if compile_err:
            failed_correctness = CorrectnessResult(
                passed=False, lint_ok=False, sim_ok=False,
                lint_stdout="", lint_stderr=compile_err,
                sim_stdout="", sim_stderr="", sim_returncode=-1,
            )
            failed_cost = CostResult(ok=False, value=None, stats={}, error=compile_err)
            return EvaluationResult(
                correctness=failed_correctness,
                cost=failed_cost,
                passed=False,
                cost_value=None,
                cost_metric_name=cost_metric.metric_name,
                pass_rate=0.0,
                python_run_output=python_run_output,
            )
        verilog_file = workdir / SPIREHDL_VERILOG_OUTPUT
    elif language == "amaranth":
        compile_err, python_run_output = _compile_amaranth(workdir, design_file)
        if compile_err:
            failed_correctness = CorrectnessResult(
                passed=False, lint_ok=False, sim_ok=False,
                lint_stdout="", lint_stderr=compile_err,
                sim_stdout="", sim_stderr="", sim_returncode=-1,
            )
            failed_cost = CostResult(ok=False, value=None, stats={}, error=compile_err)
            return EvaluationResult(
                correctness=failed_correctness,
                cost=failed_cost,
                passed=False,
                cost_value=None,
                cost_metric_name=cost_metric.metric_name,
                pass_rate=0.0,
                python_run_output=python_run_output,
            )
        verilog_file = workdir / AMARANTH_VERILOG_OUTPUT
    else:
        verilog_file = (workdir / design_file) if design_file else None

    # RTL correctness simulation (verilator) for every language, after the spire/amaranth
    # compile above. run_rtl_sim=False skips it -> correctness is None
    correctness = evaluate_correctness(workdir, design_file=verilog_file) if run_rtl_sim else None
    cost = cost_metric.evaluate(workdir, design_top_module, design_file=verilog_file,
                                sim_stats=correctness.sim_stats if correctness else None)

    # Combinational equivalence check vs a golden reference.
    cec_required = run_cec and cec_reference is not None
    sim_failed = correctness is not None and not correctness.passed
    cec_result = None
    if cec_required and not sim_failed:
        from rtlscout.equivalence import run_cec as _run_cec
        design = verilog_file
        if design is None:
            # Match synthesis order and testbench exclusions.
            sources = sorted(workdir.glob("*.sv")) + sorted(workdir.glob("*.v"))
            design = [p for p in sources if p.name not in ("tb.sv", "tb.v")]
        cec_result = _run_cec(
            design_file=design,
            reference_file=Path(cec_reference),
            workdir=workdir,
            design_top_module=design_top_module,
        )
        if cec_result is None:
            cec_result = CECResult(ran=False, equivalent=None, tool_ok=False,
                                   error="required CEC returned no result")

    if cec_required:
        passed = (not sim_failed and cec_result is not None and cec_result.ran
                  and cec_result.tool_ok and cec_result.equivalent is True)
    else:
        passed = correctness is not None and correctness.passed

    return EvaluationResult(
        correctness=correctness,
        cost=cost,
        passed=passed,
        cost_value=cost.value if cost.ok else None,
        cost_metric_name=cost_metric.metric_name,
        pass_rate=correctness.pass_rate if correctness else None,
        python_run_output=python_run_output,
        cec=cec_result,
    )
