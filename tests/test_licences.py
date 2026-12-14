"""Source licences (countdb/licences.py): the overlay in data/sources/licences.json, how the loader applies it
without touching the ledger's records, what `check_licences` reports, and how a source's terms are worked out."""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from countdb.licences import (OVERLAY_PATH, apply_overlay, check_licences, classify, effective, load_overlay,
                              redundant_entries)
from countdb.loader import load_repository

REPO_ROOT = Path(__file__).resolve().parent.parent
SOURCES = {
    "src_own": {"id": "src_own", "title": "Own", "license": "CC BY 4.0"},
    "src_none": {"id": "src_none", "title": "None"},
    "src_nc": {"id": "src_nc", "title": "NC", "license": "CC BY-NC-SA 3.0 IGO"},
}
OVERLAY = {
    "src_none": {"license": "US Public Domain", "commercial_use": "yes", "note": "read on the page"},
    "src_own": {"license": "CC0 1.0", "commercial_use": "yes"},
}


class TestClassify(unittest.TestCase):
    def test_known_licences(self) -> None:
        self.assertEqual(classify("CC BY 4.0"), ("yes", "https://creativecommons.org/licenses/by/4.0/"))
        self.assertEqual(classify("CC0 1.0")[0], "yes")
        self.assertEqual(classify("US Public Domain"), ("yes", None))
        self.assertEqual(classify("CC BY 4.0 (Eurostat reuse policy)")[1], "https://ec.europa.eu/eurostat/about-us/policies/copyright")
        self.assertEqual(classify("Open Database License (ODC-ODbL)")[0], "yes")
        self.assertEqual(classify("Creative Commons Attribution for Intergovernmental Organisations (CC BY-IGO)")[0], "yes")

    def test_non_commercial_wins_over_a_cc_match(self) -> None:
        for text in ("CC BY-NC-SA 3.0 IGO", "CC BY-NC-ND 4.0", "CC BY-NC-SA 4.0", "IUCN (non-commercial reproduction permitted)"):
            self.assertEqual(classify(text)[0], "no", text)

    def test_unknown_or_missing_is_unclear(self) -> None:
        for text in (None, "", "AAMC terms of use", "Other", "Open data, stat.gov.kz"):
            self.assertEqual(classify(text), ("unclear", None), text)


class TestOverlay(unittest.TestCase):
    def sources(self):
        return json.loads(json.dumps(SOURCES))

    def test_fills_a_missing_licence_and_leaves_an_own_one(self) -> None:
        sources = self.sources()
        original = sources["src_none"]
        self.assertEqual(apply_overlay(sources, OVERLAY), 1)
        self.assertEqual(sources["src_none"]["license"], "US Public Domain")
        self.assertEqual(sources["src_none"]["license_note"], "read on the page")
        self.assertEqual(sources["src_own"]["license"], "CC BY 4.0")  # no override: its own wins
        self.assertNotIn("license", original)  # the record the ledger file holds is not edited
        self.assertNotIn("commercial_use", SOURCES["src_none"])

    def test_override_replaces_an_own_licence(self) -> None:
        sources = self.sources()
        overlay = {"src_own": {**OVERLAY["src_own"], "override": True}}
        self.assertEqual(apply_overlay(sources, overlay), 1)
        self.assertEqual(sources["src_own"]["license"], "CC0 1.0")
        self.assertEqual(redundant_entries(self.sources(), OVERLAY), ["src_own"])

    def test_unknown_ids_are_skipped_when_applying(self) -> None:
        sources = self.sources()
        self.assertEqual(apply_overlay(sources, {"src_ghost": OVERLAY["src_none"]}), 0)
        self.assertEqual(sources, SOURCES)

    def test_effective_terms(self) -> None:
        sources = self.sources()
        apply_overlay(sources, OVERLAY)
        self.assertEqual(effective(sources["src_none"])["commercial_use"], "yes")
        self.assertEqual(effective(sources["src_none"])["license_note"], "read on the page")
        own = effective(sources["src_own"])
        self.assertEqual((own["license"], own["commercial_use"], own["license_url"]),
                         ("CC BY 4.0", "yes", "https://creativecommons.org/licenses/by/4.0/"))
        self.assertEqual(effective(sources["src_nc"])["commercial_use"], "no")
        self.assertEqual(effective({"id": "src_x"}), {"commercial_use": "unclear"})
        # An overlay's own answer beats the guess from the text.
        self.assertEqual(effective({"license": "Weird terms", "commercial_use": "no"})["commercial_use"], "no")


