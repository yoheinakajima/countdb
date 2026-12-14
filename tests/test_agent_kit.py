"""The agent kit (countdb/agent_kit.py), `countdb get` (countdb/lookup.py), the report link and which
conflicts mark a figure, on a small made-up repository (no ledger), so each test takes milliseconds.

The scene is cattle in Brazil: two sources disagreed by 11% about 1975, agree about 2024, and the
figure shown is one source's 2025 count. An old disagreement is listed with its year; it does not
make today's figure doubtful."""

from __future__ import annotations

import contextlib
import csv
import io
import json
import re
import tempfile
import unittest
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from countdb import agent_kit
from countdb.agent_kit import ISSUE_FORMS, NEEDS, RECIPES, REPORT_FIELDS, REPOSITORY, report_url, slug
from countdb.build_site import FLAG_CONFLICT, FLAG_ESTIMATE, FLAG_INFERRED, FLAG_STALE, compile_site, unpack_rows, write_site
from countdb.licences import apply_public_filter
from countdb.loader import RepositoryState
from countdb.planner import generate_frontier
from countdb.reconcile import reconcile_repository

REPO_ROOT = Path(__file__).resolve().parent.parent
POLICY = json.loads((REPO_ROOT / "policy" / "scoring_policy.json").read_text(encoding="utf-8"))
SITE = REPO_ROOT / "site"
WIDGET = "test.widget"
TALLY = "test.widget_mapped"


def obs(oid, source, end, value, entity=WIDGET, region="iso:XX", breakdown=None):
    return {
        "id": oid, "region_id": region, "entity_id": entity, "breakdown": breakdown or {}, "value": value,
        "uncertainty": {"low": value, "high": value, "precision": "exact"},
        "clocks": {"counted_at_start": end, "counted_at_end": end, "reported_at": end, "discovered_at": "2026-12-11"},
        "methodology": {"type": "administrative_registry", "how_summary": "Test figure."},
        "citation": {"source_id": source, "locator": "Table 1", "verbatim_excerpt": f"{value} counted"},
    }


def entity(eid, name, unit, category, **extra):
    return {"id": eid, "name": name, "unit": unit, "category": category, "refresh_cadence_days": 365,
            "fill_phase": 1, "priority_weight": 1.0, "description": f"{name} (test).", "aliases": [], **extra}


# Cattle in "Testland": FAO and IBGE disagree about 1975, agree about 2024; IBGE alone counts 2025.
CATTLE = [obs("o_fao_1975", "src_fao", "1975-12-31", 92_495_360), obs("o_ibge_1975", "src_ibge", "1975-12-31", 102_531_758),
          obs("o_fao_2024", "src_fao", "2024-12-31", 230_000_000), obs("o_ibge_2024", "src_ibge", "2024-12-31", 231_000_000),
          obs("o_ibge_2025", "src_ibge", "2025-12-31", 234_251_041),
          obs("o_people", "src_ibge", "2025-12-31", 200_000_000, entity="human"),
          # A town (filed in a pack, not the core) where the two sources disagree too.
          obs("o_town_fao", "src_fao", "2020-12-31", 1000, region="city:xx-1"), obs("o_town_ibge", "src_ibge", "2020-12-31", 1500, region="city:xx-1")]


