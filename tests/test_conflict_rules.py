"""Conflict rules of reconcile on a small made-up repository: which figures are compared at all.

These run on a handful of hand-written observations (no ledger), so each takes milliseconds."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from countdb.loader import RepositoryState
from countdb.reconcile import reconcile_repository

REPO_ROOT = Path(__file__).resolve().parent.parent
POLICY = json.loads((REPO_ROOT / "policy" / "scoring_policy.json").read_text(encoding="utf-8"))

ENTITY = "test.widget"
COUNTRY = "iso:XX"
PROVINCES = ("iso:XX-A", "iso:XX-B")


def obs(oid, source, end, value, region=COUNTRY, breakdown=None):
    return {
        "id": oid,
        "region_id": region,
        "entity_id": ENTITY,
        "breakdown": breakdown or {},
        "value": value,
        "uncertainty": {"low": value, "high": value, "precision": "exact"},
        "clocks": {"counted_at_start": end, "counted_at_end": end, "reported_at": end, "discovered_at": "2026-12-11"},
        "methodology": {"type": "administrative_registry", "how_summary": "Test figure."},
        "citation": {"source_id": source, "locator": "Table 1", "verbatim_excerpt": f"{value} widgets counted"},
    }


def reconcile(observations, publishers=None):
    """Reconciles the observations in a country with two provinces (a complete partition) and one
    kind of thing with an exhaustive colour breakdown. publishers maps source ids to the source
    registry's publisher field; sources not named get a publisher of their own."""
    publishers = publishers or {}
    regions = {
        "earth": {"id": "earth", "name": "Earth", "level": "global"},
        COUNTRY: {"id": COUNTRY, "name": "Testland", "level": "country", "parent_id": "earth",
                  "complete_partitions": [{"group": "xx_provinces", "expected_count": len(PROVINCES)}]},
    }
    for rid in PROVINCES:
        regions[rid] = {"id": rid, "name": rid, "level": "admin1", "parent_id": COUNTRY,
                        "partition_memberships": [{"parent_id": COUNTRY, "group": "xx_provinces"}]}
    entities = {ENTITY: {
        "id": ENTITY, "name": "Widget", "unit": "widgets", "refresh_cadence_days": 365,
        "breakdown_dimensions": {"colour": {"buckets": ["red", "blue"], "mutually_exclusive": True, "exhaustive": True}},
    }}
    sources = {}
    for o in observations:
        sid = o["citation"]["source_id"]
        sources[sid] = {"id": sid, "title": sid, "publisher": publishers.get(sid, f"Publisher of {sid}"),
                        "authority_tier": "tier_1_official", "is_primary": True}
    state = RepositoryState(root=REPO_ROOT, policy=json.loads(json.dumps(POLICY)), schemas={},
                            regions=regions, entities=entities, sources=sources,
                            observations={o["id"]: o for o in observations})
    return reconcile_repository(state, write_disk=False)


def conflicts(observations, publishers=None, kind=None):
    found = reconcile(observations, publishers)["conflicts"]
    return [c for c in found if kind is None or c["type"] == kind]


