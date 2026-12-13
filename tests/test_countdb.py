"""End-to-end unit and integration tests for CountDB."""

from __future__ import annotations

import contextlib
import copy
import os
import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from countdb.build_site import FRONTIER_TASK_LIMIT, build_site_bundle
from countdb.cli import main as cli_main
from countdb.embed import CONCEPT_DIM, build_entity_embeddings, embed_text, search_entities
from countdb.loader import load_repository
from countdb.planner import generate_frontier
from countdb.query import query_cells
from countdb.reconcile import reconcile_repository
from countdb.scoring import score_observation
from countdb.validate import SchemaChecker, validate_repository

REPO_ROOT = Path(__file__).resolve().parent.parent
# The four changesets of the original import. The value tests below check exact figures
# computed from them, so they run on these observations only (with today's registries):
# new data elsewhere in the ledger can't change the numbers they expect.
SEED_LEDGER_PREFIX = "ledger/2026/2026-12-10-"


def load_seed():
    """The repository with today's registries but only the seed changesets' observations (and
    their raw files, so validate_repository can schema-check modified copies). Loading only
    these keeps the tests' memory flat however large the ledger grows."""
    return load_repository(REPO_ROOT, keep_observations=lambda rel: rel.startswith(SEED_LEDGER_PREFIX))