def build(observations, comparisons=None, exclude_reuse=None, ibge_license=None):
    regions = {
        "earth": {"id": "earth", "name": "World (Earth)", "level": "global"},
        "cont:test": {"id": "cont:test", "name": "Testinent", "level": "continent", "parent_id": "earth"},
        "iso:XX": {"id": "iso:XX", "name": "Testland", "level": "country", "parent_id": "cont:test", "iso_code": "XX"},
        "city:xx-1": {"id": "city:xx-1", "name": "Testville", "level": "locality", "parent_id": "iso:XX"},
    }
    entities = {
        WIDGET: entity(WIDGET, "Widgets", "widgets", "test_things",
                       breakdown_dimensions={"colour": {"buckets": ["red", "blue"], "mutually_exclusive": True, "exhaustive": True}}),
        "human": entity("human", "People", "persons", "demographics"),
    }
    if comparisons:  # a second count of widgets, from volunteers' maps
        entities[TALLY] = entity(TALLY, "Widgets mapped in OpenStreetMap", "widgets", "test_things")
    sources = {
        "src_fao": {"id": "src_fao", "title": "FAOSTAT", "publisher": "Food and Agriculture Organization of the United Nations (FAO)",
                    "authority_tier": "tier_1_official", "is_primary": True, "url": "https://example.org/fao", "license": "CC BY 4.0"},
        "src_ibge": {"id": "src_ibge", "title": "Pesquisa da Pecuaria Municipal", "publisher": "Instituto Brasileiro de Geografia e Estatistica (IBGE)",
                     "authority_tier": "tier_1_official", "is_primary": True, "url": "https://example.org/ibge",
                     **({"license": ibge_license} if ibge_license else {})},
    }
    state = RepositoryState(root=REPO_ROOT, policy=json.loads(json.dumps(POLICY)), schemas={}, regions=regions,
                            entities=entities, sources=sources, observations={o["id"]: o for o in observations},
                            comparisons=list(comparisons or []))
    apply_public_filter(state, exclude_reuse or [])
    rec = reconcile_repository(state, write_disk=False)
    plan = generate_frontier(state, reconciled=rec, write_disk=False, keep_tasks=100)
    emb = {"model": "test", "dimensions": 0, "concept_axes": [], "entities": []}
    return rec, compile_site(state, rec, plan, emb, rec["as_of"])


def core_row(files, eid, rid):
    core = files["core.json"]
    index = next(i for i, r in enumerate(core["regions"]) if r["id"] == rid)
    return next(r for r in unpack_rows(core["cells"][eid]) if r[0] == index)


def conflicts_of(files, eid, rid, bk=""):
    return [c for n, f in files.items() if n.startswith("detail/") and n != "detail/index.json"
            for c in f.get("conflicts") or [] if (c["entity_id"], c["region_id"], c["bk"]) == (eid, rid, bk)]


def read_csv(text):
    return list(csv.DictReader(io.StringIO(text)))


