"""The gn.airfield correction (ledger 2026-12-11-385xx): GeoNames feature code S.AIRF alone became
S.AIRP, S.AIRF and S.AIRB. Runs on the real ledger files, reconciled on a copy of the repository that
holds only a few places' airfield figures, so it takes milliseconds."""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from countdb.loader import load_repository
from countdb.reconcile import reconcile_repository
from countdb.validate import validate_repository

REPO_ROOT = Path(__file__).resolve().parent.parent
OLD_FILES = sorted(REPO_ROOT.glob("ledger/2026/2026-12-11-1710[0-3]-geonames-round2-gn-airfield-*.json"))
NEW_FILES = sorted(REPO_ROOT.glob("ledger/2026/2026-12-11-385*-geonames-airports-correction-gn-airfield-*.json"))


class TestAirfieldCorrection(unittest.TestCase):
    """gn.airfield counted GeoNames feature code S.AIRF only; the correction counts S.AIRP, S.AIRF and S.AIRB."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.old = [o for fp in OLD_FILES for o in json.loads(fp.read_text(encoding="utf-8"))["observations"]]
        cls.new = [o for fp in NEW_FILES for o in json.loads(fp.read_text(encoding="utf-8"))["observations"]]

    def test_every_old_figure_is_superseded_once_with_a_reason(self) -> None:
        self.assertEqual(len(OLD_FILES), 4)
        self.assertEqual(len(NEW_FILES), 6)
        old_ids = {o["id"] for o in self.old}
        sup = [o["supersedes_observation_id"] for o in self.new if "supersedes_observation_id" in o]
        self.assertEqual(sorted(sup), sorted(old_ids))  # each old figure once, nothing else
        new_ids = [o["id"] for o in self.new]
        self.assertEqual(len(set(new_ids)), len(new_ids))
        self.assertFalse(old_ids & set(new_ids))
        for o in self.new:
            self.assertEqual(o["entity_id"], "gn.airfield")
            self.assertIn("S.AIRP, S.AIRF or S.AIRB", o["citation"]["locator"])
            self.assertEqual(o["clocks"]["counted_at_end"], "2026-12-11")
            if "supersedes_observation_id" in o:
                self.assertTrue(o["correction_reason"].startswith("Counted only feature code S.AIRF; now counts S.AIRP, S.AIRF and S.AIRB"))
            else:
                self.assertNotIn("correction_reason", o)
        by_region = {o["region_id"]: o["value"] for o in self.new}
        self.assertEqual(by_region["earth"], 37_702)
        countries = sum(v for rid, v in by_region.items() if rid.startswith("iso:") and len(rid) == 6)
        self.assertLessEqual(countries, by_region["earth"])
        self.assertGreater(countries, 0.99 * by_region["earth"])

    def test_reconciliation_uses_the_corrected_figure_and_drops_the_old_one(self) -> None:
        # The United States and two of its states (Delaware had no S.AIRF figure, so it is a plain new
        # observation), the United Arab Emirates and one of its emirates, whose figure is unchanged.
        places = {"earth": ("Earth", "global", None), "iso:US": ("United States", "country", "earth"),
                  "iso:US-CA": ("California", "admin1", "iso:US"), "iso:US-DE": ("Delaware", "admin1", "iso:US"),
                  "iso:AE": ("United Arab Emirates", "country", "earth"), "iso:AE-AJ": ("Ajman", "admin1", "iso:AE")}
        entity = next(e for e in json.loads((REPO_ROOT / "data" / "entities" / "wave7.json").read_text(encoding="utf-8"))
                      if e["id"] == "gn.airfield")
        self.assertEqual(entity["name"], "Named airports and airfields")
        source = next(s for fp in (REPO_ROOT / "data" / "sources").glob("*.json") if fp.name not in ("licences.json", "public_filter.json")
                      for s in json.loads(fp.read_text(encoding="utf-8")) if s["id"] == "src_geonames_2026_allcountries")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("schemas", "policy"):
                shutil.copytree(REPO_ROOT / name, root / name)
            for kind, items in (("regions", [{"id": rid, "name": n, "level": lv, "parent_id": p} for rid, (n, lv, p) in places.items()]),
                                ("entities", [entity]), ("sources", [source])):
                (root / "data" / kind).mkdir(parents=True)
                (root / "data" / kind / "all.json").write_text(json.dumps(items), encoding="utf-8")
            (root / "ledger" / "2026").mkdir(parents=True)
            for fp in OLD_FILES + NEW_FILES:
                cs = json.loads(fp.read_text(encoding="utf-8"))
                cs["observations"] = [o for o in cs["observations"] if o["region_id"] in places]
                if cs["observations"]:
                    (root / "ledger" / "2026" / fp.name).write_text(json.dumps(cs), encoding="utf-8")
            state = load_repository(root)
            report = validate_repository(state)
            self.assertTrue(report.ok, report.errors)
            rec = reconcile_repository(state, write_disk=False)
        old = {o["region_id"]: o for o in self.old if o["region_id"] in places}
        new = {o["region_id"]: o for o in self.new if o["region_id"] in places}
        self.assertNotIn("iso:US-DE", old)
        self.assertEqual(new["iso:AE-AJ"]["value"], old["iso:AE-AJ"]["value"])
        self.assertEqual((old["earth"]["value"], new["earth"]["value"]), (13_466, 37_702))
        self.assertEqual((old["iso:US"]["value"], new["iso:US"]["value"]), (1_752, 16_929))
        scored = {o["id"] for o in rec["scored_observations"]}
        self.assertFalse(scored & {o["id"] for o in old.values()})
        cells = {c["region_id"]: c for c in rec["cells"] if c["entity_id"] == "gn.airfield" and not c.get("breakdown")}
        for rid, o in new.items():
            self.assertEqual(cells[rid]["best"]["value"], o["value"], rid)
            self.assertEqual(cells[rid]["direct_observation_count"], 1, rid)
            if "supersedes_observation_id" in o:
                self.assertEqual(state.superseded_by[o["supersedes_observation_id"]], o["id"])


if __name__ == "__main__":
    unittest.main()
