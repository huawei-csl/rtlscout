"""The reference check of a slot run with reference DBs: one line, the agent's best admitted design against the best
design of the reference DBs on the slot's objective. `./remaining_time` runs it on every call, in the agent's
container; each nudge carries it too.

    python3 -m rtlscout.reference_check <spec_key> <candidate DB> <workspace> <reference DB in the workspace>...

prints the line, or nothing. It needs Spire only (Spire never imports RTLScout back).
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Dict, Optional, Sequence

from spire.design_db import DesignDB, DesignDBError


def _best_ranked(spec_key: str, objective: str, system: Optional[str], db: Any, *,
                 original: bool = True) -> Optional[tuple]:
    """The first design of a DB's ranking by `objective` in `system` (without the starting point unless `original`),
    with the system the ranking used; None when nothing is ranked."""
    from spire.design_db.select import rank_designs
    try:
        ranked = rank_designs(spec_key, objective, metric=system, db=db)
    except DesignDBError:
        return None
    rows = [r for r in ranked["ranking"] if original or r.get("source") != "original"]
    return (rows[0], ranked["metric"]) if rows else None


def reference_check(spec_key: str, ver: Dict[str, Any], references: Sequence[Dict[str, Any]],
                    candidate_root: Any) -> Optional[str]:
    """One line: the agent's best admitted design against the best design of the reference DBs (`source`: where the DB
    is; `path`: what the line calls it), all ranked by this slot's objective in this slot's measurement system, as the
    factor between their objective values, and which reference design that is; no advice. None when the slot has no
    objective, nothing is ranked, or no reference DB has a design other than its starting point measured that way."""
    from spire.design_db.annotate import rtlscout_system
    objective, setting = ver.get("objective"), ver.get("rtlscout_metric")
    found = _best_ranked(spec_key, objective, rtlscout_system(setting) if setting else None, candidate_root) \
        if objective else None
    if not found:
        return None
    mine, system = found
    refs = []
    for r in references:
        best = _best_ranked(spec_key, objective, system, r["source"], original=False)
        if best:
            refs.append((r, best[0]))
    if not refs:
        return None
    ref, theirs = min(refs, key=lambda x: x[1][objective])
    a, b = mine[objective], theirs[objective]
    verdict = (f"{a / b:.2f}x worse" if a > b and b else f"{b / a:.2f}x better" if a < b and a
               else "worse" if a > b else "better" if a < b else "equal")
    start = " (the starting point: nothing of yours is admitted yet)" if mine.get("source") == "original" else ""
    return (f"Your best admitted design{start} against reference in `{objective}` is {verdict} "
            f"(reference: `{theirs['design_id']}` in `{ref['path']}`)")


def main(argv: Sequence[str]) -> int:
    """The slot's settings from the candidate DB, the references from their copies in the workspace."""
    from spire.design_db.verify import read_verification
    spec_key, db, workspace, *paths = argv
    ver = read_verification(DesignDB(Path(db)), spec_key, {})
    line = reference_check(spec_key, ver, [{"path": p, "source": str(Path(workspace) / p)} for p in paths], db)
    if line:
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
