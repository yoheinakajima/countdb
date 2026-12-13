"""Sense check: figures far from what the rest of the ledger leads one to expect.

Three rules, each cheap and each aimed at a kind of mistake the transcription checks cannot see,
because the figure was copied faithfully from a publisher who got it wrong, or from the wrong
column of the right table:

- size: across the places of one level (countries, states, counties...), a kind's latest figures
  are fitted against population on a log scale, robustly (median slope of sampled pairs, median
  intercept), less each country's own median offset where the level pools several countries (cars
  per person differ by country, not by province). A figure many typical errors and at least
  `size_min_factor` times away from its fit is flagged. Only kinds that population predicts well
  are tested (typical error at most `size_max_mad` on a log10 scale): livestock by county or
  palaces by province follow land and history, not people. Crowdsourced tallies (mapping effort),
  kinds that are not additive, and kinds near zero by nature in many places
  (`skip_size_prefixes`, such as people without basic water) are left out, as are kinds that follow
  land below country level (`land_kind_prefixes`: farms, herds, nature) until regions carry land
  area. Below country level, a kind where more than `size_max_flag_share` of places would be
  flagged is concentrated, not wrong, and is skipped too (among countries, many odd figures in one
  kind are more often a publisher's systematic slip, so they stay listed); so are flags where both figure and expectation are under
  `size_min_magnitude` (one veteran where twenty were expected is noise, not news), and figures
  more than `size_max_year_gap` years from the population they are compared with.
- jump: within one source's series for one cell, a figure `jump_factor` times above or below the
  median of up to two neighbours on each side, when those neighbours agree with one another. Steady
  growth, however fast, is not a jump.
- twin: two figures from the same source for the same cell in the same year, `twin_factor` times
  apart. The one further from the size fit is the suspect when there is a fit.

A flagged figure is reviewed in data/reviews/ (see loader.REVIEW_VERDICTS): real and definition keep
it; source_error and ingestion_error withdraw it from reconciliation, so it is never shown or summed,
while the append-only ledger keeps it. Settings come from the policy's `sense_check` section.
"""

from __future__ import annotations

import math
import statistics
from typing import Any, Iterable

from countdb.loader import RepositoryState, canonical_breakdown_key

DEFAULTS: dict[str, Any] = {
    "population_entity": "human",
    "min_places": 40,
    "fit_sample": 300,
    "size_min_mads": 6.0,
    "size_min_factor": 30.0,
    "size_max_mad": 0.5,
    "size_skip_methods": ["crowdsourced_audit"],
    "country_effect_min_places": 5,
    "size_max_flag_share": 0.02,
    "size_min_magnitude": 1000.0,
    "size_max_year_gap": 15,
    "land_kind_prefixes": ["animal.", "machine.tractor", "machine.harvester", "machine.milking",
                           "economy.farm", "human.farm_producer", "biosphere.", "geo.", "gn."],
    "skip_size_prefixes": ["human.without_"],
    "jump_factor": 100.0,
    "jump_neighbour_spread": 10.0,
    "jump_min_points": 4,
    "twin_factor": 30.0,
}


def settings(state: RepositoryState) -> dict[str, Any]:
    merged = dict(DEFAULTS)
    merged.update(state.policy.get("sense_check") or {})
    return merged


def _number(v: Any) -> float | None:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    f = float(v)
    return f if math.isfinite(f) else None


def _robust_fit(xs: list[float], ys: list[float], sample: int) -> tuple[float, float, float] | None:
    """(intercept, slope, median absolute residual) of y on x, robust to the outliers it hunts."""
    order = sorted(range(len(xs)), key=lambda i: (xs[i], ys[i]))
    if len(order) > sample:
        step = (len(order) - 1) / (sample - 1)
        order = [order[round(k * step)] for k in range(sample)]
    slopes = [
        (ys[j] - ys[i]) / (xs[j] - xs[i])
        for n, i in enumerate(order) for j in order[n + 1:]
        if abs(xs[j] - xs[i]) > 0.3
    ]
    if len(slopes) < 10:
        return None
    b = statistics.median(slopes)
    a = statistics.median(y - b * x for x, y in zip(xs, ys))
    mad = statistics.median(abs(y - (a + b * x)) for x, y in zip(xs, ys))
    return a, b, max(mad, 0.05)