class TestConflictRules(unittest.TestCase):
    def test_one_source_two_close_figures_compared_three_are_a_series(self) -> None:
        # Kept as before: a source's only two figures under 300 days apart are compared ...
        two = [obs("o1", "src_a", "2024-01-01", 1000), obs("o2", "src_a", "2024-10-01", 1500)]
        self.assertEqual(len(conflicts(two)), 1)
        # ... but three or more dated figures are its time series.
        self.assertEqual(conflicts(two + [obs("o3", "src_a", "2024-12-01", 1500)]), [])

    def test_cross_source_figures_compared_only_within_90_days(self) -> None:
        base = obs("o_a", "src_a", "2020-07-01", 1000)
        # 90 days apart: one count against another of the same period.
        self.assertEqual(len(conflicts([base, obs("o_b", "src_b", "2020-09-29", 1200)])), 1)
        # 91 days or a year apart: growth in between is not a disagreement.
        self.assertEqual(conflicts([base, obs("o_b", "src_b", "2020-09-30", 1200)]), [])
        self.assertEqual(conflicts([base, obs("o_b", "src_b", "2021-07-01", 1080)]), [])
        # A figure for a year the other series skips has nothing of its period to be set against.
        series = [obs(f"o_a{y}", "src_a", f"{y}-07-01", 1000 + 80 * (y - 2018)) for y in (2018, 2019, 2021, 2022)]
        self.assertEqual(conflicts(series + [obs("o_b2020", "src_b", "2020-07-01", 5000)]), [])

    def test_releases_of_one_publisher_are_one_series(self) -> None:
        pubs = {"src_2024": "Example  Statistics Office", "src_2025": " example statistics OFFICE"}
        # Two releases a month apart, 20% different: the later release's figure is the series' next value.
        later = [obs("o_24", "src_2024", "2023-12-31", 1000), obs("o_25", "src_2025", "2024-01-31", 1200)]
        self.assertEqual(conflicts(later, pubs), [])
        # Two different publishers for the same pair of dates do disagree.
        self.assertEqual(len(conflicts(later, {"src_2024": "One office", "src_2025": "Another office"})), 1)
        # The same publisher's two releases for the same date are still compared (a revision).
        revised = [obs("o_24", "src_2024", "2023-12-31", 1000), obs("o_25", "src_2025", "2023-12-31", 1200)]
        self.assertEqual(len(conflicts(revised, pubs)), 1)

    def test_breakdown_sum_mismatch_needs_one_count(self) -> None:
        total = obs("o_t", "src_a", "2020-12-31", 1000)

        def parts(source, red_end="2020-12-31", blue_end="2020-12-31"):
            return [obs("o_red", source, red_end, 300, breakdown={"colour": "red"}),
                    obs("o_blue", source, blue_end, 300, breakdown={"colour": "blue"})]

        kind = "breakdown_sum_mismatch"
        # The total's own parts that fall short of it: the parts and total are one count that disagrees.
        self.assertEqual(len(conflicts([total] + parts("src_a"), kind=kind)), 1)
        # Another source's parts under the total: two counts, the gap is not a conflict.
        self.assertEqual(conflicts([total] + parts("src_b"), kind=kind), [])
        # One source's parts from different years: the latest bucket matches the total's date but the
        # earliest is a year off, so the sum mixes periods.
        self.assertEqual(conflicts([total] + parts("src_a", blue_end="2019-12-31"), kind=kind), [])

    def test_geo_partition_mismatch_needs_one_count(self) -> None:
        parent = obs("o_p", "src_a", "2020-12-31", 1000)

        def children(source, b_end="2020-12-31"):
            return [obs("o_ca", source, "2020-12-31", 300, region=PROVINCES[0]),
                    obs("o_cb", source, b_end, 300, region=PROVINCES[1])]

        kind = "geo_partition_mismatch"
        self.assertEqual(len(conflicts([parent] + children("src_a"), kind=kind)), 1)
        self.assertEqual(conflicts([parent] + children("src_b"), kind=kind), [])
        self.assertEqual(conflicts([parent] + children("src_a", b_end="2019-12-31"), kind=kind), [])

    def test_divergence_skips_zeros_and_small_counts(self) -> None:
        def pair(v1, v2):
            return [obs("o_a", "src_a", "2020-12-31", v1), obs("o_b", "src_b", "2020-12-31", v2)]

        # A zero is more likely a missing figure than a count 179,328 short.
        self.assertEqual(conflicts(pair(0, 179328)), [])
        self.assertEqual(conflicts(pair(179328, 0)), [])
        # Both under 100: a handful more or fewer is not a meaningful percentage.
        self.assertEqual(conflicts(pair(40, 90)), [])
        # One of them 100 or more: compared as before.
        self.assertEqual(len(conflicts(pair(60, 100))), 1)
        # Small counts that agree still corroborate each other.
        scored = {o["id"]: o for o in reconcile(pair(40, 40))["scored_observations"]}
        self.assertEqual(scored["o_a"]["score"]["corroboration_status"], "corroborated")


if __name__ == "__main__":
    unittest.main()
