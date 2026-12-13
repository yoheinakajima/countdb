"""Kinds that do not add up across places (`additive: false`): reconcile makes no geographic sums for them.

Small made-up repository, as in test_conflict_rules: a country with two provinces (a complete partition)."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from countdb.loader import RepositoryState
from countdb.reconcile import reconcile_repository

REPO_ROOT = Path(__file__).resolve().parent.parent
POLICY = json.loads((REPO_ROOT / "policy" / "scoring_policy.json").read_text(encoding="utf-8"))

COUNTRY = "iso:XX"
PROVINCES = ("iso:XX-A", "iso:XX-B")


def obs(entity, oid, value, region, breakdown=None, end="2020-12-31", source="src_a"):
    return {
        "id": oid, "region_id": region, "entity_id": entity, "breakdown": breakdown or {}, "value": value,
        "uncertainty": {"low": value, "high": value, "precision": "exact"},
        "clocks": {"counted_at_start": end, "counted_at_end": end, "reported_at": end, "discovered_at": "2026-12-11"},
        "methodology": {"type": "administrative_registry", "how_summary": "Test figure."},
        "citation": {"source_id": source, "locator": "Table 1", "verbatim_excerpt": f"{value} counted"},
    }


def reconcile(observations, additive=True):
    """Entities: `test.thing` (additive or not, with a sex breakdown and `test.people` as its proxy) and `test.people`."""
    regions = {
        "earth": {"id": "earth", "name": "Earth", "level": "global"},
        COUNTRY: {"id": COUNTRY, "name": "Testland", "level": "country", "parent_id": "earth",
                  "complete_partitions": [{"group": "xx_provinces", "expected_count": len(PROVINCES)}]},
    }
    for rid in PROVINCES:
        regions[rid] = {"id": rid, "name": rid, "level": "admin1", "parent_id": COUNTRY,
                        "partition_memberships": [{"parent_id": COUNTRY, "group": "xx_provinces"}]}
    thing = {"id": "test.thing", "name": "Thing", "unit": "things", "refresh_cadence_days": 365,
             "proxy_entity_id": "test.people",
             "breakdown_dimensions": {"sex": {"buckets": ["female", "male"], "mutually_exclusive": True, "exhaustive": True}}}
    if not additive:
        thing["additive"] = False
    entities = {"test.thing": thing,
                "test.people": {"id": "test.people", "name": "People", "unit": "people", "refresh_cadence_days": 365}}
    sources = {"src_a": {"id": "src_a", "title": "src_a", "publisher": "Publisher", "authority_tier": "tier_1_official", "is_primary": True}}
    state = RepositoryState(root=REPO_ROOT, policy=json.loads(json.dumps(POLICY)), schemas={}, regions=regions,
                            entities=entities, sources=sources, observations={o["id"]: o for o in observations})
    return reconcile_repository(state, write_disk=False)


def inferred(result, mtype, entity="test.thing"):
    return [r for r in result["inferred"] if r["methodology"]["type"] == mtype and r["entity_id"] == entity]


class TestNonAdditive(unittest.TestCase):
    def children_only(self):
        return [obs("test.thing", "o_a", 300, PROVINCES[0]), obs("test.thing", "o_b", 700, PROVINCES[1])]

    def test_complete_partition_rolls_up_only_for_additive_kinds(self) -> None:
        rolled = inferred(reconcile(self.children_only()), "inferred_geo_rollup")
        self.assertEqual([(r["region_id"], r["value"]) for r in rolled], [(COUNTRY, 1000.0)])
        self.assertEqual(inferred(reconcile(self.children_only(), additive=False), "inferred_geo_rollup"), [])

    def test_missing_child_is_inferred_only_for_additive_kinds(self) -> None:
        figures = [obs("test.thing", "o_p", 1000, COUNTRY), obs("test.thing", "o_a", 300, PROVINCES[0])]
        residual = inferred(reconcile(figures), "inferred_geo_residual")
        self.assertEqual([(r["region_id"], r["value"]) for r in residual], [(PROVINCES[1], 700.0)])
        self.assertEqual(inferred(reconcile(figures, additive=False), "inferred_geo_residual"), [])

    def test_geographic_sum_checks_are_skipped_for_non_additive_kinds(self) -> None:
        # Children of 600 + 700 against a parent of 1000: a conflict for an additive kind, none for a species count.
        figures = [obs("test.thing", "o_p", 1000, COUNTRY), obs("test.thing", "o_a", 600, PROVINCES[0]),
                   obs("test.thing", "o_b", 700, PROVINCES[1])]
        kinds = lambda res: {c["type"] for c in res["conflicts"]}
        self.assertIn("geo_partition_mismatch", kinds(reconcile(figures)))
        self.assertEqual(kinds(reconcile(figures, additive=False)), set())
        # A residual that would be negative: one province alone above the parent.
        over = [obs("test.thing", "o_p", 1000, COUNTRY), obs("test.thing", "o_a", 1200, PROVINCES[0])]
        self.assertIn("negative_geo_residual", kinds(reconcile(over)))
        self.assertEqual(kinds(reconcile(over, additive=False)), set())

    def test_proxy_disaggregation_is_skipped_for_non_additive_kinds(self) -> None:
        figures = [obs("test.thing", "o_p", 1000, COUNTRY), obs("test.people", "p_p", 100, COUNTRY),
                   obs("test.people", "p_a", 30, PROVINCES[0])]
        split = inferred(reconcile(figures), "inferred_proxy_disaggregation")
        self.assertIn(PROVINCES[0], [r["region_id"] for r in split])
        self.assertEqual(inferred(reconcile(figures, additive=False), "inferred_proxy_disaggregation"), [])

    def test_breakdown_rollup_within_one_place_is_unaffected(self) -> None:
        figures = [obs("test.thing", "o_f", 400, COUNTRY, {"sex": "female"}), obs("test.thing", "o_m", 600, COUNTRY, {"sex": "male"})]
        for additive in (True, False):
            rolled = inferred(reconcile(figures, additive=additive), "inferred_breakdown_rollup")
            self.assertEqual([r["value"] for r in rolled], [1000.0], additive)


if __name__ == "__main__":
    unittest.main()
