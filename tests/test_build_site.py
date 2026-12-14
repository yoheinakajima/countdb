"""The atlas data files: a small core, with breakdowns, yearly series, county packs and provenance fetched on demand."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from countdb.build_site import (
    FINE_LEVELS,
    FRONTIER_TASK_LIMIT,
    LONG_SERIES_YEARS,
    OFFICIAL_METHODS,
    TALLY_METHOD,
    TextTable,
    decode_texts,
    compile_site,
    detail_bucket,
    kept_reviews,
    pack_rows,
    read_detail,
    series_points,
    series_runs,
    unpack_rows,
    write_site,
    yearly_series,
)
from countdb.build_site import _method_code
from countdb.embed import build_entity_embeddings
from countdb.loader import canonical_breakdown_key
from countdb.planner import generate_frontier
from countdb.reconcile import reconcile_repository
from test_countdb import load_seed

REPO_ROOT = Path(__file__).resolve().parent.parent
# Small enough that the seed data is split into several provenance, pack and series files.
SMALL = {"detail": 6_000, "pack": 3_000, "series": 400}


def size_of(obj) -> int:
    return len(json.dumps(obj, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))


class TestBuildSite(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        # The seed changesets with today's registries: the build step already compiles the full
        # ledger, so running it again here would only double the time and memory a check needs.
        cls.state = load_seed()
        cls.emb = build_entity_embeddings(cls.state, write_disk=False)
        cls.rec = reconcile_repository(cls.state, write_disk=False)
        cls.plan = generate_frontier(cls.state, reconciled=cls.rec, write_disk=False, keep_tasks=FRONTIER_TASK_LIMIT)
        cls.files = compile_site(cls.state, cls.rec, cls.plan, cls.emb, cls.rec["as_of"], limits=SMALL)
        cls.core = cls.files["core.json"]

    def test_comparison_pairs_ride_in_the_core(self) -> None:
        compare = self.core["compare"]
        ids = {e["id"] for e in self.core["entities"]}
        self.assertIn("gn.airfield", [a for a, _b, _note in compare])
        self.assertTrue(all(a in ids and b in ids and len(note) >= 20 for a, b, note in compare), compare)
        self.assertLess(size_of(compare), 6_000)  # the first view loads the core

    def all_rows(self) -> dict[tuple[str, str, str], list]:
        """Every cell row of every file, keyed by (region id, entity id, breakdown key)."""
        core = self.core
        out: dict[tuple[str, str, str], list] = {}

        def take(region_id: str, eid: str, bk: str, row: list) -> None:
            self.assertNotIn((region_id, eid, bk), out)
            out[(region_id, eid, bk)] = row

        for eid, block in core["cells"].items():
            for row in unpack_rows(block):
                take(core["regions"][row[0]]["id"], eid, "", row)
        for eid in core["parts"]:
            part = self.files[f"parts/{eid}.json"]
            self.assertNotIn("", part["cells"])
            for bk, block in part["cells"].items():
                for row in unpack_rows(block):
                    take(core["regions"][row[0]]["id"], eid, bk, row)
        for continent, name in core["sub"].items():
            sub = self.files[name]
            self.assertEqual(sub["continent"], continent)
            for eid, by_bk in sub["cells"].items():
                for bk, block in by_bk.items():
                    for row in unpack_rows(block):
                        region = core["regions"][row[0]]
                        # Only first-level regions, of countries that have their own total for the thing.
                        self.assertEqual(region["level"], "admin1")
                        self.assertIn((region["parent_id"], eid), self.country_totals())
                        take(region["id"], eid, bk, row)
        for country_id, info in core["packs"].items():
            seen_groups = set()
            # Pack files are shared between countries; a country's groups say which files hold them.
            numbers = sorted(set(info["groups"].values()))
            self.assertEqual(len(numbers), info["files"])
            for n in numbers:
                pack = self.files[f"{info['prefix']}{n}.json"]
                self.assertIn(country_id, pack["countries"])
                for group_id, group in pack["groups"].items():
                    if group_id not in info["groups"]:
                        continue  # another country's group in a shared file
                    self.assertEqual(info["groups"][group_id], n)
                    seen_groups.add(group_id)
                    for eid, by_bk in group["cells"].items():
                        for bk, block in by_bk.items():
                            for row in unpack_rows(block):
                                take(group["regions"][row[0]][0], eid, bk, row)
            self.assertEqual(seen_groups, set(info["groups"]))
        return out

    def country_totals(self) -> set[tuple[str, str]]:
        return {(c["region_id"], c["entity_id"]) for c in self.rec["cells"]
                if not c["breakdown_key"] and self.state.regions[c["region_id"]]["level"] == "country"}

    def test_regions_figures_wait_in_continent_files(self) -> None:
        core = self.core
        self.assertTrue(core["sub"], "the seed has first-level regions with figures")
        totals = self.country_totals()
        for eid, block in core["cells"].items():
            for row in unpack_rows(block):
                region = core["regions"][row[0]]
                if region["level"] == "admin1" and region["parent_id"] in {r["id"] for r in core["regions"] if r["level"] == "country"}:
                    # A region stays in the core only while its country has no total of its own.
                    self.assertNotIn((region["parent_id"], eid), totals)

    def test_every_cell_has_exactly_one_row(self) -> None:
        core = self.core
        rows = self.all_rows()
        cells = {(c["region_id"], c["entity_id"], c["breakdown_key"]): c for c in self.rec["cells"]}
        self.assertEqual(set(rows), set(cells))
        self.assertEqual(sum(info["places"] for info in core["packs"].values()),
                         sum(1 for r in self.state.regions.values() if r["level"] in FINE_LEVELS))
        self.assertEqual(sum(info["cells"] for info in core["packs"].values()),
                         sum(1 for rid, _, _ in rows if self.state.regions[rid]["level"] in FINE_LEVELS))
        # The core lists no second-level place or town, and holds no breakdown rows.
        self.assertFalse([r for r in core["regions"] if r["level"] in FINE_LEVELS])
        for key, row in rows.items():
            best = cells[key]["best"]
            self.assertAlmostEqual(row[1], best["value"], delta=0.5)
            self.assertEqual(bool(row[7] & core["flags"]["inferred"]), best["is_inferred"])
            self.assertEqual(core["methods"][row[4]], best["origin"] if best["is_inferred"] else best["methodology"]["type"])
            self.assertEqual(row[5], int(best["clocks"]["counted_at_end"][:4]))
        self.assertNotIn("citation", json.dumps(core))
        by_level: dict[str, dict[str, int]] = {}
        for (rid, eid, bk) in rows:
            if not bk:
                level = self.state.regions[rid]["level"]
                by_level.setdefault(eid, {})[level] = by_level.setdefault(eid, {}).get(level, 0) + 1
        self.assertEqual(core["by_level"], by_level)
        self.assertEqual(core["dimensions"]["sex"]["buckets"][:2], ["female", "male"])
        for eid, (first, last, n) in core["series_span"].items():
            self.assertLess(first, last)
            self.assertGreater(n, 0)
            self.assertIn("", core["series"][eid])

    def test_row_packing_round_trips(self) -> None:
        rows = [[3, 10, 0, 0, 1, 2020, 50, 0], [1, 20, 1990, 5, 1, 2020, 50, 0], [2, 30, 0, 0, 2, 2019, 40, 1]]
        block = pack_rows(rows)
        self.assertEqual(block["d"], [1, 2020, 50, 0])
        self.assertEqual(block["r"], [[1, 20, 1990, 5], [2, 30, 0, 0, 2, 2019, 40, 1], [3, 10]])
        self.assertEqual(unpack_rows(block), sorted(rows))

    def test_text_table_round_trips(self) -> None:
        texts = [
            "Eurostat demo_r_pjanaggr3, unit NR, NUTS 2024 code TRC21, sex F, age TOTAL; official estimate.",
            "Eurostat demo_r_pjanaggr3, unit NR, NUTS 2024 code TRC22, sex F, age TOTAL; official estimate.",
            "short", "Tabelle 12411-0015, Zeile München, Landeshauptstadt", "Tabelle 12411-0015, Zeile Nürnberg, Landeshauptstadt",
            "count \U0001F600 of things in the table, row 1", "count \U0001F600 of things in the table, row 2",
            "count of things in the table, row 2", "aaaaaaaaaaaaaaaaaaaaaaaa", "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", "aaaaaaaaaaaaaaaaaaaaaaaa",
        ]
        table = TextTable()
        positions = [table.add(t) for t in texts]
        self.assertEqual(table.add(""), 0)
        self.assertEqual(table.add(None), 0)
        self.assertEqual(positions[-1], positions[-3])  # the same text is stored once
        decoded = decode_texts(json.loads(json.dumps(table.entries)))
        self.assertEqual([decoded[p - 1] for p in positions], texts)
        self.assertEqual(table.entries[1], [55, 38, "2"])
        self.assertIsInstance(table.entries[5], str)  # outside the BMP: stored plain, and so is the next
        self.assertIsInstance(table.entries[6], str)

    def test_places_file_lists_every_fine_place(self) -> None:
        places = self.files["places.json"]
        core_regions = self.core["regions"]
        fine = {r["id"]: r for r in self.state.regions.values() if r["level"] in FINE_LEVELS}
        self.assertEqual({row[0] for row in places["rows"]}, set(fine))
        for row in places["rows"][:: max(1, len(places["rows"]) // 200)]:
            parent = core_regions[row[2]]["id"] if row[2] >= 0 else places["rows"][-2 - row[2]][0]
            self.assertEqual(parent, fine[row[0]]["parent_id"])
            self.assertEqual(row[1], fine[row[0]]["name"])
        self.assertLess(size_of(places), 1_500_000)
        # Pack region rows agree with the registry, and every pack group is a first-level region.
        for country_id, info in self.core["packs"].items():
            for group_id in info["groups"]:
                self.assertIn(self.state.regions[group_id]["level"], ("admin1", "country"))

    def test_yearly_series(self) -> None:
        obs = lambda y, v, s: {"value": v, "clocks": {"counted_at_end": f"{y}-12-31"}, "citation": {"source_id": s}}  # noqa: E731
        # Newest and best first, as reconcile hands them over; the second 2020 loses to the first.
        history = [obs(2021, 5, "a"), obs(2020, 4, "a"), obs(2020, 99, "b"), obs(2018, 2, "a"), obs(2000, 1, "a"), obs(1999, 7, "b")]
        points = yearly_series(history)
        self.assertEqual(points, [(1999, 7, "b"), (2000, 1, "a"), (2018, 2, "a"), (2020, 4, "a"), (2021, 5, "a")])
        index, sources = {}, []
        runs = series_runs(points, 9, index, sources)
        self.assertEqual(runs, [[9, 0, 1999, [7]], [9, 1, 2000, [1]], [9, 1, 2018, [2, None, 4, 5]]])
        self.assertEqual(series_points(runs, sources), {9: points})

    def test_series_files_match_the_history(self) -> None:
        core = self.core
        want: dict[tuple[str, str, str], list] = {}
        for c in self.rec["cells"]:
            points = yearly_series(c["history"])
            if len(points) > 1:
                want[(c["region_id"], c["entity_id"], c["breakdown_key"])] = points
        self.assertTrue(want, "the seed data should hold at least one cell counted in two different years")
        got: dict[tuple[str, str, str], list] = {}
        shared_used = 0
        for eid, by_dims in core["series"].items():
            for dims, where in by_dims.items():
                if isinstance(where, str):  # a small series in a shared file, keyed "entity|dims"
                    shared = self.files[f"series/{where}.json"]
                    self.assertLess(size_of(shared), 2 * SMALL["series"] + 2_000)
                    parts = [shared["series"][f"{eid}|{dims}"]]
                    shared_used += 1
                else:
                    names = [f"series/{eid}" + (f"~{dims.replace('&', '~')}" if dims else "") + ("" if n == 1 else f".{n}") + ".json"
                             for n in range(1, where + 1)]
                    parts = [self.files[name] for name in names]
                for f in parts:
                    self.assertLess(size_of(f), 4 * SMALL["series"] + 2_000)
                    for bk, rows in f["rows"].items():
                        self.assertEqual("&".join(p.split("=")[0] for p in bk.split("&")) if bk else "", dims)
                        for ri, points in series_points(rows, f["sources"]).items():
                            got.setdefault((core["regions"][ri]["id"], eid, bk), []).extend(points)
        for info in core["packs"].values():
            for n in sorted(set(info["groups"].values())):
                for group_id, group in self.files[f"{info['prefix']}{n}.json"]["groups"].items():
                    if group_id not in info["groups"]:
                        continue
                    for eid, by_bk in group["series"].items():
                        for bk, rows in by_bk.items():
                            for li, points in series_points(rows, group["sources"]).items():
                                got.setdefault((group["regions"][li][0], eid, bk), []).extend(points)
        self.assertTrue(shared_used, "the seed data should put at least one small series in a shared file")
        self.assertEqual({k: sorted(v) for k, v in got.items()}, want)
        rows = self.all_rows()
        for key, points in want.items():
            self.assertEqual(rows[key][2], points[0][0])  # first year, for "since 1990" without the series file
            self.assertIn(points[0][2], self.state.sources)
        self.assertEqual(core["summary"]["series_points"], sum(len(p) for p in want.values()))

    def test_detail_files_carry_provenance_for_every_cell(self) -> None:
        index = self.files["detail/index.json"]
        self.assertGreater(index["files"], 2, "the small limits should split the seed provenance")
        for cell in self.rec["cells"]:
            eid, best = cell["entity_id"], cell["best"]
            n = index["groups"][eid][detail_bucket(self.state.regions[cell["region_id"]], self.state.regions)]
            entry = read_detail(self.files[f"detail/{n}.json"], eid, cell["region_id"], cell["breakdown_key"])
            self.assertAlmostEqual(entry["value"], best["value"], delta=abs(best["value"]) * 1e-5 + 1e-9)
            self.assertEqual(entry["how"], (best.get("methodology") or {}).get("how_summary"))
            self.assertEqual(entry["notes"], (best.get("methodology") or {}).get("coverage_notes") or None)
            self.assertEqual(entry["method"], best["methodology"]["type"])
            self.assertEqual(entry["clocks"]["end"], best["clocks"]["counted_at_end"])
            self.assertEqual(entry["score"][5], best["score"]["effective_score"])
            cite = best.get("citation")
            if cite:
                self.assertIn(entry["source"], self.state.sources)
                self.assertEqual(entry["quote"], cite["verbatim_excerpt"])
                self.assertEqual(entry["locator"], cite["locator"])
            if (best.get("lineage") or {}).get("formula"):
                self.assertEqual(entry["formula"], best["lineage"]["formula"])
        for n in range(1, index["files"] + 1):
            f = self.files[f"detail/{n}.json"]
            for conflict in f["conflicts"]:
                self.assertIn(conflict["bk"], f["cells"][conflict["entity_id"]][conflict["region_id"]])
        # Every cell with a conflict record lists one or two disagreements: the one about the figure shown
        # (now: 1, which also sets the conflict flag) and the widest, each with the year(s) it is about.
        listed = {}
        for n, f in self.files.items():
            if n.startswith("detail/") and "conflicts" in f:
                for c in f["conflicts"]:
                    listed.setdefault((c["entity_id"], c["region_id"], c["bk"]), []).append(c)
        self.assertEqual(set(listed), {(c["entity_id"], c["region_id"], canonical_breakdown_key(c.get("breakdown"))) for c in self.rec["conflicts"]})
        core_rows = {(eid, self.core["regions"][r[0]]["id"]): r for eid, block in self.core["cells"].items() for r in unpack_rows(block)}
        for key, entries in listed.items():
            self.assertLessEqual(len(entries), 2, key)
            self.assertLessEqual(sum(1 for c in entries if c.get("now")), 1, key)
            for c in entries:
                self.assertTrue(c["years"] and all(isinstance(y, int) for y in c["years"]), c)
            if not key[2] and key[:2] in core_rows:
                self.assertEqual(any(c.get("now") for c in entries), bool(core_rows[key[:2]][7] & 4), key)
        self.assertNotIn("frontier.json", self.files)  # the site no longer lists open tasks

    def test_honest_progress_numbers(self) -> None:
        """A thing counted once per place: all such pairs, those from a full count or a registry,
        those a crowd mapped, and those followed for ten years or more."""
        totals = [c for c in self.rec["cells"] if not canonical_breakdown_key(c.get("breakdown"))]
        summary = self.core["summary"]
        self.assertEqual(summary["pairs"], len(totals))
        self.assertEqual(summary["pairs"], len({(c["region_id"], c["entity_id"]) for c in totals}))
        code = lambda c: _method_code(c["best"])
        self.assertEqual(summary["pairs_official"], sum(code(c) in OFFICIAL_METHODS for c in totals))
        self.assertEqual(summary["pairs_tally"], sum(code(c) == TALLY_METHOD for c in totals))
        self.assertEqual(summary["pairs_decade"], sum(len(yearly_series(c.get("history") or [])) >= LONG_SERIES_YEARS for c in totals))
        self.assertGreater(summary["pairs_official"], 0)
        self.assertLess(summary["pairs_official"] + summary["pairs_tally"], summary["pairs"] + 1)
        self.assertLess(summary["pairs"], summary["cells"] + 1)

    def test_deep_file_counts_places_below_country_level(self) -> None:
        core, deep = self.core, self.files["deep.json"]["things"]
        self.assertEqual(core["deep"], "deep.json")
        by_id = self.state.regions
        want: dict[str, dict[str, list[int]]] = {}
        for c in self.rec["cells"]:
            region = by_id[c["region_id"]]
            if canonical_breakdown_key(c.get("breakdown")) or region["level"] not in ("admin1", *FINE_LEVELS):
                continue
            up = region
            while up and up["level"] != "country":
                up = by_id.get(up.get("parent_id"))
            if up:
                want.setdefault(c["entity_id"], {}).setdefault(up["id"], [0, 0])[region["level"] != "admin1"] += 1
        got = {eid: {core["regions"][i]["id"]: [a, b] for i, a, b in rows} for eid, rows in deep.items()}
        self.assertEqual(got, want)
        self.assertTrue(any(b for rows in deep.values() for _, _, b in rows))
        self.assertLess(size_of(self.files["deep.json"]), 40 * sum(len(rows) for rows in deep.values()) + 2_000)

    def test_kept_reviews_mark_their_cells(self) -> None:
        cell = next(c for c in self.rec["cells"] if not c["best"].get("is_inferred") and not canonical_breakdown_key(c.get("breakdown")))
        other = next(c for c in self.rec["cells"] if c is not cell and not c["best"].get("is_inferred"))
        report = {"flags": [
            {"rule": "size", "observation_id": cell["best"]["id"], "observation_ids": [cell["best"]["id"]],
             "verdict": "real", "review_note": "Checked against the source table."},
            {"rule": "jump", "observation_id": other["best"]["id"], "observation_ids": [other["best"]["id"]], "verdict": None},
            {"rule": "twin", "observation_id": None, "observation_ids": ["obs_gone"], "verdict": "source_error", "review_note": "x"},
        ]}
        reviewed = kept_reviews(report)
        self.assertEqual(reviewed, {cell["best"]["id"]: ["real", "size", "Checked against the source table."]})
        self.assertNotIn("checked", self.core)  # nothing reviewed: the key costs no bytes
        seen: dict[str, object] = {}
        compile_site(self.state, self.rec, self.plan, self.emb, self.rec["as_of"], limits=SMALL, reviewed=reviewed,
                     sink=lambda name, obj: seen.update({name: obj}) if name == "core.json" else None)
        self.assertEqual(seen["core.json"]["checked"],
                         {f"{cell['entity_id']}|{cell['region_id']}|": ["real", "size", "Checked against the source table."]})

    def test_budgets(self) -> None:
        sizes = {n: size_of(f) for n, f in self.files.items()}
        cells = len(self.rec["cells"])
        # The core: entities and core regions (about 150 bytes each), and at most ~40 bytes a total row.
        core_rows = sum(len(b["r"]) for b in self.core["cells"].values())
        self.assertLess(sizes["core.json"], 60_000 + 500 * len(self.core["entities"]) + 150 * len(self.core["regions"]) + 40 * core_rows)
        # Provenance: a group is never split, so a file is at most the limit plus one group.
        detail = {n: s for n, s in sizes.items() if n.startswith("detail/") and n != "detail/index.json"}
        self.assertLess(max(detail.values()), 60_000, max(detail, key=detail.get))
        # About 600 bytes a cell at seed scale (little is shared between 1,500 cells from dozens of sources).
        self.assertLess(sum(detail.values()), 600 * cells)
        packs = {n: s for n, s in sizes.items() if n.startswith("cells/")}
        # A first-level region's places are never split: the largest seed group is a US state with
        # every county and town listed.
        self.assertLess(max(packs.values()), 150_000, max(packs, key=packs.get))
        self.assertGreater(len(packs), 6)
        # Full-ledger budgets (250 MB, 480 files, 2 MB a file) are checked by scripts/check_site_budget.py.

    def test_budget_script_measures_a_built_site(self) -> None:
        import importlib.util

        spec = importlib.util.spec_from_file_location("check_site_budget", REPO_ROOT / "scripts" / "check_site_budget.py")
        budget = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(budget)
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "site" / "data"
            sizes = write_site(self.files, out)
            (out / "geo").mkdir()
            (out / "geo" / "big-shapes.json").write_text("x" * 2_000_000, encoding="utf-8")
            m = budget.measure(out)
            data = {n: s for n, s in sizes.items() if not n.startswith("../")}
            self.assertEqual(m["files"], len(data) + 1)
            self.assertEqual(m["core"], sizes["core.json"])
            self.assertEqual(m["total"], sum(data.values()) + 2_000_000)
            # The agent kit beside index.html counts towards the artifact's file limit and the kit's budget.
            self.assertEqual(m["site_files"], len(sizes) + 1)
            self.assertEqual(sum(m["kit"].values()), sum(s for n, s in sizes.items() if n.startswith(("../", "tables/"))))
            self.assertLess(m["kit"]["ideas.json"], budget.IDEAS_MAX)
            # Map shape files are exempt from the per-file limit, so the largest file is never one.
            self.assertFalse(m["largest"][0].startswith("geo/"))
            self.assertLess(m["largest"][1], budget.FILE_MAX)
            self.assertLess(m["core"], budget.CORE_MAX)

    def test_budgets_warn_and_only_the_pages_limit_fails(self) -> None:
        """An exceeded budget must not stop the public site deploying (contributions grow it unattended);
        only GitHub Pages' own limit does, and --strict makes every budget fail."""
        import contextlib
        import importlib.util
        import io
        import sys
        from unittest import mock

        spec = importlib.util.spec_from_file_location("check_site_budget", REPO_ROOT / "scripts" / "check_site_budget.py")
        budget = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(budget)
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "site" / "data"
            write_site(self.files, out)

            def run(*flags: str, **limits: int) -> int:
                with mock.patch.multiple(budget, **limits), mock.patch.object(sys, "argv", ["x", str(out), *flags]), \
                        contextlib.redirect_stdout(io.StringIO()):
                    return budget.main()

            self.assertEqual(run(TOTAL_MAX=1), 0)
            self.assertEqual(run("--strict", TOTAL_MAX=1), 1)
            self.assertEqual(run(PAGES_MAX=1), 1)
            self.assertEqual(run(CORE_MAX=budget.CORE_MAX), 0)  # the real limits, on a small site

    def test_write_site_replaces_stale_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "site" / "data"  # the agent kit writes llms.txt, agent.json and ideas.json beside it
            for stale in ("detail/gone.json", "cells/admin2-zz.json", "series/gone.json", "parts/gone.json", "tables/gone.csv", "bundle.json", "frontier.json"):
                (out / stale).parent.mkdir(parents=True, exist_ok=True)
                (out / stale).write_text("{}")
            (out / "geo").mkdir()
            (out / "geo" / "index.json").write_text("{}")
            sizes = write_site(self.files, out)
            for stale in ("detail/gone.json", "cells/admin2-zz.json", "series/gone.json", "parts/gone.json", "tables/gone.csv", "bundle.json", "frontier.json"):
                self.assertFalse((out / stale).exists())
            for name in ("llms.txt", "agent.json", "ideas.json"):
                self.assertTrue((out.parent / name).is_file(), name)
            self.assertTrue((out / "geo" / "index.json").exists())  # map shapes are an input, not an output
            self.assertEqual(json.loads((out / "core.json").read_text())["v"], 6)
            self.assertEqual(set(sizes), set(self.files))
            self.assertEqual(json.loads((out / "detail" / "1.json").read_text()), self.files["detail/1.json"])


if __name__ == "__main__":
    unittest.main()