class TestCountDB(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        # The whole ledger is validated the lean way `countdb validate` does it (schemas checked as
        # each file is read, one copy of each observation) and only its sizes are kept.
        # `make all` and CI validate the whole ledger in the step before the tests and say so with
        # COUNTDB_LEDGER_VALIDATED=1; validating it again here only doubled the time a run takes.
        cls.report = cls.full_sizes = None
        if os.environ.get("COUNTDB_LEDGER_VALIDATED") != "1":
            checker = SchemaChecker(REPO_ROOT)
            full = load_repository(REPO_ROOT, keep_raw=False, check_file=checker)
            cls.report = validate_repository(full, schema_checker=checker)
            cls.full_sizes = {"regions": len(full.regions), "entities": len(full.entities),
                              "observations": len(full.observations)}
            del full
        cls.state = load_seed()
        cls.emb = build_entity_embeddings(cls.state, write_disk=False)
        cls.rec = reconcile_repository(cls.state, write_disk=False)
        # With only the seed observations every registered kind is missing almost everywhere (close to
        # a million tasks): keep the first ones in queue order, as the site build does.
        cls.plan = generate_frontier(cls.state, reconciled=cls.rec, write_disk=False, keep_tasks=FRONTIER_TASK_LIMIT)

    def test_01_repository_validates_cleanly(self) -> None:
        if self.report is None:  # the whole ledger was validated before the tests; check the seed
            seed_report = validate_repository(self.state)
            self.assertTrue(seed_report.ok, f"Validation errors: {seed_report.errors}")
            self.assertGreaterEqual(len(self.state.regions), 20)
            self.assertGreaterEqual(len(self.state.entities), 10)
            self.assertGreaterEqual(len(self.state.observations), 30)
            return
        self.assertTrue(self.report.ok, f"Validation errors: {self.report.errors}")
        self.assertGreaterEqual(self.full_sizes["regions"], 20)
        self.assertGreaterEqual(self.full_sizes["entities"], 10)
        self.assertGreaterEqual(self.full_sizes["observations"], 30)
        self.assertGreaterEqual(len(self.state.observations), 30)  # the seed the value tests use

    def test_02_three_clocks_and_empirical_guardrails(self) -> None:
        bad_state = copy.deepcopy(self.state)
        bad_obs = copy.deepcopy(bad_state.observations["obs_us_human_2020_census"])
        bad_obs["id"] = "obs_bad_clock_test"
        bad_obs["clocks"]["reported_at"] = "2019-01-01"  # Before counted_at_end!
        bad_state.observations[bad_obs["id"]] = bad_obs
        rep = validate_repository(bad_state)
        self.assertFalse(rep.ok)
        self.assertTrue(any("counted_at_end" in e for e in rep.errors))

        bad_method_state = copy.deepcopy(self.state)
        bad_m_obs = copy.deepcopy(bad_method_state.observations["obs_us_human_2020_census"])
        bad_m_obs["id"] = "obs_bad_method_test"
        bad_m_obs["methodology"]["type"] = "inferred_geo_rollup"
        bad_method_state.observations[bad_m_obs["id"]] = bad_m_obs
        rep2 = validate_repository(bad_method_state)
        self.assertFalse(rep2.ok)
        self.assertTrue(any("empirical method" in e for e in rep2.errors))

    def test_03_semantic_entity_embeddings_and_search(self) -> None:
        hits_dogs = search_entities(self.state, "puppies", top_k=2, embedding_index=self.emb)
        self.assertIn(hits_dogs[0]["entity_id"], {"animal.dog", "animal.dog.pet"})

        # Skyscrapers have a kind of their own; a word that names no kind still finds buildings.
        hits_sky = search_entities(self.state, "skyscrapers", top_k=1, embedding_index=self.emb)
        self.assertEqual(hits_sky[0]["entity_id"], "built.skyscraper")
        hits_bld = search_entities(self.state, "edifices", top_k=1, embedding_index=self.emb)
        self.assertEqual(hits_bld[0]["entity_id"], "building.footprint")

        hits_ev = search_entities(self.state, "electric cars", top_k=1, embedding_index=self.emb)
        self.assertIn(hits_ev[0]["entity_id"], {"vehicle.car.electric", "vehicle.road", "vehicle.car"})

    def test_04_scoring_and_freshness_decay(self) -> None:
        obs = self.state.observations["obs_us_human_2020_census"]
        fresh_sc = score_observation(self.state, obs, as_of="2021-06-01")
        stale_sc = score_observation(self.state, obs, as_of="2026-12-11")
        self.assertFalse(fresh_sc["is_stale"])
        self.assertEqual(fresh_sc["freshness_factor"], 1.0)
        self.assertTrue(stale_sc["is_stale"])
        self.assertLess(stale_sc["effective_score"], fresh_sc["effective_score"])

    def test_05_algebraic_rollups_and_residuals(self) -> None:
        cells = {(c["region_id"], c["entity_id"], c["breakdown_key"]): c for c in self.rec["cells"]}

        # Geographic residual: US (331,449,281) - 50 States (330,759,736) = DC (689,545)
        dc = cells[("iso:US-DC", "human", "")]
        self.assertTrue(dc["best"]["is_inferred"])
        self.assertEqual(dc["best"]["methodology"]["type"], "inferred_geo_residual")
        self.assertEqual(dc["best"]["value"], 689545)

        # Geographic rollup: WA + OR + ID = PNW (13,781,643)
        pnw = cells[("grp:us-pnw", "human", "")]
        self.assertTrue(pnw["best"]["is_inferred"])
        self.assertEqual(pnw["best"]["methodology"]["type"], "inferred_geo_rollup")
        self.assertEqual(pnw["best"]["value"], 7705281 + 4237256 + 1839106)

        # Breakdown rollup: Bellevue 2026 single_family + multifamily + mobile = 68,736
        bel_hu = cells[("place:us-wa-bellevue", "housing_unit", "")]
        self.assertTrue(bel_hu["best"]["is_inferred"])
        self.assertEqual(bel_hu["best"]["methodology"]["type"], "inferred_breakdown_rollup")
        self.assertEqual(bel_hu["best"]["value"], 68736)

        # Breakdown residual: WA total housing (3,202,241) - occupied (2,974,692) = vacant (227,549)
        wa_vac = cells[("iso:US-WA", "housing_unit", "occupancy_status=vacant")]
        self.assertTrue(wa_vac["best"]["is_inferred"])
        self.assertEqual(wa_vac["best"]["methodology"]["type"], "inferred_breakdown_residual")
        self.assertEqual(wa_vac["best"]["value"], 227549)

        # Breakdown residual: WA human total (7,705,281) - household_pop (7,545,074) = group_quarters (160,207)
        wa_gq = cells[("iso:US-WA", "human", "living_arrangement=group_quarters")]
        self.assertEqual(wa_gq["best"]["value"], 160207)

    def test_06_top_down_proxy_disaggregation_and_conflict_detection(self) -> None:
        cells = {(c["region_id"], c["entity_id"], c["breakdown_key"]): c for c in self.rec["cells"]}

        # Proxy disaggregation of US buildings to Washington State via housing_unit share
        wa_bld = cells[("iso:US-WA", "building.footprint", "")]
        self.assertTrue(wa_bld["best"]["is_inferred"])
        self.assertEqual(wa_bld["best"]["methodology"]["type"], "inferred_proxy_disaggregation")
        self.assertGreater(wa_bld["best"]["value"], 2500000)

        # Conflict detection on US dog-owning households (AVMA 59.8M vs APPA 71.0M)
        self.assertGreaterEqual(len(self.rec["conflicts"]), 1)
        self.assertTrue(any(c["entity_id"] == "household" for c in self.rec["conflicts"]))

    def test_07_supersede_correction_excludes_erroneous_observation(self) -> None:
        mod_state = copy.deepcopy(self.state)
        fix_obs = {
            "id": "obs_shoreline_human_2020_corrected",
            "region_id": "place:us-wa-shoreline",
            "entity_id": "human",
            "breakdown": {},
            "value": 58610,
            "uncertainty": {"low": 58610, "high": 58610, "precision": "exact"},
            "clocks": {
                "counted_at_start": "2020-04-01",
                "counted_at_end": "2020-04-01",
                "reported_at": "2021-08-12",
                "discovered_at": "2026-12-11"
            },
            "methodology": {"type": "census_complete", "how_summary": "Corrected municipal count."},
            "citation": {
                "source_id": "src_wsdot_2020_census_places",
                "locator": "King County Cities",
                "verbatim_excerpt": "Shoreline corrected figure 58,610."
            },
            "supersedes_observation_id": "obs_shoreline_human_2020",
            "correction_reason": "Test supersede workflow."
        }
        mod_state.observations[fix_obs["id"]] = fix_obs
        mod_state.superseded_by["obs_shoreline_human_2020"] = fix_obs["id"]
        self.assertTrue(validate_repository(mod_state).ok)
        rec2 = reconcile_repository(mod_state, write_disk=False)
        shoreline = [c for c in rec2["cells"] if c["region_id"] == "place:us-wa-shoreline" and c["entity_id"] == "human"][0]
        self.assertEqual(shoreline["best"]["value"], 58610)
        self.assertEqual(shoreline["direct_observation_count"], 1)

    def test_08_multi_filter_query_and_planner(self) -> None:
        wa_direct = query_cells(
            self.state,
            reconciled=self.rec,
            embedding_index=self.emb,
            region_id="iso:US-WA",
            include_descendants=True,
            direct_only=True,
            totals_only=True,
        )
        self.assertTrue(all(not c["best"]["is_inferred"] for c in wa_direct))
        self.assertTrue(all(c["breakdown"] == {} for c in wa_direct))

        self.assertGreater(self.plan["summary"]["total_tasks"], 10)
        phases = [t["phase"] for t in self.plan["tasks"]]
        self.assertEqual(phases, sorted(phases))  # incomplete partitions (phase 0), if any, come first

    def test_09_corroboration_keeps_inherited_points_on_inferred_records(self) -> None:
        # An exhaustive living_arrangement breakdown for the PNW group rolls up into an
        # inferred total, which the WA + OR + ID partition sum then corroborates.
        mod_state = copy.deepcopy(self.state)
        tmpl = next(
            o for o in mod_state.observations.values()
            if o["region_id"] == "iso:US-WA" and o["entity_id"] == "human" and not o.get("breakdown")
        )
        for bucket, val in (("household_population", 13_400_000), ("group_quarters", 381_643)):
            obs = copy.deepcopy(tmpl)
            obs["id"] = f"obs_test_pnw_{bucket}"
            obs["region_id"] = "grp:us-pnw"
            obs["breakdown"] = {"living_arrangement": bucket}
            obs["value"] = val
            obs["uncertainty"] = {"low": val, "high": val, "precision": "exact"}
            mod_state.observations[obs["id"]] = obs

        rec2 = reconcile_repository(mod_state, write_disk=False)
        best = next(c for c in rec2["cells"] if c["cell_id"] == "grp:us-pnw::human::total")["best"]
        self.assertTrue(best["is_inferred"])
        self.assertEqual(best["score"]["corroboration_status"], "corroborated")

        # Corroboration must keep the points inherited from the inputs, not reset them
        # to the policy defaults (22.5 authority / 11.25 verifiability).
        scored = {o["id"]: o for o in rec2["scored_observations"]}
        inputs = [scored[i] for i in best["lineage"]["input_ids"]]
        for field in ("authority_pts", "verifiability_pts"):
            expected = round(sum(i["score"][field] for i in inputs) / len(inputs), 2)
            self.assertEqual(best["score"][field], expected, field)

    def test_10_query_honours_as_of(self) -> None:
        self.assertGreater(len(query_cells(self.state, exclude_stale=True)), 0)
        self.assertEqual(query_cells(self.state, as_of="2040-01-01", exclude_stale=True), [])

        # The command line on a copy holding only the seed changesets: on the full ledger this
        # would reconcile every observation again just to check one flag is passed through.
        buf = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("schemas", "policy", "data"):
                shutil.copytree(REPO_ROOT / name, root / name)
            (root / "ledger" / "2026").mkdir(parents=True)
            for fp in sorted(REPO_ROOT.glob(SEED_LEDGER_PREFIX + "*")):
                shutil.copy(fp, root / "ledger" / "2026" / fp.name)
            with contextlib.redirect_stdout(buf):
                code = cli_main(["--root", tmp, "--as-of", "2040-01-01", "query", "--exclude-stale", "--json"])
            self.assertEqual(code, 0)
            self.assertEqual(json.loads(buf.getvalue()), [])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                cli_main(["--root", tmp, "query", "--exclude-stale", "--json"])
            self.assertGreater(len(json.loads(buf.getvalue())), 0)

    def test_11_short_words_do_not_activate_concept_axes(self) -> None:
        for word in ("a", "in", "of", "to", "the"):
            vec = embed_text(word)
            self.assertTrue(all(v == 0.0 for v in vec[:CONCEPT_DIM]), f"'{word}' lit a concept axis")

        hits = search_entities(self.state, "dogs in a city", top_k=1, embedding_index=self.emb)
        self.assertIn(hits[0]["entity_id"], {"animal.dog", "animal.dog.pet"})


    def test_12_one_sources_yearly_series_is_not_a_conflict(self) -> None:
        base = self.state.observations["obs_shoreline_human_2020"]

        def variant(oid, source_id, end, value):
            o = copy.deepcopy(base)
            o.update(id=oid, value=value, uncertainty={"low": value, "high": value, "precision": "exact"})
            o["clocks"] = dict(o["clocks"], counted_at_start=end, counted_at_end=end)
            o["citation"] = dict(o["citation"], source_id=source_id)
            o.pop("supersedes_observation_id", None)
            return o

        def shoreline_conflicts(extra):
            mod_state = copy.copy(self.state)
            mod_state.observations = dict(self.state.observations, **{o["id"]: o for o in extra})
            rec2 = reconcile_repository(mod_state, write_disk=False)
            return [c for c in rec2["conflicts"] if c.get("region_id") == "place:us-wa-shoreline"]

        src = base["citation"]["source_id"]
        # The same publisher's figure 15 months later, 8% higher: a time series, not a disagreement.
        self.assertEqual(shoreline_conflicts([variant("obs_t_next_year", src, "2021-07-01", round(base["value"] * 1.08))]), [])
        # The same figure from a different source counts as a disagreement, as before.
        other = variant("obs_t_other_source", "src_t_other", base["clocks"]["counted_at_end"], round(base["value"] * 1.08))
        self.assertEqual(len(shoreline_conflicts([other])), 1)

    def test_13_two_sources_series_compare_year_by_year_and_report_once(self) -> None:
        base = self.state.observations["obs_shoreline_human_2020"]
        v0 = base["value"]

        def variant(oid, source_id, year, value):
            o = copy.deepcopy(base)
            end = f"{year}-07-01"
            o.update(id=oid, value=value, uncertainty={"low": value, "high": value, "precision": "exact"})
            o["clocks"] = dict(o["clocks"], counted_at_start=end, counted_at_end=end)
            o["citation"] = dict(o["citation"], source_id=source_id)
            o.pop("supersedes_observation_id", None)
            return o

        def conflicts(extra):
            mod_state = copy.copy(self.state)
            observations = {k: o for k, o in self.state.observations.items() if k != base["id"]}
            mod_state.observations = dict(observations, **{o["id"]: o for o in extra})
            rec2 = reconcile_repository(mod_state, write_disk=False)
            return [c for c in rec2["conflicts"] if c.get("region_id") == "place:us-wa-shoreline"]

        growing = {y: round(v0 * 1.08 ** (y - 2018)) for y in range(2018, 2023)}
        # Two sources that agree year by year: growth between neighbouring years is not a conflict.
        agree = [variant(f"obs_a_{y}", "src_t_a", y, v) for y, v in growing.items()]
        agree += [variant(f"obs_b_{y}", "src_t_b", y, round(v * 1.01)) for y, v in growing.items()]
        self.assertEqual(conflicts(agree), [])
        # A second source 20% higher every year: one conflict for the pair, not one per year.
        high = [variant(f"obs_a_{y}", "src_t_a", y, v) for y, v in growing.items()]
        high += [variant(f"obs_b_{y}", "src_t_b", y, round(v * 1.2)) for y, v in growing.items()]
        found = conflicts(high)
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["comparisons"], 5)
        self.assertIn("2018-2022", found[0]["summary"])
        # An old table that ends where a new one begins is a series break, not a disagreement.
        handover = [variant(f"obs_a_{y}", "src_t_a", y, v) for y, v in growing.items() if y <= 2020]
        handover += [variant(f"obs_b_{y}", "src_t_b", y, round(v * 1.2)) for y, v in growing.items() if y > 2020]
        self.assertEqual(conflicts(handover), [])
        # A figure for a year the other series skips has nothing within 90 days to be compared with:
        # its neighbours are a year away, however far it lies outside them.
        gap = [variant(f"obs_a_{y}", "src_t_a", y, v) for y, v in growing.items() if y != 2020]
        self.assertEqual(conflicts(gap + [variant("obs_b_2020", "src_t_b", 2020, growing[2020])]), [])
        self.assertEqual(conflicts(gap + [variant("obs_b_2020", "src_t_b", 2020, round(growing[2022] * 1.2))]), [])

if __name__ == "__main__":
    unittest.main()
