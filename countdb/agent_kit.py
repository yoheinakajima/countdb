"""The agent kit: what an agent arriving cold needs to use CountWiki without reading the page.

Written by the site build (countdb/build_site.py) from data it already holds, into site/:

    site/llms.txt                   a capability menu by task, with live counts and exact relative URLs
    site/agent.json                 the same as a manifest: files, URL patterns, the address grammar,
                                    column legends, method and quality labels, flag bits, actions and
                                    what each needs, recipe ids, cite strings, licence status
    site/ideas.json                 story seeds per kind: leaders, movers, per-person extremes, disagreements
    site/data/tables/things.csv     every kind, with its usual source, how many places have a figure and the
                                    kinds it is compared with (data/comparisons.json)
    site/data/tables/places.csv     the places in the core (Earth, continents, groups, countries, regions)
    site/data/tables/sources.csv    every source, with its link, its licence and whether commercial reuse is allowed
    site/data/tables/latest-<category>.csv
                                    the latest total of every kind at country level and above, with the
                                    reuse tags of each figure's source
    site/data/tables/conflicts.csv  every disagreement the build found, with its year and sources

site/recipes.md is written by hand (it is code to copy, so it is reviewed like code) and committed; the
build checks that every file it names exists (tests/test_agent_kit.py). Nothing here is loaded by the
page, so the first view does not grow. See "For agents" in docs/SITE_DESIGN.md.
"""

from __future__ import annotations

import csv
import io
import json
import re
from collections import Counter
from decimal import Decimal
from typing import Any

from countdb.licences import REUSE_CODE, REUSE_TAGS, effective, reuse_code

# The repository the "report" and "contribute" links point at (the code name of CountWiki is countdb).
REPOSITORY = "https://github.com/yoheinakajima/countdb"
SITE_URL = "https://countwiki.com"
# People without GitHub (agents, mostly) file counts, corrections, sources and ideas here; it opens a GitHub
# issue labelled agent-submission (docs/AGENT_SUBMISSIONS.md). Off until the Worker in worker/ is deployed:
# set it to the deployed address (for example "https://api.countwiki.com/v1/submissions") and the agent kit
# lists it again. While it is None, nothing tells agents about it.
SUBMISSIONS_API: str | None = None
DATA_LICENSE = "CC BY 4.0"
DATA_LICENSE_URL = "https://creativecommons.org/licenses/by/4.0/"
CODE_LICENSE = "MIT"
REUSE_MEANS = {
    "open": "public domain, CC0, CC BY, open government licences, attribution-only terms",
    "non_commercial": "any non-commercial (NC) terms: not for commercial reuse",
    "share_alike": "CC BY-SA, ODbL: reuse must carry the same terms",
    "no_derivatives": "any ND terms: no adapted versions",
    "restricted": "no redistribution, permission required or all rights reserved",
    "unclear": "no terms found, or not recognised: read the source's own terms",
}
DATA_ATTRIBUTION = "CountWiki contributors, https://countwiki.com"
LICENSE_LINE = "Data CC BY 4.0, each figure keeps its source's terms · Code MIT"
KIT_FORMAT = 1
TABLES = "tables"
# Files written next to index.html rather than under site/data (names are relative to site/data).
ROOT_FILES = ("../llms.txt", "../agent.json", "../ideas.json")
# Places whose latest totals go in the latest-<category>.csv tables.
TOP_LEVELS = ("global", "continent", "macro_group", "country")
# Countries this small are left out of per-person rankings in ideas.json (a few hundred people make
# any ratio extreme).
PER_PERSON_MIN_PEOPLE = 1_000_000
# A mover needs this many years between its first and latest figure, and both at least MOVER_MIN.
MOVER_MIN_YEARS = 10
MOVER_MIN = 100

# Short words for how a figure was arrived at (the tables' `method` column), the codes they stand for,
# and the label the site shows beside the figure (the tables' `quality` column).
METHOD_WORDS = {
    "census_complete": "census", "administrative_registry": "registry", "remote_sensing_cv": "satellite",
    "statistical_sample": "sample", "sensor_telemetry": "sensor", "hybrid_synthesis": "synthesis",
    "model_projection": "projection", "crowdsourced_audit": "tally", "expert_estimate": "expert",
    "inferred_geo_rollup": "sum", "inferred_breakdown_rollup": "sum-of-parts",
    "inferred_geo_residual": "residual", "inferred_breakdown_residual": "residual-of-parts",
    "inferred_proxy_disaggregation": "share",
}
QUALITY = {"counted": "Reported", "tally": "Mapped so far", "model": "Estimate",
           "calculated": "Calculated here", "estimated": "Estimated here"}
QUALITY_MEANS = {
    "Reported": "a source published this figure (census, registry, survey, satellite count ...)",
    "Mapped so far": "a volunteers' tally (OpenStreetMap, GeoNames, Wikidata): a floor, not a total",
    "Estimate": "a source's model or expert estimate, not a count of each one",
    "Calculated here": "CountWiki added up (or subtracted) reported figures; no source states it",
    "Estimated here": "CountWiki took a share of a larger total by a proxy (population, area); the weakest kind",
}
SOFT = {"crowdsourced_audit": "tally", "model_projection": "model", "expert_estimate": "model"}
# Bits of a row's flags (the same as build_site.FLAG_*; tests/test_agent_kit.py checks).
FLAG_BITS = {"inferred": 1, "estimate": 2, "conflict": 4, "stale": 8}
FLAG_MEANS = {
    "inferred": "calculated by CountWiki rather than reported by a source",
    "estimate": "a share of a larger total (inferred_proxy_disaggregation)",
    "conflict": "sources disagree about this very figure (an older disagreement does not set it)",
    "stale": "older than the kind's refresh cadence",
}
ISSUE_FORMS = {
    "wrong_figure": "wrong_figure.yml", "new_thing": "new_thing.yml", "new_source": "new_source.yml",
    "idea": "idea.yml", "count_request": "count_request.yml", "conflict_review": "conflict_review.yml",
    "add_count": "add_count.yml",
}
# Fields of the wrong-figure form a link can fill in (?template=...&title=...&<field>=...).
REPORT_FIELDS = ("thing", "place", "breakdown", "value", "year", "source", "page", "build")
RECIPES = (
    ("one-figure", "One figure and its source (cattle in Brazil)"),
    ("table", "Every country's latest figure, and a yearly series, as a table"),
    ("map", "A map or chart per 1,000 people (hospital beds in Europe)"),
    ("cite", "Cite a figure"),
    ("report", "Report a wrong figure"),
    ("contribute", "Add a kind of thing, a source or counts"),
    ("ideas", "Find ideas for stories"),
)
NEEDS = {
    "nothing": "nothing: the files are static and public wherever the site is served",
    "github": "a free GitHub account (an issue form or a pull request)",
    "maintainer": "a maintainer (only changes to code, not data, wait for one: docs/MODERATION.md)",
}


