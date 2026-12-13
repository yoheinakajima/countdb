"""The sense check (countdb/sense.py) and the reviews that withdraw figures (data/reviews/)."""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from countdb.loader import RepositoryState, load_repository, load_structured_file
from countdb.reconcile import reconcile_repository
from countdb.sense import check_sense
from countdb.validate import ObservationChecker, validate_repository

ROOT = Path(__file__).resolve().parents[1]


def obs(oid: str, rid: str, eid: str, value: float, end: str, src: str = "src_a",
        breakdown: dict[str, str] | None = None, method: str = "administrative_registry") -> dict:
    return {
        "id": oid, "region_id": rid, "entity_id": eid, "value": value,
        "breakdown": breakdown or {},
        "clocks": {"counted_at_start": end, "counted_at_end": end, "reported_at": end, "discovered_at": end},
        "citation": {"source_id": src}, "methodology": {"type": method},
        "uncertainty": {"low": value, "high": value}, "_ledger_file": f"ledger/{src}.json",
    }


def small_world() -> RepositoryState:
    """60 countries whose widgets are 1% of their people (within 20%), and nothing odd."""
    policy = load_structured_file(ROOT / "policy" / "scoring_policy.json")
    st = RepositoryState(root=ROOT, policy=policy, schemas={})
    st.regions["earth"] = {"id": "earth", "level": "global", "parent_id": None}
    st.entities.update({e: {"id": e} for e in ("human", "widget", "gizmo", "animal.goat", "palace")})
    st.entities["palace"]["additive"] = False
    for i in range(60):
        rid = f"iso:C{i:02d}"
        st.regions[rid] = {"id": rid, "level": "country", "parent_id": "earth"}
        pop = 10 ** (5 + 3 * i / 59)
        wiggle = 1 + 0.2 * ((i * 7) % 5 - 2) / 2
        for o in (obs(f"obs_pop_{i}", rid, "human", round(pop), "2024-07-01"),
                  obs(f"obs_widget_{i}", rid, "widget", round(pop / 100 * wiggle), "2024-12-31")):
            st.observations[o["id"]] = o
    return st


def add(st: RepositoryState, *items: dict) -> None:
    for o in items:
        st.observations[o["id"]] = o


class TestRules(unittest.TestCase):
    def test_a_clean_world_raises_nothing(self):
        report = check_sense(small_world())
        self.assertEqual(report["flags"], [])
        self.assertEqual(report["summary"]["size_models"], 1)

    def test_size_flags_a_figure_far_from_its_population(self):
        st = small_world()
        st.observations["obs_widget_30"]["value"] /= 1000  # a thousands slip
        flags = check_sense(st)["flags"]
        self.assertEqual([(f["rule"], f["observation_id"]) for f in flags], [("size", "obs_widget_30")])
        f = flags[0]
        self.assertAlmostEqual(f["factor"], 0.001, delta=0.0006)
        self.assertIsNone(f["verdict"])

    def test_size_leaves_out_tallies_old_figures_and_non_additive_kinds(self):
        st = small_world()
        st.observations["obs_widget_30"]["methodology"]["type"] = "crowdsourced_audit"
        st.observations["obs_widget_30"]["value"] /= 1000
        st.observations["obs_widget_31"]["clocks"]["counted_at_end"] = "1975-12-31"
        st.observations["obs_widget_31"]["value"] /= 1000
        for i in range(60):  # palaces: not additive, and one country with a thousand times more
            add(st, obs(f"obs_palace_{i}", f"iso:C{i:02d}", "palace", 5000 if i == 3 else 5, "2024-12-31"))
        self.assertEqual(check_sense(st)["flags"], [])

    def test_land_kinds_are_tested_only_among_countries(self):
        st = small_world()
        st.regions["iso:C59"]["level"] = "country"
        for i in range(60):
            rid = f"iso:C59-{i:02d}"
            st.regions[rid] = {"id": rid, "level": "admin1", "parent_id": "iso:C59"}
            add(st, obs(f"obs_ppop_{i}", rid, "human", 10 ** (4 + 2 * i / 59), "2024-07-01"),
                obs(f"obs_pgoat_{i}", rid, "animal.goat", 3 if i == 50 else 10 ** (4 + 2 * i / 59) / 10, "2024-12-31"))
        self.assertEqual([f for f in check_sense(st)["flags"] if f["entity_id"] == "animal.goat"], [])

    def test_jump_flags_a_lone_spike_not_steady_growth(self):
        st = small_world()
        rid = "iso:C10"
        for k, v in enumerate([10, 20, 40, 80, 160, 320, 640, 1280, 2560, 5120]):  # doubling every year
            add(st, obs(f"obs_g_{k}", rid, "gizmo", v, f"{2010 + k}-12-31"))
        for k, v in enumerate([1000, 1100, 5, 1200, 1300]):  # 5 between steady thousands
            add(st, obs(f"obs_s_{k}", rid, "gizmo", v, f"{2010 + k}-12-31", src="src_b"))
        flags = check_sense(st)["flags"]
        self.assertEqual([(f["rule"], f["observation_id"]) for f in flags], [("jump", "obs_s_2")])
        self.assertEqual(flags[0]["expected"], 1150)
        self.assertEqual(sorted(flags[0]["observation_ids"]), ["obs_s_0", "obs_s_1", "obs_s_2", "obs_s_3", "obs_s_4"])

    def test_twin_names_the_figure_off_the_fit_as_suspect(self):
        st = small_world()
        good = st.observations["obs_widget_20"]
        add(st, obs("obs_widget_20_jan", good["region_id"], "widget", round(good["value"] / 200), "2024-01-01"))
        twins = [f for f in check_sense(st)["flags"] if f["rule"] == "twin"]
        self.assertEqual(len(twins), 1)
        self.assertEqual(twins[0]["observation_id"], "obs_widget_20_jan")
        self.assertEqual(sorted(twins[0]["observation_ids"]), ["obs_widget_20", "obs_widget_20_jan"])
        # Without a fit (a breakdown cell), the pair is listed with no suspect.
        add(st, obs("obs_b1", "iso:C01", "gizmo", 9000, "2023-03-01", breakdown={"sex": "female"}),
            obs("obs_b2", "iso:C01", "gizmo", 30, "2023-09-01", breakdown={"sex": "female"}))
        pair = [f for f in check_sense(st)["flags"] if "obs_b1" in f["observation_ids"]]
        self.assertEqual(len(pair), 1)
        self.assertIsNone(pair[0]["observation_id"])

    def test_reviews_mark_flags_and_only_files_selects_a_batch(self):
        st = small_world()
        st.observations["obs_widget_30"]["value"] /= 1000
        st.reviews["obs_widget_30"] = {"observation_ids": ["obs_widget_30"], "verdict": "source_error",
                                       "note": "Published in thousands for this country only."}
        st.withdrawn.add("obs_widget_30")
        report = check_sense(st)
        self.assertEqual(report["summary"]["reviewed"], 1)
        self.assertEqual(report["summary"]["open"], 0)
        self.assertEqual(report["flags"][0]["verdict"], "source_error")
        self.assertEqual(report["summary"]["withdrawn_observations"], 1)
        self.assertNotIn("obs_widget_30", {o["id"] for o in st.active_observations()})
        st.observations["obs_widget_30"]["_ledger_file"] = "ledger/new-batch.json"
        self.assertEqual(len(check_sense(st, only_files=["ledger/new-batch.json"])["flags"]), 1)
        self.assertEqual(check_sense(st, only_files=["ledger/other.json"])["flags"], [])

    def test_report_is_deterministic(self):
        st = small_world()
        st.observations["obs_widget_7"]["value"] *= 900
        self.assertEqual(json.dumps(check_sense(st)), json.dumps(check_sense(st)))