class TestConflictYears(unittest.TestCase):
    def test_an_old_disagreement_is_listed_with_its_year_and_does_not_mark_the_figure(self) -> None:
        rec, files = build(CATTLE)
        (c,) = [c for c in rec["conflicts"] if c["entity_id"] == WIDGET and c["region_id"] == "iso:XX"]
        self.assertEqual((c["years"], c["source_ids"], c["disagree_years"]), ([1975, 1975], ["src_fao", "src_ibge"], [1975]))
        row = core_row(files, WIDGET, "iso:XX")
        self.assertEqual((row[1], row[5]), (234_251_041, 2025))
        self.assertFalse(row[7] & FLAG_CONFLICT)
        (entry,) = conflicts_of(files, WIDGET, "iso:XX")
        self.assertEqual(entry["years"], [1975])
        self.assertEqual(entry["sources"], ["src_fao", "src_ibge"])
        self.assertEqual(entry["values"], [92_495_360, 102_531_758])
        self.assertNotIn("now", entry)
        (line,) = [r for r in read_csv(files["tables/conflicts.csv"]) if r["thing_id"] == WIDGET and r["place_id"] == "iso:XX"]
        self.assertEqual((line["year_a"], line["source_a"], line["year_b"], line["source_b"], line["about_latest"]),
                         ("1975", "src_fao", "1975", "src_ibge", "no"))
        # The town's disagreement is about its only figure, so it is marked, and listed with the rest.
        (town,) = [r for r in read_csv(files["tables/conflicts.csv"]) if r["place_id"] == "city:xx-1"]
        self.assertEqual((town["year_a"], town["about_latest"]), ("2020", "yes"))
        self.assertEqual(conflicts_of(files, WIDGET, "city:xx-1")[0]["now"], 1)

    def test_a_disagreement_about_the_figure_shown_marks_it(self) -> None:
        # FAO's 2025 figure is 8% below IBGE's: the same pair of sources now disagrees about today too.
        rec, files = build(CATTLE + [obs("o_fao_2025", "src_fao", "2025-12-31", 215_000_000)])
        (c,) = [c for c in rec["conflicts"] if c["entity_id"] == WIDGET and c["region_id"] == "iso:XX"]
        self.assertEqual(c["years"], [1975, 1975])  # the widest pair
        self.assertEqual(c["latest"]["years"], [2025, 2025])
        self.assertEqual(c["comparisons"], 2)
        self.assertTrue(core_row(files, WIDGET, "iso:XX")[7] & FLAG_CONFLICT)
        now, widest = conflicts_of(files, WIDGET, "iso:XX")
        self.assertEqual((now["now"], now["years"], sorted(now["values"])), (1, [2025], [215_000_000, 234_251_041]))
        self.assertEqual(sorted(now["sources"]), ["src_fao", "src_ibge"])
        self.assertEqual((widest["years"], widest["n"], widest["spans"]), ([1975], 2, [[1975, 1975], [2025, 2025]]))
        self.assertNotIn("now", widest)
        (line,) = [r for r in read_csv(files["tables/conflicts.csv"]) if r["thing_id"] == WIDGET and r["place_id"] == "iso:XX"]
        self.assertEqual((line["about_latest"], line["comparisons"], line["years"]), ("yes", "2", "1975, 2025"))

    def test_parts_that_do_not_add_up_say_their_year(self) -> None:
        parts = [obs("o_total", "src_ibge", "2020-12-31", 1000), obs("o_red", "src_ibge", "2020-12-31", 300, breakdown={"colour": "red"}),
                 obs("o_blue", "src_ibge", "2020-12-31", 300, breakdown={"colour": "blue"}),
                 obs("o_people", "src_ibge", "2020-12-31", 5000, entity="human")]
        rec, files = build(parts)
        (c,) = [c for c in rec["conflicts"] if c["type"] == "breakdown_sum_mismatch"]
        self.assertEqual(c["year"], 2020)
        self.assertTrue(core_row(files, WIDGET, "iso:XX")[7] & FLAG_CONFLICT)
        (entry,) = conflicts_of(files, WIDGET, "iso:XX")
        self.assertEqual((entry["kind"], entry["values"], entry["years"], entry["now"]), ("breakdown_sum_mismatch", [1000, 600], [2020], 1))


class TestPublicFilter(unittest.TestCase):
    def test_restricted_sources_are_left_out_of_every_output(self) -> None:
        license_ = "Copyright IBGE. All rights reserved."
        _, whole = build(CATTLE, ibge_license=license_)
        _, files = build(CATTLE, exclude_reuse=["restricted"], ibge_license=license_)
        # The whole build has IBGE's figures, tagged restricted; the public one has none of them.
        sources = {r["id"]: r for r in read_csv(whole["tables/sources.csv"])}
        self.assertEqual(sources["src_ibge"]["reuse"], "restricted")
        text = json.dumps(files, default=str)
        self.assertNotIn("src_ibge", text)
        self.assertIn("src_fao", text)
        self.assertEqual({r["id"] for r in read_csv(files["tables/sources.csv"])}, {"src_fao"})
        for name, content in files.items():
            if name.startswith("tables/latest-"):
                for r in read_csv(content):
                    self.assertIn(r["source_id"], ("", "*", "src_fao"), r)
        widget = [r for r in read_csv(files["tables/latest-test_things.csv"]) if r["place_id"] == "iso:XX"]
        self.assertEqual([(r["year"], r["value"]) for r in widget], [("2024", "230000000")])  # FAO's, not IBGE's 2025

    def test_default_filter_changes_nothing(self) -> None:
        _, a = build(CATTLE)
        _, b = build(CATTLE, exclude_reuse=[])
        self.assertEqual(json.dumps(a, default=str, sort_keys=True), json.dumps(b, default=str, sort_keys=True))


