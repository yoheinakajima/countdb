"""Upward & downward reconciliation, algebraic/proxy inference, and conflict engine."""

from __future__ import annotations

import copy
import json
from datetime import date
from typing import Any

from countdb.loader import RepositoryState, canonical_breakdown_key, dump_json_compact, parse_breakdown_key
from countdb.scoring import score_observation


def _days_between(d1: str, d2: str) -> int:
    return abs((date.fromisoformat(d1) - date.fromisoformat(d2)).days)


def _year(rec: dict[str, Any]) -> int | None:
    """The year a record was counted in (the year of counted_at_end), for saying when a conflict was."""
    end = (rec.get("clocks") or {}).get("counted_at_end") or ""
    return int(end[:4]) if end[:4].isdigit() else None


def _pair(o1: dict[str, Any], o2: dict[str, Any], rel_diff: float) -> dict[str, Any]:
    """Two figures that disagree: ids, values, the year each was counted in and its source, in one order."""
    return {
        "observation_ids": [o1["id"], o2["id"]],
        "values": [float(o1["value"]), float(o2["value"])],
        "years": [_year(o1), _year(o2)],
        "source_ids": [o1["citation"]["source_id"], o2["citation"]["source_id"]],
        "relative_divergence": round(rel_diff, 4),
    }


def _intervals_overlap(low1: float, high1: float, low2: float, high2: float) -> bool:
    return max(low1, low2) <= min(high1, high2)


def _inherited_pts(inputs: list[dict[str, Any]], field: str, default: float) -> float:
    vals = [float(inp["score"][field]) for inp in inputs if "score" in inp]
    return round(sum(vals) / len(vals), 2) if vals else default


def _one_count(records: list[dict[str, Any]]) -> bool:
    """True when a total and its known parts come from one count: direct observations citing the same
    source, or different publications of one complete enumeration (a census and a statistics office's
    tables built from it, all dated the census day). A residual is only as good as the agreement between
    the total and its parts; parts and total from different counts (a survey's age bands under a modelled
    national total) differ by more than the piece left over, so the gap would be reported as that piece.
    For the same reason parts that do not add up to a total are a conflict only when they are one count."""
    sources, ends, complete = set(), set(), True
    for r in records:
        if r.get("is_inferred"):
            return False
        sources.add((r.get("citation") or {}).get("source_id"))
        ends.add(r["clocks"]["counted_at_end"])
        complete = complete and (r.get("methodology") or {}).get("type") == "census_complete"
    if None in sources:
        return False
    return len(sources) == 1 or (complete and len(ends) == 1)


