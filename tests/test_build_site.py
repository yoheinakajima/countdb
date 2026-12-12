"""The atlas data files: small core, lazy provenance."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from countdb.build_site import DETAIL_SPLIT_BYTES, FRONTIER_TASK_LIMIT, compile_site, detail_bucket, detail_text, write_site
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
        level = {r["id"]: r["level"] for r in core["regions"]}
        rows = [(core["regions"][row[0]]["id"], eid, bk, row) for eid, by_bk in core["cells"].items() for bk, rs in by_bk.items() for row in rs]
        # Second-level places live in one pack per country, never in the core.
        self.assertFalse([r for r in rows if level[r[0]] == "admin2"])
        core_count = len(rows)
        for country_id, info in core["packs"].items():
            pack = self.files[info["file"]]
            self.assertEqual(pack["country"], country_id)
            packed = [(pack["regions"][row[0]], eid, bk, row) for eid, by_bk in pack["cells"].items() for bk, rs in by_bk.items() for row in rs]
            self.assertEqual(len(packed), info["cells"])
            self.assertTrue(all(level[r[0]] == "admin2" for r in packed))
            self.assertEqual(info["by_entity"], {eid: len(by_bk[""]) for eid, by_bk in pack["cells"].items() if "" in by_bk})
            rows.extend(packed)
        self.assertEqual(len(rows), len(self.rec["cells"]))
        self.assertEqual(len({r[:3] for r in rows}), len(rows))
        by_key = {(c["region_id"], c["entity_id"], c["breakdown_key"]): c for c in self.rec["cells"]}
        for rid, eid, bk, row in rows[:: max(1, len(rows) // 80)]:
            cell = by_key[(rid, eid, bk)]
            self.assertAlmostEqual(row[1], cell["best"]["value"], delta=0.5)
            self.assertEqual(bool(row[5] & core["flags"]["inferred"]), cell["best"]["is_inferred"])
        size = len(json.dumps(core, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
        # Fixed overhead (about 125 bytes a region, plus entities) and at most ~60 bytes a core cell.
        self.assertLess(size, 100_000 + 140 * len(core["regions"]) + 60 * core_count)
        self.assertNotIn("citation", json.dumps(core))

    def test_detail_files_carry_provenance_for_every_cell(self) -> None:
        split = self.files["core.json"]["detail_split"]
        for cell in self.rec["cells"]:
            eid = cell["entity_id"]
            name = f"detail/{eid}/{split[eid][detail_bucket(self.state.regions[cell['region_id']])]}.json" if eid in split else f"detail/{eid}.json"
            detail = self.files[name]
            entry = detail["cells"][f"{cell['region_id']}|{cell['breakdown_key']}"]
            how = (cell["best"].get("methodology") or {}).get("how_summary")
            if how:
                self.assertEqual(detail_text(detail, entry, "method", "how"), how)
            self.assertAlmostEqual(entry["value"], cell["best"]["value"], delta=abs(cell["best"]["value"]) * 1e-5 + 1e-9)
            if cell["best"].get("citation"):
                self.assertIn(entry["cite"]["source"], self.state.sources)
        self.assertLessEqual(len(self.files["frontier.json"]["tasks"]), FRONTIER_TASK_LIMIT)

    def test_no_detail_file_is_megabytes(self) -> None:
        sizes = {n: len(json.dumps(f, separators=(",", ":"), ensure_ascii=False).encode("utf-8")) for n, f in self.files.items() if n.startswith("detail/")}
        # A single file holds at most DETAIL_SPLIT_BYTES before repeats are folded; one group of siblings
        # (the largest is a region's districts with every breakdown) stays well under a megabyte.
        self.assertLess(max(sizes.values()), 4 * DETAIL_SPLIT_BYTES, max(sizes, key=sizes.get))
        self.assertLess(len(sizes), 256)
        for conflict_file in (f for n, f in self.files.items() if n.startswith("detail/")):
            for conflict in conflict_file["conflicts"]:
                self.assertTrue(any(k.startswith(conflict["region_id"] + "|") for k in conflict_file["cells"]))

    def test_write_site_replaces_stale_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            (out / "detail").mkdir()
            (out / "detail" / "gone.json").write_text("{}")
            (out / "bundle.json").write_text("{}")
            (out / "cells").mkdir()
            (out / "cells" / "admin2-zz.json").write_text("{}")
            sizes = write_site(self.files, out)
            self.assertFalse((out / "detail" / "gone.json").exists())
            self.assertFalse((out / "bundle.json").exists())
            self.assertFalse((out / "cells" / "admin2-zz.json").exists())
            self.assertEqual(json.loads((out / "core.json").read_text())["v"], 3)
            self.assertEqual(set(sizes), set(self.files))


if __name__ == "__main__":
    unittest.main()