class TestCheck(unittest.TestCase):
    def test_sound_overlay_has_no_problems(self) -> None:
        self.assertEqual(check_licences(SOURCES, OVERLAY), [])

    def test_unknown_source_id_is_an_error(self) -> None:
        errors = check_licences(SOURCES, {"src_ghost": OVERLAY["src_none"]})
        self.assertEqual(len(errors), 1)
        self.assertIn("src_ghost", errors[0])
        self.assertIn("unknown source id", errors[0])

    def test_bad_entries_are_reported(self) -> None:
        bad = {
            "src_none": {"license": "X", "commercial_use": "maybe", "license_url": "ftp://x", "colour": "red", "override": "yes"},
            "src_nc": {"commercial_use": "no"},
            "src_own": ["not", "an", "object"],
        }
        text = "\n".join(check_licences(SOURCES, bad))
        for part in ("commercial_use must be one of", "license_url must be", "unknown field 'colour'", "override must be",
                     "src_nc]: license is required", "src_own]: must be an object"):
            self.assertIn(part, text)
        self.assertIn("override: true on a source with no licence",
                      "\n".join(check_licences(SOURCES, {"src_none": {**OVERLAY["src_none"], "override": True}})))

    def test_accepts_a_loaded_state_and_reads_the_file_at_its_root(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / OVERLAY_PATH).parent.mkdir(parents=True)
            (root / OVERLAY_PATH).write_text(json.dumps({"src_ghost": OVERLAY["src_none"]}), encoding="utf-8")
            self.assertEqual(len(check_licences(SOURCES, root=root)), 1)

            class State:  # what validate holds: .sources and .root
                sources = SOURCES

            State.root = root
            self.assertEqual(len(check_licences(State)), 1)
            self.assertEqual(check_licences(State(), overlay={}), [])


class TestLoader(unittest.TestCase):
    def test_loader_skips_the_overlay_file_and_applies_it(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shutil.copytree(REPO_ROOT / "policy", root / "policy")
            (root / "data" / "sources").mkdir(parents=True)
            sources = [{"id": "src_none", "title": "None", "publisher": "P", "url": "https://example.org/n",
                        "authority_tier": "tier_1_official", "is_primary": True},
                       {"id": "src_own", "title": "Own", "publisher": "P", "url": "https://example.org/o",
                        "authority_tier": "tier_1_official", "is_primary": True, "license": "CC BY 4.0"}]
            (root / "data" / "sources" / "all.json").write_text(json.dumps(sources), encoding="utf-8")
            (root / OVERLAY_PATH).write_text(json.dumps(OVERLAY), encoding="utf-8")
            state = load_repository(root)
            self.assertEqual(sorted(state.sources), ["src_none", "src_own"])
            self.assertEqual(state.sources["src_none"]["license"], "US Public Domain")
            self.assertEqual(state.sources["src_own"]["license"], "CC BY 4.0")
            # The raw file's records (what validate checks against the source schema) are unchanged.
            raw = next(items for kind, fp, items in state.raw_files if kind == "source_list")
            self.assertNotIn("license", next(s for s in raw if s["id"] == "src_none"))
            self.assertEqual(check_licences(state), [])


class TestRealOverlay(unittest.TestCase):
    """The committed file: sound in itself. Whether every id is a real source is `check_licences(state)`'s job
    in `validate` (it needs the whole ledger, which a unit test does not load)."""

    def test_entries_are_well_formed_and_consistent(self) -> None:
        overlay = load_overlay(REPO_ROOT)
        self.assertGreater(len(overlay), 0)
        self.assertEqual(check_licences({sid: {} for sid in overlay}, overlay), [])
        for sid, entry in overlay.items():
            self.assertRegex(sid, r"^src_[a-z0-9_]+$")
            # The stated answer agrees with what the licence text says, where the text says anything.
            guess = classify(entry["license"])[0]
            if guess != "unclear":
                self.assertEqual(entry["commercial_use"], guess, sid)

    def test_matches_its_schema(self) -> None:
        try:
            from jsonschema import Draft202012Validator
        except ImportError:
            self.skipTest("jsonschema not installed")
        schema = json.loads((REPO_ROOT / "schemas" / "licences.schema.json").read_text(encoding="utf-8"))
        errors = [e.message for e in Draft202012Validator(schema).iter_errors(load_overlay(REPO_ROOT))]
        self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()