def reconcile_repository(
    state: RepositoryState,
    as_of: str | None = None,
    write_disk: bool = True,
) -> dict[str, Any]:
    if write_disk and state.lazy_texts:
        raise ValueError("derived/ needs every observation's texts: load the repository without lazy_texts")
    policy = state.policy
    as_of_date = as_of or policy.get("as_of_default", "2026-12-11")
    tol = float(policy["reconciliation"]["conflict_relative_tolerance"])
    max_spread = int(policy["reconciliation"]["rollup_max_clock_spread_days"])
    # A residual subtracts known parts from a total, so figures from different dates would count the
    # change between those dates as part of the missing piece (a year of population growth read as
    # people over 85). Residuals therefore need their inputs dated much closer together than sums do.
    residual_spread = int(policy["reconciliation"].get("residual_max_clock_spread_days", max_spread))
    # Parts and a total that agree corroborate each other across up to max_spread days, but a
    # disagreement is only reported when both describe the same period: a 2021 age breakdown under
    # a 2024 total differs by three years of growth, which is not a conflict between sources.
    sum_conflict_spread = int(policy["reconciliation"].get("sum_conflict_max_clock_spread_days", max_spread))
    # Two sources' figures are compared only when they were counted at most this far apart: a year
    # of growth, ageing between age bands or a release revision is not a disagreement between sources.
    cross_gap = int(policy["reconciliation"].get("cross_source_max_clock_gap_days", 90))
    proxy_margin = float(policy["reconciliation"]["proxy_uncertainty_margin"])

    # Kinds that do not add up across places (a species lives in many countries; a language is spoken
    # in many): `"additive": false` on the entity. They get no geographic rollup, residual, partition
    # check or proxy disaggregation; breakdowns within one place are unaffected.
    non_additive = {eid for eid, e in state.entities.items() if e.get("additive") is False}

    conflicts: list[dict[str, Any]] = []
    seen_conflict_keys: set[str] = set()

    def add_conflict(c_type: str, key_id: str, payload: dict[str, Any]) -> None:
        ck = f"{c_type}:{key_id}"
        if ck in seen_conflict_keys:
            return
        seen_conflict_keys.add(ck)
        rec = {"conflict_id": f"conf_{len(conflicts)+1:04d}", "type": c_type, **payload}
        conflicts.append(rec)

    active_obs = state.active_observations()
    cell_raw: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    for obs in active_obs:
        bkey = canonical_breakdown_key(obs.get("breakdown"))
        cell = (obs["region_id"], obs["entity_id"], bkey)
        # No copy: scoring builds a new record per observation and replaces, never edits, nested fields.
        cell_raw.setdefault(cell, []).append(obs)

    obs_corr_status: dict[str, str] = {}
    cell_has_conflict: set[tuple[str, str, str]] = set()

    publisher_keys: dict[str, str | None] = {}

    def publisher_key(source_id: str) -> str | None:
        """The source registry's publisher, ignoring case and spacing (None when it has none)."""
        if source_id not in publisher_keys:
            pub = (state.sources.get(source_id) or {}).get("publisher")
            key = " ".join(pub.split()).casefold() if isinstance(pub, str) else ""
            publisher_keys[source_id] = key or None
        return publisher_keys[source_id]

    def comparable_pairs(items: list[dict[str, Any]]):
        """Pairs of figures for one cell that ought to agree.

        One source's figures for the same date (a revision, a second table) are compared. So are a
        source's only two figures under ~10 months apart (a compendium quoting two surveys); once a
        source has three or more dated figures for the cell it publishes a series, and figures for
        different dates are its time series, however close (IOM displacement rounds come weeks
        apart). Across sources, each figure is set against the other source's figure closest in
        time, so two long yearly series are compared year by year rather than every year against
        its neighbours, and only when the two were counted at most `cross_gap` days apart: a
        figure for a year the other source skips has nothing of the same period to be set against.
        Two sources with the same publisher (successive releases of a yearbook, each registered as
        a source of its own) are one series: compared for the same date (a revision), never across
        dates, where the later release's figure is simply the series' next value.
        """
        by_src: dict[str, list[dict[str, Any]]] = {}
        for o in items:
            by_src.setdefault(o["citation"]["source_id"], []).append(o)
        seen: set[tuple[str, str]] = set()
        for src_items in by_src.values():
            few = len(src_items) == 2
            for i in range(len(src_items)):
                for j in range(i + 1, len(src_items)):
                    o1, o2 = src_items[i], src_items[j]
                    e1, e2 = o1["clocks"]["counted_at_end"], o2["clocks"]["counted_at_end"]
                    if e1 == e2 or (few and _days_between(e1, e2) < 300):
                        yield o1, o2
        srcs = sorted(by_src)
        span = {s: (min(o["clocks"]["counted_at_end"] for o in v), max(o["clocks"]["counted_at_end"] for o in v))
                for s, v in by_src.items()}
        for a in range(len(srcs)):
            for b in range(a + 1, len(srcs)):
                (a0, a1), (b0, b1) = span[srcs[a]], span[srcs[b]]
                # Two series that follow one another (a publisher's old table ends, the new one
                # begins) are one series with a break, not two sources disagreeing.
                if len(by_src[srcs[a]]) > 1 and len(by_src[srcs[b]]) > 1 and (a1 < b0 or b1 < a0):
                    continue
                pub = publisher_key(srcs[a])
                max_gap = 0 if pub is not None and pub == publisher_key(srcs[b]) else cross_gap
                for xs, ys in ((by_src[srcs[a]], by_src[srcs[b]]), (by_src[srcs[b]], by_src[srcs[a]])):
                    for o1 in xs:
                        end1 = o1["clocks"]["counted_at_end"]
                        o2 = min(ys, key=lambda o: _days_between(end1, o["clocks"]["counted_at_end"]))
                        if _days_between(end1, o2["clocks"]["counted_at_end"]) > max_gap:
                            continue
                        pair = (o1["id"], o2["id"]) if o1["id"] < o2["id"] else (o2["id"], o1["id"])
                        if pair not in seen:
                            seen.add(pair)
                            yield o1, o2

    for cell, items in cell_raw.items():
        if len(items) < 2:
            continue
        # One conflict per cell and pair of sources, however many of their years disagree.
        groups: dict[tuple[str, str], list[tuple[float, dict[str, Any], dict[str, Any]]]] = {}
        for o1, o2 in comparable_pairs(items):
            u1, u2 = o1["uncertainty"], o2["uncertainty"]
            v1, v2 = float(o1["value"]), float(o2["value"])
            rel_diff = abs(v1 - v2) / max(1.0, min(v1, v2))
            overlap = _intervals_overlap(u1["low"], u1["high"], u2["low"], u2["high"])
            s1, s2 = o1["citation"]["source_id"], o2["citation"]["source_id"]
            if not overlap and rel_diff > tol:
                # A zero against a count is more often a missing figure recorded as 0 than a
                # disagreement, and between two counts under 100 a few items more or fewer make a
                # large percentage: neither is tested for divergence (agreement still corroborates).
                if v1 == 0 or v2 == 0 or (v1 < 100 and v2 < 100):
                    continue
                obs_corr_status[o1["id"]] = "conflicted"
                obs_corr_status[o2["id"]] = "conflicted"
                groups.setdefault((min(s1, s2), max(s1, s2)), []).append((rel_diff, o1, o2))
            elif s1 != s2:
                if obs_corr_status.get(o1["id"]) != "conflicted":
                    obs_corr_status[o1["id"]] = "corroborated"
                if obs_corr_status.get(o2["id"]) != "conflicted":
                    obs_corr_status[o2["id"]] = "corroborated"
        for (s1, s2), diffs in groups.items():
            cell_has_conflict.add(cell)
            rel_diff, o1, o2 = max(diffs, key=lambda t: t[0])
            v1, v2 = float(o1["value"]), float(o2["value"])
            years = sorted({o["clocks"]["counted_at_end"][:4] for _, a, b in diffs for o in (a, b)})
            span = f" They disagree in {len(diffs)} comparisons, {years[0]}-{years[-1]}." if len(diffs) > 1 else ""
            # The widest pair may be decades old; the latest pair says whether the two sources still
            # disagree about the figures of recent years (the site marks a figure only for its own year).
            latest = max(diffs, key=lambda t: (max(t[1]["clocks"]["counted_at_end"], t[2]["clocks"]["counted_at_end"]), t[0]))
            widest = _pair(o1, o2, rel_diff)
            add_conflict(
                "cross_source_divergence",
                f"{cell[0]}|{cell[1]}|{cell[2]}|{s1}|{s2}",
                {
                    "region_id": cell[0],
                    "entity_id": cell[1],
                    "breakdown": parse_breakdown_key(cell[2]),
                    "relative_divergence": round(rel_diff, 4),
                    "observation_ids": [o1["id"], o2["id"]],
                    "values": [v1, v2],
                    "years": widest["years"],
                    "source_ids": widest["source_ids"],
                    "disagree_years": sorted({y for _, a, b in diffs for y in (_year(a), _year(b)) if y is not None}),
                    **({"latest": _pair(latest[1], latest[2], latest[0])} if latest[1] is not o1 or latest[2] is not o2 else {}),
                    "comparisons": len(diffs),
                    "summary": (
                        f"Contemporaneous counts for {cell[0]} / {cell[1]} "
                        f"({cell[2] or 'total'}) diverge by {rel_diff*100:.1f}%: "
                        f"{o1['id']}={v1:,.0f} vs {o2['id']}={v2:,.0f}.{span}"
                    ),
                },
            )

    # Every scored observation in scoring order (a list: an index by id cost a few hundred MB at
    # four million observations, and records are scored in place, so nothing needs looking up).
    scored_raw: list[dict[str, Any]] = []
    # Score records are never edited in place (re-scoring assigns a new one), so identical ones
    # are shared: most observations of one source and year score the same.
    score_table: dict[tuple, dict[str, Any]] = {}

    def shared_score(sc: dict[str, Any]) -> dict[str, Any]:
        return score_table.setdefault(tuple((k, v.__class__, v) for k, v in sc.items()), sc)
    best_cells: dict[tuple[str, str, str], dict[str, Any]] = {}
    # Each cell's own list of observations, sorted in place (newest first), is its history: a second
    # list per cell cost a few hundred megabytes at a million cells. cell_raw is not read again.
    cell_history: dict[tuple[str, str, str], list[dict[str, Any]]] = cell_raw

    for cell, items in cell_raw.items():
        enriched_list = items
        for obs in items:
            c_state = obs_corr_status.get(obs["id"], "neutral")
            sc = shared_score(score_observation(state, obs, as_of=as_of_date, corroboration_state=c_state))
            # Scored in place: a scored copy of every observation doubled the memory the build needs.
            obs["is_inferred"] = False
            obs["origin"] = "direct_observation"
            obs["lineage"] = None
            obs["score"] = sc
            scored_raw.append(obs)

        enriched_list.sort(
            key=lambda r: (r["clocks"]["counted_at_end"], r["score"]["effective_score"]),
            reverse=True,
        )

        newest_date = enriched_list[0]["clocks"]["counted_at_end"]
        candidates = [
            r for r in enriched_list
            if _days_between(r["clocks"]["counted_at_end"], newest_date) <= 365
        ]
        candidates.sort(key=lambda r: (r["score"]["effective_score"], r["clocks"]["counted_at_end"]), reverse=True)
        # The best record itself, not a copy: the only later change to it (a corroborated score) is
        # made to the observation's own record anyway.
        best_cells[cell] = candidates[0]

    inferred_records: list[dict[str, Any]] = []

    def mark_corroborated(rec: dict[str, Any]) -> None:
        if rec["score"]["corroboration_status"] == "conflicted":
            return
        if rec["score"]["corroboration_status"] != "corroborated":
            to_score = rec
            if rec["is_inferred"]:
                # Inferred records have no citation; carry their inherited authority and
                # verifiability points forward instead of falling back to policy defaults.
                to_score = {
                    **rec,
                    "_inherited_authority_pts": rec["score"]["authority_pts"],
                    "_inherited_verifiability_pts": rec["score"]["verifiability_pts"],
                }
            # A direct record is the observation itself (scored in place), so this rescores it too.
            rec["score"] = shared_score(score_observation(state, to_score, as_of=as_of_date, corroboration_state="corroborated"))

    def make_inferred_record(
        inf_id: str,
        region_id: str,
        entity_id: str,
        breakdown: dict[str, str],
        value: float,
        low: float,
        high: float,
        mtype: str,
        how_summary: str,
        inputs: list[dict[str, Any]],
        lineage: dict[str, Any],
    ) -> dict[str, Any]:
        c_starts = [inp["clocks"]["counted_at_start"] for inp in inputs]
        c_ends = [inp["clocks"]["counted_at_end"] for inp in inputs]
        r_ats = [inp["clocks"]["reported_at"] for inp in inputs]
        d_ats = [inp["clocks"]["discovered_at"] for inp in inputs]
        exact_all = all(inp["uncertainty"]["precision"] == "exact" for inp in inputs) and mtype != "inferred_proxy_disaggregation"
        obs_like: dict[str, Any] = {
            "id": inf_id,
            "region_id": region_id,
            "entity_id": entity_id,
            "breakdown": breakdown,
            "value": round(value) if exact_all or value >= 10 else round(value, 2),
            "uncertainty": {
                "low": round(max(0.0, low)),
                "high": round(max(value, high)),
                "precision": "exact" if exact_all else "range_estimate",
            },
            "clocks": {
                "counted_at_start": min(c_starts),
                "counted_at_end": max(c_ends),
                "reported_at": max(r_ats),
                "discovered_at": max(d_ats),
            },
            "methodology": {
                "type": mtype,
                "how_summary": how_summary,
            },
            "citation": None,
            "_inherited_authority_pts": _inherited_pts(inputs, "authority_pts", 22.0),
            "_inherited_verifiability_pts": _inherited_pts(inputs, "verifiability_pts", 11.0),
            "is_inferred": True,
            "origin": mtype,
            "lineage": lineage,
        }
        obs_like["score"] = shared_score(score_observation(state, obs_like, as_of=as_of_date, corroboration_state="neutral"))
        obs_like.pop("_inherited_authority_pts", None)
        obs_like.pop("_inherited_verifiability_pts", None)
        return obs_like

    for _round in range(6):
        changed = False

        for rid in sorted(state.regions):
            for eid, ent in sorted(state.entities.items()):
                dims = ent.get("breakdown_dimensions", {})
                total_cell = (rid, eid, "")
                total_rec = best_cells.get(total_cell)

                for dim_key, dim_cfg in sorted(dims.items()):
                    if not (dim_cfg.get("mutually_exclusive") and dim_cfg.get("exhaustive")):
                        continue
                    buckets = dim_cfg["buckets"]
                    present: dict[str, dict[str, Any]] = {}
                    missing: list[str] = []
                    for b in buckets:
                        bc = (rid, eid, canonical_breakdown_key({dim_key: b}))
                        if bc in best_cells:
                            present[b] = best_cells[bc]
                        else:
                            missing.append(b)

                    if len(missing) == 0 and len(present) == len(buckets):
                        inputs = [present[b] for b in buckets]
                        derived_from_total = any(
                            (inp.get("lineage") or {}).get("operation") == "inferred_breakdown_residual"
                            and (inp.get("lineage") or {}).get("dimension") == dim_key
                            for inp in inputs
                        )
                        ends = [inp["clocks"]["counted_at_end"] for inp in inputs]
                        if _days_between(min(ends), max(ends)) <= max_spread and not derived_from_total:
                            v_sum = sum(float(inp["value"]) for inp in inputs)
                            l_sum = sum(float(inp["uncertainty"]["low"]) for inp in inputs)
                            h_sum = sum(float(inp["uncertainty"]["high"]) for inp in inputs)
                            need_rollup = (
                                total_rec is None
                                or (
                                    date.fromisoformat(min(ends))
                                    - date.fromisoformat(total_rec["clocks"]["counted_at_end"])
                                ).days > 365
                            )
                            if need_rollup:
                                inf_id = f"inf_brollup_{rid}_{eid}_{dim_key}".replace(":", "_").replace(".", "_")
                                rec = make_inferred_record(
                                    inf_id=inf_id,
                                    region_id=rid,
                                    entity_id=eid,
                                    breakdown={},
                                    value=v_sum,
                                    low=l_sum,
                                    high=h_sum,
                                    mtype="inferred_breakdown_rollup",
                                    how_summary=f"Summed exhaustive '{dim_key}' buckets ({', '.join(buckets)}) for {rid}.",
                                    inputs=inputs,
                                    lineage={
                                        "operation": "inferred_breakdown_rollup",
                                        "dimension": dim_key,
                                        "input_ids": [inp["id"] for inp in inputs],
                                        "formula": " + ".join(f"{b}({inp['value']:,.0f})" for b, inp in zip(buckets, inputs)),
                                    },
                                )
                                best_cells[total_cell] = rec
                                total_rec = rec
                                inferred_records.append(rec)
                                changed = True
                            elif total_rec and (total_rec.get("lineage") or {}).get("dimension") != dim_key:
                                t_end = total_rec["clocks"]["counted_at_end"]
                                gap = _days_between(max(ends), t_end)
                                if gap <= max_spread:
                                    t_val = float(total_rec["value"])
                                    rel_diff = abs(v_sum - t_val) / max(1.0, t_val)
                                    overlap = _intervals_overlap(
                                        l_sum, h_sum,
                                        total_rec["uncertainty"]["low"], total_rec["uncertainty"]["high"]
                                    )
                                    if rel_diff <= tol or overlap:
                                        mark_corroborated(total_rec)
                                        for inp in inputs:
                                            mark_corroborated(inp)
                                    # A disagreement is a conflict only between a total and its own
                                    # parts: one count, as for a residual (a modelled total over a
                                    # survey's buckets differs by definition), with the earliest
                                    # bucket as well as the latest counted near the total.
                                    elif (max(gap, _days_between(min(ends), t_end)) <= sum_conflict_spread
                                          and _one_count([total_rec] + inputs)):
                                        cell_has_conflict.add(total_cell)
                                        add_conflict(
                                            "breakdown_sum_mismatch",
                                            f"{rid}_{eid}_{dim_key}",
                                            {
                                                "region_id": rid,
                                                "entity_id": eid,
                                                "dimension": dim_key,
                                                "parent_value": t_val,
                                                "children_sum": v_sum,
                                                "relative_divergence": round(rel_diff, 4),
                                                "year": _year(total_rec),
                                                "observation_ids": [total_rec["id"]] + [inp["id"] for inp in inputs],
                                                "summary": (
                                                    f"Sum of '{dim_key}' buckets ({v_sum:,.0f}) diverges from "
                                                    f"{rid} {eid} total ({t_val:,.0f}) by {rel_diff*100:.1f}%."
                                                ),
                                            },
                                        )

                    elif len(missing) == 1 and total_rec is not None:
                        if (total_rec.get("lineage") or {}).get("dimension") == dim_key:
                            continue
                        miss_b = missing[0]
                        known_inputs = [present[b] for b in buckets if b in present]
                        all_dates = [total_rec["clocks"]["counted_at_end"]] + [
                            inp["clocks"]["counted_at_end"] for inp in known_inputs
                        ]
                        if (_days_between(min(all_dates), max(all_dates)) <= residual_spread
                                and _one_count([total_rec] + known_inputs)):
                            known_sum = sum(float(inp["value"]) for inp in known_inputs)
                            res_val = float(total_rec["value"]) - known_sum
                            if res_val < 0:
                                cell_has_conflict.add(total_cell)
                                add_conflict(
                                    "negative_breakdown_residual",
                                    f"{rid}_{eid}_{dim_key}_{miss_b}",
                                    {
                                        "region_id": rid,
                                        "entity_id": eid,
                                        "dimension": dim_key,
                                        "missing_bucket": miss_b,
                                        "parent_value": total_rec["value"],
                                        "year": _year(total_rec),
                                        "observation_ids": [total_rec["id"]] + [inp["id"] for inp in known_inputs],
                                        "known_buckets_sum": known_sum,
                                        "summary": (
                                            f"Known '{dim_key}' buckets ({known_sum:,.0f}) exceed "
                                            f"{rid} {eid} total ({total_rec['value']:,.0f})."
                                        ),
                                    },
                                )
                            else:
                                res_low = max(
                                    0.0,
                                    float(total_rec["uncertainty"]["low"])
                                    - sum(float(inp["uncertainty"]["high"]) for inp in known_inputs),
                                )
                                res_high = max(
                                    res_val,
                                    float(total_rec["uncertainty"]["high"])
                                    - sum(float(inp["uncertainty"]["low"]) for inp in known_inputs),
                                )
                                target_bdown = {dim_key: miss_b}
                                target_cell = (rid, eid, canonical_breakdown_key(target_bdown))
                                inf_id = f"inf_bres_{rid}_{eid}_{dim_key}_{miss_b}".replace(":", "_").replace(".", "_")
                                rec = make_inferred_record(
                                    inf_id=inf_id,
                                    region_id=rid,
                                    entity_id=eid,
                                    breakdown=target_bdown,
                                    value=res_val,
                                    low=res_low,
                                    high=res_high,
                                    mtype="inferred_breakdown_residual",
                                    how_summary=(
                                        f"Subtracted known '{dim_key}' buckets from {rid} {eid} total "
                                        f"to infer '{miss_b}'."
                                    ),
                                    inputs=[total_rec] + known_inputs,
                                    lineage={
                                        "operation": "inferred_breakdown_residual",
                                        "dimension": dim_key,
                                        "inferred_bucket": miss_b,
                                        "input_ids": [total_rec["id"]] + [inp["id"] for inp in known_inputs],
                                        "formula": (
                                            f"total({total_rec['value']:,.0f}) - ("
                                            + " + ".join(f"{inp['value']:,.0f}" for inp in known_inputs)
                                            + ")"
                                        ),
                                    },
                                )
                                best_cells[target_cell] = rec
                                inferred_records.append(rec)
                                changed = True

        for parent_id, r in sorted(state.regions.items()):
            for cp in r.get("complete_partitions", []):
                grp = cp["group"]
                expected_n = int(cp["expected_count"])
                members = state.partition_members(parent_id, grp)
                if len(members) != expected_n:
                    continue

                candidate_slices: set[tuple[str, str]] = set()
                for (c_rid, c_eid, c_bkey), c_rec in best_cells.items():
                    if c_rec["origin"] == "inferred_proxy_disaggregation":
                        continue
                    if c_rid == parent_id or c_rid in members:
                        candidate_slices.add((c_eid, c_bkey))

                for eid, bkey in sorted(candidate_slices):
                    if eid in non_additive:
                        continue
                    parent_cell = (parent_id, eid, bkey)
                    parent_rec = best_cells.get(parent_cell)
                    present_m: dict[str, dict[str, Any]] = {}
                    missing_m: list[str] = []
                    for mid in members:
                        mc = (mid, eid, bkey)
                        if mc in best_cells and best_cells[mc]["origin"] != "inferred_proxy_disaggregation":
                            present_m[mid] = best_cells[mc]
                        else:
                            missing_m.append(mid)

                    if len(missing_m) == 0 and len(present_m) == expected_n:
                        inputs = [present_m[mid] for mid in members]
                        derived_from_parent = any(
                            (inp.get("lineage") or {}).get("operation") == "inferred_geo_residual"
                            and (inp.get("lineage") or {}).get("parent_region_id") == parent_id
                            and (inp.get("lineage") or {}).get("partition_group") == grp
                            for inp in inputs
                        )
                        ends = [inp["clocks"]["counted_at_end"] for inp in inputs]
                        if _days_between(min(ends), max(ends)) <= max_spread and not derived_from_parent:
                            v_sum = sum(float(inp["value"]) for inp in inputs)
                            l_sum = sum(float(inp["uncertainty"]["low"]) for inp in inputs)
                            h_sum = sum(float(inp["uncertainty"]["high"]) for inp in inputs)
                            need_rollup = (
                                parent_rec is None
                                or (
                                    date.fromisoformat(min(ends))
                                    - date.fromisoformat(parent_rec["clocks"]["counted_at_end"])
                                ).days > 365
                            )
                            if need_rollup:
                                inf_id = f"inf_grollup_{parent_id}_{grp}_{eid}_{bkey or 'total'}".replace(":", "_").replace(".", "_").replace("&", "_").replace("=", "_")
                                rec = make_inferred_record(
                                    inf_id=inf_id,
                                    region_id=parent_id,
                                    entity_id=eid,
                                    breakdown=parse_breakdown_key(bkey),
                                    value=v_sum,
                                    low=l_sum,
                                    high=h_sum,
                                    mtype="inferred_geo_rollup",
                                    how_summary=(
                                        f"Rolled up {expected_n} complete-partition children "
                                        f"('{grp}') into {parent_id}."
                                    ),
                                    inputs=inputs,
                                    lineage={
                                        "operation": "inferred_geo_rollup",
                                        "partition_group": grp,
                                        "child_region_ids": members,
                                        "input_ids": [inp["id"] for inp in inputs],
                                        "formula": " + ".join(f"{mid}({present_m[mid]['value']:,.0f})" for mid in members),
                                    },
                                )
                                best_cells[parent_cell] = rec
                                parent_rec = rec
                                inferred_records.append(rec)
                                changed = True
                            elif parent_rec and (parent_rec.get("lineage") or {}).get("partition_group") != grp:
                                p_end = parent_rec["clocks"]["counted_at_end"]
                                gap = _days_between(max(ends), p_end)
                                if gap <= max_spread:
                                    p_val = float(parent_rec["value"])
                                    rel_diff = abs(v_sum - p_val) / max(1.0, p_val)
                                    overlap = _intervals_overlap(
                                        l_sum, h_sum,
                                        parent_rec["uncertainty"]["low"], parent_rec["uncertainty"]["high"]
                                    )
                                    if rel_diff <= tol or overlap:
                                        mark_corroborated(parent_rec)
                                        for inp in inputs:
                                            mark_corroborated(inp)
                                    # As for breakdowns: only children from the parent's own count,
                                    # the earliest as well as the latest counted near the parent.
                                    elif (max(gap, _days_between(min(ends), p_end)) <= sum_conflict_spread
                                          and _one_count([parent_rec] + inputs)):
                                        cell_has_conflict.add(parent_cell)
                                        add_conflict(
                                            "geo_partition_mismatch",
                                            f"{parent_id}_{grp}_{eid}_{bkey}",
                                            {
                                                "region_id": parent_id,
                                                "partition_group": grp,
                                                "entity_id": eid,
                                                "breakdown": parse_breakdown_key(bkey),
                                                "parent_value": p_val,
                                                "children_sum": v_sum,
                                                "relative_divergence": round(rel_diff, 4),
                                                "year": _year(parent_rec),
                                                "observation_ids": [parent_rec["id"]] + [inp["id"] for inp in inputs],
                                                "summary": (
                                                    f"Partition '{grp}' sum ({v_sum:,.0f}) diverges from "
                                                    f"{parent_id} {eid} ({p_val:,.0f}) by {rel_diff*100:.1f}%."
                                                ),
                                            },
                                        )

                    elif len(missing_m) == 1 and parent_rec is not None:
                        if (parent_rec.get("lineage") or {}).get("partition_group") == grp:
                            continue
                        miss_mid = missing_m[0]
                        known_inputs = [present_m[mid] for mid in members if mid in present_m]
                        all_dates = [parent_rec["clocks"]["counted_at_end"]] + [
                            inp["clocks"]["counted_at_end"] for inp in known_inputs
                        ]
                        if (_days_between(min(all_dates), max(all_dates)) <= residual_spread
                                and _one_count([parent_rec] + known_inputs)):
                            known_sum = sum(float(inp["value"]) for inp in known_inputs)
                            res_val = float(parent_rec["value"]) - known_sum
                            if res_val < 0:
                                cell_has_conflict.add(parent_cell)
                                add_conflict(
                                    "negative_geo_residual",
                                    f"{parent_id}_{grp}_{miss_mid}_{eid}_{bkey}",
                                    {
                                        "region_id": parent_id,
                                        "missing_child_id": miss_mid,
                                        "entity_id": eid,
                                        "parent_value": parent_rec["value"],
                                        "year": _year(parent_rec),
                                        "observation_ids": [parent_rec["id"]] + [inp["id"] for inp in known_inputs],
                                        "known_children_sum": known_sum,
                                        "summary": (
                                            f"Known children in '{grp}' ({known_sum:,.0f}) exceed "
                                            f"parent {parent_id} ({parent_rec['value']:,.0f})."
                                        ),
                                    },
                                )
                            else:
                                res_low = max(
                                    0.0,
                                    float(parent_rec["uncertainty"]["low"])
                                    - sum(float(inp["uncertainty"]["high"]) for inp in known_inputs),
                                )
                                res_high = max(
                                    res_val,
                                    float(parent_rec["uncertainty"]["high"])
                                    - sum(float(inp["uncertainty"]["low"]) for inp in known_inputs),
                                )
                                target_cell = (miss_mid, eid, bkey)
                                inf_id = f"inf_gres_{miss_mid}_{grp}_{eid}_{bkey or 'total'}".replace(":", "_").replace(".", "_").replace("&", "_").replace("=", "_")
                                rec = make_inferred_record(
                                    inf_id=inf_id,
                                    region_id=miss_mid,
                                    entity_id=eid,
                                    breakdown=parse_breakdown_key(bkey),
                                    value=res_val,
                                    low=res_low,
                                    high=res_high,
                                    mtype="inferred_geo_residual",
                                    how_summary=(
                                        f"Subtracted {expected_n - 1} sibling region(s) in '{grp}' from "
                                        f"{parent_id} to infer {miss_mid}."
                                    ),
                                    inputs=[parent_rec] + known_inputs,
                                    lineage={
                                        "operation": "inferred_geo_residual",
                                        "parent_region_id": parent_id,
                                        "partition_group": grp,
                                        "inferred_region_id": miss_mid,
                                        "input_ids": [parent_rec["id"]] + [inp["id"] for inp in known_inputs],
                                        "formula": (
                                            f"{parent_id}({parent_rec['value']:,.0f}) - ("
                                            + " + ".join(f"{inp['region_id']}({inp['value']:,.0f})" for inp in known_inputs)
                                            + ")"
                                        ),
                                    },
                                )
                                best_cells[target_cell] = rec
                                inferred_records.append(rec)
                                changed = True

        if not changed:
            break

    for parent_id, r in sorted(state.regions.items()):
        for cp in r.get("complete_partitions", []):
            grp = cp["group"]
            members = state.partition_members(parent_id, grp)
            if not members or len(members) == int(cp["expected_count"]):
                continue
            for eid in sorted(state.entities):
                if eid in non_additive:
                    continue
                p_rec = best_cells.get((parent_id, eid, ""))
                if not p_rec:
                    continue
                m_recs = [
                    best_cells[(mid, eid, "")]
                    for mid in members
                    if (mid, eid, "") in best_cells
                    and _days_between(best_cells[(mid, eid, "")]["clocks"]["counted_at_end"], p_rec["clocks"]["counted_at_end"]) <= max_spread
                ]
                if m_recs:
                    low_sum = sum(float(mr["uncertainty"]["low"]) for mr in m_recs)
                    if low_sum > float(p_rec["uncertainty"]["high"]) * (1.0 + tol):
                        add_conflict(
                            "partial_partition_exceeds_parent",
                            f"{parent_id}_{grp}_{eid}",
                            {
                                "region_id": parent_id,
                                "partition_group": grp,
                                "entity_id": eid,
                                "parent_value": p_rec["value"],
                                "year": _year(p_rec),
                                "observation_ids": [p_rec["id"]],
                                "partial_children_sum": sum(float(mr["value"]) for mr in m_recs),
                                "summary": (
                                    f"Partial children in '{grp}' exceed parent {parent_id} for {eid}."
                                ),
                            },
                        )

    topo_regions = state.descendants_of("earth", include_self=True)
    for rid in topo_regions:
        r_level = state.regions[rid]["level"]
        ancestors = state.ancestors_of(rid)
        if not ancestors:
            continue

        for eid, ent in sorted(state.entities.items()):
            target_levels = ent.get("target_levels", [])
            if target_levels and r_level not in target_levels:
                continue
            cell = (rid, eid, "")
            if cell in best_cells or eid in non_additive:
                continue

            proxy_chain: list[str] = []
            curr_p = ent.get("proxy_entity_id")
            while curr_p and curr_p not in proxy_chain:
                proxy_chain.append(curr_p)
                curr_p = state.entities.get(curr_p, {}).get("proxy_entity_id")
            if not proxy_chain:
                continue

            chosen_anc: dict[str, Any] | None = None
            chosen_proxy_eid: str | None = None
            child_proxy_rec: dict[str, Any] | None = None
            anc_proxy_rec: dict[str, Any] | None = None

            for anc_id in ancestors:
                anc_cell_rec = best_cells.get((anc_id, eid, ""))
                if not anc_cell_rec or anc_cell_rec["origin"] == "inferred_proxy_disaggregation":
                    continue
                for p_eid in proxy_chain:
                    cp_rec = best_cells.get((rid, p_eid, ""))
                    ap_rec = best_cells.get((anc_id, p_eid, ""))
                    if (
                        cp_rec and ap_rec
                        and cp_rec["origin"] != "inferred_proxy_disaggregation"
                        and ap_rec["origin"] != "inferred_proxy_disaggregation"
                        and float(ap_rec["value"]) > 0
                    ):
                        share_test = float(cp_rec["value"]) / float(ap_rec["value"])
                        if 0.0 < share_test <= 1.0:
                            chosen_anc = anc_cell_rec
                            chosen_proxy_eid = p_eid
                            child_proxy_rec = cp_rec
                            anc_proxy_rec = ap_rec
                            break
                if chosen_anc:
                    break

            if chosen_anc and chosen_proxy_eid and child_proxy_rec and anc_proxy_rec:
                share = float(child_proxy_rec["value"]) / float(anc_proxy_rec["value"])
                est_val = round(float(chosen_anc["value"]) * share)
                est_low = max(0.0, round(float(chosen_anc["uncertainty"]["low"]) * share * (1.0 - proxy_margin)))
                est_high = max(float(est_val), round(float(chosen_anc["uncertainty"]["high"]) * share * (1.0 + proxy_margin)))
                inf_id = f"inf_proxy_{rid}_{eid}_via_{chosen_proxy_eid}".replace(":", "_").replace(".", "_")
                rec = make_inferred_record(
                    inf_id=inf_id,
                    region_id=rid,
                    entity_id=eid,
                    breakdown={},
                    value=est_val,
                    low=est_low,
                    high=est_high,
                    mtype="inferred_proxy_disaggregation",
                    how_summary=(
                        f"Disaggregated {chosen_anc['region_id']} {eid} ({chosen_anc['value']:,.0f}) "
                        f"to {rid} proportionally via '{chosen_proxy_eid}' share ({share*100:.3f}%)."
                    ),
                    inputs=[chosen_anc, child_proxy_rec, anc_proxy_rec],
                    lineage={
                        "operation": "inferred_proxy_disaggregation",
                        "ancestor_region_id": chosen_anc["region_id"],
                        "proxy_entity_id": chosen_proxy_eid,
                        "share_ratio": round(share, 8),
                        "input_ids": [chosen_anc["id"], child_proxy_rec["id"], anc_proxy_rec["id"]],
                        "formula": (
                            f"{chosen_anc['region_id']}.{eid}({chosen_anc['value']:,.0f}) * "
                            f"[{rid}.{chosen_proxy_eid}({child_proxy_rec['value']:,.0f}) / "
                            f"{chosen_anc['region_id']}.{chosen_proxy_eid}({anc_proxy_rec['value']:,.0f})]"
                        ),
                    },
                )
                best_cells[cell] = rec
                inferred_records.append(rec)

    reconciled_cells: list[dict[str, Any]] = []
    for cell_key in sorted(best_cells):
        rid, eid, bkey = cell_key
        best = best_cells[cell_key]
        # Observations are scored in place, so the history holds the scored records themselves.
        hist = cell_history.get(cell_key) or []
        reconciled_cells.append({
            "cell_id": f"{rid}::{eid}::{bkey or 'total'}",
            "region_id": rid,
            "region_name": state.regions[rid]["name"],
            "region_level": state.regions[rid]["level"],
            "entity_id": eid,
            "entity_name": state.entities[eid]["name"],
            "unit": state.entities[eid]["unit"],
            "breakdown": parse_breakdown_key(bkey),
            "breakdown_key": bkey,
            "has_conflict": cell_key in cell_has_conflict,
            "best": best,
            "direct_observation_count": len(hist),
            "history": hist,
        })

    result = {
        "as_of": as_of_date,
        "summary": {
            "total_reconciled_cells": len(reconciled_cells),
            "direct_cells": sum(1 for c in reconciled_cells if not c["best"]["is_inferred"]),
            "inferred_cells": sum(1 for c in reconciled_cells if c["best"]["is_inferred"]),
            "inferred_by_type": {
                m: sum(1 for c in reconciled_cells if c["best"]["methodology"]["type"] == m)
                for m in (
                    "inferred_geo_rollup",
                    "inferred_breakdown_rollup",
                    "inferred_geo_residual",
                    "inferred_breakdown_residual",
                    "inferred_proxy_disaggregation",
                )
            },
            "raw_observations_scored": len(scored_raw),
            "conflicts_detected": len(conflicts),
        },
        "cells": reconciled_cells,
        "inferred": inferred_records,
        "conflicts": conflicts,
        "scored_observations": scored_raw,
    }

    if write_disk:
        derived_dir = state.root / "derived"
        derived_dir.mkdir(parents=True, exist_ok=True)
        # Streamed and compact: at 100k+ observations an indented one-shot dump needs gigabytes.
        with (derived_dir / "reconciled.json").open("w", encoding="utf-8") as f:
            dump_json_compact({"as_of": as_of_date, "summary": result["summary"], "cells": reconciled_cells}, f, depth=2)
            f.write("\n")
        for name, rows in (("inferred.jsonl", inferred_records), ("conflicts.jsonl", conflicts),
                           ("observations_scored.jsonl", scored_raw)):
            with (derived_dir / name).open("w", encoding="utf-8") as f:
                f.writelines(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)

    return result
