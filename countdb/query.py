"""Rich multi-parameter filtering & semantic query engine over reconciled CountDB cells."""

from __future__ import annotations

from datetime import date
from typing import Any

from countdb.embed import build_entity_embeddings, search_entities
from countdb.loader import RepositoryState
from countdb.reconcile import reconcile_repository


def query_cells(
    state: RepositoryState,
    reconciled: dict[str, Any] | None = None,
    embedding_index: dict[str, Any] | None = None,
    *,
    as_of: str | None = None,
    region_id: str | None = None,
    include_descendants: bool = False,
    level: str | None = None,
    entity_id: str | None = None,
    search_query: str | None = None,
    search_min_sim: float = 0.22,
    category: str | None = None,
    breakdown_filter: dict[str, str] | None = None,
    totals_only: bool = False,
    min_score: float = 0.0,
    score_mode: str = "effective",
    authority_tiers: list[str] | None = None,
    methodologies: list[str] | None = None,
    primary_only: bool = False,
    direct_only: bool = False,
    include_inferred: bool = True,
    allowed_inference_types: list[str] | None = None,
    conflicts_only: bool = False,
    exclude_conflicts: bool = False,
    counted_after: str | None = None,
    counted_before: str | None = None,
    reported_after: str | None = None,
    discovered_after: str | None = None,
    max_age_days: int | None = None,
    exclude_stale: bool = False,
) -> list[dict[str, Any]]:
    # as_of only applies when reconciliation runs here; a passed-in `reconciled`
    # result already carries the as_of date it was scored against.
    rec = reconciled or reconcile_repository(state, as_of=as_of, write_disk=False)
    allowed_regions: set[str] | None = None
    if region_id:
        if include_descendants:
            allowed_regions = set(state.descendants_of(region_id, include_self=True))
        else:
            allowed_regions = {region_id}

    semantic_scores: dict[str, float] = {}
    if search_query:
        idx = embedding_index or build_entity_embeddings(state, write_disk=False)
        hits = search_entities(state, search_query, top_k=len(state.entities), embedding_index=idx)
        semantic_scores = {
            h["entity_id"]: h["hybrid_score"]
            for h in hits
            if h["hybrid_score"] >= search_min_sim
        }

    out: list[dict[str, Any]] = []
    for cell in rec["cells"]:
        rid = cell["region_id"]
        eid = cell["entity_id"]
        best = cell["best"]
        sc = best["score"]
        clocks = best["clocks"]
        mtype = best["methodology"]["type"]

        if allowed_regions is not None and rid not in allowed_regions:
            continue
        if level and cell["region_level"] != level:
            continue
        if entity_id and eid != entity_id:
            continue
        if search_query and eid not in semantic_scores:
            continue
        if category and state.entities[eid]["category"] != category:
            continue

        bdown = cell["breakdown"]
        if totals_only and bdown:
            continue
        if breakdown_filter:
            if not all(bdown.get(k) == v for k, v in breakdown_filter.items()):
                continue

        if direct_only and best["is_inferred"]:
            continue
        if not include_inferred and best["is_inferred"]:
            continue
        if allowed_inference_types and best["is_inferred"] and mtype not in allowed_inference_types:
            continue

        if conflicts_only and not cell["has_conflict"]:
            continue
        if exclude_conflicts and cell["has_conflict"]:
            continue

        score_val = sc["intrinsic_score"] if score_mode == "intrinsic" else sc["effective_score"]
        if score_val < min_score:
            continue

        if methodologies and mtype not in methodologies:
            continue

        cit = best.get("citation")
        src = state.sources.get(cit["source_id"]) if cit and cit.get("source_id") else None
        if authority_tiers:
            if not src or src["authority_tier"] not in authority_tiers:
                continue
        if primary_only:
            if not src or not src.get("is_primary"):
                continue

        if counted_after and date.fromisoformat(clocks["counted_at_end"]) < date.fromisoformat(counted_after):
            continue
        if counted_before and date.fromisoformat(clocks["counted_at_start"]) > date.fromisoformat(counted_before):
            continue
        if reported_after and date.fromisoformat(clocks["reported_at"]) < date.fromisoformat(reported_after):
            continue
        if discovered_after and date.fromisoformat(clocks["discovered_at"]) < date.fromisoformat(discovered_after):
            continue
        if max_age_days is not None and sc["age_days"] > max_age_days:
            continue
        if exclude_stale and sc["is_stale"]:
            continue

        row = dict(cell)
        if search_query:
            row["_semantic_match_score"] = semantic_scores[eid]
        out.append(row)

    if search_query:
        out.sort(
            key=lambda c: (
                c.get("_semantic_match_score", 0.0),
                c["best"]["score"]["effective_score"],
            ),
            reverse=True,
        )
    else:
        out.sort(
            key=lambda c: (c["best"]["score"]["effective_score"], c["region_id"], c["entity_id"]),
            reverse=True,
        )
    return out
