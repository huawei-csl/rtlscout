"""Per-technology PPA scoring for stored design-DB designs — the `db-score` command.

``score_designs`` measures area/delay/… on admitted designs via the existing cost metrics
(tech_eval/OpenROAD) and — unless ``dry_run`` — hands the values to spire's ``annotate`` gate,
unlocking ``pick_design(..., metric="asap7")``. This backs the ``design-db-score`` skill in
the OpenCode skills flow (via ``python -m rtlscout.containers db-score``); the non-agentic campaign filler
lives separately in ``rtlscout.design_db_fill``.

``measure_design`` is the measurement of one design file, shared by ``score_designs`` and by Spire's insert
gate for a contract slot whose metadata sets ``rtlscout_metric``.

Direction note: RTLScout imports Spire (this module imports ``spire.design_db``); Spire imports RTLScout back in
one place only, and only for a slot with ``rtlscout_metric``: its gate calls ``measure_design`` here.
"""
from __future__ import annotations

import shutil
import tempfile
from pathlib import Path
from typing import Any, Dict, Optional, Sequence, Tuple

from spire.design_db import DesignDB, DesignDBError
from spire.design_db.verify_sim import _top_module_name


def measure_design(design_v: Path, *, name: str = "area", run_netlist_sim: bool = False,
                   **params: Any) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Measure one design file with a cost metric: ``make_cost_metric(name, **params)`` (``technology``,
    ``target_delay``, ``keep_registers``, …; its defaults for what is not given) evaluated on a copy of
    ``design_v``. Returns ``(values, stats)``: the axes ``area`` / ``delay`` / ``adp`` / ``edap`` the metric reports,
    and its raw stats. Raises ``DesignDBError`` when the evaluation fails."""
    from rtlscout.cost import make_cost_metric
    metric = make_cost_metric(name, run_netlist_sim=run_netlist_sim, **params)
    with tempfile.TemporaryDirectory(prefix="db_score_") as td:
        w = Path(td)
        shutil.copyfile(design_v, w / "design.v")
        top = _top_module_name(Path(design_v).read_text())
        cost = metric.evaluate(w, top_module=top, design_file=w / "design.v")
    if not cost.ok:
        raise DesignDBError(getattr(cost, "error", "") or "cost evaluation failed")
    stats = dict(cost.stats or {})
    values = {"area": stats.get("area"),
              "delay": stats.get("delay", stats.get("delay_ps", stats.get("runtime"))),
              "adp": stats.get("adp", stats.get("area_delay_product")),
              "edap": stats.get("access_area_runtime_product", stats.get("edap"))}
    if values["adp"] is None and values["area"] is not None and values["delay"] is not None:
        values["adp"] = values["area"] * values["delay"]
    return {k: v for k, v in values.items() if v is not None}, stats


def score_designs(spec_keys: Optional[Sequence[str]] = None, *, db: Optional[Any] = None,
                  technology: str = "asap7", target_delay: float = 500.0,
                  run_netlist_sim: bool = False, force: bool = False,
                  max_designs: Optional[int] = None,
                  designs: Optional[Sequence[str]] = None,
                  dry_run: bool = False) -> Dict[str, Any]:
    """Measure per-technology PPA on stored designs and (unless ``dry_run``) annotate the DB.

    Adds ``metrics[<technology>] = {area, delay, ...}`` to each design's ``metrics.json`` and the
    slot ``index.json`` — after this, ``pick_design(..., metric=technology)`` works.
    ``designs`` limits scoring to the named design_ids (or unique prefixes) within the selected
    slots. ``dry_run`` runs the same cost flow but **writes nothing** — the measured values are
    only returned (report ``measured``), for looking at numbers without committing them.
    """
    from spire.design_db import annotate
    d = DesignDB.open(db)
    keys = list(spec_keys) if spec_keys else \
        sorted(p.name for p in d.v1.iterdir() if p.is_dir()) if d.v1.is_dir() else []
    scored, skipped, failed = 0, 0, []
    measured: Dict[str, Dict[str, Any]] = {}
    for key in keys:
        slot = d.slot_dir(key)
        index = d.read_index(key)                   # derived from designs/ (source of truth)
        wanted = None
        if designs is not None:                 # exact ids or unique prefixes, within this slot
            wanted = set()
            for ref in designs:
                hits = [did for did in index if did == ref or did.startswith(ref)]
                if len(hits) == 1:
                    wanted.add(hits[0])
                elif len(hits) > 1:
                    raise DesignDBError(f"ambiguous design ref {ref!r} in slot {key[:12]}…: "
                                        f"{len(hits)} matches")
        for design_id in sorted(index):
            if wanted is not None and design_id not in wanted:
                continue
            if max_designs is not None and scored >= max_designs:
                break
            if not dry_run and not force and technology in (index[design_id].get("metrics") or {}):
                skipped += 1
                continue
            design_v = slot / "designs" / design_id / "design.v"
            if not design_v.exists():
                failed.append(f"{design_id}: design.v missing")
                continue
            try:
                values, stats = measure_design(design_v, name="area", technology=technology,
                                               target_delay=target_delay, run_netlist_sim=run_netlist_sim)
            except DesignDBError as exc:
                failed.append(f"{design_id}: {exc}")
                continue
            measured[design_id] = values
            if not dry_run:
                # spire owns the write (metrics.json + index mirror, schema, reserved-name guard)
                annotate(key, design_id, tech=technology, values=values, raw=stats, force=True,
                         db=db)
            scored += 1
    return {"technology": technology, "scored": scored, "skipped": skipped, "failed": failed,
            "dry_run": dry_run, "measured": measured}
