"""Source licences (countdb/licences.py): the overlay in data/sources/licences.json, how the loader applies it
without touching the ledger's records, what `check_licences` reports, and how a source's terms are worked out."""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from countdb.licences import (OVERLAY_PATH, PUBLIC_FILTER_PATH, apply_overlay, apply_public_filter, check_licences, classify,
                              effective, load_overlay, load_public_filter, redundant_entries, reuse_code, reuse_from_license)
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


class TestReuseTags(unittest.TestCase):
    def test_mapping(self) -> None:
        cases = {
            "CC0 1.0": ["open"], "CC0-1.0": ["open"], "US Public Domain": ["open"], "Public domain (CIA World Factbook)": ["open"],
            "CC BY 4.0": ["open"], "CC-BY-4.0": ["open"], "CC BY 3.0 IGO": ["open"], "Creative Commons Attribution International (CC BY)": ["open"],
            "Creative Commons Attribution for Intergovernmental Organisations (CC BY-IGO)": ["open"],
            "CC BY 4.0 (Eurostat reuse policy)": ["open"], "Open Government Licence v3.0": ["open"], "OGL-UK-3.0": ["open"],
            "Licence Ouverte / Open Licence (Etalab)": ["open"], "Datenlizenz Deutschland - Namensnennung 2.0": ["open"],
            "Government of Japan Standard Terms of Use (compatible with CC BY 4.0)": ["open"], "PeeringDB AUP / CC0 public data": ["open"],
            "OECD Terms and Conditions (CC BY 4.0 for OECD Data Explorer)": ["open"], "ODC-By-1.0": ["open"], "MIT": ["open"],
            "CC BY-SA 4.0": ["share_alike"], "CC-BY-SA-4.0": ["share_alike"], "ODbL-1.0": ["share_alike"],
            "Open Database License (ODC-ODbL)": ["share_alike"], "ODbL 1.0 (OpenStreetMap contributors)": ["share_alike"],
            "CC BY-NC-SA 3.0 IGO": ["non_commercial", "share_alike"], "CC-BY-NC-SA-4.0": ["non_commercial", "share_alike"],
            "CC BY-NC-ND 4.0": ["non_commercial", "no_derivatives"], "CC BY-NC 4.0": ["non_commercial"],
            "CC BY-ND 4.0": ["no_derivatives"], "IUCN (non-commercial reproduction permitted)": ["non_commercial"],
            "Copyright Health Forum LLC": ["restricted"], "All rights reserved": ["restricted"],
            "AAMC terms of use": ["unclear"], "Other": ["unclear"], "": ["unclear"], None: ["unclear"], "license": ["unclear"],
            "Open data, stat.gov.kz": ["unclear"], "OECD Terms and Conditions (https://www.oecd.org/termsandconditions/)": ["unclear"],
            "NASA open data": ["unclear"], "Data licence Germany - attribution - version 2.0": ["open"],
            "Statistics Canada Open Licence": ["open"], "Statistics Denmark open data, free use with source": ["open"],
            "INE reuse conditions (free reuse with attribution)": ["open"], "INEGI Términos de libre uso de la información": ["open"],
            "GUS Local Data Bank (open data, source to be cited)": ["open"], "Public press release": ["unclear"], "LicenseRef-Custom": ["unclear"],
        }
        for text, tags in cases.items():
            self.assertEqual(reuse_from_license(text), tags, text)

    def test_every_licence_text_in_the_repository_gets_a_tag(self) -> None:
        # The sources the repository itself holds (core_sources.json, world_sources.json): none fails to classify.
        for fp in (REPO_ROOT / "data" / "sources").glob("*_sources.json"):
            for src in json.loads(fp.read_text(encoding="utf-8")):
                tags = effective(src)["reuse"]
                self.assertTrue(tags and all(t for t in tags), src["id"])
                self.assertTrue(len(tags) == 1 or not ({"restricted", "unclear"} & set(tags)), src["id"])

    def test_codes_and_commercial_follow_the_tags(self) -> None:
        self.assertEqual(reuse_code(["non_commercial", "share_alike"]), "ns")
        self.assertEqual(effective({"license": "CC BY-NC-SA 3.0 IGO"})["commercial_use"], "no")
        self.assertEqual(effective({"license": "ODbL-1.0"})["commercial_use"], "yes")
        self.assertEqual(effective({"license": "Copyright X"})["commercial_use"], "unclear")

    def test_overlay_reuse_wins_and_is_checked(self) -> None:
        sources = {"src_a": {"id": "src_a"}}
        entry = {"license": "Custom terms", "commercial_use": "no", "reuse": ["non_commercial", "no_derivatives"],
                 "evidence_url": "https://example.org/terms", "confidence": "high", "attribution_required": True}
        apply_overlay(sources, {"src_a": entry})
        e = effective(sources["src_a"])
        self.assertEqual((e["reuse"], e["confidence"], e["evidence_url"], e["attribution_required"]),
                         (["non_commercial", "no_derivatives"], "high", "https://example.org/terms", True))
        self.assertEqual(check_licences(sources, {"src_a": entry}), [])
        for bad, part in (({"reuse": ["restricted", "open"]}, "stand alone"), ({"reuse": ["bogus"]}, "reuse must be"),
                          ({"reuse": ["open", "open"]}, "reuse must be"), ({"commercial_use": "yes"}, "contradicts"),
                          ({"reuse": ["open"]}, "commercial_use no needs"), ({"confidence": 3}, "confidence must be text"),
                          ({"evidence_url": "x"}, "evidence_url must be"), ({"attribution_required": "yes"}, "attribution_required")):
            self.assertIn(part, "\n".join(check_licences(sources, {"src_a": {**entry, **bad}})), bad)
        # Entry without reuse: the licence text is classified; a lone commercial_use no still tags non_commercial.
        s2 = {"src_b": {"id": "src_b"}}
        apply_overlay(s2, {"src_b": {"license": "Weird", "commercial_use": "no"}})
        self.assertEqual(effective(s2["src_b"])["reuse"], ["non_commercial"])


class TestPublicFilterFile(unittest.TestCase):
    def test_default_is_empty_and_tags_are_checked(self) -> None:
        self.assertEqual(load_public_filter(REPO_ROOT), [])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertEqual(load_public_filter(root), [])
            (root / PUBLIC_FILTER_PATH).parent.mkdir(parents=True)
            (root / PUBLIC_FILTER_PATH).write_text('{"exclude_reuse": ["restricted", "non_commercial"]}', encoding="utf-8")
            self.assertEqual(load_public_filter(root), ["restricted", "non_commercial"])
            (root / PUBLIC_FILTER_PATH).write_text('{"exclude_reuse": ["secret"]}', encoding="utf-8")
            with self.assertRaises(ValueError):
                load_public_filter(root)

    def test_apply_removes_sources_and_their_observations_in_memory(self) -> None:
        class State:
            sources = {"src_r": {"id": "src_r", "license": "All rights reserved"}, "src_o": {"id": "src_o", "license": "CC0 1.0"}}
            observations = {"o1": {"citation": {"source_id": "src_r"}}, "o2": {"citation": {"source_id": "src_o"}}}

        self.assertEqual(apply_public_filter(State, []), {"sources": 0, "observations": 0})
        self.assertEqual(len(State.observations), 2)
        self.assertEqual(apply_public_filter(State, ["restricted"]), {"sources": 1, "observations": 1})
        self.assertEqual((sorted(State.sources), sorted(State.observations)), (["src_o"], ["o2"]))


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
        self.assertEqual(effective({"id": "src_x"}), {"commercial_use": "unclear", "reuse": ["unclear"]})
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