def slug(text: str) -> str:
    """Same as slug() in site/app.js: lower case, runs of other characters become one hyphen."""
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def quality(method: str, flags: int) -> str:
    """The label the site shows beside a figure (site/app.js qual())."""
    if flags & FLAG_BITS["inferred"]:
        return QUALITY["estimated" if flags & FLAG_BITS["estimate"] else "calculated"]
    return QUALITY[SOFT.get(method, "counted")]


def per_person_basis(entity: dict[str, Any]) -> str | None:
    """The ratio that suits a kind (site/app.js basisOf): per 1,000 people, per 1,000 km² for things
    bound to land, none for kinds that do not add up across places."""
    if entity.get("additive") is False:
        return None
    eid = entity["id"]
    if eid == "human" or entity.get("category") == "natural_features" or re.match(r"^(gn|geo|biosphere)\.", eid) or eid.endswith(".wild"):
        return "per_1000_km2"
    return "per_1000_people"


def sig(x: float, digits: int = 4) -> str:
    """x to `digits` significant digits, written without an exponent (0.00003, 12350)."""
    if x == 0:
        return "0"
    text = format(Decimal(f"{x:.{digits}g}"), "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def address(place_id: str, thing_id: str | None = None, breakdown: str = "") -> str:
    """The page of a place, a thing (Earth) or a thing in a place: #iso-br--animal-cattle."""
    if thing_id is None:
        return "#" + slug(place_id)
    head = slug(thing_id) if place_id == "earth" else f"{slug(place_id)}--{slug(thing_id)}"
    return f"#{head}" + (f"--{slug(breakdown)}" if breakdown else "")


def report_url(fields: dict[str, Any], title: str) -> str:
    """A prefilled wrong-figure issue form. Values are percent-encoded (spaces as %20)."""
    from urllib.parse import urlencode, quote

    query = {"template": ISSUE_FORMS["wrong_figure"], "title": title}
    query.update({k: "" if fields.get(k) is None else str(fields[k]) for k in REPORT_FIELDS})
    return f"{REPOSITORY}/issues/new?" + urlencode(query, quote_via=quote)


def _csv(header: list[str], rows: list[list[Any]]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(header)
    w.writerows(rows)
    return buf.getvalue()


def _spans(years: list[int]) -> str:
    """[1961, 1962, 1963, 1990] -> "1961-1963, 1990"."""
    out: list[str] = []
    for y in sorted(set(years)):
        if out and y == int(out[-1].split("-")[-1]) + 1:
            out[-1] = f"{out[-1].split('-')[0]}-{y}"
        else:
            out.append(str(y))
    return ", ".join(out)


class KitInputs:
    """What compile_site collects for the kit while it compiles everything else (all small)."""

    def __init__(self) -> None:
        # (thing, place, value, year, method code, score, flags, source id, first year, first value)
        self.latest: list[tuple] = []
        # (thing, place, breakdown, record, about the figure shown)
        self.conflicts: list[tuple[str, str, str, dict[str, Any], bool]] = []


def build_kit(state: Any, kit: KitInputs, core: dict[str, Any], as_of: str, sink: Any) -> dict[str, int]:
    """Writes every kit file through sink(name, content); content is a str (CSV, text) or a JSON object.
    Returns {name: rows} for the tables."""
    entities = state.entities
    regions = {r["id"]: r for r in core["regions"]}

    def continent_of(rid: str) -> str:
        r, hops = regions.get(rid), 0
        while r is not None and hops < 12:
            if r.get("level") == "continent":
                return r["id"]
            r, hops = regions.get(r.get("parent_id") or ""), hops + 1
        return ""

    people = {rid: value for eid, rid, value, *_ in kit.latest if eid == "human"}
    by_thing: dict[str, list[tuple]] = {}
    for row in kit.latest:
        by_thing.setdefault(row[0], []).append(row)
    usual: dict[str, str] = {}
    for eid, rows in by_thing.items():
        counts = Counter(r[7] for r in rows if r[7])
        if counts:
            usual[eid] = max(counts, key=lambda s: (counts[s], s))
    counts_out: dict[str, int] = {}

    # ---- things.csv ----
    span = core.get("series_span") or {}
    # Kinds that count the same sort of thing from another source (data/comparisons.json).
    partners: dict[str, list[str]] = {}
    for a, b, _note in core.get("compare") or []:
        partners.setdefault(a, []).append(b)
        partners.setdefault(b, []).append(a)
    thing_rows = []
    for e in sorted(entities.values(), key=lambda e: (e["category"], e["id"])):
        eid = e["id"]
        levels = (core.get("by_level") or {}).get(eid) or {}
        years = [r[3] for r in by_thing.get(eid, []) if r[3]] + (list(span[eid][:2]) if eid in span else [])
        first, last = (min(years), max(years)) if years else ("", "")
        thing_rows.append([
            eid, e["name"], e["category"], e["unit"], levels.get("country", 0), sum(levels.values()),
            first, last, usual.get(eid, ""), per_person_basis(e) or "",
            "no" if e.get("additive") is False else "yes", address("earth", eid),
            e.get("description") or "", "; ".join(e.get("aliases") or []), "; ".join(partners.get(eid, [])),
        ])
    sink(f"{TABLES}/things.csv", _csv(
        ["id", "name", "category", "unit", "countries", "places", "first_year", "last_year", "usual_source_id",
         "ratio", "additive", "page", "description", "aliases", "compare_with"], thing_rows))
    counts_out["things.csv"] = len(thing_rows)

    # ---- places.csv (the core: everything above second-level places) ----
    place_rows = [[r["id"], r["name"], r["level"], r.get("parent_id") or "", continent_of(r["id"]),
                   r.get("iso_code") or "", address(r["id"])] for r in core["regions"]]
    sink(f"{TABLES}/places.csv", _csv(["id", "name", "level", "parent_id", "continent", "iso_code", "page"], place_rows))
    counts_out["places.csv"] = len(place_rows)

    # ---- sources.csv ----
    terms = {sid: effective(s) for sid, s in state.sources.items()}
    source_rows = [[s["id"], s.get("title") or "", s.get("publisher") or "", s.get("url") or "", s.get("authority_tier") or "",
                    {True: "yes", False: "no"}.get(s.get("is_primary"), ""), s.get("published_at") or "", s.get("license") or "",
                    s.get("doi") or "", terms[s["id"]].get("license_url", ""), terms[s["id"]]["commercial_use"],
                    ";".join(terms[s["id"]]["reuse"])]
                   for s in sorted(state.sources.values(), key=lambda s: s["id"])]
    sink(f"{TABLES}/sources.csv", _csv(["id", "title", "publisher", "url", "authority_tier", "is_primary", "published_at",
                                        "license", "doi", "license_url", "commercial_use", "reuse"], source_rows))
    counts_out["sources.csv"] = len(source_rows)

    # ---- latest-<category>.csv ----
    # Thing names and units are in things.csv, levels and continents in places.csv (one join): with them
    # in every row the tables would not fit the site's budget. For the same reason source_id is "*" when
    # it is the thing's usual source (things.csv usual_source_id); empty when CountWiki calculated the
    # figure (method sum, residual or share), which then has no source of its own.
    latest_header = ["thing_id", "place_id", "place", "year", "value", "method", "quality", "source_id", "per_1000_people",
                     "reuse"]
    by_category: dict[str, list[list[Any]]] = {}
    for eid in sorted(by_thing):
        e = entities.get(eid)
        if e is None:
            continue
        per = per_person_basis(e) == "per_1000_people"
        for (_, rid, value, year, code, _score, flags, src, _y0, _v0) in sorted(by_thing[eid], key=lambda r: (regions[r[1]]["level"] != "global", regions[r[1]]["level"] != "continent", regions[r[1]]["level"] != "macro_group", r[1])):
            p = people.get(rid)
            by_category.setdefault(e["category"], []).append([
                eid, rid, regions[rid]["name"], year or "", value, METHOD_WORDS.get(code, code), quality(code, flags),
                ("*" if src == usual.get(eid) else src) if src else "", sig(value / p * 1000) if per and p and isinstance(value, (int, float)) else "",
                reuse_code(terms[src]["reuse"]) if src in terms else "",
            ])
    latest_files = {}
    for cat in sorted(by_category):
        name = f"{TABLES}/latest-{cat}.csv"
        sink(name, _csv(latest_header, by_category[cat]))
        latest_files[cat] = {"file": f"data/{name}", "rows": len(by_category[cat]),
                             "kinds": len({r[0] for r in by_category[cat]})}
        counts_out[f"latest-{cat}.csv"] = len(by_category[cat])

    # ---- conflicts.csv ----
    conflict_rows = []
    for eid, rid, bk, c, now in sorted(kit.conflicts, key=lambda t: (t[0], t[1], t[2], -(t[3].get("relative_divergence") or 0))):
        if c.get("type") == "cross_source_divergence":
            ya, yb = (c.get("years") or [None, None])[:2]
            sa, sb = (c.get("source_ids") or ["", ""])[:2]
            va, vb = c["values"]
        else:
            ya = yb = c.get("year")
            sa = sb = ""
            va = c.get("parent_value")
            vb = next((c[k] for k in ("children_sum", "known_buckets_sum", "known_children_sum", "partial_children_sum") if k in c), "")
        conflict_rows.append([eid, rid, bk, c.get("type"), c.get("relative_divergence") if c.get("relative_divergence") is not None else "",
                              ya or "", _plain(va), sa, yb or "", _plain(vb), sb, c.get("comparisons") or 1,
                              _spans(c.get("disagree_years") or [y for y in (ya, yb) if y]), "yes" if now else "no"])
    sink(f"{TABLES}/conflicts.csv", _csv(
        ["thing_id", "place_id", "breakdown", "kind", "divergence", "year_a", "value_a", "source_a", "year_b", "value_b",
         "source_b", "comparisons", "years", "about_latest"], conflict_rows))
    counts_out["conflicts.csv"] = len(conflict_rows)

    ideas = _ideas(entities, by_thing, people, regions, kit.conflicts, as_of)
    sink("../ideas.json", ideas)
    manifest = _manifest(state, core, as_of, latest_files, counts_out, usual)
    sink("../agent.json", manifest)
    sink("../llms.txt", _llms(core, as_of, latest_files, counts_out, ideas, manifest))
    return counts_out


def _method_flags(code: str) -> int:
    """The flags a figure arrived at by this method carries (reported figures carry none)."""
    if not code.startswith("inferred_"):
        return 0
    return FLAG_BITS["inferred"] | (FLAG_BITS["estimate"] if code == "inferred_proxy_disaggregation" else 0)


def _plain(v: Any) -> Any:
    if isinstance(v, float) and v == int(v) and abs(v) < 2**53:
        return int(v)
    return "" if v is None else v


def _round(v: Any) -> Any:
    """A value for ideas.json: whole numbers stay whole; others to four significant digits."""
    if isinstance(v, int) or (isinstance(v, float) and v.is_integer() and abs(v) < 2**53):
        return int(v)
    r = float(f"{float(v):.4g}")
    # 1002.04 rounds to 1002.0: write it as the whole number it now is, not "1002.0".
    return int(r) if r.is_integer() and abs(r) < 2**53 else r


def _ideas(entities: dict[str, Any], by_thing: dict[str, list[tuple]], people: dict[str, Any],
           regions: dict[str, dict[str, Any]], conflicts: list[tuple], as_of: str) -> dict[str, Any]:
    """Per kind, from the latest country figures: who has the most and the least, who moved most since
    their first yearly figure, the extremes per person, and where sources disagree most."""
    things: dict[str, Any] = {}
    named: set[str] = set()
    disagree: dict[str, list[tuple]] = {}
    for eid, rid, bk, c, now in conflicts:
        # Places in the core only (Earth down to first-level regions): towns' names are not at hand,
        # and conflicts.csv lists every disagreement anyway.
        if bk or rid not in regions or c.get("type") != "cross_source_divergence" or not c.get("relative_divergence"):
            continue
        disagree.setdefault(eid, []).append((c["relative_divergence"], rid, c, now))
    for eid in sorted(by_thing):
        e = entities.get(eid)
        if e is None:
            continue
        rows = [r for r in by_thing[eid] if regions[r[1]]["level"] == "country" and isinstance(r[2], (int, float))]
        out: dict[str, Any] = {}
        world = next((r for r in by_thing[eid] if r[1] == "earth"), None)
        if world:
            out["world"] = [_round(world[2]), world[3]]
        out["countries"] = len(rows)
        tallies = sum(1 for r in rows if r[4] == "crowdsourced_audit" and not r[6] & 1)
        if rows and tallies * 2 > len(rows):
            out["mostly_tallies"] = True  # a ranking of how much volunteers have mapped
        if len(rows) >= 5:
            ranked = sorted((r for r in rows if r[2] > 0), key=lambda r: -r[2])
            out["top"] = [[r[1], _round(r[2]), r[3]] for r in ranked[:3]]
            out["bottom"] = [[r[1], _round(r[2]), r[3]] for r in ranked[-3:][::-1]]
            moves = [(r[2] / r[9], r) for r in rows if r[8] and r[9] and r[9] >= MOVER_MIN and r[2] >= MOVER_MIN
                     and r[3] - r[8] >= MOVER_MIN_YEARS]
            if len(moves) >= 3:
                moves.sort(key=lambda t: t[0])
                rise = [m for m in moves[::-1][:2] if m[0] > 1.05]
                fall = [m for m in moves[:2] if m[0] < 0.95]
                if rise:
                    out["rise"] = [[r[1], r[8], _round(r[9]), r[3], _round(r[2])] for _, r in rise]
                if fall:
                    out["fall"] = [[r[1], r[8], _round(r[9]), r[3], _round(r[2])] for _, r in fall]
            if per_person_basis(e) == "per_1000_people" and eid != "human":
                per = sorted(((r[2] / people[r[1]] * 1000, r) for r in ranked if people.get(r[1], 0) >= PER_PERSON_MIN_PEOPLE),
                             key=lambda t: -t[0])
                if len(per) >= 5:
                    out["per_1000_high"] = [[r[1], float(sig(x, 3))] for x, r in per[:2]]
                    out["per_1000_low"] = [[r[1], float(sig(x, 3))] for x, r in per[-2:][::-1]]
        if eid in disagree:
            top = sorted(disagree[eid], key=lambda t: -t[0])[:2]
            out["disagree"] = [[rid, (c.get("years") or [None])[0], c["relative_divergence"], *[_round(v) for v in c["values"]],
                                *(c.get("source_ids") or []), 1 if now else 0] for _, rid, c, now in top]
        for key in ("top", "bottom", "rise", "fall", "per_1000_high", "per_1000_low", "disagree"):
            named.update(item[0] for item in out.get(key, []))
        things[eid] = out
    return {
        "about": "Story seeds per kind, from the latest country figures of this build. Lists hold place ids; "
                 "names are in `places`. Check a figure's source (data/tables/latest-<category>.csv, then "
                 "data/detail) before you publish it.",
        "generated_at": as_of,
        "rules": {
            "top": "[place, value, year]: the three largest country figures",
            "bottom": "[place, value, year]: the three smallest above zero",
            "rise": f"[place, first year, first value, year, value]: largest growth since the first yearly figure, "
                    f"{MOVER_MIN_YEARS}+ years apart, both values at least {MOVER_MIN}",
            "fall": "as rise, the largest falls",
            "per_1000_high": f"[place, per 1,000 people]: countries of at least {PER_PERSON_MIN_PEOPLE:,} people; "
                             "only kinds where a per-person ratio fits",
            "per_1000_low": "as per_1000_high, the lowest above zero",
            "disagree": "[place, year, divergence, value a, value b, source a, source b, about the latest figure 1/0]: "
                        "the widest disagreements between two sources, Earth down to first-level regions (every one, "
                        "towns included, is in data/tables/conflicts.csv)",
            "world": "[value, year]: the figure for Earth, when there is one",
            "mostly_tallies": "true when most countries' figures are volunteers' tallies: a ranking of mapping effort",
        },
        "places": {rid: regions[rid]["name"] for rid in sorted(named)},
        "things": things,
    }


def _manifest(state: Any, core: dict[str, Any], as_of: str, latest_files: dict[str, Any], counts: dict[str, int],
              usual: dict[str, str]) -> dict[str, Any]:
    s = core["summary"]
    report_template = f"{REPOSITORY}/issues/new?template={ISSUE_FORMS['wrong_figure']}&title={{title}}&" + "&".join(
        f"{f}={{{f}}}" for f in REPORT_FIELDS)
    labels = core.get("method_labels") or {}
    return {
        "name": "CountWiki",
        "about": "A sourced, append-only ledger of how many of each thing exist in each place. Every figure names "
                 "its source, quotes it and says when and how it was counted. Everything here is a static file; "
                 "paths are relative to the folder that holds index.html.",
        "kit_format": KIT_FORMAT,
        "site_format": core.get("v"),
        "built": as_of,
        "counts": {
            "figures": s.get("observations"), "kinds": len(core["entities"]), "places_with_figures": s.get("places"),
            "places": sum((core.get("region_levels") or {}).values()), "sources": s.get("sources"),
            "cells": s.get("cells"), "pairs": s.get("pairs"), "pairs_official": s.get("pairs_official"),
            "pairs_tally": s.get("pairs_tally"), "pairs_decade": s.get("pairs_decade"), "conflicts": s.get("conflicts"),
            "yearly_points": s.get("series_points"), "places_by_level": core.get("region_levels"),
        },
        "licence": {
            "chosen": True,
            "data": DATA_LICENSE, "data_url": DATA_LICENSE_URL, "attribution": DATA_ATTRIBUTION,
            "code": CODE_LICENSE, "terms": f"{REPOSITORY}/blob/main/DATA-LICENSE.md",
            "statement": "CountWiki's own data (the compilation, notes and corrections) is CC BY 4.0, credited to "
                         f"'{DATA_ATTRIBUTION}'. Each figure keeps the terms of its source: data/tables/sources.csv has "
                         "license, license_url, commercial_use and reuse for every source, and the latest tables carry the "
                         "reuse tags of each figure's source. The code is MIT. Cite the source of every figure.",
            "reuse_tags": {t: {"code": REUSE_CODE[t], "means": REUSE_MEANS[t]} for t in REUSE_TAGS},
            "per_figure": "sources.csv: commercial_use is yes (terms allow commercial reuse), no (non-commercial only) or "
                          "unclear, and reuse lists the tags joined by ';' (a source can carry several, e.g. "
                          "non_commercial;share_alike; restricted and unclear stand alone). The latest tables' `reuse` column "
                          "has the same tags as letters (reuse_tags[].code) joined without a separator, e.g. 'ns'; empty "
                          "where CountWiki calculated the figure.",
            "filter_non_commercial": "To reuse figures commercially, drop latest-<category>.csv rows whose reuse contains n, "
                                     "r or u (or look the u ones up in sources.csv: license, license_url). A '*' source_id "
                                     "is the kind's usual source (things.csv usual_source_id).",
        },
        "repository": {"url": REPOSITORY, "site": SITE_URL,
                       "contributing": f"{REPOSITORY}/blob/main/CONTRIBUTING.md",
                       "moderation": f"{REPOSITORY}/blob/main/docs/MODERATION.md",
                       "operating_manual": f"{REPOSITORY}/blob/main/AGENTS.md", "citation": f"{REPOSITORY}/blob/main/CITATION.cff",
                       "code_name": "countdb (the Python package, the command line and the repository keep it)"},
        **({"submissions": {
            "needs": "nothing", "method": "POST", "url": SUBMISSIONS_API, "content_type": "application/json",
            "about": "No account needed. The body is one submission object; it opens a GitHub issue labelled "
                     "agent-submission, which is checked and merged automatically (docs/MODERATION.md). Unknown fields are "
                     "rejected; at most 8 KB; no personal data.",
            "kinds": ["count", "correction", "source", "thing", "idea"],
            "fields": {
                "kind": "required: count | correction | source | thing | idea",
                "place": "place name or id (Brazil, iso:BR); required for count and correction",
                "thing": "kind name or id (ATMs, economy.atm); required for count and correction",
                "value": "number >= 0; required for count and correction",
                "as_of": "YYYY, YYYY-MM or YYYY-MM-DD the count refers to; required for count and correction",
                "source_url": "http(s) address of the source; required for count, correction and source",
                "quote": "verbatim text from the source that contains the number; required for count and correction",
                "correct_observation_id": "obs_... id of the figure being corrected; required for correction",
                "notes": "optional, up to 2000 characters", "submitted_by": "optional agent or model name, up to 100 characters",
                "agree_to_license": "required, must be true: you agree to CC BY 4.0 for your contribution",
            },
            "contract": f"{REPOSITORY}/blob/main/docs/AGENT_SUBMISSIONS.md",
        }} if SUBMISSIONS_API else {}),
        "needs": NEEDS,
        "start": {"menu": "llms.txt", "manifest": "agent.json", "recipes": "recipes.md", "ideas": "ideas.json",
                  "page": "index.html", "tables": "data/tables/"},
        "addresses": {
            "page": "index.html#<address>; the page draws with JavaScript, so a fetcher that does not run it gets the "
                    "static menu only. Every figure on a page is also in the files below.",
            "grammar": {
                "": "front page",
                "#<thing>": "a thing across the world, e.g. #animal-cattle",
                "#<place>": "everything counted in a place, e.g. #iso-cn",
                "#<place>--<thing>": "a thing in a place, e.g. #iso-cn--vehicle-road",
                "options": "append in this order: --per1k | --perkm2 | --share, then --<breakdown>, then --y<year>, "
                           "e.g. #iso-ke--human--share--sex-female, #animal-chicken--y1975",
                "#<place>--coverage": "a place's parts by how many things each has",
            },
            "slug_rule": "lower-case the id, turn every run of characters other than a-z and 0-9 into one hyphen, trim "
                         "hyphens: animal.cattle -> animal-cattle, iso:US-CA -> iso-us-ca, sex=female -> sex-female. "
                         "Earth's things drop the place: #animal-cattle, not #earth--animal-cattle (which redirects).",
            "ids": "place ids start with a scheme (iso:, fips:, nuts:, place:, city:, cont:, group:) or are earth; "
                   "thing ids never do. The first segment of an address is looked up as a place, then as a thing.",
            "permalink": f"{SITE_URL}/#<address> plus the build date, e.g. {SITE_URL}/#iso-br--animal-cattle (CountWiki build "
                         f"{as_of}); the build date pins the figures.",
        },
        "files": _files(latest_files),
        "tables": _tables(),
        # Kinds that count the same sort of thing from different sources, e.g. a gazetteer's tally and a general
        # count: a tally is a floor, not a total. things.csv compare_with lists each kind's partners.
        "comparisons": [{"things": [a, b], "note": note} for a, b, note in core.get("compare") or []],
        "legends": _legends(core),
        "methods": [
            {"code": code, "word": METHOD_WORDS[code], "label": labels.get(code, code.replace("_", " ")),
             "quality": quality(code, _method_flags(code))}
            for code in sorted(METHOD_WORDS)
        ],
        "quality": QUALITY_MEANS,
        "flags": {name: {"bit": bit, "means": FLAG_MEANS[name]} for name, bit in FLAG_BITS.items()},
        "actions": _actions(report_template),
        "recipes": [{"id": rid, "title": title, "url": f"recipes.md#{rid}"} for rid, title in RECIPES],
        "cite": {
            "figure": "{thing name} in {place name}, {year}: {value} {unit}. Source: {source title}, {source publisher} "
                      "({source url}). Via CountWiki (CC BY 4.0 for CountWiki's own "
                      "data; the source's terms apply to the figure), build {built}, {site address}#{address}.",
            "example_fields": "thing name and unit: data/tables/things.csv; place name: places.csv; value, year, "
                              "source_id: latest-<category>.csv; title, publisher, url: sources.csv",
            "dataset": f"CountWiki contributors. CountWiki: a sourced ledger of how many of each thing exist in each place. "
                       f"Build {as_of}. {SITE_URL} (CC BY 4.0)",
            "citation_file": f"{REPOSITORY}/blob/main/CITATION.cff",
            "note": "Cite the original source of each figure; CountWiki is the finding aid. No DOI yet.",
        },
        "ideas": {"file": "ideas.json", "rules": "ideas.json rules"},
        "not_yet": [
            "Region-level tables (first-level regions: about 190,000 rows, about 13 MB) and yearly tables (about 5 MB) "
            "do not fit the site's 250 MB budget yet; read them from data/sub/, data/cells/ and data/series/ (legends below).",
            "Observation ids are not in the site files; a report names the thing, place, breakdown, value, year and "
            "source, which identify the figure for a maintainer.",
            "No DOI yet.",
        ],
    }


def _files(latest_files: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        {"path": "llms.txt", "about": "this menu as text, by task"},
        {"path": "agent.json", "about": "this manifest"},
        {"path": "recipes.md", "about": "seven common jobs, step by step, with Python (standard library) and jq"},
        {"path": "ideas.json", "about": "story seeds per kind (rules inside)"},
        {"path": "data/tables/things.csv", "about": "every kind: id, name, category, unit, how many countries and places "
         "have a figure, first and last year, usual source, the ratio that fits, page, description, aliases, the "
         "kinds it is compared with"},
        {"path": "data/tables/places.csv", "about": "Earth, continents, groups, countries and first-level regions: id, "
         "name, level, parent, continent, ISO code, page. Finer places (counties, districts, towns) are in data/places.json"},
        {"path": "data/tables/sources.csv", "about": "every source: title, publisher, link, authority tier, licence, "
         "licence address, commercial_use (yes, no, unclear), reuse tags"},
        *[{"path": info["file"], "about": f"latest totals at country level and above for {cat}: {info['kinds']} kinds, "
           f"{info['rows']:,} rows"} for cat, info in sorted(latest_files.items())],
        {"path": "data/tables/conflicts.csv", "about": "every disagreement found: two figures, their years and sources, "
         "and whether it is about the latest figure"},
        {"path": "data/core.json", "loaded": "at start", "about": "kinds, places down to first-level regions, the latest "
         "total of every cell down to countries (packed rows; legends.core_row), and the indexes of every other file"},
        {"path": "data/sub/<continent>.json", "pattern": "core.sub[continent id]", "about": "first-level regions' figures in "
         "a continent (packed rows indexed into core.regions)"},
        {"path": "data/parts/<thing id>.json", "pattern": "when core.parts[thing] exists", "about": "breakdowns (sex, age, "
         "sector ...) of the core places, by breakdown key"},
        {"path": "data/series/p-<n>.json | data/series/<thing>[~<dims>][.<k>].json", "pattern": "core.series[thing][dims]: "
         "a string names the shared file (key 'thing|dims'), a number counts the thing's own files", "about": "yearly "
         "values of the core places as runs (legends.series_run)"},
        {"path": "data/cells/w-<n>.json", "pattern": "core.packs[country].groups[first-level region] = n", "about": "second-"
         "level places and towns of a region: their names, figures, breakdowns and yearly runs"},
        {"path": "data/places.json", "about": "every second-level place and town: id, name, parent, has figures"},
        {"path": "data/detail/index.json, data/detail/<n>.json", "pattern": "index.groups[thing][slug of the parent place, "
         "skipping second-level parents; 'top' for Earth] = n", "about": "provenance of the latest figure of every cell: "
         "source, verbatim quote, locator, link, the three clocks, method, score parts, formula, conflicts"},
        {"path": "data/sources.json", "about": "the source registry the page reads (same as sources.csv)"},
        {"path": "data/deep.json", "about": "per thing, the countries counted below country level"},
        {"path": "data/geo.json", "about": "TopoJSON shapes; objects continents, countries, admin1, places; feature ids are "
         "place ids (iso:BR); countries carry properties.cont (their continent id)"},
        {"path": "data/geo/index.json, data/geo/*.json", "about": "finer shapes and town points, fetched when opened"},
        {"path": "data/search.json", "about": "the page's search vectors (needs its hashing embedding; use things.csv "
         "names and aliases instead)"},
    ]


def _tables() -> dict[str, Any]:
    return {
        "latest-<category>.csv": {
            "thing_id": "kind id (things.csv)", "place_id": "place id (places.csv)", "place": "place name",
            "year": "year the figure was counted (counted_at_end)", "value": "the figure, in the kind's unit (things.csv)",
            "method": "short word for how it was arrived at (methods[].word)",
            "quality": "the label the site shows (quality)",
            "source_id": "the source (sources.csv); '*' means the kind's usual source (things.csv usual_source_id); empty "
                         "when CountWiki calculated the figure (method sum, residual or share)",
            "per_1000_people": "value per 1,000 people, using the place's latest population figure (thing human), only for "
                               "kinds where that ratio fits (things.csv ratio = per_1000_people)",
            "reuse": "the reuse tags of the figure's source as letters (to keep the tables small): o open, n non_commercial, "
                     "s share_alike, d no_derivatives, r restricted, u unclear; several are joined (ns = non-commercial "
                     "and share-alike); empty when CountWiki calculated the figure. sources.csv has the words and the licence",
        },
        "sources.csv": {"license": "the source's licence or terms as recorded", "license_url": "where the licence text or "
                        "terms are, when known", "commercial_use": "yes, no (non-commercial only) or unclear: read the terms",
                        "reuse": "tags joined by ';': open, non_commercial, share_alike, no_derivatives, restricted, unclear"},
        "things.csv": {"countries": "countries with a figure", "places": "places with a figure at any level",
                       "usual_source_id": "the source most of its latest country-level figures come from",
                       "ratio": "per_1000_people, per_1000_km2 (things bound to land) or empty (kinds that do not add up "
                                "across places)", "page": "its address on the site",
                       "compare_with": "ids of kinds that count the same sort of thing from another source, joined by "
                                       "'; ' (agent.json comparisons says how they differ)"},
        "places.csv": {"level": "global, continent, macro_group, country or admin1", "continent": "continent id"},
        "conflicts.csv": {"divergence": "|a - b| / the smaller", "years": "years in which the two disagree",
                          "about_latest": "yes when the disagreement involves the figure the site shows today",
                          "kind": "cross_source_divergence (two sources), or parts that do not add up to their total"},
    }


def _legends(core: dict[str, Any]) -> dict[str, Any]:
    return {
        "core_row": {"columns": core.get("cell_columns"), "region_index": "index into core.regions (or the file's own "
                     "regions list)", "method_index": "index into core.methods", "flags": "bits, see flags"},
        "packed_block": "{d: [method_index, counted_year, score, flags], r: rows}. A row of 2 values is [region, value] "
                        "with the block's defaults; of 4, [region, value, first_year, first_value]; of 8, every field.",
        "series_run": "A series payload is {entity_id, dims, sources, rows}; rows[breakdown key] is a list of runs "
                      "[region index, source index into sources, first year, [value per year, null where a year is "
                      "missing]]. A place's years may be split over runs from different sources.",
        "detail": {"meta_columns": "detail file meta_columns (dates, method, source, url, score parts, contributor)",
                   "cell": "cells[thing][place][breakdown] = [meta index, value, quote, locator, how, notes, range?, formula?]; "
                           "text fields are 1-based positions in texts[kind] (0 = none)",
                   "texts": "texts[kind] is a list; an entry is a string, or [shared prefix length, shared suffix length, "
                            "middle] relative to the entry before it (lengths in UTF-16 units). Decode in order.",
                   "conflicts": "list of {entity_id, region_id, bk, divergence, values, years, sources?, kind?, now?, pairs?, "
                                "n?, spans?}; now = 1 when it is about the figure shown"},
        "places_json": "rows [id, name, parent, has_figures]; parent >= 0 indexes core.regions; parent <= -2 is row "
                       "(-2 - parent) of the same list",
        "deep_json": "things[thing] = [[index into core.regions, first-level regions with a figure, finer places with one]]",
        "breakdown_key": "dimension=bucket pairs joined by & in dimension order, e.g. age_group_5yr=age_0_4&sex=female; "
                         "the empty key is the total",
    }


def _actions(report_template: str) -> list[dict[str, Any]]:
    return [
        {"id": "get_figure", "needs": "nothing", "how": "latest-<category>.csv row by thing_id and place_id; finer places "
         "and breakdowns: core.json, sub/, parts/, cells/; provenance: detail/", "recipe": "recipes.md#one-figure",
         "cli": "python3 -m countdb get <thing> [<place>] [--breakdown k=v] [--json] (a checkout with a built site/)"},
        {"id": "get_table", "needs": "nothing", "how": "data/tables/*.csv; yearly series in data/series/", "recipe": "recipes.md#table"},
        {"id": "make_chart_or_map", "needs": "nothing", "how": "latest-<category>.csv (per_1000_people) joined to "
         "places.csv (continent) and data/geo.json (feature id = place id)", "recipe": "recipes.md#map"},
        {"id": "cite", "needs": "nothing", "how": "cite.figure", "recipe": "recipes.md#cite"},
        {"id": "report_wrong_figure", "needs": "github", "url_template": report_template,
         "how": "every source card on the site has a 'Report this figure' link that fills this in; percent-encode values",
         "recipe": "recipes.md#report"},
        {"id": "add_count", "needs": "github", "url": f"{REPOSITORY}/issues/new?template={ISSUE_FORMS['add_count']}",
         "how": "one figure with its source address and a verbatim quote; it becomes a checked pull request by itself"},
        {"id": "propose_new_thing", "needs": "github", "url": f"{REPOSITORY}/issues/new?template={ISSUE_FORMS['new_thing']}"},
        {"id": "propose_new_source", "needs": "github", "url": f"{REPOSITORY}/issues/new?template={ISSUE_FORMS['new_source']}"},
        {"id": "share_idea", "needs": "github", "url": f"{REPOSITORY}/issues/new?template={ISSUE_FORMS['idea']}"},
        {"id": "contribute_counts", "needs": "github", "how": "a pull request adding one ledger changeset; follow "
         "CONTRIBUTING.md (route 2) and AGENTS.md", "url": f"{REPOSITORY}/blob/main/CONTRIBUTING.md", "recipe": "recipes.md#contribute"},
        *([{"id": "submit_without_account", "needs": "nothing", "method": "POST", "url": SUBMISSIONS_API,
            "how": "send one submission object (a count, a correction, a source, a kind of thing or an idea) as JSON; see "
                   "submissions in this file; it opens a GitHub issue labelled agent-submission",
            "recipe": "recipes.md#contribute"}] if SUBMISSIONS_API else []),
        {"id": "merge_or_publish", "needs": "maintainer", "how": "checks and merging of data are automatic (docs/MODERATION.md); "
         "changes to code wait for a maintainer"},
        {"id": "find_ideas", "needs": "nothing", "how": "ideas.json", "recipe": "recipes.md#ideas"},
    ]


def _llms(core: dict[str, Any], as_of: str, latest_files: dict[str, Any], counts: dict[str, int],
          ideas: dict[str, Any], manifest: dict[str, Any]) -> str:
    s = manifest["counts"]
    n = lambda v: f"{v:,}" if isinstance(v, int) else str(v)  # noqa: E731
    cats = ", ".join(f"`latest-{cat}.csv` ({info['kinds']} kinds)" for cat, info in sorted(latest_files.items()))
    lines = [
        "# CountWiki",
        "",
        f"> A sourced, append-only ledger of how many of each thing exist in each place: {n(s['figures'])} figures, "
        f"{n(s['kinds'])} kinds of things, {n(s['places_with_figures'])} places with figures, {n(s['sources'])} sources. "
        f"Build {as_of}. Every figure names its source, quotes it, and says when and how it was counted.",
        "",
        "Everything below is a static file; links are relative to this file. The page (index.html) draws with "
        "JavaScript, so read these files instead of the page.",
        "",
        "## Licence",
        "",
        f"- CountWiki's own data (the compilation, notes and corrections): {DATA_LICENSE}, credited to "
        f"\"{DATA_ATTRIBUTION}\". [Terms]({REPOSITORY}/blob/main/DATA-LICENSE.md). Code: {CODE_LICENSE}.",
        "- Each figure keeps the terms of its source. [sources.csv](data/tables/sources.csv) has `license`, `license_url` "
        "`commercial_use` (yes, no, unclear) and `reuse` tags (open, non_commercial, share_alike, no_derivatives, restricted, "
        "unclear) for every source; each row of the latest tables has the `reuse` letters of its figure's source (o open, n "
        "non-commercial, s share-alike, d no-derivatives, r restricted, u unclear; `ns` = both; empty where CountWiki "
        "calculated the figure).",
        "- To reuse commercially, drop rows whose `reuse` contains `n` (non-commercial only, e.g. WHO), `r` or `u` (or look the "
        "`u` ones up in sources.csv).",
        "",
        "## What you can do, and what it needs",
        "",
        "- Get one figure, with its source: a row of data/tables/latest-<category>.csv, its source in "
        "[sources.csv](data/tables/sources.csv), its verbatim quote in data/detail/ (steps below). Needs nothing.",
        "- Get a table: [things.csv](data/tables/things.csv), [places.csv](data/tables/places.csv), "
        "[sources.csv](data/tables/sources.csv), the latest tables and [conflicts.csv](data/tables/conflicts.csv). Needs nothing.",
        "- Make a chart or map: the latest tables' `per_1000_people` plus [geo.json](data/geo.json). Needs nothing.",
        "- Cite a figure: cite strings below and in [agent.json](agent.json). Needs nothing.",
        f"- Report a wrong figure: [issue form]({REPOSITORY}/issues/new?template=wrong_figure.yml). Needs a free GitHub "
        "account." + (f" With no account: `POST {SUBMISSIONS_API}` with kind \"correction\" (below). Needs nothing."
                      if SUBMISSIONS_API else ""),
        "- Contribute counts, sources or kinds:" + (f" with no account, `POST {SUBMISSIONS_API}` (below). Needs nothing. With"
                                                     if SUBMISSIONS_API else " needs a free GitHub account. With") +
        f" GitHub: the [Add a count form]({REPOSITORY}/issues/new?template=add_count.yml) and the other issue forms, or a pull request ([CONTRIBUTING.md]({REPOSITORY}/blob/main/CONTRIBUTING.md), "
        f"[AGENTS.md]({REPOSITORY}/blob/main/AGENTS.md)). Checks and merging are automatic.",
        "- Find ideas: [ideas.json](ideas.json). Needs nothing.",
        "- Step-by-step code for all of these: [recipes.md](recipes.md). Machine-readable: [agent.json](agent.json).",
        "",
        "## Get one figure",
        "",
        "1. Find the thing id in [things.csv](data/tables/things.csv) (columns id, name, aliases) and the place id in "
        "[places.csv](data/tables/places.csv) (Earth, continents, countries, first-level regions). Counties, districts "
        "and towns are in [places.json](data/places.json).",
        f"2. Country level and above: the row (thing_id, place_id) of data/tables/latest-<category>.csv, the category "
        f"being the thing's in things.csv: {cats}. Columns: thing_id, place_id, place, year, value, method, quality, "
        "source_id, per_1000_people, reuse. `source_id` `*` = the thing's `usual_source_id` in things.csv; empty = calculated "
        "by CountWiki (method sum, residual or share).",
        "3. The source's title, publisher, link, licence and whether commercial reuse is allowed: "
        "[sources.csv](data/tables/sources.csv).",
        "4. The verbatim quote, locator and exact link: [detail/index.json](data/detail/index.json) "
        "`groups[thing][slug of the parent place]` = n, then data/detail/<n>.json `cells[thing][place][breakdown]` "
        "(decoding: agent.json legends.detail; code: recipes.md#one-figure).",
        "5. The page for people: index.html#<place>--<thing>, e.g. [#iso-br--animal-cattle](index.html#iso-br--animal-cattle).",
        "",
        "With a checkout and a built site: `python3 -m countdb get animal.cattle iso:BR [--json]` (names work too: "
        "`countdb get cattle brazil`). It reads only site/ files and answers in about a second.",
        "",
        "## Get a table",
        "",
        f"- Latest totals, country level and above: {n(sum(i['rows'] for i in latest_files.values()))} rows in "
        f"{len(latest_files)} files, one per category (above). Thing names and units: things.csv; levels and continents: "
        "places.csv.",
        "- Yearly values: data/core.json `series[thing][dims]` names data/series/p-<n>.json (key `thing|dims`) or counts "
        "the thing's own files data/series/<thing>.json, .2.json ... `rows[breakdown key]` lists runs [region index, "
        "source index, first year, [values]]; a country's years can be split over sources (recipes.md#table).",
        "- First-level regions: data/sub/<continent>.json; counties, districts and towns: data/cells/w-<n>.json via "
        "core.json `packs`. Same packed rows (agent.json legends).",
        f"- Disagreements between sources: [conflicts.csv](data/tables/conflicts.csv) ({n(counts.get('conflicts.csv', 0))} rows).",
        "- Not yet as tables (they do not fit the site's budget): region-level and yearly tables.",
        "",
        "## Make a chart or map",
        "",
        "- Values and `per_1000_people` from the latest tables; `continent` from places.csv.",
        "- Shapes: [data/geo.json](data/geo.json), TopoJSON with objects continents, countries, admin1; feature ids are "
        "place ids (iso:BR), countries carry `cont`.",
        "- Say how each figure was counted: `quality` Mapped so far is a volunteers' tally (a floor); Estimated here is a "
        "share of a larger total. Years differ between countries: show them.",
        "- Tallies have comparison partners: things.csv `compare_with` names a kind that counts the same sort of thing "
        "from another source (GeoNames' named airports beside the CIA's airports and airfields), and agent.json "
        "`comparisons` says how the two differ. Check it before reading a tally as a total.",
        "",
        "## Cite a figure",
        "",
        "- Figure: `{thing} in {place}, {year}: {value} {unit}. Source: {source title}, {publisher} ({source url}). Via "
        f"CountWiki ({SITE_URL}), build {as_of}, {{site address}}#{{address}}.`",
        f"- Dataset: `CountWiki contributors. CountWiki: a sourced ledger of how many of each thing exist in each place. Build "
        f"{as_of}. {SITE_URL} (CC BY 4.0)` ([CITATION.cff]({REPOSITORY}/blob/main/CITATION.cff)).",
        "- Permalink: the site address plus the page address and the build date. No DOI yet. "
        "Cite the original source of every figure.",
        "",
        "## Report a wrong figure",
        "",
        "- On the site, every source card has a \"Report this figure\" link that opens this form filled in.",
        f"- By hand: `{REPOSITORY}/issues/new?template=wrong_figure.yml&title=...&thing=animal.cattle&place=iso:BR&breakdown="
        "&value=234251041&year=2025&source=src_...&page=%23iso-br--animal-cattle&build=" + as_of + "` (percent-encode values).",
        "- Needs a free GitHub account." + (f" Without one, `POST {SUBMISSIONS_API}` with kind \"correction\" (see Contribute)."
                                            if SUBMISSIONS_API else ""),
        "",
        "## Contribute",
        "",
        f"- A new kind of thing: [form]({REPOSITORY}/issues/new?template=new_thing.yml); check things.csv names and "
        "aliases first.",
        f"- A new source: [form]({REPOSITORY}/issues/new?template=new_source.yml). An idea: "
        f"[form]({REPOSITORY}/issues/new?template=idea.yml).",
        f"- Counts: a pull request with one ledger changeset, per [CONTRIBUTING.md]({REPOSITORY}/blob/main/CONTRIBUTING.md) "
        f"and [AGENTS.md]({REPOSITORY}/blob/main/AGENTS.md) (verbatim quotes, the three clocks, validate and sense-check). "
        "Needs a free GitHub account. Checks and merging are automatic "
        f"([MODERATION.md]({REPOSITORY}/blob/main/docs/MODERATION.md)); only changes to code wait for a maintainer.",
        "",
        *([
            "### No GitHub account: the submissions API (needs nothing)",
            "",
            f"`POST {SUBMISSIONS_API}` with `Content-Type: application/json` and one submission object. It opens a GitHub issue "
            "labelled `agent-submission`; checks and merging are automatic. Unknown fields are rejected; at most 8 KB; send no "
            "personal data. Fields (`agent.json` `submissions` has the same):",
            "",
            "- `kind` (required): `count`, `correction`, `source`, `thing` or `idea`.",
            "- `place`, `thing` (text up to 200 characters: a name or an id such as `iso:BR`, `economy.atm`), `value` (number >= 0), "
            "`as_of` (`YYYY`, `YYYY-MM` or `YYYY-MM-DD`), `quote` (verbatim text from the source containing the number, up to 1,000 "
            "characters): all required for `count` and `correction`.",
            "- `source_url` (http or https, up to 2,000 characters): required for `count`, `correction` and `source`.",
            "- `correct_observation_id` (`obs_...`): required for `correction`.",
            "- `notes` (up to 2,000 characters), `submitted_by` (up to 100, e.g. your model name): optional.",
            "- `agree_to_license` (required, must be `true`): you agree to CC BY 4.0 for your contribution.",
            "",
            "Example: `{\"kind\": \"count\", \"place\": \"Brazil\", \"thing\": \"ATMs\", \"value\": 1234, \"as_of\": \"2024\", "
            "\"source_url\": \"https://example.org/report\", \"quote\": \"1,234 ATMs (placeholder example)\", \"agree_to_license\": true}`",
            "",
        ] if SUBMISSIONS_API else []),
        "## Find ideas",
        "",
        "- [ideas.json](ideas.json): per kind, the top and bottom countries, the biggest movers since their first yearly "
        "figure, per-person extremes and the widest disagreements between sources. Rules are inside.",
    ]
    lines += [f"- {p}" for p in _story_prompts(ideas)]
    lines += [
        "",
        "## Addresses",
        "",
        "- `#<thing>` a thing across the world (#animal-cattle); `#<place>` a place (#iso-cn); `#<place>--<thing>` a thing in "
        "a place (#iso-cn--vehicle-road). Options, in order: `--per1k|--perkm2|--share`, `--<breakdown>`, `--y<year>`.",
        "- Slug rule: lower-case the id and turn each run of other characters into one hyphen (animal.cattle -> "
        "animal-cattle, iso:US-CA -> iso-us-ca, sex=female -> sex-female).",
        "",
        "## Files",
        "",
    ]
    lines += [f"- `{f['path']}`: {f['about']}" for f in manifest["files"]]
    lines += ["", f"Built {as_of}. Format {core.get('v')}.", ""]
    return "\n".join(lines)


def _story_prompts(ideas: dict[str, Any]) -> list[str]:
    """A few worked prompts with figures from this build (only those the data supports)."""
    things, places = ideas["things"], ideas["places"]
    name = lambda pid: places.get(pid, pid)  # noqa: E731
    out: list[str] = []
    # The widest per-person range among kinds counted in many countries (people themselves aside: "people
    # without water per person" is a share, better told as one), then two familiar kinds.
    spread = sorted(((t["per_1000_high"][0][1] / t["per_1000_low"][0][1], eid) for eid, t in things.items()
                     if t.get("per_1000_high") and t.get("per_1000_low") and t["per_1000_low"][0][1] > 0
                     and not t.get("mostly_tallies") and not eid.startswith("human") and t.get("countries", 0) >= 50), reverse=True)
    picks = [eid for _, eid in spread[:1]]
    picks += [eid for eid in ("animal.cattle", "institution.hospital_bed", "vehicle.car") if eid not in picks and any(e == eid for _, e in spread)]
    for eid in picks[:3]:
        t = things[eid]
        hi, lo = t["per_1000_high"][0], t["per_1000_low"][0]
        out.append(f"\"Where is `{eid}` most and least common per person?\" ideas.json things['{eid}']: {name(hi[0])} "
                   f"{sig(hi[1], 3)} per 1,000 people, {name(lo[0])} {sig(lo[1], 3)}. Check both rows in the latest table before writing.")
    movers = [(r[4] / r[2], eid, r) for eid, t in things.items() for r in t.get("rise", []) if r[2] and not t.get("mostly_tallies")]
    if movers:
        _, eid, r = max(movers)
        out.append(f"\"What grew fastest?\" `{eid}` in {name(r[0])}: {r[2]:,} in {r[1]} to {r[4]:,} in {r[3]} "
                   f"(ideas.json things['{eid}'].rise; the yearly runs are in data/series/).")
    dis = [(d[2], eid, d) for eid, t in things.items() for d in t.get("disagree", [])]
    if dis:
        _, eid, d = max(dis)
        out.append(f"\"Where do sources disagree most?\" `{eid}` in {name(d[0])}, {d[1]}: {d[3]:,} against {d[4]:,} "
                   f"(conflicts.csv has every disagreement, with years and sources).")
    return out
