"""The ways the pipeline saves memory on a large ledger give exactly the results of the plain way:
validation that checks each observation as it is read, a site build that leaves the quotes in the
ledger, and a planner that keeps only the tasks the site shows."""

from __future__ import annotations

import copy
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from countdb.build_site import FRONTIER_TASK_LIMIT, compile_site
from countdb.embed import build_entity_embeddings
from countdb.licences import OVERLAY_KEYS
from countdb.loader import load_repository
from countdb.planner import generate_frontier
from countdb.reconcile import reconcile_repository
from countdb.validate import ObservationChecker, SchemaChecker, validate_repository
from test_build_site import SMALL
from test_countdb import SEED_LEDGER_PREFIX, load_seed

REPO_ROOT = Path(__file__).resolve().parent.parent


def make_seed_repo(dest: Path) -> Path:
    """A repository with today's registries (those of data/ and of every changeset, as data files)
    and only the seed changesets' observations, small enough to run each pipeline twice."""
    seed = load_seed()
    for name in ("schemas", "policy"):
        shutil.copytree(REPO_ROOT / name, dest / name)
    for kind, items in (("regions", seed.regions), ("entities", seed.entities), ("sources", seed.sources)):
        (dest / "data" / kind).mkdir(parents=True)
        records = list(items.values())
        if kind == "sources":  # the loader adds the licence overlay's fields: the files hold the schema's
            records = [{k: v for k, v in s.items() if k not in OVERLAY_KEYS} for s in records]
        (dest / "data" / kind / "all.json").write_text(json.dumps(records), encoding="utf-8")
    (dest / "ledger" / "2026").mkdir(parents=True)
    for fp in sorted(REPO_ROOT.glob(SEED_LEDGER_PREFIX + "*")):
        cs = json.loads(fp.read_text(encoding="utf-8"))
        assert not any(cs.get(k) for k in ("regions", "entities", "sources")), fp  # registered above otherwise
        shutil.copy(fp, dest / "ledger" / "2026" / fp.name)
    (dest / "queue").mkdir()
    if (REPO_ROOT / "queue" / "claims.jsonl").exists():
        shutil.copy(REPO_ROOT / "queue" / "claims.jsonl", dest / "queue" / "claims.jsonl")
    return dest


def shrink_to_seed_world(state) -> None:
    """Keeps only the seed's places (with every country and group above them) and things, so a
    full reconciliation and task list take seconds rather than minutes."""
    used_regions = {o["region_id"] for o in state.observations.values()}
    keep_regions = set()
    for rid in used_regions:
        keep_regions.add(rid)
        keep_regions.update(state.ancestors_of(rid))
    keep_regions.update(rid for rid, r in state.regions.items() if r["level"] in ("global", "macro_group", "continent", "country"))
    todo = list(keep_regions)
    while todo:  # the parents of the groups they belong to, and theirs
        r = state.regions[todo.pop()]
        for pid in [m["parent_id"] for m in r.get("partition_memberships", [])] + [r.get("parent_id")]:
            if pid and pid not in keep_regions:
                keep_regions.add(pid)
                todo.append(pid)
    keep_things = set()
    for eid in {o["entity_id"] for o in state.observations.values()}:
        while eid and eid not in keep_things:
            keep_things.add(eid)
            proxy = state.entities[eid].get("proxy_entity_id")
            if proxy:
                keep_things.add(proxy)
            eid = state.entities[eid].get("parent_entity_id")
    state.regions = {rid: r for rid, r in state.regions.items() if rid in keep_regions}
    state.entities = {eid: e for eid, e in state.entities.items() if eid in keep_things}


def both_reports(root: Path):
    """The report for a loaded ledger and for one checked as it is read."""
    schema_a = SchemaChecker(root)
    loaded = load_repository(root, keep_raw=False, check_file=schema_a)
    a = validate_repository(loaded, schema_checker=schema_a)
    schema_b, checker = SchemaChecker(root), ObservationChecker()
    streamed = load_repository(root, keep_raw=False, check_file=schema_b, on_observation=checker)
    b = validate_repository(streamed, schema_checker=schema_b, observation_checker=checker)
    return a, b, loaded, streamed