class TestKitFiles(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.rec, cls.files = build(CATTLE)
        cls.manifest = cls.files["../agent.json"]
        cls.llms = cls.files["../llms.txt"]

    def test_tables(self) -> None:
        f = self.files
        latest = read_csv(f["tables/latest-test_things.csv"])
        self.assertEqual(list(latest[0]), ["thing_id", "place_id", "place", "year", "value", "method", "quality", "source_id", "per_1000_people", "reuse"])
        (row,) = [r for r in latest if r["place_id"] == "iso:XX"]
        self.assertEqual((row["place"], row["year"], row["value"], row["method"], row["quality"], row["source_id"]),
                         ("Testland", "2025", "234251041", "registry", "Reported", "*"))
        self.assertEqual(row["reuse"], "u")  # its usual source (IBGE) records no licence
        self.assertEqual(row["per_1000_people"], "1171")  # 234,251,041 per 200,000,000 people, four digits
        things = {r["id"]: r for r in read_csv(f["tables/things.csv"])}
        self.assertEqual((things[WIDGET]["usual_source_id"], things[WIDGET]["ratio"], things[WIDGET]["page"]),
                         ("src_ibge", "per_1000_people", "#test-widget"))
        self.assertEqual((things[WIDGET]["first_year"], things[WIDGET]["last_year"]), ("1975", "2025"))
        self.assertEqual(things["human"]["ratio"], "per_1000_km2")  # people per person makes no sense
        places = {r["id"]: r for r in read_csv(f["tables/places.csv"])}
        self.assertEqual((places["iso:XX"]["level"], places["iso:XX"]["continent"], places["iso:XX"]["page"]),
                         ("country", "cont:test", "#iso-xx"))
        sources = {r["id"]: r for r in read_csv(f["tables/sources.csv"])}
        self.assertEqual(sources["src_fao"]["license"], "CC BY 4.0")
        self.assertEqual((sources["src_fao"]["commercial_use"], sources["src_fao"]["license_url"], sources["src_fao"]["reuse"]),
                         ("yes", "https://creativecommons.org/licenses/by/4.0/", "open"))
        self.assertEqual((sources["src_ibge"]["license"], sources["src_ibge"]["commercial_use"], sources["src_ibge"]["reuse"]),
                         ("", "unclear", "unclear"))
        # Every latest row's thing, place and source resolve in the other tables.
        for r in latest + read_csv(f["tables/latest-demographics.csv"]):
            self.assertIn(r["thing_id"], things)
            self.assertIn(r["place_id"], places)
            self.assertTrue(r["source_id"] in ("*", "") or r["source_id"] in sources, r)

    def test_manifest(self) -> None:
        m = self.manifest
        self.assertEqual(m["built"], self.rec["as_of"])
        self.assertEqual((m["licence"]["data"], m["licence"]["code"]), ("CC BY 4.0", "MIT"))
        self.assertIn("CountWiki contributors, https://countwiki.com", m["licence"]["attribution"])
        self.assertIn("sources.csv", m["licence"]["statement"])
        self.assertIn("reuse", m["licence"]["filter_non_commercial"])
        self.assertEqual(m["licence"]["reuse_tags"]["non_commercial"]["code"], "n")
        self.assertEqual(m["name"], "CountWiki")
        # The submissions API is off until it is deployed: nothing points agents at it.
        self.assertIsNone(agent_kit.SUBMISSIONS_API)
        self.assertNotIn("submissions", m)
        self.assertNotIn("submit_without_account", {a["id"] for a in m["actions"]})
        self.assertEqual(m["counts"]["kinds"], 2)
        self.assertEqual({a["needs"] for a in m["actions"]}, set(NEEDS))
        report = next(a for a in m["actions"] if a["id"] == "report_wrong_figure")
        self.assertTrue(report["url_template"].startswith(f"{REPOSITORY}/issues/new?template=wrong_figure.yml&title="))
        self.assertEqual({k: v["bit"] for k, v in m["flags"].items()},
                         {"inferred": FLAG_INFERRED, "estimate": FLAG_ESTIMATE, "conflict": FLAG_CONFLICT, "stale": FLAG_STALE})
        self.assertEqual([r["id"] for r in m["recipes"]], [rid for rid, _ in RECIPES])
        self.assertEqual(m["addresses"]["grammar"]["#<place>--<thing>"].split(", e.g. ")[1], "#iso-cn--vehicle-road")
        paths = {f["path"] for f in m["files"]}
        for name in self.files:
            if name.startswith("tables/"):
                self.assertIn(f"data/{name}", paths)
        self.assertIn("{site address}", m["cite"]["figure"])
        self.assertIn("CountWiki contributors", m["cite"]["dataset"])

    def test_switching_the_submissions_api_on_lists_it(self) -> None:
        from unittest import mock
        url = "https://api.example.org/v1/submissions"
        with mock.patch.object(agent_kit, "SUBMISSIONS_API", url):
            _, files = build(CATTLE)
        m, text = files["../agent.json"], files["../llms.txt"]
        self.assertEqual((m["submissions"]["url"], m["submissions"]["needs"]), (url, "nothing"))
        self.assertEqual({a["id"]: a for a in m["actions"]}["submit_without_account"]["url"], url)
        self.assertIn(f"`POST {url}`", text)
        self.assertIn("### No GitHub account: the submissions API (needs nothing)", text)

    def test_llms_txt_is_a_menu_by_task(self) -> None:
        text = self.llms
        self.assertTrue(text.startswith("# CountWiki\n\n> A sourced, append-only ledger"))
        for heading in ("## Licence", "## Get one figure", "## Get a table", "## Make a chart or map", "## Cite a figure",
                        "## Report a wrong figure", "## Contribute", "## Find ideas", "## Addresses", "## Files"):
            self.assertIn(f"\n{heading}\n", text)
        for need in ("Needs nothing", "free GitHub account"):
            self.assertIn(need, text)
        for absent in ("api.countwiki.com", "submissions API", "POST "):
            self.assertNotIn(absent, text)
        self.assertIn(f"Build {self.rec['as_of']}", text)
        self.assertIn("CC BY 4.0", text)
        self.assertNotIn("No licence has been chosen", text)
        # Every relative link names a file the build writes, a committed one, or the page.
        written = {n.removeprefix("../") if n.startswith("../") else f"data/{n}" for n in self.files}
        for target in re.findall(r"\]\(([^)#]+)(?:#[^)]*)?\)", text):
            if not target.startswith("https://"):
                self.assertTrue(target in written or (SITE / target).exists(), target)

    def test_ideas(self) -> None:
        ideas = self.files["../ideas.json"]
        self.assertEqual(ideas["generated_at"], self.rec["as_of"])
        widget = ideas["things"][WIDGET]
        self.assertEqual(widget["countries"], 1)
        self.assertEqual(widget["disagree"][0][:3], ["iso:XX", 1975, 0.1085])
        self.assertEqual(widget["disagree"][0][-1], 0)  # not about the latest figure
        self.assertEqual(ideas["places"]["iso:XX"], "Testland")
        self.assertNotIn("city:xx-1", json.dumps(ideas))  # towns are not in the core; conflicts.csv lists them
        self.assertLess(len(json.dumps(ideas)), 250_000)

    def test_written_beside_index_html(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp) / "site" / "data"
            sizes = write_site(self.files, data)
            self.assertEqual((data.parent / "llms.txt").read_text(encoding="utf-8"), self.llms)
            self.assertEqual(json.loads((data.parent / "agent.json").read_text(encoding="utf-8")), self.manifest)
            self.assertTrue((data / "tables" / "things.csv").read_text(encoding="utf-8").startswith("id,name,category,unit,"))
            self.assertEqual(sizes["../llms.txt"], len(self.llms.encode("utf-8")))
            with self.assertRaises(ValueError):
                write_site({"../../escape.txt": "x"}, data)


class TestComparisons(unittest.TestCase):
    NOTE = "The census counts every widget; volunteers have mapped some of them."

    def test_pairs_reach_the_core_things_csv_agent_json_and_llms_txt(self) -> None:
        _, files = build(CATTLE + [obs("o_tally", "src_fao", "2025-12-31", 1000, entity=TALLY)],
                         comparisons=[{"things": [TALLY, WIDGET], "note": self.NOTE}])
        self.assertEqual(files["core.json"]["compare"], [[TALLY, WIDGET, self.NOTE]])
        things = {r["id"]: r for r in read_csv(files["tables/things.csv"])}
        self.assertEqual((things[WIDGET]["compare_with"], things[TALLY]["compare_with"], things["human"]["compare_with"]),
                         (TALLY, WIDGET, ""))
        manifest = files["../agent.json"]
        self.assertEqual(manifest["comparisons"], [{"things": [TALLY, WIDGET], "note": self.NOTE}])
        self.assertIn("compare_with", manifest["tables"]["things.csv"])
        self.assertIn("Tallies have comparison partners", files["../llms.txt"])

    def test_a_pair_with_an_unknown_kind_is_left_out(self) -> None:
        _, files = build(CATTLE, comparisons=[{"things": [WIDGET, "test.unknown"], "note": self.NOTE}])
        self.assertNotIn("compare", files["core.json"])
        self.assertEqual(files["../agent.json"]["comparisons"], [])
        self.assertEqual({r["compare_with"] for r in read_csv(files["tables/things.csv"])}, {""})

    def test_the_page_draws_the_line_through_html_with_a_slug_link(self) -> None:
        app = (SITE / "app.js").read_text(encoding="utf-8")
        start = app.index("function compareHtml(")
        fn = app[start:app.index("\n  }\n", start)]
        self.assertIn("B.compare", app[app.index("const COMPARE"):start])
        self.assertIn('html`<p class="cnote">For comparison: <a href="${hashFor(r.id, o)}">${thingName(o)}</a>', fn)
        self.assertIn('there is no figure for <a href="${hashFor(\'earth\', o)}">${lower(thingName(o))}</a> in ${r.name} yet.', fn)
        self.assertNotIn("innerHTML", fn)
        self.assertGreaterEqual(app.count("${compareHtml(r, e)}"), 4)  # each way the hero can show a figure, or none


class TestIdeasRounding(unittest.TestCase):
    def test_rounded_values_that_become_whole_are_written_whole(self):
        self.assertEqual(agent_kit._round(1002.04), 1002)
        self.assertIsInstance(agent_kit._round(1002.04), int)
        self.assertIsInstance(agent_kit._round(3826.0), int)
        self.assertEqual(agent_kit._round(165.5), 165.5)
        self.assertEqual(agent_kit._round(0.000527123), 0.0005271)
        self.assertEqual(f"{agent_kit._round(1002.04):,}", "1,002")


class TestReportLink(unittest.TestCase):
    def test_values_are_percent_encoded(self) -> None:
        fields = {"thing": "animal.cattle", "place": "iso:BR", "breakdown": "age=0-4&sex=female", "value": 234251041,
                  "year": 2025, "source": "src_ibge", "page": "#iso-br--animal-cattle", "build": "2026-12-11"}
        url = report_url(fields, "Wrong figure: Cattle in Brazil, 2025")
        self.assertTrue(url.startswith(f"{REPOSITORY}/issues/new?template=wrong_figure.yml&title=Wrong%20figure%3A%20Cattle"))
        self.assertNotIn(" ", url)
        self.assertNotIn("+", url)
        self.assertIn("breakdown=age%3D0-4%26sex%3Dfemale", url)
        self.assertIn("page=%23iso-br--animal-cattle", url)
        query = parse_qs(urlsplit(url).query, keep_blank_values=True)
        self.assertEqual({k: v[0] for k, v in query.items() if k in REPORT_FIELDS}, {k: str(v) for k, v in fields.items()})
        self.assertEqual(urlsplit(url).scheme, "https")

    def test_the_page_and_the_form_agree(self) -> None:
        app = (SITE / "app.js").read_text(encoding="utf-8")
        self.assertEqual(re.search(r"const REPO = '([^']+)'", app).group(1), REPOSITORY)
        self.assertEqual(re.findall(r"'(\w+)'", re.search(r"const REPORT_FIELDS = \[([^\]]+)\]", app).group(1)), list(REPORT_FIELDS))
        # The link is built with URLSearchParams, must pass safeUrl, and reaches markup only through html`...`.
        start = app.index("function reportUrl(")
        fn = app[start:app.index("\n}\n", start)]
        self.assertIn("URLSearchParams", fn)
        self.assertIn("return safeUrl(", fn)
        self.assertIn('html`<p class="report"><a href="${report}"', app)
        forms = REPO_ROOT / ".github" / "ISSUE_TEMPLATE"
        for template in ISSUE_FORMS.values():
            self.assertTrue((forms / template).is_file(), template)
        ids = re.findall(r"^\s+id: (\w+)$", (forms / "wrong_figure.yml").read_text(encoding="utf-8"), re.M)
        self.assertTrue(set(REPORT_FIELDS) <= set(ids), set(REPORT_FIELDS) - set(ids))
        self.assertTrue((forms / "config.yml").is_file())

    def test_no_personal_names_in_the_citation(self) -> None:
        cff = (REPO_ROOT / "CITATION.cff").read_text(encoding="utf-8")
        self.assertIn("name: CountWiki contributors", cff)
        self.assertIn(REPOSITORY, cff)
        self.assertNotIn("@", cff)
        self.assertNotRegex(cff, r"(?m)^\s*-?\s*(family-names|given-names|email):")


class TestPageAndRecipes(unittest.TestCase):
    def test_index_html_has_the_menu_without_javascript(self) -> None:
        html = (SITE / "index.html").read_text(encoding="utf-8")
        head = html[:html.index("</head>")]
        self.assertIn('<link rel="alternate" type="text/plain" href="llms.txt"', head)
        self.assertIn('<link rel="describedby" type="application/json" href="agent.json">', head)
        ld = json.loads(re.search(r'<script type="application/ld\+json">(.*?)</script>', head, re.S).group(1))
        self.assertEqual((ld["@type"], ld["name"], ld["creator"]["name"]), ("Dataset", "CountWiki", "CountWiki contributors"))
        self.assertEqual((ld["url"], ld["license"]), ("https://countwiki.com/", "https://creativecommons.org/licenses/by/4.0/"))
        menu = html[html.index('<details id="agents" open>'):html.index("</details>")]
        self.assertLess(html.index('<details id="agents"'), html.index('<script src="app.js"'))
        for href in ("llms.txt", "agent.json", "recipes.md", "ideas.json", "data/tables/things.csv", "data/tables/sources.csv",
                     f"{REPOSITORY}/issues/new?template=wrong_figure.yml"):
            self.assertIn(f'href="{href}"', menu)
        # Licence: in the menu (no JavaScript) and in the footer.
        footer = html[html.index('<footer id="licence">'):html.index("</footer>")]
        for part in (menu, footer):
            self.assertIn("CC BY 4.0", part)
            self.assertIn("its source's terms", part)
            self.assertIn("MIT", part)
        self.assertNotIn("api.countwiki.com", menu)  # the submissions API is not deployed yet

    def test_recipes(self) -> None:
        md = (SITE / "recipes.md").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r'<a id="([\w-]+)"></a>', md), [rid for rid, _ in RECIPES])
        blocks = re.findall(r"```python\n(.*?)```", md, re.S)
        self.assertGreaterEqual(len(blocks), 7)
        for block in blocks:
            compile(block, "recipes.md", "exec")
            self.assertLessEqual(len(block.strip().splitlines()), 10, block)
        def listed(p):
            data = json.loads(p.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else data.get("entities", [])
        categories = {e["category"] for p in (REPO_ROOT / "data" / "entities").glob("*.json") for e in listed(p)}
        for name in set(re.findall(r"data/tables/([\w-]+)\.csv", md)):
            self.assertTrue(name in ("things", "places", "sources", "conflicts") or name.removeprefix("latest-") in categories, name)


class TestCountdbGet(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.tmp.name)
        _, files = build(CATTLE)
        write_site(files, cls.root / "site" / "data")

    @classmethod
    def tearDownClass(cls) -> None:
        cls.tmp.cleanup()

    def test_one_figure_with_its_source(self) -> None:
        from countdb.lookup import get_figure

        for thing, place in (("test.widget", "iso:XX"), ("Widgets", "Testland"), ("test-widget", "xx"), ("widget", "iso-xx")):
            fig = get_figure(self.root / "site", thing, place)
            self.assertTrue(fig["found"], (thing, place))
            self.assertEqual((fig["value"], fig["year"], fig["quality"], fig["method"]), (234_251_041, 2025, "Reported", "administrative_registry"))
            self.assertEqual((fig["source"]["id"], fig["source"]["url"]), ("src_ibge", "https://example.org/ibge"))
            self.assertEqual(fig["page"], "index.html#iso-xx--test-widget")
            self.assertEqual(fig["quote"], "234251041 counted")
            self.assertEqual([c["years"] for c in fig["conflicts"]], [[1975]])

    def test_cli(self) -> None:
        from countdb.cli import main

        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = main(["--root", str(self.root), "get", "test.widget", "XX", "--json"])
        self.assertEqual(code, 0)
        fig = json.loads(out.getvalue())
        self.assertEqual((fig["thing"]["id"], fig["place"]["id"], fig["build"]), (WIDGET, "iso:XX", fig["build"]))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(main(["--root", str(self.root), "get", "widgets", "testland"]), 0)
        self.assertIn("Widgets in Testland: 234,251,041 widgets (2025)", out.getvalue())
        self.assertIn("index.html#iso-xx--test-widget", out.getvalue())
        # A part nobody counted: no figure (exit 1); an unknown thing: exit 2 with a hint.
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(main(["--root", str(self.root), "get", WIDGET, "iso:XX", "--breakdown", "colour=red"]), 1)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(main(["--root", str(self.root), "get", "unicorns"]), 2)
        self.assertIn("things.csv", err.getvalue())


class TestHelpers(unittest.TestCase):
    def test_slug_and_address(self) -> None:
        self.assertEqual(slug("iso:US-CA"), "iso-us-ca")
        self.assertEqual(agent_kit.address("earth", "animal.cattle"), "#animal-cattle")
        self.assertEqual(agent_kit.address("iso:KE", "human", "sex=female"), "#iso-ke--human--sex-female")
        self.assertEqual(agent_kit.address("iso:CN"), "#iso-cn")

    def test_quality_matches_the_page(self) -> None:
        q = agent_kit.quality
        self.assertEqual(q("census_complete", 0), "Reported")
        self.assertEqual(q("crowdsourced_audit", 0), "Mapped so far")
        self.assertEqual(q("expert_estimate", 0), "Estimate")
        self.assertEqual(q("inferred_geo_rollup", FLAG_INFERRED), "Calculated here")
        self.assertEqual(q("inferred_proxy_disaggregation", FLAG_INFERRED | FLAG_ESTIMATE), "Estimated here")
        self.assertEqual(agent_kit.sig(0.0000293), "0.0000293")
        self.assertEqual(agent_kit.sig(1171.255), "1171")
        self.assertEqual((agent_kit._round(1002.0), agent_kit._round(0.5), agent_kit._round(1234567.8)), (1002, 0.5, 1235000.0))


if __name__ == "__main__":
    unittest.main()
