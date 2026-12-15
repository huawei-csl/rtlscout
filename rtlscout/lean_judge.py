"""Container entry points for Lean promotion. Only the judge can access the DB."""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from dataclasses import asdict
from pathlib import Path
from typing import TYPE_CHECKING

from spire.design_db import DesignDB, DesignDBError, add_lean_module, insert_design
from spire.design_db.insert import Elaboration, InsertResult
from spire.design_db.lean.ir_json import decode
from spire.design_db.lean.proof_check import CheckError, LeanBuild
from spire.design_db.verify import VerificationError

if TYPE_CHECKING:
    from rtlscout.design_db_slot_run import JudgeContext


def run_judge(judge: JudgeContext, stage: Path, slot: str, db: DesignDB, source: str,
              module: str = "") -> InsertResult | None:
    """The judge owns the verdict. Only the host launches its sibling builder.

    A duplicate or an early rejection needs no build. Otherwise the judge
    publishes one read-only solution project and waits for the worker to exit.
    """
    from rtlscout.agent_backend import RunLimits
    from rtlscout.sandbox import SandboxSpec

    env = {**judge.env, "HOME": "/tmp/home", "PYTHONPATH": judge.env["RTLSCOUT_REPO"]}
    base = ["python3", "-P", "-m", "rtlscout.lean_judge"]
    root = Path(db.root).resolve()
    spec = SandboxSpec(workdir=stage, limits=RunLimits(wall_clock_s=7200), env=env,
                       mounts_ro=judge.mounts_ro, mounts_rw=(root,))
    with ThreadPoolExecutor(max_workers=1) as pool:
        cmd = [*base, "admit", str(root), slot, source, module]
        admission = pool.submit(judge.sandbox.run_command, cmd, spec)
        solution = stage / "solution"
        while not admission.done() and not solution.exists():
            time.sleep(0.1)
        if not admission.done():
            worker = SandboxSpec(workdir=solution, container_role="builder", read_only_work_root=True, env=env,
                                 mounts_ro=judge.mounts_ro, limits=RunLimits(wall_clock_s=4200),
                                 stdout_file=stage / "output")
            status = {"error": "could not start Lean builder"}
            try:
                result = judge.sandbox.run_command([*base, "build"], worker)
                if result.returncode:
                    status = {"error": result.stderr or "Lean builder failed"}
                else:
                    status = {"error": None, "log": result.stderr}
            finally:
                response = stage / "response"
                response.write_text(json.dumps(status))
                response.rename(stage / "finished")
        result = admission.result()
    if result.returncode:
        raise DesignDBError(result.stderr.strip()[-1500:] or "Lean judge failed")
    if not module:
        return InsertResult(**json.loads(result.stdout))


def build():
    """Run with a read-only solution project. Stream the result, never a build tree."""
    job = LeanBuild(**json.loads(Path("build.json").read_text()))
    with tempfile.TemporaryDirectory() as tmp:
        work = shutil.copytree(".", Path(tmp) / "solution")
        export = Path(tmp) / "solution.ndjson"
        result = job.run(work, export)
        if job.kind == "strict_proof":
            print(result["log"], file=sys.stderr)
            with export.open("rb") as stream:
                shutil.copyfileobj(stream, sys.stdout.buffer)
        else:
            print(json.dumps(result))


def isolated_build(job: LeanBuild, project: Path, export: Path | None) -> dict:
    """Publish one request atomically. The host launches the sibling builder.

    Copy only the solution sources. The challenge can be under project/_check
    and must stay private to the judge. The host owns the response files.
    """
    pending = Path("pending")
    pending.mkdir()
    for src in [*project.glob("*.lean"), project / "lean-toolchain"]:
        shutil.copyfile(src, pending / src.name)
    (pending / "build.json").write_text(json.dumps(asdict(job)))
    pending.rename("solution")
    deadline = time.monotonic() + job.budget_s + job.timeout + 600
    while not Path("finished").exists():
        if time.monotonic() > deadline:
            raise CheckError("setup", "isolated Lean build timed out")
        time.sleep(0.1)
    status = json.loads(Path("finished").read_text())
    if status["error"]:
        raise CheckError("build", status["error"])
    if export is not None:
        shutil.copyfile("output", export)
        return {"log": status["log"]}
    return json.loads(Path("output").read_text())


def admit(db: str, slot: str, source: str, module: str = ""):
    if module:
        add_lean_module(slot, Path(module), db=db, author=source, sandbox=isolated_build)
        return
    entry = Path("design/design.py").resolve()
    helpers = {str(p.relative_to(entry.parent)): p for p in entry.parent.rglob("*.py") if p != entry}
    net, constants = decode(Path("graph.json").read_text())
    design = Elaboration(net, constants, entry, helpers, sandbox="docker")
    proof = Path("Proof.lean")
    # Reserve stdout for the admission result, including when a metric logs progress.
    with redirect_stdout(sys.stderr):
        result = insert_design(slot, design, db=db, source=source, proof=proof if proof.exists() else None,
                               sandbox=isolated_build)
    print(json.dumps(asdict(result)))


if __name__ == "__main__":
    try:
        if sys.argv[1] == "build":
            build()
        elif sys.argv[1] == "admit":
            admit(*sys.argv[2:])
        else:
            sys.exit("unknown judge command")
    except (DesignDBError, VerificationError) as exc:
        sys.exit(str(exc))
