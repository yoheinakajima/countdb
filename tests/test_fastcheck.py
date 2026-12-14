"""The fast check (countdb/fastcheck.py, `validate --fast`) reports what the full validate and sense
check report for the changed files, without loading the ledger."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from countdb.fastcheck import is_ledger_file, needle_pattern, run_fastcheck
from countdb.loader import load_repository
from countdb.sense import check_sense
from countdb.validate import SchemaChecker, validate_repository
from pipeline_world import changeset, make_world, obs, write

NEW = "ledger/2026/2026-12-13-new-atms.json"


def quiet(_msg: str) -> None:
    pass


class FastCheckTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = make_world(Path(self._tmp.name))

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def fast(self, rel: str = NEW, status: str = "A", **kw):
        return run_fastcheck(self.root, [(status, rel)], log=quiet, workers=1, **kw)

    def full_errors(self) -> list[str]:
        checker = SchemaChecker(self.root)
        state = load_repository(self.root, check_file=checker)
        return validate_repository(state, schema_checker=checker).errors

    def test_the_tiny_world_is_valid(self) -> None:
        self.assertEqual(self.full_errors(), [])

    def test_a_clean_changeset_passes(self) -> None:
        write(self.root, NEW, changeset("cs_2026_12_13_new_atms", [
            obs("obs_br_atm_2023", entity="economy.atm", value=181_000),
            obs("obs_sp_human_2024", region="iso:BR-SP", value=44_500_000, end="2024-12-31",
                clocks={"counted_at_start": "2024-12-31", "counted_at_end": "2024-12-31",
                        "reported_at": "2025-06-30", "discovered_at": "2026-12-13"}),
        ]))
        r = self.fast()
        self.assertTrue(r["ok"], r["errors"])
        self.assertEqual(r["observations"], 2)
        self.assertEqual(r["ledger"]["observation_ids"], 9)          # 7 in the ledger and 2 new
        self.assertEqual(r["names"]["regions"]["iso:BR-SP"], "São Paulo")  # a region registered by a changeset
        self.assertIn("src_test_stats_2024", r["sources"])
        self.assertEqual(sorted(r["observation_ids"]), ["obs_br_atm_2023", "obs_sp_human_2024"])
        for step in ("changed_files", "ledger_scan", "registries", "validate", "sense", "total"):
            self.assertIn(step, r["timings"])
        self.assertIn("self", r["peak_memory_mb"])

    def test_the_licence_files_beside_the_source_lists_are_not_read_as_sources(self) -> None:
        # data/sources/ also holds the licence overlay and the public filter (countdb/licences.py),
        # which are objects, not lists of sources; the intake crashed on them (issue #17).
        from countdb.fastcheck import load_registries
        from countdb.quotes import load_sources_for
        write(self.root, "data/sources/licences.json", {"src_test_stats_2024": {
            "license": "CC BY 4.0", "license_url": "https://creativecommons.org/licenses/by/4.0/",
            "commercial_use": "yes", "confidence": "high"}})
        write(self.root, "data/sources/public_filter.json", {"exclude_reuse": []})
        write(self.root, NEW, changeset("cs_2026_12_14_new_atm", [obs("obs_br_atm_2023", entity="economy.atm", value=181_000)]))
        r = self.fast()
        self.assertTrue(r["ok"], r["errors"])
        state = load_registries(self.root)
        self.assertEqual(sorted(state.sources), ["src_test_stats_2024"])
        self.assertEqual(state.sources["src_test_stats_2024"].get("license"), "CC BY 4.0")  # the overlay applies
        self.assertEqual(sorted(load_sources_for(self.root, [])), ["src_test_stats_2024"])

    def test_problems_get_the_messages_validate_gives(self) -> None:
        write(self.root, NEW, changeset("cs_2026_12_13_new_atms", [
            obs("obs_br_human_2022", value=5),                         # an id already in the ledger
            obs("obs_nowhere", region="nowhere"),                      # unknown region
            obs("obs_no_thing", entity="economy.nothing"),             # unknown thing
            obs("obs_no_source", citation={"source_id": "src_missing", "locator": "p. 1",
                                           "verbatim_excerpt": "There were 1,000 of them."}),
            obs("obs_late", clocks={"counted_at_start": "2023-12-31", "counted_at_end": "2023-12-31",
                                    "reported_at": "2023-01-01", "discovered_at": "2026-12-13"}),  # reported before the end
            obs("obs_fix_nothing", supersedes_observation_id="obs_nope", correction_reason="Typo."),
            obs("obs_fix_no_reason", supersedes_observation_id="obs_br_human_2023"),
            obs("obs_bad_schema", value=-1),
        ]))
        fast = self.fast()
        self.assertFalse(fast["ok"])
        joined = "\n".join(fast["errors"])
        self.assertIn("observation:obs_br_human_2022", joined)
        # Apart from the duplicate (the full run names the file by its absolute path), every message is
        # the one `validate` gives for the same ledger.
        full = [e for e in self.full_errors() if "Duplicate canonical ID" not in e]
        mine = [e for e in fast["errors"] if "Duplicate canonical ID" not in e]
        self.assertEqual(sorted(mine), sorted(full))
        for oid in ("obs_nowhere", "obs_no_thing", "obs_no_source", "obs_late", "obs_fix_nothing", "obs_fix_no_reason"):
            self.assertIn(oid, joined)
        self.assertIn("schema error", joined)

    def test_corrections_carry_the_figure_they_replace(self) -> None:
        write(self.root, NEW, changeset("cs_2026_12_13_fix", [
            obs("obs_br_human_2023_fixed", value=203_100_000, supersedes_observation_id="obs_br_human_2023",
                correction_reason="The yearbook's revised table."),
        ]))
        r = self.fast()
        self.assertTrue(r["ok"], r["errors"])
        (corr,) = r["corrections"]
        self.assertEqual(corr["target"]["value"], 203_000_000)
        self.assertEqual(corr["target"]["ledger_file"], "ledger/2025/2025-01-01-base-population.json")

    def test_duplicate_registry_ids_from_the_change_are_reported(self) -> None:
        write(self.root, NEW, changeset("cs_2026_12_13_regs", [obs("obs_new_one")],
                                        regions=[{"id": "iso:BR-SP", "name": "Sao Paulo", "level": "admin1", "parent_id": "iso:BR"}]))
        r = self.fast()
        self.assertIn("region:iso:BR-SP", "\n".join(r["errors"]))
        self.assertEqual(r["registers"]["regions"], ["iso:BR-SP"])

    def test_other_changes_need_the_full_run(self) -> None:
        r = run_fastcheck(self.root, [("M", "countdb/cli.py"), ("D", "ledger/2025/2025-01-01-base-population.json")],
                          log=quiet, workers=1)
        self.assertFalse(r["ok"])
        joined = "\n".join(r["errors"])
        self.assertIn("needs the full run", joined)
        self.assertIn("append-only", joined)

    def test_sense_flags_match_the_whole_ledger_sense_check(self) -> None:
        # A series of ATM counts from one source, then figures 100 times off it, one in a year the
        # source already has (twin).
        series = [obs(f"obs_br_atm_{y}", entity="economy.atm", value=170_000 + 1000 * (y - 2015), end=f"{y}-12-31",
                      clocks={"counted_at_start": f"{y}-12-31", "counted_at_end": f"{y}-12-31",
                              "reported_at": f"{y + 1}-06-30", "discovered_at": "2026-12-01"})
                  for y in range(2015, 2022)]
        write(self.root, "ledger/2026/2026-04-01-atm-series.json", changeset("cs_2026_04_01_atm_series", series))
        write(self.root, NEW, changeset("cs_2026_12_13_odd", [
            obs("obs_br_atm_2023_odd", entity="economy.atm", value=18_000_000),
            obs("obs_br_atm_2022_twin", entity="economy.atm", value=18_000_000, end="2022-12-31"),
            obs("obs_us_human_2024", region="iso:US", value=336_000_000, end="2024-12-31",
                clocks={"counted_at_start": "2024-12-31", "counted_at_end": "2024-12-31",
                        "reported_at": "2025-06-30", "discovered_at": "2026-12-13"}),
        ]))
        fast = self.fast()
        state = load_repository(self.root)
        full = check_sense(state, only_files=[NEW])

        def key(f):
            return (f["rule"], tuple(sorted(f["observation_ids"])), f["value"], f["expected"])
        self.assertEqual(sorted(map(key, fast["sense"]["flags"])), sorted(map(key, full["flags"])))
        self.assertEqual(fast["sense"]["summary"], full["summary"])
        self.assertIn("twin", {f["rule"] for f in full["flags"]})  # the check is not vacuous
        self.assertEqual(fast["sense"]["open"], len(full["flags"]))

    def test_ledger_wide_warnings_are_left_out(self) -> None:
        # A secondary source without cites_source_id elsewhere in the registries is not this change's concern.
        src = json.loads((self.root / "data/sources/all.json").read_text())
        src.append(dict(src[0], id="src_other_secondary", is_primary=False))
        (self.root / "data/sources/all.json").write_text(json.dumps(src))
        write(self.root, NEW, changeset("cs_2026_12_13_new_atms", [obs("obs_br_atm_2023", entity="economy.atm", value=181_000)]))
        r = self.fast()
        self.assertTrue(r["ok"])
        self.assertEqual(r["warnings"], [])
        self.assertGreaterEqual(r["ledger_wide_warnings"], 1)

    def test_ledger_file_names(self) -> None:
        self.assertTrue(is_ledger_file("ledger/2026/2026-12-13-issue-42-economy-atm.json"))
        for bad in ("ledger/2025/2026-12-13-x.json", "ledger/2026/2026-12-13-X.json", "ledger/2026/notes.json",
                    "data/regions/x.json", "ledger/2026/2026-12-13-x.json.bak", "ledger/2026/sub/2026-12-13-x.json",
                    "ledger/2026/2026-12-13-../x.json"):
            self.assertFalse(is_ledger_file(bad), bad)

    def test_needle_pattern(self) -> None:
        import re
        pat = re.compile(needle_pattern(["economy.atm"], ["obs_a.b"]))
        self.assertTrue(pat.search(b'{"entity_id": "economy.atm"}'))
        self.assertFalse(pat.search(b'{"entity_id": "economy.atms"}'))
        self.assertTrue(pat.search(b'"supersedes_observation_id": "obs_a.b"'))
        self.assertFalse(pat.search(b'"obs_aXb"'))
        self.assertIsNone(needle_pattern([], []))


if __name__ == "__main__":
    unittest.main()
