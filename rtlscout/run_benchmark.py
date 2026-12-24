#!/usr/bin/env python3
"""CLI: Execute agent on a single benchmark with a given model.

Run as ``python -m rtlscout.run_benchmark``.
"""

import argparse
import sys
from pathlib import Path

from rtlscout.agent_backend import BackendConfig, wall_clock_seconds
from rtlscout.benchmarks import load_benchmarks
from rtlscout.cost import COST_METRICS, make_cost_metric
from rtlscout.runner import default_benchmarks_roots, parse_model_spec, run_agent_on_benchmark


def main(argv=None):
    parser = argparse.ArgumentParser(description="Run RTL agent on a single benchmark")
    parser.add_argument("--benchmark", required=True, help="Benchmark name (directory name)")
    parser.add_argument("--model", default="deepinfra:meta-llama/Llama-3.3-70B-Instruct-Turbo",
                        help="Model spec as '<provider>:<model>' (e.g. 'anthropic:claude-sonnet-4-5-20250929'). "
                             "Provider prefix is required (deepinfra, anthropic, openrouter, fake)")
    parser.add_argument("--benchmarks-root", nargs="+", default=None,
                        help="Benchmark root dir(s); default: benchmarks/ plus internal/benchmarks/ when present")
    parser.add_argument("--runs-dir", default="runs", help="Output directory for runs")
    parser.add_argument("--max-steps", type=int, default=20, help="Max agent steps")
    parser.add_argument("--api-key", default=None, help="API key (provider-specific)")
    parser.add_argument("--cost-metric", default="transistors", choices=sorted(COST_METRICS),
                        help="Cost metric to optimize (default: transistors)")
    parser.add_argument("--target-delay", type=float, default=500.0,
                        help="Target delay in ps for PPA metrics (default: 500)")
    parser.add_argument("--technology", default="asap7",
                        help="Process technology for PPA metrics: asap7, nangate45, freepdk45 (default: asap7)")
    parser.add_argument("--energy-exp", type=float, default=1.0,
                        help="For --cost-metric edap: exponent k in edap = energy**k * runtime * area. "
                             "k=1 balanced EDAP, k>1 weights data-movement/reuse harder, k=0 == adp (default: 1.0)")
    parser.add_argument("--language", default="verilog", choices=["verilog", "spirehdl", "amaranth"],
                        help="Source language: verilog (direct RTL), spirehdl (Python EDSL → Verilog), or amaranth (Amaranth HDL → Verilog)")
    parser.add_argument("--dont-save-workspaces", action="store_true",
                        help="Skip saving a workspace snapshot before each "
                             "evaluation (by default snapshots ARE saved)")
    parser.add_argument("--flowy-optimize", action="store_true",
                        help="Enable @flowy_optimized decorator guidance in system prompt (Spire only)")
    parser.add_argument("--abc-optimize", action="store_true",
                        help="Enable @abc_optimized decorator guidance in system prompt (Spire only)")
    parser.add_argument("--arith-autoconfig", action="store_true",
                        help="Enable replace_arithmetic_ops() guidance in system prompt (Spire only)")
    parser.add_argument("--fsm-optimize", action="store_true",
                        help="Enable FSM / state-encoding optimization guidance "
                             "(optimized_fsm / optimized_encoding) in system prompt (Spire only)")
    parser.add_argument("--dont-touch-main-arith", action="store_true",
                        help="Tell agent to not modify core multiplier/adder configs (for later-stage arithmetic sweeps)")
    parser.add_argument("--skip-cec", action="store_true",
                        help="Skip the combinational equivalence check (yosys-abc cec). "
                             "CEC runs by default against the benchmark's golden_reference "
                             "(if any) and gates pass/fail on it")
    parser.add_argument("--skip-netlist-sim", action="store_true",
                        help="For PPA metrics (area/delay/power/runtime/adp/area_delay_product), "
                             "skip re-simulating the synthesized gate-level netlist against tb.sv. "
                             "This is the slow step for large designs; skipping it makes synthesis+STA "
                             "run in seconds. Only safe when RTL correctness already covers the design.")
    parser.add_argument("--agent-backend", default="react", choices=["react", "opencode"],
                        help="Agent backend: 'react' (default, in-process loop) or 'opencode' "
                             "(external shell agent). NOTE: this single-run path produces ADVISORY "
                             "numbers only; for authoritative re-eval use rtlscout.run_multirun --total-runs 1")
    parser.add_argument("--wall-clock-min", type=wall_clock_seconds, dest="wall_clock_s", metavar="MINUTES", default=600,
                        help="Hard wall-clock budget in MINUTES for the opencode backend "
                             "(default 10; 0 = no limit; minimum positive budget 1 second). The react backend ignores this.")
    parser.add_argument("--design-db-skills", action="store_true",
                        help="Include the design-DB skills layer in the opencode run: skill pack, rtl-subcircuit/rtl-dv-prep subagents, AGENTS.md section, and the DB handover. The DB itself is spire's (auto-creates on use); this flag adds the guidance.")
    parser.add_argument("--design-db-path", default=None,
                        help="Explicit design-DB root for the run (default: workspace-local ./design_db). Implies nothing without --design-db-skills.")
    args = parser.parse_args(argv)

    model_provider, model = parse_model_spec(args.model)
    cost_metric = make_cost_metric(args.cost_metric, target_delay=args.target_delay,
                                   technology=args.technology,
                                   run_netlist_sim=not args.skip_netlist_sim,
                                   energy_exp=args.energy_exp)

    benchmarks_root = args.benchmarks_root or default_benchmarks_roots()
    benchmarks = load_benchmarks(benchmarks_root, [args.benchmark])
    if not benchmarks:
        print(f"Benchmark not found: {args.benchmark}")
        sys.exit(1)

    result = run_agent_on_benchmark(
        benchmarks[0],
        model=model,
        runs_dir=Path(args.runs_dir),
        max_steps=args.max_steps,
        api_key=args.api_key,
        provider=model_provider,
        cost_metric=cost_metric,
        language=args.language,
        save_workspaces=not args.dont_save_workspaces,
        flowy_optimize=args.flowy_optimize,
        abc_optimize=args.abc_optimize,
        arith_autoconfig=args.arith_autoconfig,
        fsm_optimize=args.fsm_optimize,
        dont_touch_main_arith=args.dont_touch_main_arith,
        run_cec=not args.skip_cec,
        backend_cfg=BackendConfig(
            name=args.agent_backend, wall_clock_s=args.wall_clock_s,
            design_db_skills=args.design_db_skills,
            design_db_path=Path(args.design_db_path) if args.design_db_path else None),
    )

    if result.passed:
        best_step = result.best_eval.get("eval_index", "?") if result.best_eval else "?"
        print(f"\nBest: PASS | {result.best_cost} {result.cost_metric_name} (step {best_step})")
    else:
        print(f"\nBest: FAIL | No fully correct design found")


if __name__ == "__main__":
    main()
