"""Every command-line tool is a module of the package (``python -m rtlscout.<module>``); the repository root holds
no scripts."""

import importlib
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
MODULES = ["run_benchmark", "run_eval", "run_multirun", "run_pipeline", "run_sweep", "batch_eval", "extract_pareto",
           "containers"]
TOOLS = ["run_model", "add_benchmark", "plots.plot_results", "plots.plot_multirun", "plots.plot_pareto_paper",
         "plots.plot_area_delay", "plots.plot_area_delay_with_ref", "plots.visualize_db_run",
         "tools.extract_best_designs", "tools.extract_sweep_pareto", "tools.measure_db_compositions"]


@pytest.mark.parametrize("name", MODULES)
def test_module_has_main_taking_argv(name):
    main = importlib.import_module(f"rtlscout.{name}").main
    with pytest.raises(SystemExit) as exit_info:
        main(["--help"])
    assert exit_info.value.code == 0


@pytest.mark.parametrize("name", MODULES + TOOLS)
def test_runs_as_module_from_any_directory(name, tmp_path):
    proc = subprocess.run([sys.executable, "-m", f"rtlscout.{name}", "--help"], cwd=tmp_path, capture_output=True,
                          text=True, env=_env_with_repo_on_path())
    assert proc.returncode == 0 and "usage:" in proc.stdout.lower(), proc.stderr


def test_no_scripts_at_the_repository_root():
    assert sorted(p.name for p in REPO.glob("*.py")) == []


def _env_with_repo_on_path():
    """The package may be importable only through the checkout (tests run without `pip install -e .` too)."""
    import os
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join(p for p in (str(REPO), env.get("PYTHONPATH")) if p)
    return env


@pytest.mark.parametrize("module,runner", [
    ("run_benchmark", "run_agent_on_benchmark"),
    ("run_multirun", "run_multirun"),
])
def test_wall_clock_budget(module, runner, monkeypatch):
    """Only an explicit zero may disable the OpenCode time limit."""
    from types import SimpleNamespace

    cli = importlib.import_module("rtlscout." + module)
    budgets = []

    def capture(*args, **kwargs):
        budgets.append(kwargs["backend_cfg"].wall_clock_s)
        return SimpleNamespace(passed=False)

    monkeypatch.setattr(cli, runner, capture)
    if module == "run_benchmark":
        monkeypatch.setattr(cli, "load_benchmarks", lambda *_: [object()])
    args = ["--benchmark", "simple_adder", "--model", "fake:simple_adder_pass", "--agent-backend", "opencode"]
    cli.main(args)
    for minutes in ("0", "0.01", "1.5"):
        cli.main(args + ["--wall-clock-min", minutes])
    assert budgets == [600, 0, 1, 90]

    for invalid in ("-1", "nan", "inf"):
        with pytest.raises(SystemExit) as exc:
            cli.main(args + ["--wall-clock-min", invalid])
        assert exc.value.code == 2
    assert len(budgets) == 4