class TestLeanMemory(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._template = tempfile.TemporaryDirectory()
        cls.template = make_seed_repo(Path(cls._template.name) / "repo")

    @classmethod
    def tearDownClass(cls) -> None:
        cls._template.cleanup()

    def seed_copy(self, dest: Path) -> Path:
        shutil.copytree(self.template, dest / "repo")
        return dest / "repo"

    def test_validation_as_read_reports_what_a_loaded_ledger_does(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = self.seed_copy(Path(tmp))
            a, b, loaded, streamed = both_reports(root)
            self.assertTrue(a.ok, a.errors)
            self.assertEqual((a.errors, a.warnings), (b.errors, b.warnings))
            self.assertEqual(streamed.observations, {})
            self.assertEqual(streamed.streamed_ids, set(loaded.observations))

            # A changeset with problems, and one that uses a thing and a source registered only by a
            # later changeset: checking as it is read must wait for those, then report the same.
            base = json.loads((root / "ledger/2026/2026-12-10-001-global-baselines.json").read_text())["observations"][0]

            def obs(oid: str, **changes) -> dict:
                o = copy.deepcopy(base)
                o["id"] = oid
                o.update(changes)
                return o

            later_cit = dict(base["citation"], source_id="src_test_later")
            first = {
                "changeset_id": "cs_test_problems", "created_at": "2026-12-12",
                "contributor": {"actor_id": "agent:test", "actor_type": "agent", "task_id": "test"},
                "summary": "Observations with problems.",
                "observations": [
                    obs("obs_t_bad_bounds", value=1, uncertainty={"low": 5, "high": 9, "precision": "exact"}),
                    obs("obs_t_unknown_region", region_id="nowhere"),
                    obs("obs_t_later_thing", entity_id="test.later_thing", citation=later_cit),
                    obs("obs_t_supersedes_nothing", supersedes_observation_id="obs_nope", correction_reason="Fix."),
                    obs("obs_t_no_reason", supersedes_observation_id="obs_earth_tree_2015_crowther"),
                    obs("obs_t_bad_method", methodology={"type": "inferred_geo_rollup", "how_summary": "x"}),
                ],
            }
            thing = dict(loaded.entities["human"], id="test.later_thing", name="Test thing")
            source = dict(loaded.sources[base["citation"]["source_id"]], id="src_test_later")
            second = {
                "changeset_id": "cs_test_later_registry", "created_at": "2026-12-13",
                "contributor": first["contributor"], "summary": "Registers a thing and a source.",
                "entities": [thing], "sources": [source],
                "observations": [obs("obs_t_registered_here", entity_id="test.later_thing", citation=later_cit)],
            }
            (root / "ledger/2026/2026-12-12-900-test-problems.json").write_text(json.dumps(first))
            (root / "ledger/2026/2026-12-13-901-test-later-registry.json").write_text(json.dumps(second))

            a, b, loaded, streamed = both_reports(root)
            self.assertFalse(a.ok)
            self.assertEqual((a.errors, a.warnings), (b.errors, b.warnings))
            joined = "\n".join(b.errors)
            for oid in ("obs_t_bad_bounds", "obs_t_unknown_region", "obs_t_supersedes_nothing", "obs_t_no_reason", "obs_t_bad_method"):
                self.assertIn(f"Observation '{oid}'", joined)
            self.assertNotIn("obs_t_later_thing", joined)
            self.assertNotIn("obs_t_registered_here", joined)

    def test_site_from_lazy_texts_is_identical(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = self.seed_copy(Path(tmp))
            plain = load_repository(root, keep_raw=False)
            lazy = load_repository(root, keep_raw=False, lazy_texts=True)
            cited = [o for o in lazy.observations.values() if o.get("citation")]
            self.assertTrue(cited)
            for o in cited:
                self.assertNotIn("verbatim_excerpt", o["citation"])
                self.assertNotIn("locator", o["citation"])
                self.assertNotIn("coverage_notes", o.get("methodology") or {})

            shrink_to_seed_world(plain)
            shrink_to_seed_world(lazy)
            emb = build_entity_embeddings(plain, write_disk=False)
            rec_plain = reconcile_repository(plain, write_disk=False)
            rec_lazy = reconcile_repository(lazy, write_disk=False)
            self.assertEqual({k: o["score"] for k, o in plain.observations.items()},
                             {k: o["score"] for k, o in lazy.observations.items()})
            # The task list does not depend on the texts (the planner has its own test below).
            plan = generate_frontier(plain, reconciled=rec_plain, write_disk=False, keep_tasks=FRONTIER_TASK_LIMIT)
            files_plain = compile_site(plain, rec_plain, plan, emb, rec_plain["as_of"], limits=SMALL)
            files_lazy = compile_site(lazy, rec_lazy, plan, emb, rec_lazy["as_of"], limits=SMALL)
            self.assertGreater(sum(1 for n in files_plain if n.startswith("detail/")), 2)
            self.assertEqual(sorted(files_plain), sorted(files_lazy))
            for name, obj in files_plain.items():
                self.assertEqual(json.dumps(obj, ensure_ascii=False), json.dumps(files_lazy[name], ensure_ascii=False), name)
            quotes = [q for n, f in files_lazy.items() if n.startswith("detail/") and "texts" in f for q in f["texts"]["quote"]]
            self.assertTrue(quotes)
            with self.assertRaises(ValueError):
                reconcile_repository(lazy, write_disk=True)
            with self.assertRaises(ValueError):
                load_repository(root, keep_raw=True, lazy_texts=True)

    def test_first_tasks_kept_alone_are_the_first_of_all_tasks(self) -> None:
        # A small world (the seed's places and things), so every task can be listed to compare against.
        state = load_repository(self.template)
        shrink_to_seed_world(state)
        rec = reconcile_repository(state, write_disk=False)
        everything = generate_frontier(state, reconciled=rec, write_disk=False)
        self.assertGreater(len(everything["tasks"]), 2 * 150 + 1024)  # enough for the short lists to be trimmed
        for keep in (0, 1, 5, 150, len(everything["tasks"]) + 10):
            first = generate_frontier(state, reconciled=rec, write_disk=False, keep_tasks=keep)
            self.assertEqual(first["summary"], everything["summary"], keep)
            self.assertEqual(first["tasks"], everything["tasks"][:keep], keep)


if __name__ == "__main__":
    unittest.main()
