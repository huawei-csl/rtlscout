"""Benchmark descriptions must cite context files by their path inside context/:
the provisioning step (rtlscout.runner.provision_workspace) places the contents of a
benchmark's context/ directory at the agent workspace root, subfolders kept, so
`context/starting_point.py` names a path that does not exist there (it cost every
run one wasted step before the 2026-10 sweep)."""
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
ROOTS = [ROOT / "benchmarks", ROOT / "internal" / "benchmarks",
         ROOT / "internal" / "task_level" / "benchmarks"]
CONTEXT_FILE = re.compile(r"context/[A-Za-z0-9_.-]+\.(?:py|sv|v)\b")


def _descriptions():
    for root in ROOTS:
        if root.is_dir():
            yield from sorted(f for n in ("description.txt", "description.md") for f in root.rglob(n))


def test_descriptions_cite_context_files_by_bare_name():
    offenders = [str(f.relative_to(ROOT)) for f in _descriptions() if CONTEXT_FILE.search(f.read_text())]
    assert not offenders, "descriptions citing context/<file> (workspace is flat):\n" + "\n".join(offenders)


def test_generated_spire_starting_point_reproduces_reference(tmp_path, monkeypatch):
    import runpy
    import sys
    from rtlscout import add_benchmark

    monkeypatch.setattr(sys, "argv", [
        "add_benchmark", "adder", "--n-bits", "4", "--num-vectors", "8",
        "--name", "adder", "--benchmarks-dir", str(tmp_path),
    ])
    add_benchmark.main()
    bench = tmp_path / "adder"
    context = bench / "context"
    assert (context / "int_arithmetic_config.py").is_file()
    reference, = bench.glob("*.v")
    monkeypatch.chdir(context)
    runpy.run_path("starting_point.py")
    assert Path("design.v").read_bytes() == reference.read_bytes()


def test_provisioning_copies_context_flat(tmp_path):
    """Pin the layout the descriptions rely on."""
    from rtlscout.benchmarks import load_benchmark
    from rtlscout.runner import provision_workspace
    bench_dir = ROOT / "benchmarks" / "fpadd_f16"
    if not (bench_dir / "context").is_dir():
        pytest.skip("fpadd_f16 benchmark with context/ not present")
    bench = load_benchmark(bench_dir)
    ws, _ = provision_workspace(bench, tmp_path, language="spirehdl", run_cec=False)
    assert (ws / "starting_point.py").exists()
    assert not (ws / "context").exists()


def test_description_md_fallback(tmp_path):
    """description.md is read when there is no description.txt; description.txt wins when both exist."""
    from rtlscout.benchmarks import discover_benchmarks, load_benchmark
    bench = tmp_path / "md_bench"
    bench.mkdir()
    (bench / "metadata.json").write_text('{"name": "md_bench", "module_name": "top"}')
    (bench / "tb.sv").write_text("module tb; endmodule\n")
    (bench / "description.md").write_text("# Task\n\nfrom md\n")
    assert discover_benchmarks(tmp_path) == [bench]
    assert load_benchmark(bench).description == "# Task\n\nfrom md"
    (bench / "description.txt").write_text("from txt\n")
    assert load_benchmark(bench).description == "from txt"
