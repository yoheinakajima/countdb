"""Transparent 5-factor source & observation scoring engine (0-100) with freshness decay."""

from __future__ import annotations

from datetime import date
from typing import Any

from countdb.loader import RepositoryState


def compute_precision_points(obs: dict[str, Any], max_pts: float = 10.0) -> float:
    unc = obs.get("uncertainty", {})
    prec = unc.get("precision", "range_estimate")
    val = float(obs.get("value", 0))
    low = float(unc.get("low", val))
    high = float(unc.get("high", val))

    base_map = {
        "exact": 1.00,
        "rounded_hundreds": 0.92,
        "rounded_thousands": 0.86,
        "confidence_interval_95": 0.85,
        "rounded_millions": 0.75,
        "range_estimate": 0.65,
    }
    ratio = base_map.get(prec, 0.60)
    if val > 0 and high > low:
        rel_half_width = (high - low) / (2.0 * val)
        width_factor = max(0.35, 1.0 - min(0.65, rel_half_width * 1.5))
        ratio = min(ratio, width_factor + 0.15)
    return round(max_pts * min(1.0, ratio), 2)


def compute_verifiability_points(
    obs: dict[str, Any],
    source: dict[str, Any] | None,
    max_pts: float = 15.0,
) -> float:
    if not source:
        return 0.0
    pts = 0.0
    if source.get("is_primary"):
        pts += 7.0
    elif source.get("cites_source_id"):
        pts += 3.5
    else:
        pts += 1.5

    cit = obs.get("citation", {})
    # A loader that left the texts in the ledger (lazy_texts) keeps the quote's length, capped at 20,
    # and whether there is a locator.
    quote_len = cit.get("_quote_len")
    if quote_len is None:
        quote_len = len(cit.get("verbatim_excerpt", ""))
    if quote_len >= 20:
        pts += 4.0
    elif quote_len >= 10:
        pts += 2.5

    if cit["_has_locator"] if "_has_locator" in cit else cit.get("locator"):
        pts += 2.0

    if source.get("archive_url") or source.get("doi"):
        pts += 2.0
    elif source.get("url"):
        pts += 1.0

    return round(min(max_pts, pts), 2)


def compute_freshness_factor(
    counted_at_end: str,
    refresh_cadence_days: int,
    as_of_str: str,
) -> tuple[float, int, bool]:
    as_of = date.fromisoformat(as_of_str)
    c_end = date.fromisoformat(counted_at_end)
    age_days = max(0, (as_of - c_end).days)
    is_stale = age_days > refresh_cadence_days
    if not is_stale:
        return 1.0, age_days, False
    over_days = age_days - refresh_cadence_days
    half_life = max(365.0, refresh_cadence_days * 2.5)
    decay = 0.5 ** (over_days / half_life)
    factor = round(max(0.35, min(1.0, decay)), 4)
    return factor, age_days, True


def score_observation(
    state: RepositoryState,
    obs: dict[str, Any],
    as_of: str | None = None,
    corroboration_state: str = "neutral",
) -> dict[str, Any]:
    policy = state.policy
    as_of_date = as_of or policy.get("as_of_default", "2026-12-11")
    weights = policy["score_weights"]

    entity = state.entities[obs["entity_id"]]
    mtype = obs["methodology"]["type"]
    m_cfg = policy["methodology_types"][mtype]
    methodology_pts = round(weights["methodology_max"] * float(m_cfg["rigor"]), 2)

    cit = obs.get("citation")
    source = state.sources.get(cit["source_id"]) if cit and cit.get("source_id") else None

    if source:
        tier_key = source["authority_tier"]
        auth_weight = float(policy["authority_tiers"][tier_key]["weight"])
        authority_pts = round(weights["authority_max"] * auth_weight, 2)
        verifiability_pts = compute_verifiability_points(obs, source, weights["verifiability_max"])
    else:
        authority_pts = round(float(obs.get("_inherited_authority_pts", weights["authority_max"] * 0.75)), 2)
        verifiability_pts = round(float(obs.get("_inherited_verifiability_pts", weights["verifiability_max"] * 0.75)), 2)

    precision_pts = compute_precision_points(obs, weights["precision_max"])

    corr_max = float(weights["corroboration_max"])
    if corroboration_state == "corroborated":
        corroboration_pts = corr_max
    elif corroboration_state == "conflicted":
        corroboration_pts = round(corr_max * 0.20, 2)
    else:
        corroboration_pts = round(corr_max * 0.67, 2)

    intrinsic = round(
        authority_pts + methodology_pts + verifiability_pts + precision_pts + corroboration_pts,
        2,
    )

    freshness_factor, age_days, is_stale = compute_freshness_factor(
        obs["clocks"]["counted_at_end"],
        int(entity["refresh_cadence_days"]),
        as_of_date,
    )

    discount = 1.0
    if mtype == "inferred_proxy_disaggregation":
        discount = float(policy["reconciliation"].get("proxy_score_discount", 0.62))

    effective = round(intrinsic * freshness_factor * discount, 2)

    return {
        "authority_pts": authority_pts,
        "methodology_pts": methodology_pts,
        "verifiability_pts": verifiability_pts,
        "precision_pts": precision_pts,
        "corroboration_pts": corroboration_pts,
        "corroboration_status": corroboration_state,
        "intrinsic_score": intrinsic,
        "freshness_factor": freshness_factor,
        "age_days": age_days,
        "is_stale": is_stale,
        "inference_discount": discount,
        "effective_score": effective,
    }
