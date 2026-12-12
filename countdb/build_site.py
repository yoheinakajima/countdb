"""Compiles the static data files the atlas (site/) loads.

The site used to download one bundle.json holding every reconciled cell with its full
provenance. At ~3 KB per cell that does not survive 15,000 cells, so the output is split:

    site/data/core.json            everything needed to draw any map, ranking or catalogue:
                                   entities, regions and one short row per cell
    site/data/detail/<entity>.json provenance for one entity's cells (source, quote, clocks,
                                   score parts, lineage, earlier counts), fetched when a
                                   figure is opened
    site/data/sources.json         the source registry, fetched with the first detail file
    site/data/search.json          entity embeddings for semantic search, fetched when idle
    site/data/frontier.json        queue summary and the highest-priority open tasks

Formats are documented in docs/SITE_DESIGN.md. site/app.js is the only reader.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

from countdb.embed import build_entity_embeddings
from countdb.loader import RepositoryState, dump_json_compact
from countdb.planner import generate_frontier
from countdb.reconcile import reconcile_repository

FORMAT_VERSION = 2
FRONTIER_TASK_LIMIT = 1500

# Bit flags in a core cell row.
FLAG_INFERRED = 1  # calculated by reconcile rather than reported by a source
FLAG_ESTIMATE = 2  # inferred_proxy_disaggregation: a share of a larger total
FLAG_CONFLICT = 4  # sources disagree
FLAG_STALE = 8  # older than the entity's refresh cadence


def _num(value: Any) -> Any:
    """Whole numbers as ints; anything else to 6 significant digits."""
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, int):
        return value
    f = float(value)
    if f == int(f) and abs(f) < 2**53:
        return int(f)
    return float(f"{f:.6g}")


def _core_value(value: Any) -> Any:
    """Counts are whole things: the core carries rounded values, the detail files the published precision."""
    v = _num(value)
    return round(v) if isinstance(v, float) and abs(v) >= 100 else v


def _prune(obj: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in obj.items() if v not in (None, "", [], {})}


def _method_code(best: dict[str, Any]) -> str:
    if best.get("is_inferred"):
        return best.get("origin") or best["methodology"]["type"]
    return best["methodology"]["type"]


def _detail_observation(obs: dict[str, Any]) -> dict[str, Any]:
    """One observation with everything the provenance card shows, and nothing else."""
    unc = obs.get("uncertainty") or {}
    clocks = obs.get("clocks") or {}
    meth = obs.get("methodology") or {}
    cit = obs.get("citation") or {}
    lin = obs.get("lineage") or {}
    score = obs.get("score") or {}
    out: dict[str, Any] = {
        "id": obs.get("id"),
        "value": _num(obs.get("value")),
        "clocks": _prune(
            {
                "start": clocks.get("counted_at_start"),
                "end": clocks.get("counted_at_end"),
                "reported": clocks.get("reported_at"),
                "discovered": clocks.get("discovered_at"),
            }
        ),
        "method": _prune(
            {
                "type": meth.get("type"),
                "how": meth.get("how_summary"),
                "notes": meth.get("coverage_notes"),
            }
        ),
    }
    if unc.get("low") is not None and unc.get("high") is not None and unc.get("low") != unc.get("high"):
        out["range"] = [_num(unc["low"]), _num(unc["high"])]
    if cit:
        out["cite"] = _prune(
            {
                "source": cit.get("source_id"),
                "locator": cit.get("locator"),
                "quote": cit.get("verbatim_excerpt"),
                "url": cit.get("direct_url"),
            }
        )
    if lin.get("formula"):
        out["formula"] = lin["formula"]
    if score:
        out["score"] = [
            _num(score.get("authority_pts", 0)),
            _num(score.get("methodology_pts", 0)),
            _num(score.get("verifiability_pts", 0)),
            _num(score.get("precision_pts", 0)),
            _num(score.get("corroboration_pts", 0)),
            _num(score.get("effective_score", 0)),
            _num(score.get("inference_discount", 1)),
        ]
    actor = (obs.get("_contributor") or {}).get("actor_id")
    if actor:
        out["by"] = actor
    return _prune(out)


def _history_row(obs: dict[str, Any]) -> list[Any]:
    clocks = obs.get("clocks") or {}
    return [
        _num(obs.get("value")),
        clocks.get("counted_at_start"),
        clocks.get("counted_at_end"),
        (obs.get("citation") or {}).get("source_id"),
    ]


def compile_site(
    state: RepositoryState,
    rec: dict[str, Any],
    plan: dict[str, Any],
    emb: dict[str, Any],
    as_of: str,
) -> dict[str, Any]:
    """Pure: returns {relative file name: JSON-serialisable object}."""
    regions = list(state.regions.values())
    region_index = {r["id"]: i for i, r in enumerate(regions)}
    methods: list[str] = []
    method_index: dict[str, int] = {}

    core_cells: dict[str, dict[str, list[list[Any]]]] = {}
    details: dict[str, dict[str, Any]] = {}

    for cell in rec["cells"]:
        best = cell["best"]
        eid, rid, bk = cell["entity_id"], cell["region_id"], cell.get("breakdown_key") or ""
        if rid not in region_index:
            continue
        code = _method_code(best)
        if code not in method_index:
            method_index[code] = len(methods)
            methods.append(code)
        score = best.get("score") or {}
        flags = 0
        if best.get("is_inferred"):
            flags |= FLAG_INFERRED
        if best.get("origin") == "inferred_proxy_disaggregation":
            flags |= FLAG_ESTIMATE
        if cell.get("has_conflict"):
            flags |= FLAG_CONFLICT
        if score.get("is_stale"):
            flags |= FLAG_STALE
        end = (best.get("clocks") or {}).get("counted_at_end") or ""
        year = int(end[:4]) if end[:4].isdigit() else 0
        core_cells.setdefault(eid, {}).setdefault(bk, []).append(
            [region_index[rid], _core_value(best["value"]), method_index[code], year, round(score.get("effective_score", 0)), flags]
        )

        d = details.setdefault(eid, {"entity_id": eid, "cells": {}, "conflicts": []})
        entry = _detail_observation(best)
        older = [_history_row(o) for o in cell.get("history") or [] if o.get("id") != best.get("id")]
        if older:
            entry["earlier"] = older
        d["cells"][f"{rid}|{bk}"] = entry

    for rows_by_bk in core_cells.values():
        for rows in rows_by_bk.values():
            rows.sort(key=lambda r: r[0])

    for conflict in rec.get("conflicts") or []:
        d = details.get(conflict.get("entity_id"))
        if d is None:
            continue
        bk = ",".join(f"{k}={v}" for k, v in sorted((conflict.get("breakdown") or {}).items()))
        d["conflicts"].append(
            {
                "region_id": conflict.get("region_id"),
                "bk": bk,
                "divergence": conflict.get("relative_divergence"),
                "values": [_num(v) for v in conflict.get("values") or []],
            }
        )

    core_regions = []
    for r in regions:
        groups = [m["parent_id"] for m in r.get("partition_memberships") or [] if m.get("parent_id")]
        core_regions.append(
            _prune(
                {
                    "id": r["id"],
                    "name": r["name"],
                    "level": r["level"],
                    "parent_id": r.get("parent_id"),
                    "iso_code": r.get("iso_code"),
                    "aliases": r.get("aliases"),
                    "member_of": groups,
                }
            )
        )

    core_entities = [
        _prune(
            {
                "id": e["id"],
                "name": e["name"],
                "category": e["category"],
                "unit": e["unit"],
                "description": e.get("description"),
                "aliases": e.get("aliases"),
                "parent_entity_id": e.get("parent_entity_id"),
                "priority_weight": e.get("priority_weight"),
            }
        )
        for e in state.entities.values()
    ]

    rec_summary = rec["summary"]
    plan_summary = plan["summary"]
    core = {
        "v": FORMAT_VERSION,
        "generated_at": as_of,
        "summary": {
            "cells": rec_summary.get("total_reconciled_cells", len(rec["cells"])),
            "direct_cells": rec_summary.get("direct_cells"),
            "inferred_cells": rec_summary.get("inferred_cells"),
            "observations": rec_summary.get("raw_observations_scored"),
            "conflicts": rec_summary.get("conflicts_detected"),
            "sources": len(state.sources),
            "open_tasks": plan_summary.get("open_tasks", plan_summary.get("total_tasks")),
        },
        "cell_columns": ["region_index", "value", "method_index", "counted_year", "score", "flags"],
        "flags": {"inferred": FLAG_INFERRED, "estimate": FLAG_ESTIMATE, "conflict": FLAG_CONFLICT, "stale": FLAG_STALE},
        "methods": methods,
        "method_labels": {k: v.get("label") for k, v in (state.policy.get("methodology_types") or {}).items() if isinstance(v, dict) and v.get("label")},
        "entities": core_entities,
        "regions": core_regions,
        "cells": core_cells,
    }

    files: dict[str, Any] = {"core.json": core}
    for eid, d in details.items():
        files[f"detail/{eid}.json"] = d

    files["sources.json"] = {
        "sources": [
            _prune(
                {
                    "id": s["id"],
                    "title": s.get("title"),
                    "publisher": s.get("publisher"),
                    "url": s.get("url"),
                    "authority_tier": s.get("authority_tier"),
                    "license": s.get("license"),
                    "published_at": s.get("published_at"),
                }
            )
            for s in state.sources.values()
        ]
    }

    files["search.json"] = {
        "model": emb.get("model"),
        "dimensions": emb.get("dimensions"),
        "concept_axes": [{"index": a["index"], "keywords": a["keywords"]} for a in emb.get("concept_axes") or []],
        "entities": [
            {
                "entity_id": rec_["entity_id"],
                "name": rec_.get("name", ""),
                "aliases": rec_.get("aliases") or [],
                "breakdowns": rec_.get("breakdowns") or [],
                "vector": [round(float(x), 4) for x in rec_["vector"]],
            }
            for rec_ in emb.get("entities") or []
        ],
    }

    tasks = plan.get("tasks") or []
    files["frontier.json"] = {
        "summary": plan_summary,
        "shown": min(len(tasks), FRONTIER_TASK_LIMIT),
        "task_columns": ["task_type", "phase", "region_id", "entity_id", "reason"],
        "tasks": [
            [t.get("task_type"), t.get("phase"), t.get("region_id"), t.get("entity_id"), t.get("reason")]
            for t in tasks[:FRONTIER_TASK_LIMIT]
        ],
    }
    return files


def write_site(files: dict[str, Any], out_dir: Path) -> dict[str, int]:
    """Writes compiled files under out_dir (site/data). Returns {file name: bytes}."""
    out_dir.mkdir(parents=True, exist_ok=True)
    detail_dir = out_dir / "detail"
    if detail_dir.exists():
        shutil.rmtree(detail_dir)  # entities come and go; never leave stale provenance behind
    legacy = out_dir / "bundle.json"
    if legacy.exists():
        legacy.unlink()
    sizes: dict[str, int] = {}
    for name, obj in files.items():
        path = out_dir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8") as f:
            dump_json_compact(obj, f, depth=2)
            f.write("\n")
        sizes[name] = path.stat().st_size
    return sizes


def build_site_bundle(state: RepositoryState, as_of: str | None = None) -> dict[str, Any]:
    as_of_date = as_of or state.policy.get("as_of_default", "2026-12-11")
    emb = build_entity_embeddings(state, write_disk=True)
    rec = reconcile_repository(state, as_of=as_of_date, write_disk=True)
    plan = generate_frontier(state, reconciled=rec, as_of=as_of_date, write_disk=True)

    files = compile_site(state, rec, plan, emb, as_of_date)
    sizes = write_site(files, state.root / "site" / "data")

    # Shape kept for callers that print a one-line summary (countdb/cli.py).
    return {
        "generated_at": as_of_date,
        "reconciled": {"as_of": rec["as_of"], "summary": rec["summary"]},
        "frontier": {"summary": plan["summary"]},
        "files": sizes,
    }