class TestReviewFiles(unittest.TestCase):
    """data/reviews/ on disk: loading, withdrawing from reconciliation, and validation."""

    @classmethod
    def setUpClass(cls):
        from test_lean_memory import make_seed_repo  # a small repository with today's registries
        cls.tmp = Path(tempfile.mkdtemp(prefix="countdb_sense_"))
        cls.repo = make_seed_repo(cls.tmp / "repo")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def write_reviews(self, reviews: list[dict]) -> None:
        d = self.repo / "data" / "reviews"
        d.mkdir(parents=True, exist_ok=True)
        (d / "sense.json").write_text(json.dumps(reviews), encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.repo / "data" / "reviews", ignore_errors=True)

    def test_a_withdrawing_review_takes_the_figure_out_of_reconciliation(self):
        before = load_repository(self.repo)
        target = sorted(before.observations)[0]
        keep = sorted(before.observations)[1]
        self.write_reviews([
            {"observation_ids": [target], "verdict": "ingestion_error", "reviewed_at": "2026-12-13",
             "note": "Read from the wrong column of the source table."},
            {"observation_ids": [keep], "verdict": "real", "reviewed_at": "2026-12-13",
             "note": "Unusual but confirmed against the publisher."},
        ])
        st = load_repository(self.repo)
        self.assertEqual(st.withdrawn, {target})
        self.assertEqual(set(st.reviews), {target, keep})
        scored = {o["id"] for o in reconcile_repository(st, write_disk=False)["scored_observations"]}
        self.assertNotIn(target, scored)
        self.assertIn(keep, scored)
        report = validate_repository(st)
        self.assertEqual([e for e in report.errors if "Review" in e], [])

    def test_validation_rejects_reviews_of_missing_figures_and_bare_verdicts(self):
        st0 = load_repository(self.repo)
        real_id = sorted(st0.observations)[0]
        self.write_reviews([
            {"observation_ids": ["obs_does_not_exist"], "verdict": "source_error", "reviewed_at": "2026-12-13",
             "note": "A review of a figure nobody recorded."},
            {"observation_ids": [real_id], "verdict": "real", "reviewed_at": "2026-12-13", "note": "ok"},
        ])
        for streamed in (False, True):
            checker = ObservationChecker() if streamed else None
            st = load_repository(self.repo, on_observation=checker)
            errors = [e for e in validate_repository(st, observation_checker=checker).errors if "Review" in e]
            self.assertEqual(len(errors), 2, errors)
            self.assertIn("obs_does_not_exist", errors[0] + errors[1])


if __name__ == "__main__":
    unittest.main()
