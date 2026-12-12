"""The atlas data files: small core, lazy provenance."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from countdb.build_site import FRONTIER_TASK_LIMIT, compile_site, write_site
from countdb.embed import build_entity_embeddings
from countdb.loader import load_repository
from countdb.planner import generate_frontier
from countdb.reconcile import reconcile_repository
from test_countdb import seed_state

REPO_ROOT = Path(__file__).resolve().parent.parent


class TestBuildSite(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        # The seed changesets with today's registries: the build step already compiles the full
        # ledger, so running it again here would only double the time and memory a check needs.
        cls.state = seed_state(load_repository(REPO_ROOT))
        cls.emb = build_entity_embeddings(cls.state, write_disk=False)
        cls.rec = reconcile_repository(cls.state, write_disk=False)
        cls.plan = generate_frontier(cls.state, reconciled=cls.rec, write_disk=False)
        cls.files = compile_site(cls.state, cls.rec, cls.plan, cls.emb, cls.rec["as_of"])

    def test_core_has_one_row_per_cell_and_stays_small(self) -> None:
        core = self.files["core.json"]
        rows = [(eid, bk, row) for eid, by_bk in core["cells"].items() for bk, rs in by_bk.items() for row in rs]
        self.assertEqual(len(rows), len(self.rec["cells"]))
        by_key = {(c["region_id"], c["entity_id"], c["breakdown_key"]): c for c in self.rec["cells"]}
        for eid, bk, row in rows[:: max(1, len(rows) // 50)]:
            cell = by_key[(core["regions"][row[0]]["id"], eid, bk)]
            self.assertAlmostEqual(row[1], cell["best"]["value"], delta=0.5)
            self.assertEqual(bool(row[5] & core["flags"]["inferred"]), cell["best"]["is_inferred"])
        size = len(json.dumps(core, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
        # Fixed overhead (regions, entities) plus at most ~60 bytes a cell: 15k cells stay under 1.5 MB.
        self.assertLess(size, 400_000 + 60 * len(rows))
        self.assertNotIn("citation", json.dumps(core))

    def test_detail_files_carry_provenance_for_every_cell(self) -> None:
        for cell in self.rec["cells"]:
            detail = self.files[f"detail/{cell['entity_id']}.json"]
            entry = detail["cells"][f"{cell['region_id']}|{cell['breakdown_key']}"]
            self.assertAlmostEqual(entry["value"], cell["best"]["value"], delta=abs(cell["best"]["value"]) * 1e-5 + 1e-9)
            if cell["best"].get("citation"):
                self.assertIn(entry["cite"]["source"], self.state.sources)
        self.assertLessEqual(len(self.files["frontier.json"]["tasks"]), FRONTIER_TASK_LIMIT)

    def test_write_site_replaces_stale_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            (out / "detail").mkdir()
            (out / "detail" / "gone.json").write_text("{}")
            (out / "bundle.json").write_text("{}")
            sizes = write_site(self.files, out)
            self.assertFalse((out / "detail" / "gone.json").exists())
            self.assertFalse((out / "bundle.json").exists())
            self.assertEqual(json.loads((out / "core.json").read_text())["v"], 2)
            self.assertEqual(set(sizes), set(self.files))


if __name__ == "__main__":
    unittest.main()