def check_sense(state: RepositoryState, only_files: Iterable[str] | None = None) -> dict[str, Any]:
    """Flags for the observations in state (superseded ones aside; withdrawn ones are still checked,
    so their reviews show). only_files: ledger files (as in an observation's _ledger_file) to report
    on, for checking a new batch against everything else; every figure still informs the fits."""
    cfg = settings(state)
    pop_eid = cfg["population_entity"]
    skip_prefixes = tuple(cfg["skip_size_prefixes"])
    skip_methods = set(cfg["size_skip_methods"])
    land_prefixes = tuple(cfg["land_kind_prefixes"])

    # One pass: each source's series per cell, and the latest total figure per place and kind.
    series: dict[tuple[str, str, str, str], list[tuple[str, float, str]]] = {}
    latest: dict[tuple[str, str], tuple[str, str, float]] = {}
    files: dict[str, str] = {}
    for oid, obs in state.observations.items():
        if oid in state.superseded_by:
            continue
        v = _number(obs.get("value"))
        clocks = obs.get("clocks") or {}
        end = clocks.get("counted_at_end")
        if v is None or not end:
            continue
        rid, eid = obs.get("region_id"), obs.get("entity_id")
        bkey = canonical_breakdown_key(obs.get("breakdown"))
        src = (obs.get("citation") or {}).get("source_id") or ""
        series.setdefault((rid, eid, bkey, src), []).append((end, v, oid))
        files[oid] = obs.get("_ledger_file") or ""
        if not bkey and v > 0 and (obs.get("methodology") or {}).get("type") not in skip_methods:
            prev = latest.get((rid, eid))
            if prev is None or (end, oid) > (prev[0], prev[1]):
                latest[(rid, eid)] = (end, oid, v)

    def level(rid: str) -> str | None:
        return (state.regions.get(rid) or {}).get("level")

    country_cache: dict[str, str | None] = {}

    def country_of(rid: str) -> str | None:
        if rid not in country_cache:
            reg, seen, found = state.regions.get(rid), set(), None
            while reg is not None and reg.get("id") not in seen:
                seen.add(reg.get("id"))
                if reg.get("level") == "country":
                    found = reg.get("id")
                    break
                reg = state.regions.get(reg.get("parent_id"))
            country_cache[rid] = found
        return country_cache[rid]

    population = {rid: v for (rid, eid), (_, _, v) in latest.items() if eid == pop_eid}
    pop_year = {rid: int(end[:4]) for (rid, eid), (end, _, _) in latest.items() if eid == pop_eid}
    flags: list[dict[str, Any]] = []

    def flag(rule: str, suspect: str | None, ids: list[str], rid: str, eid: str, bkey: str, src: str,
             end: str, value: float, expected: float | None, score: float) -> None:
        flags.append({
            "rule": rule,
            "observation_id": suspect,
            "observation_ids": ids,
            "region_id": rid,
            "entity_id": eid,
            "breakdown": bkey,
            "source_id": src,
            "counted_at_end": end,
            "value": value,
            "expected": None if expected is None else round(expected, 3),
            "factor": None if not expected else round(value / expected, 6),
            "score": round(score, 2),
        })

    # ---- size ----
    groups: dict[tuple[str, str], list[tuple[str, float, float, str, str]]] = {}
    for (rid, eid), (end, oid, v) in latest.items():
        if eid == pop_eid or rid not in population or eid.startswith(skip_prefixes):
            continue
        if eid.startswith(land_prefixes) and level(rid) != "country":
            continue
        if abs(pop_year[rid] - int(end[:4])) > cfg["size_max_year_gap"]:
            continue  # a 1974 school count says nothing against today's population
        if (state.entities.get(eid) or {}).get("additive") is False:
            continue
        lvl = level(rid)
        if lvl is None:
            continue
        groups.setdefault((lvl, eid), []).append((rid, math.log10(population[rid]), math.log10(v), oid, end))
    models: dict[tuple[str, str], tuple[float, float, float]] = {}
    offsets: dict[tuple[str, str], dict[str | None, float]] = {}
    min_log = math.log10(cfg["size_min_factor"])
    for key in sorted(groups):
        rows = groups[key]
        if len(rows) < cfg["min_places"]:
            continue
        fit = _robust_fit([r[1] for r in rows], [r[2] for r in rows], cfg["fit_sample"])
        if fit is None:
            continue
        a, b, _ = fit
        res = {r[0]: r[2] - (a + b * r[1]) for r in rows}
        offset: dict[str | None, float] = {}
        if key[0] != "country":
            by_country: dict[str | None, list[float]] = {}
            for rid in res:
                by_country.setdefault(country_of(rid), []).append(res[rid])
            offset = {c: statistics.median(v) for c, v in by_country.items()
                      if c is not None and len(v) >= cfg["country_effect_min_places"]}
        res = {rid: e - offset.get(country_of(rid), 0.0) for rid, e in res.items()}
        mad = max(statistics.median(abs(e) for e in res.values()), 0.05)
        if mad > cfg["size_max_mad"]:
            continue  # population does not predict this kind well enough here to call a figure odd
        models[key] = (a, b, mad)
        offsets[key] = offset
        odd = []
        for rid, x, y, oid, end in rows:
            e = res[rid]
            exp = 10 ** (a + b * x + offset.get(country_of(rid), 0.0))
            if (abs(e) >= min_log and abs(e) / mad >= cfg["size_min_mads"]
                    and max(10 ** y, exp) >= cfg["size_min_magnitude"]):
                odd.append((rid, oid, end, 10 ** y, exp, abs(e) / mad))
        if key[0] != "country" and len(odd) > max(3, cfg["size_max_flag_share"] * len(rows)):
            continue  # many places far from the fit: the kind is concentrated, not wrong
        for rid, oid, end, value, exp, score in odd:
            src = (state.observations[oid].get("citation") or {}).get("source_id") or ""
            flag("size", oid, [oid], rid, key[1], "", src, end, value, exp, score)

    def expected_for(rid: str, eid: str, bkey: str) -> float | None:
        key = (level(rid), eid)
        m = models.get(key) if not bkey else None
        if m is None or rid not in population:
            return None
        return 10 ** (m[0] + m[1] * math.log10(population[rid]) + offsets[key].get(country_of(rid), 0.0))

    # ---- jump and twin ----
    jump_log = math.log10(cfg["jump_factor"])
    twin_log = math.log10(cfg["twin_factor"])
    for (rid, eid, bkey, src) in sorted(series, key=lambda k: (k[0] or "", k[1] or "", k[2], k[3])):
        pts = series[(rid, eid, bkey, src)]
        if len(pts) < 2:
            continue
        pts.sort()
        if len(pts) >= cfg["jump_min_points"]:
            for i, (end, v, oid) in enumerate(pts):
                near = [p for p in pts[max(0, i - 2):i] + pts[i + 1:i + 3] if p[1] > 0]
                if v <= 0 or len(near) < 2:
                    continue
                vals = [p[1] for p in near]
                if max(vals) / min(vals) > cfg["jump_neighbour_spread"]:
                    continue
                m = statistics.median(vals)
                r = math.log10(v / m)
                if abs(r) >= jump_log:
                    flag("jump", oid, [oid] + [p[2] for p in near], rid, eid, bkey, src, end, v, m, abs(r))
        by_year: dict[str, list[tuple[str, float, str]]] = {}
        for p in pts:
            if p[1] > 0:
                by_year.setdefault(p[0][:4], []).append(p)
        for year in sorted(by_year):
            same = by_year[year]
            if len(same) < 2:
                continue
            lo = min(same, key=lambda p: (p[1], p[2]))
            hi = max(same, key=lambda p: (p[1], p[2]))
            gap = math.log10(hi[1] / lo[1])
            if gap < twin_log:
                continue
            exp = expected_for(rid, eid, bkey)
            if exp:
                suspect, other = sorted((lo, hi), key=lambda p: -abs(math.log10(p[1] / exp)))
            else:
                suspect, other = lo, hi
            flag("twin", suspect[2] if exp else None, [lo[2], hi[2]], rid, eid, bkey, src,
                 suspect[0], suspect[1], other[1], gap)

    # ---- reviews, selection, order ----
    wanted = None if only_files is None else {f.replace("\\", "/") for f in only_files}
    out: list[dict[str, Any]] = []
    for f in flags:
        f["ledger_files"] = sorted({files.get(i, "") for i in f["observation_ids"]})
        if wanted is not None and not wanted.intersection(f["ledger_files"]):
            continue
        reviewed = [state.reviews[i] for i in ([f["observation_id"]] if f["observation_id"] else f["observation_ids"])
                    if i in state.reviews]
        f["verdict"] = reviewed[0]["verdict"] if reviewed else None
        f["review_note"] = reviewed[0]["note"] if reviewed else None
        out.append(f)
    out.sort(key=lambda f: (f["verdict"] is not None, -f["score"], f["rule"], f["observation_ids"]))
    by_rule: dict[str, int] = {}
    for f in out:
        by_rule[f["rule"]] = by_rule.get(f["rule"], 0) + 1
    summary = {
        "flags": len(out),
        "open": sum(1 for f in out if f["verdict"] is None),
        "reviewed": sum(1 for f in out if f["verdict"] is not None),
        "by_rule": dict(sorted(by_rule.items())),
        "withdrawn_observations": len(state.withdrawn),
        "size_models": len(models),
    }
    return {"summary": summary, "flags": out}
