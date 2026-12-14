"""Compiles the static data files the atlas (site/) loads.

At a million observations nothing can be "one file with everything", so the output is layered by
what a view needs (formats in docs/SITE_DESIGN.md; site/app.js is the only reader):

    site/data/core.json          loaded at start: entities, the regions down to first-level
                                 (countries, states, provinces), and one short row per total
                                 (no breakdown) for those regions, plus the indexes below and
                                 the comparison pairs of data/comparisons.json
    site/data/parts/<entity>.json
                                 breakdown rows (sex, age, sector ...) of those regions for one
                                 thing; fetched when the thing is selected
    site/data/series/p-<n>.json, series/<entity>[~<dims>][.n].json
                                 yearly values for those regions: totals, and one series per
                                 breakdown dimension; fetched when a line, sparkline or the year
                                 scrubber needs them. Each run of years names its source. Small
                                 series share files of about SERIES_FILE_BYTES (p-<n>, keyed
                                 "entity|dims"); a large one keeps its own file(s). The core's
                                 series index gives the shared file's name or the own files' count.
    site/data/cells/<cc>-<n>.json
                                 everything about a country's second-level places and their
                                 towns (counties, districts, cities): region rows, cell rows,
                                 breakdowns and yearly series, grouped by first-level region and
                                 packed into files of about PACK_FILE_BYTES; fetched with the
                                 shapes when one of those regions is opened
    site/data/places.json        id, name and parent of every second-level place and town, for
                                 search and for links that land on one directly
    site/data/detail/<n>.json    provenance of the headline figure of each cell (verbatim excerpt,
                                 locator, the three clocks, method, score parts, formula). Cells
                                 are grouped by thing and by sibling places and packed into files
                                 of about DETAIL_FILE_BYTES; detail/index.json maps
                                 thing -> group -> n. Fields shared by many cells (one source,
                                 year and method) are stored once per file, and each text as its
                                 difference from the one before it (TextTable).
    site/data/sources.json       the source registry
    site/data/search.json        entity embeddings for semantic search
    site/data/deep.json          per thing, the countries where it is counted below country level and
                                 how many of their regions and finer places have a figure; fetched
                                 with the first thing page
    site/data/tables/*.csv, site/llms.txt, site/agent.json, site/ideas.json
                                 the agent kit (countdb/agent_kit.py): plain tables and a menu of what
                                 an agent can do; never loaded by the page

Earlier counts of a cell are kept as value, year and source in the series; their excerpts and
locators stay in the ledger only (see "What was dropped" in docs/SITE_DESIGN.md).

Memory: files are handed to a sink as soon as they are complete (compile_site(..., sink=...)),
so the build never holds more than one provenance file at a time.
"""

from __future__ import annotations

import gc
import json
import shutil
from pathlib import Path
from typing import Any

from countdb.agent_kit import ROOT_FILES, TOP_LEVELS, KitInputs, build_kit, slug
from countdb.embed import build_entity_embeddings
from countdb.licences import apply_public_filter, effective, load_public_filter, reuse_code
from countdb.loader import REVIEW_VERDICTS, RepositoryState, canonical_breakdown_key, dump_json_compact, load_texts
from countdb.planner import generate_frontier
from countdb.reconcile import reconcile_repository
from countdb.sense import check_sense

FORMAT_VERSION = 6
# Target sizes. No data file may exceed 2 MB (scripts/check_site_budget.py); the targets leave room for a
# last group. Detail files are larger than the rest because there are many of them and the atlas holds at
# most 512 files.
DETAIL_FILE_BYTES = 1_700_000
PACK_FILE_BYTES = 900_000
SERIES_FILE_BYTES = 1_100_000
# Levels whose regions and cells live in country packs rather than the core.
FINE_LEVELS = ("admin2", "locality")
# A run of yearly values may skip up to this many years (stored as nulls) before a new run starts.
SERIES_MAX_GAP = 6
FRONTIER_TASK_LIMIT = 1500
# Methods that count every one: the "official" share of the front page's progress line.
OFFICIAL_METHODS = ("census_complete", "administrative_registry")
TALLY_METHOD = "crowdsourced_audit"
# A cell followed for at least this many years counts as having a history.
LONG_SERIES_YEARS = 10

# Bit flags in a core cell row.
FLAG_INFERRED = 1  # calculated by reconcile rather than reported by a source
FLAG_ESTIMATE = 2  # inferred_proxy_disaggregation: a share of a larger total
FLAG_CONFLICT = 4  # sources disagree about the figure shown (an older disagreement is listed, not flagged)
FLAG_STALE = 8  # older than the entity's refresh cadence


def _num(value: Any) -> Any:
    """Whole numbers as ints; anything else to 6 significant digits."""
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, int):
        return value
    f = float(value)
    if f == int(f) and abs(f) < 2**53:
        return int(f)
    return float(f"{f:.6g}")


def _core_value(value: Any) -> Any:
    """Counts are whole things: the core carries rounded values, the detail files the published precision."""
    v = _num(value)
    return round(v) if isinstance(v, float) and abs(v) >= 100 else v


def _prune(obj: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in obj.items() if v not in (None, "", [], {})}


def _method_code(best: dict[str, Any]) -> str:
    if best.get("is_inferred"):
        return best.get("origin") or best["methodology"]["type"]
    return best["methodology"]["type"]


def kept_reviews(report: dict[str, Any]) -> dict[str, list[str]]:
    """{observation id: [verdict, rule, note]} for the sense-check flags a reviewer kept (real or
    definition). The site says so beside such a figure; withdrawn figures never reach it."""
    out: dict[str, list[str]] = {}
    for f in report.get("flags") or []:
        if f.get("verdict") in REVIEW_VERDICTS and not REVIEW_VERDICTS[f["verdict"]]:
            for oid in ([f["observation_id"]] if f.get("observation_id") else f.get("observation_ids") or []):
                out[oid] = [f["verdict"], f.get("rule") or "", (f.get("review_note") or "")[:240]]
    return out


def _year_of(rec: dict[str, Any]) -> int | None:
    end = (rec.get("clocks") or {}).get("counted_at_end") or ""
    return int(end[:4]) if end[:4].isdigit() else None


def _year_runs(years: list[int]) -> list[list[int]]:
    """[1961, 1962, 1963, 1990] -> [[1961, 1963], [1990, 1990]]."""
    runs: list[list[int]] = []
    for y in sorted(set(years)):
        if runs and y == runs[-1][1] + 1:
            runs[-1][1] = y
        else:
            runs.append([y, y])
    return runs


def _conflict_entry(rec: dict[str, Any], pair: dict[str, Any] | None = None) -> dict[str, Any]:
    """One disagreement as the source card shows it: how far apart, the two figures, the year(s) they
    were counted and, between two sources, which. `pair` is the record's latest pair instead of its widest."""
    if rec.get("type") == "cross_source_divergence":
        p = pair or rec
        years = [y for y in p.get("years") or [] if y]
        out: dict[str, Any] = {"divergence": p.get("relative_divergence"), "values": [_num(v) for v in p.get("values") or []],
                               "years": years[:1] if len(set(years)) == 1 else years}
        if p.get("source_ids"):
            out["sources"] = p["source_ids"]
        if pair is None and (rec.get("comparisons") or 1) > 1:
            out["n"] = rec["comparisons"]
            out["spans"] = _year_runs(rec.get("disagree_years") or years)
        return out
    # A total whose parts disagree with it: values are [the total, what its parts add up to].
    parts = next((rec[k] for k in ("children_sum", "known_buckets_sum", "known_children_sum", "partial_children_sum") if k in rec), None)
    return {"divergence": rec.get("relative_divergence"), "kind": rec.get("type"),
            "values": [_num(v) for v in (rec.get("parent_value"), parts) if v is not None],
            "years": [rec["year"]] if rec.get("year") else []}


def cell_conflicts(records: list[dict[str, Any]], best: dict[str, Any]) -> tuple[list[dict[str, Any]], list[bool]]:
    """The disagreements of one cell as the site keeps them, and, per record, whether it is about the
    figure the cell shows. A figure is in conflict when one of its own comparisons failed (its id is in
    the widest or the latest disagreeing pair, or, for two sources, its year and source are among those
    that disagree): an old disagreement between two series does not make today's figure doubtful.
    At most two entries are kept: the one about the figure shown (now: 1) and the widest of all, with
    how many records there were (pairs)."""
    bid, byear = best.get("id"), _year_of(best)
    bsrc = (best.get("citation") or {}).get("source_id")
    conflicted = (best.get("score") or {}).get("corroboration_status") == "conflicted"
    widest: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    about: list[bool] = []
    for rec in records:
        entry = _conflict_entry(rec)
        widest.append(entry)
        hit = None
        if bid in (rec.get("observation_ids") or []):
            hit = entry
        elif rec.get("latest") and bid in rec["latest"].get("observation_ids", []):
            hit = _conflict_entry(rec, rec["latest"])
        elif (conflicted and rec.get("type") == "cross_source_divergence" and bsrc in (rec.get("source_ids") or [])
              and byear in (rec.get("disagree_years") or [])):
            hit = _conflict_entry(rec, rec.get("latest")) if rec.get("latest") else entry
        about.append(hit is not None)
        if hit is not None and (current is None or (hit.get("divergence") or 0) > (current.get("divergence") or 0)):
            current = hit
    top = max(widest, key=lambda x: x.get("divergence") or 0)
    entries = []
    if current is not None:
        current["now"] = 1
        entries.append(current)
    if top is not current:
        entries.append(top)
    if len(records) > 1:
        top["pairs"] = len(records)
    return entries, about


def detail_bucket(region: dict[str, Any], by_id: dict[str, dict[str, Any]]) -> str:
    """A place's provenance is filed with its siblings: under its parent, or "top" for Earth.
    Towns are filed with their county's siblings (the parent chain is followed past second-level
    places), so a state's counties and towns share one group."""
    parent = by_id.get(region.get("parent_id") or "")
    hops = 0
    while parent is not None and parent.get("level") == "admin2" and hops < 6:
        parent = by_id.get(parent.get("parent_id") or "")
        hops += 1
    return slug(parent["id"]) if parent is not None else "top"


def _dumps(obj: Any) -> str:
    return json.dumps(obj, separators=(",", ":"), ensure_ascii=False)


def _ancestor(region: dict[str, Any], by_id: dict[str, dict[str, Any]], level: str) -> dict[str, Any] | None:
    seen = 0
    r: dict[str, Any] | None = region
    while r is not None and seen < 12:
        if r.get("level") == level:
            return r
        r = by_id.get(r.get("parent_id") or "")
        seen += 1
    return None


def pack_rows(rows: list[list[Any]]) -> dict[str, Any]:
    """Rows are [region, value, first_year, first_value, method, year, score, flags]. Most rows of
    one thing share the last four, so they are stored once as "d" and a row is cut to
    [region, value] or, with a series, [region, value, first_year, first_value]."""
    count: dict[tuple, int] = {}
    for r in rows:
        count[tuple(r[4:])] = count.get(tuple(r[4:]), 0) + 1
    default = max(count, key=lambda k: (count[k], k)) if count else (0, 0, 0, 0)
    out = []
    for r in sorted(rows, key=lambda r: r[0]):
        if tuple(r[4:]) != default:
            out.append(r)
        elif r[2]:
            out.append(r[:4])
        else:
            out.append(r[:2])
    return {"d": list(default), "r": out}


def unpack_rows(block: dict[str, Any]) -> list[list[Any]]:
    """The inverse of pack_rows (what site/app.js does when it reads a block)."""
    d = block["d"]
    return [r if len(r) == 8 else [r[0], r[1], r[2] if len(r) > 2 else 0, r[3] if len(r) > 2 else 0, *d] for r in block["r"]]


def yearly_series(history: list[dict[str, Any]]) -> list[tuple[int, Any, str]]:
    """One (year, value, source id) per counted year, oldest first. `history` is newest and
    best-scored first, so the first observation seen for a year is the one to keep."""
    by_year: dict[int, tuple[int, Any, str]] = {}
    for obs in history:
        end = (obs.get("clocks") or {}).get("counted_at_end") or ""
        if not end[:4].isdigit():
            continue
        year = int(end[:4])
        if year not in by_year:
            by_year[year] = (year, _num(obs.get("value")), (obs.get("citation") or {}).get("source_id") or "")
    return [by_year[y] for y in sorted(by_year)]


def series_runs(points: list[tuple[int, Any, str]], region: Any, source_index: dict[str, int], sources: list[str]) -> list[list[Any]]:
    """Runs of [region, source index, first year, [value per year, null where a year is missing]].
    A new run starts when the source changes or more than SERIES_MAX_GAP years are skipped."""
    runs: list[list[Any]] = []
    last_year, last_src = None, None
    for year, value, src in points:
        if src not in source_index:
            source_index[src] = len(sources)
            sources.append(src)
        if runs and src == last_src and year - last_year <= SERIES_MAX_GAP:
            runs[-1][3].extend([None] * (year - last_year - 1))
            runs[-1][3].append(value)
        else:
            runs.append([region, source_index[src], year, [value]])
        last_year, last_src = year, src
    return runs


def series_points(rows: list[list[Any]], sources: list[str]) -> dict[Any, list[tuple[int, Any, str]]]:
    """The inverse of series_runs, per region."""
    out: dict[Any, list[tuple[int, Any, str]]] = {}
    for region, src, y0, values in rows:
        for i, v in enumerate(values):
            if v is not None:
                out.setdefault(region, []).append((y0 + i, v, sources[src]))
    return out


def _dims_of(bk: str) -> str:
    """"age_group_5yr=age_0_4&sex=female" -> "age_group_5yr&sex"."""
    return "&".join(part.split("=", 1)[0] for part in bk.split("&")) if bk else ""


def _shared(a: str, b: str) -> tuple[int, int]:
    """Lengths of the common prefix and (non-overlapping) common suffix of two strings."""
    limit = min(len(a), len(b))
    lo, hi = 0, limit
    while lo < hi:  # the longest k with a[:k] == b[:k]; startswith runs in C
        mid = (lo + hi + 1) // 2
        if a.startswith(b[:mid]):
            lo = mid
        else:
            hi = mid - 1
    prefix = lo
    lo, hi = 0, limit - prefix
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if a.endswith(b[len(b) - mid:]):
            lo = mid
        else:
            hi = mid - 1
    return prefix, lo


class TextTable:
    """Texts of one kind (excerpts, locators, notes ...), each stored once. Neighbouring cells of a
    bulk import differ in a region code or a column name, so an entry is written as its difference
    from the entry before it: [shared prefix length, shared suffix length, the middle], or the plain
    string when little is shared. Lengths count UTF-16 units so that JavaScript can slice them;
    a text with characters outside the Basic Multilingual Plane is always stored plain."""

    def __init__(self) -> None:
        self.index: dict[str, int] = {}
        self.entries: list[Any] = []
        self.last = ""
        self.size = 0

    def add(self, text: Any) -> int:
        """Returns the text's 1-based position (0 for no text)."""
        if not isinstance(text, str) or not text:
            return 0
        found = self.index.get(text)
        if found is not None:
            return found
        entry: Any = text
        simple = text.isascii() or max(text) <= "\uffff"
        if simple and self.last:
            prefix, suffix = _shared(text, self.last)
            if prefix + suffix >= 12:
                entry = [prefix, suffix, text[prefix: len(text) - suffix]]
        self.last = text if simple else ""
        self.entries.append(entry)
        self.index[text] = len(self.entries)
        self.size += (len(entry[2]) + 10) if isinstance(entry, list) else len(text.encode("utf-8")) + 3
        return len(self.entries)


def decode_texts(entries: list[Any]) -> list[str]:
    """The inverse of TextTable (site/app.js does the same when it opens a detail file)."""
    out: list[str] = []
    last = ""
    for entry in entries:
        if isinstance(entry, list):
            prefix, suffix, middle = entry
            entry = last[:prefix] + middle + (last[len(last) - suffix:] if suffix else "")
        out.append(entry)
        last = entry if entry.isascii() or max(entry) <= "\uffff" else ""
    return out


TEXT_KINDS = ("quote", "locator", "how", "notes", "formula", "url")


class _DetailWriter:
    """Packs provenance into numbered files. Within a file every text is stored once in a
    TextTable per kind ("texts"), and everything many cells share (the clocks, method type, source,
    link, score parts, contributor) is one row of "meta". A cell is
    [meta, value, quote, locator, how, notes] plus a range and formula if it has them; the texts
    are 1-based positions in their table (0 = none)."""

    def __init__(self, sink: Any, limit: int) -> None:
        self.sink, self.limit = sink, limit
        self.number = 0
        self.index: dict[str, dict[str, int]] = {}
        self._reset()

    def _reset(self) -> None:
        self.texts = {kind: TextTable() for kind in TEXT_KINDS}
        self.meta: dict[tuple, int] = {}
        self.cells: dict[str, dict[str, dict[str, list[Any]]]] = {}
        self.conflicts: list[dict[str, Any]] = []
        self.rows_size = 0

    @property
    def size(self) -> int:
        return self.rows_size + sum(t.size for t in self.texts.values())

    def start_group(self, eid: str, bucket: str, cells: int) -> None:
        """A group (one thing's cells for one set of siblings) is never split across files. A new
        file is started when the next group would not fit, guessing that its cells take as much
        room as those already in the file."""
        if self.cells:
            have = sum(len(by_bk) for by_region in self.cells.values() for by_bk in by_region.values())
            if self.size + cells * max(60, self.size // max(1, have)) > self.limit:
                self.flush()
        if not self.cells:
            self.number += 1
        self.index.setdefault(eid, {})[bucket] = self.number

    def add(self, eid: str, rid: str, bk: str, obs: dict[str, Any], conflicts: list[dict[str, Any]] | None,
            texts: tuple[Any, Any, Any, Any] | None = None) -> None:
        """texts: the observation's (quote, locator, link, coverage notes) when the loader left them in
        the ledger (see load_texts); otherwise they are read from the observation."""
        unc = obs.get("uncertainty") or {}
        clocks = obs.get("clocks") or {}
        meth = obs.get("methodology") or {}
        cit = obs.get("citation") or {}
        lin = obs.get("lineage") or {}
        score = obs.get("score") or {}
        if texts is None:
            texts = (cit.get("verbatim_excerpt"), cit.get("locator"), cit.get("direct_url"), meth.get("coverage_notes"))
        quote, locator, url, notes = texts
        t = self.texts
        meta = (
            clocks.get("counted_at_start") or "", clocks.get("counted_at_end") or "",
            clocks.get("reported_at") or "", clocks.get("discovered_at") or "",
            meth.get("type") or "", cit.get("source_id") or "", t["url"].add(url),
            _num(score.get("authority_pts", 0)), _num(score.get("methodology_pts", 0)),
            _num(score.get("verifiability_pts", 0)), _num(score.get("precision_pts", 0)),
            _num(score.get("corroboration_pts", 0)), _num(score.get("effective_score", 0)),
            _num(score.get("inference_discount", 1)),
            (obs.get("_contributor") or {}).get("actor_id") or "",
        )
        if meta not in self.meta:
            self.meta[meta] = len(self.meta)
            self.rows_size += 140
        row: list[Any] = [self.meta[meta], _num(obs.get("value")), t["quote"].add(quote),
                          t["locator"].add(locator), t["how"].add(meth.get("how_summary")),
                          t["notes"].add(notes)]
        ranged = unc.get("low") is not None and unc.get("high") is not None and unc.get("low") != unc.get("high")
        formula = lin.get("formula") or ""
        if ranged or formula:
            row.append([_num(unc["low"]), _num(unc["high"])] if ranged else 0)
        if formula:
            row.append(t["formula"].add(formula))
        by_region = self.cells.setdefault(eid, {})
        if rid not in by_region:
            by_region[rid] = {}
            self.rows_size += len(rid) + 6
        by_region[rid][bk] = row
        self.rows_size += len(bk) + 36
        for c in conflicts or ():
            self.conflicts.append({"entity_id": eid, "region_id": rid, "bk": bk, **c})

    def flush(self) -> None:
        if not self.cells:
            return
        self.sink(
            f"detail/{self.number}.json",
            {
                "meta_columns": ["start", "end", "reported", "discovered", "method", "source", "url",
                                 "authority", "methodology", "verifiable", "precision", "corroboration", "effective",
                                 "inference_discount", "by"],
                "cell_columns": ["meta", "value", "quote", "locator", "how", "notes", "range", "formula"],
                "texts": {kind: table.entries for kind, table in self.texts.items()},
                "meta": [list(m) for m in self.meta],
                "cells": self.cells,
                "conflicts": self.conflicts,
            },
        )
        self._reset()


def read_detail(detail: dict[str, Any], eid: str, rid: str, bk: str) -> dict[str, Any] | None:
    """One cell's provenance as a plain record (what site/app.js rebuilds from a detail file)."""
    row = ((detail["cells"].get(eid) or {}).get(rid) or {}).get(bk)
    if row is None:
        return None
    texts = detail.get("_decoded")
    if texts is None:
        texts = detail["_decoded"] = {kind: decode_texts(entries) for kind, entries in detail["texts"].items()}
    text = lambda kind, i: texts[kind][i - 1] if i else None  # noqa: E731
    m = detail["meta"][row[0]]
    return {
        "value": row[1], "quote": text("quote", row[2]), "locator": text("locator", row[3]),
        "how": text("how", row[4]), "notes": text("notes", row[5]),
        "range": row[6] if len(row) > 6 and row[6] else None,
        "formula": text("formula", row[7]) if len(row) > 7 else None,
        "clocks": {"start": m[0], "end": m[1], "reported": m[2], "discovered": m[3]},
        "method": m[4], "source": m[5], "url": text("url", m[6]), "score": m[7:14], "by": m[14],
    }


def _chunked(name: str, payload: dict[str, Any], rows_key: str, limit: int) -> list[tuple[str, dict[str, Any]]]:
    """Splits payload[rows_key] ({key: [rows]}) over name.json, name.2.json ... so none exceeds limit."""
    total = sum(len(_dumps(v)) for v in payload[rows_key].values())
    if total <= limit:
        return [(f"{name}.json", payload)]
    parts: list[dict[str, list[Any]]] = [{}]
    size = 0
    for key, rows in payload[rows_key].items():
        for row in rows:
            n = len(_dumps(row)) + 1
            if size + n > limit and size:
                parts.append({})
                size = 0
            parts[-1].setdefault(key, []).append(row)
            size += n
    return [(f"{name}.json" if i == 0 else f"{name}.{i + 1}.json", {**payload, rows_key: part}) for i, part in enumerate(parts)]


def comparison_rows(state: RepositoryState) -> list[list[str]]:
    """The comparison pairs whose two kinds are both known, as [thing, other thing, note]."""
    rows = []
    for pair in state.comparisons:
        things = list(pair.get("things") or [])
        if len(things) == 2 and things[0] != things[1] and all(t in state.entities for t in things):
            rows.append([things[0], things[1], str(pair.get("note") or "")])
    return rows


def compile_site(
    state: RepositoryState,
    rec: dict[str, Any],
    plan: dict[str, Any],
    emb: dict[str, Any],
    as_of: str,
    sink: Any = None,
    limits: dict[str, int] | None = None,
    reviewed: dict[str, list[str]] | None = None,
) -> dict[str, Any]:
    """Compiles every file. Without a sink, returns {relative file name: JSON-serialisable object};
    with one, calls sink(name, obj) as each file is finished and returns {} (the full ledger's
    provenance does not fit in memory at once). `limits` overrides the *_FILE_BYTES targets.
    `reviewed` is kept_reviews() of the sense check: figures flagged, looked at and kept."""
    lim = {"detail": DETAIL_FILE_BYTES, "pack": PACK_FILE_BYTES, "series": SERIES_FILE_BYTES, **(limits or {})}
    files: dict[str, Any] = {}
    if sink is None:
        sink = files.__setitem__
    by_id = state.regions

    # Regions: the core lists everything above second level; the rest belong to a country's packs.
    pack_of: dict[str, tuple[str, str] | None] = {}
    core_regions_src = []
    for r in by_id.values():
        country = _ancestor(r, by_id, "country") if r.get("level") in FINE_LEVELS else None
        if country is None:
            pack_of[r["id"]] = None
            core_regions_src.append(r)
        else:
            group = _ancestor(r, by_id, "admin1")
            pack_of[r["id"]] = (country["id"], group["id"] if group else country["id"])
    region_index = {r["id"]: i for i, r in enumerate(core_regions_src)}
    # First-level regions' figures are filed by continent (sub/<continent>.json) and fetched the first time
    # a place in that continent is opened, so the front page does not carry every province on Earth. A
    # region stays in the core for a thing its country has no total for: the world map then shows that
    # country as the sum of its regions without waiting for the file.
    sub_of: dict[str, str] = {}
    for r in core_regions_src:
        if r.get("level") == "admin1":
            cont = _ancestor(r, by_id, "continent")
            if cont is not None:
                sub_of[r["id"]] = cont["id"]
    country_totals = {(c["entity_id"], c["region_id"]) for c in rec["cells"]
                      if not c.get("breakdown_key") and by_id.get(c["region_id"], {}).get("level") == "country"}
    sub_rows: dict[str, dict[str, dict[str, list[list[Any]]]]] = {}  # continent -> entity -> breakdown key -> rows

    methods: list[str] = []
    method_index: dict[str, int] = {}
    core_rows: dict[str, dict[str, list[list[Any]]]] = {}  # entity -> breakdown key -> rows
    core_series: dict[str, dict[str, dict[str, list[list[Any]]]]] = {}  # entity -> dims -> key -> runs
    series_sources: dict[str, tuple[dict[str, int], list[str]]] = {}
    # country -> group -> {"regions": {id: local index}, "cells": ..., "series": ...}
    packs: dict[str, dict[str, dict[str, Any]]] = {}
    by_level: dict[str, dict[str, int]] = {}
    places_with_data: set[str] = set()
    series_point_count = 0
    series_span: dict[str, list[int]] = {}  # entity -> [first year, last year, core regions with a series]
    # Honest progress numbers: a thing counted once per place, however many years or parts it has.
    pairs = {"pairs": 0, "pairs_official": 0, "pairs_tally": 0, "pairs_decade": 0}
    # entity -> country -> [first-level regions with a figure, finer places with one]
    deep: dict[str, dict[str, list[int]]] = {}
    country_of: dict[str, str | None] = {}
    checked: dict[str, list[str]] = {}
    # Reconcile's conflict records by cell (one per pair of sources, or per total whose parts disagree).
    conflict_records: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    for c in rec.get("conflicts") or []:
        bk = canonical_breakdown_key(c.get("breakdown"))
        conflict_records.setdefault((c.get("entity_id"), c.get("region_id"), bk), []).append(c)
    conflicts: dict[tuple[str, str, str], list[dict[str, Any]]] = {}  # what the source cards show
    kit = KitInputs()

    detail_order: list[tuple[str, str, str, str, int]] = []
    cells = rec["cells"]
    for i, cell in enumerate(cells):
        best = cell["best"]
        eid, rid, bk = cell["entity_id"], cell["region_id"], cell.get("breakdown_key") or ""
        region = by_id.get(rid)
        if region is None:
            continue
        code = _method_code(best)
        if code not in method_index:
            method_index[code] = len(methods)
            methods.append(code)
        score = best.get("score") or {}
        flags = 0
        if best.get("is_inferred"):
            flags |= FLAG_INFERRED
        if best.get("origin") == "inferred_proxy_disaggregation":
            flags |= FLAG_ESTIMATE
        records = conflict_records.get((eid, rid, bk))
        if records:
            entries, about = cell_conflicts(records, best)
            conflicts[(eid, rid, bk)] = entries
            kit.conflicts.extend((eid, rid, bk, c, a) for c, a in zip(records, about))
            if any(about):
                flags |= FLAG_CONFLICT
        if score.get("is_stale"):
            flags |= FLAG_STALE
        end = (best.get("clocks") or {}).get("counted_at_end") or ""
        year = int(end[:4]) if end[:4].isdigit() else 0
        history = cell.get("history") or []
        points = yearly_series(history) if len(history) > 1 else []
        if len(points) < 2:
            points = []
        series_point_count += len(points)
        first = points[0] if points else (0, 0, "")
        row = [0, _core_value(best["value"]), first[0], _core_value(first[1]), method_index[code], year,
               round(score.get("effective_score", 0)), flags]
        if not bk:
            levels = by_level.setdefault(eid, {})
            levels[region["level"]] = levels.get(region["level"], 0) + 1
            places_with_data.add(rid)
            pairs["pairs"] += 1
            pairs["pairs_official"] += code in OFFICIAL_METHODS
            pairs["pairs_tally"] += code == TALLY_METHOD
            pairs["pairs_decade"] += len(points) >= LONG_SERIES_YEARS
            if region["level"] == "admin1" or region["level"] in FINE_LEVELS:
                if rid not in country_of:
                    country = _ancestor(region, by_id, "country")
                    country_of[rid] = country["id"] if country else None
                if country_of[rid] in region_index:
                    deep.setdefault(eid, {}).setdefault(country_of[rid], [0, 0])[region["level"] != "admin1"] += 1
        if reviewed and best.get("id") in reviewed:
            checked[f"{eid}|{rid}|{bk}"] = reviewed[best["id"]]
        where = pack_of[rid]
        cont = sub_of.get(rid)
        if cont is not None and (eid, region.get("parent_id")) not in country_totals:
            cont = None
        if where is None:
            row[0] = region_index[rid]
            if not bk and region["level"] in TOP_LEVELS:
                kit.latest.append((eid, rid, _num(best["value"]), year, code, row[6], flags,
                                   (best.get("citation") or {}).get("source_id") or "", first[0], _num(first[1])))
            if cont is None:
                core_rows.setdefault(eid, {}).setdefault(bk, []).append(row)
            else:
                sub_rows.setdefault(cont, {}).setdefault(eid, {}).setdefault(bk, []).append(row)
            if points and not bk:
                span = series_span.setdefault(eid, [points[0][0], points[-1][0], 0])
                span[0], span[1], span[2] = min(span[0], points[0][0]), max(span[1], points[-1][0]), span[2] + 1
            if points:
                idx, srcs = series_sources.setdefault(eid, ({}, []))
                core_series.setdefault(eid, {}).setdefault(_dims_of(bk), {}).setdefault(bk, []).extend(
                    series_runs(points, region_index[rid], idx, srcs))
        else:
            group = packs.setdefault(where[0], {}).setdefault(
                where[1], {"regions": {}, "cells": {}, "series": {}, "sources": [], "source_index": {}})
            local = group["regions"].setdefault(rid, len(group["regions"]))
            row[0] = local
            group["cells"].setdefault(eid, {}).setdefault(bk, []).append(row)
            if points:
                group["series"].setdefault(eid, {}).setdefault(bk, []).extend(
                    series_runs(points, local, group["source_index"], group["sources"]))
        detail_order.append((eid, detail_bucket(region, by_id), rid, bk, i))

    # Places nobody has counted yet still belong to their group, so a state's map shows every county.
    for r in by_id.values():
        where = pack_of[r["id"]]
        if where is not None:
            group = packs.setdefault(where[0], {}).setdefault(
                where[1], {"regions": {}, "cells": {}, "series": {}, "sources": [], "source_index": {}})
            group["regions"].setdefault(r["id"], len(group["regions"]))

    # ---- Provenance, one file at a time ----
    detail_order.sort()
    # When the loader left the quotes in the ledger, read back those of the headline figures only.
    texts: dict[str, tuple[Any, Any, Any, Any]] = {}
    if state.lazy_texts:
        wanted: dict[str, set[str]] = {}
        for *_, i in detail_order:
            best = cells[i]["best"]
            if not best.get("is_inferred"):
                wanted.setdefault(best["_ledger_file"], set()).add(best["id"])
        texts = load_texts(state.root, wanted)
        del wanted
    writer = _DetailWriter(sink, lim["detail"])
    start = 0
    while start < len(detail_order):
        eid, bucket = detail_order[start][0], detail_order[start][1]
        stop = start
        while stop < len(detail_order) and detail_order[stop][0] == eid and detail_order[stop][1] == bucket:
            stop += 1
        writer.start_group(eid, bucket, stop - start)
        for _, _, rid, bk, i in detail_order[start:stop]:
            best = cells[i]["best"]
            writer.add(eid, rid, bk, best, conflicts.get((eid, rid, bk)),
                       texts[best["id"]] if state.lazy_texts and not best.get("is_inferred") else None)
        start = stop
    writer.flush()
    sink("detail/index.json", {"files": writer.number, "groups": writer.index})
    del detail_order, texts

    # ---- Breakdowns and yearly series of the core regions, per thing ----
    parts_index: dict[str, list[str]] = {}
    sub_dims: dict[str, set[str]] = {}
    for by_entity in sub_rows.values():
        for eid, by_bk in by_entity.items():
            sub_dims.setdefault(eid, set()).update(_dims_of(bk) for bk in by_bk if bk)
    for eid in sorted(set(core_rows) | {e for e, d in sub_dims.items() if d}):
        broken = {bk: pack_rows(rows) for bk, rows in core_rows.get(eid, {}).items() if bk}
        dims = {_dims_of(bk) for bk in broken} | sub_dims.get(eid, set())
        if dims:
            # The dimensions list the regions' breakdowns too, so a thing broken down only below country level
            # still offers them; its parts file may then be empty.
            parts_index[eid] = sorted(dims)
            sink(f"parts/{eid}.json", {"entity_id": eid, "cells": broken})
    sub_index: dict[str, str] = {}
    for cont in sorted(sub_rows):
        name = f"sub/{slug(cont.split(':')[-1])}.json"
        sink(name, {"continent": cont, "cells": {eid: {bk: pack_rows(rows) for bk, rows in by_bk.items()}
                                                 for eid, by_bk in sorted(sub_rows[cont].items())}})
        sub_index[cont] = name
    del sub_rows
    # Series smaller than half a file share files (series/p-<n>.json, filled to about the series target), so the
    # site stays within the artifact's file limit; a larger one keeps its own file(s), split as before. The index
    # holds the shared file's name ("p-<n>") or the number of own files.
    series_index: dict[str, dict[str, int | str]] = {}
    shared: dict[str, Any] = {}
    shared_size, shared_no = 0, 0
    for eid in sorted(core_series):
        srcs = series_sources[eid][1]
        for dims, rows in sorted(core_series[eid].items()):
            payload = {"entity_id": eid, "dims": dims, "sources": srcs, "rows": rows}
            n = len(_dumps(payload))
            if n > lim["series"] // 2:
                name = f"series/{eid}" + (f"~{dims.replace('&', '~')}" if dims else "")
                chunks = _chunked(name, payload, "rows", lim["series"])
                for file_name, part in chunks:
                    sink(file_name, part)
                series_index.setdefault(eid, {})[dims] = len(chunks)
                continue
            if shared and shared_size + n > lim["series"]:
                sink(f"series/p-{shared_no}.json", {"series": shared})
                shared, shared_size = {}, 0
            if not shared:
                shared_no += 1
            shared[f"{eid}|{dims}"] = payload
            shared_size += n
            series_index.setdefault(eid, {})[dims] = f"p-{shared_no}"
    if shared:
        sink(f"series/p-{shared_no}.json", {"series": shared})
    del shared

    # ---- Country packs: second-level places, towns, their cells and series ----
    packs_index: dict[str, Any] = {}
    place_rows: list[list[Any]] = []  # for places.json
    # Files are shared between countries (small countries' packs go together) and numbered across all of
    # them, so the site stays within the artifact's file limit; each group is filed under one number.
    number, current, size = 0, None, 0

    def close() -> None:
        if current is not None:
            sink(f"cells/w-{number}.json", current)

    for country_id in sorted(packs):
        groups = packs[country_id]
        entry: dict[str, Any] = {"groups": {}, "places": 0, "cells": 0, "files": 0}
        used: set[int] = set()
        for group_id in sorted(groups):
            g = groups[group_id]
            regions = [[rid, by_id[rid]["name"], by_id[rid]["level"], by_id[rid].get("parent_id")] for rid in g["regions"]]
            payload = {
                "regions": regions,
                "cells": {eid: {bk: pack_rows(rows) for bk, rows in by_bk.items()} for eid, by_bk in g["cells"].items()},
                "series": g["series"],
                "sources": g["sources"],
            }
            n = len(_dumps(payload))
            if current is None or size + n > lim["pack"]:
                close()
                number += 1
                current, size = {"countries": [], "columns": ["id", "name", "level", "parent_id"], "groups": {}}, 0
            if country_id not in current["countries"]:
                current["countries"].append(country_id)
            current["groups"][group_id] = payload
            size += n
            used.add(number)
            entry["groups"][group_id] = number
            entry["places"] += len(regions)
            entry["cells"] += sum(len(rows) for by_bk in g["cells"].values() for rows in by_bk.values())
        entry["files"] = len(used)
        entry["prefix"] = "cells/w-"
        packs_index[country_id] = entry
        packs[country_id] = {}  # free
    close()

    # Every fine place by name, for search: [id, name, parent] with the parent as an index into
    # the core regions (second-level places) or into this list (towns).
    fine = [r for r in by_id.values() if pack_of[r["id"]] is not None]
    fine.sort(key=lambda r: (r["level"] != "admin2", r["id"]))
    fine_index = {r["id"]: i for i, r in enumerate(fine)}
    for r in fine:
        parent = r.get("parent_id")
        ref: Any = region_index.get(parent, -1) if parent in region_index else -2 - fine_index.get(parent, -1)
        place_rows.append([r["id"], r["name"], ref, 1 if r["id"] in places_with_data else 0])
    sink("places.json", {
        "about": "Second-level places and towns. parent >= 0 indexes core.json regions; parent <= -2 is row (-2 - parent) of this list.",
        "columns": ["id", "name", "parent", "has_figures"],
        "admin2": sum(1 for r in fine if r["level"] == "admin2"),
        "rows": place_rows,
    })

    core_regions = []
    for r in core_regions_src:
        groups_ = [m["parent_id"] for m in r.get("partition_memberships") or [] if m.get("parent_id")]
        core_regions.append(_prune({
            "id": r["id"], "name": r["name"], "level": r["level"], "parent_id": r.get("parent_id"),
            "iso_code": r.get("iso_code"), "aliases": r.get("aliases"), "member_of": groups_,
        }))
    core_entities = [
        _prune({
            "id": e["id"], "name": e["name"], "category": e["category"], "unit": e["unit"],
            "description": e.get("description"), "aliases": e.get("aliases"),
            "parent_entity_id": e.get("parent_entity_id"), "priority_weight": e.get("priority_weight"),
            # Only when false (kinds that do not add up across places), to keep the file small.
            "additive": False if e.get("additive") is False else None,
        })
        for e in state.entities.values()
    ]
    # Breakdown dimensions by name: a label and the registry's order of buckets (age groups read
    # youngest first, not largest first).
    dimensions: dict[str, dict[str, Any]] = {}
    for e in state.entities.values():
        for dim, spec in (e.get("breakdown_dimensions") or {}).items():
            d = dimensions.setdefault(dim, {"label": spec.get("label") or dim, "buckets": []})
            d["buckets"].extend(b for b in spec.get("buckets") or [] if b not in d["buckets"])
    rec_summary = rec["summary"]
    plan_summary = plan["summary"]
    level_counts: dict[str, int] = {}
    for r in by_id.values():
        level_counts[r["level"]] = level_counts.get(r["level"], 0) + 1
    core = {
        "v": FORMAT_VERSION,
        "generated_at": as_of,
        "summary": {
            "cells": rec_summary.get("total_reconciled_cells", len(cells)),
            "direct_cells": rec_summary.get("direct_cells"),
            "inferred_cells": rec_summary.get("inferred_cells"),
            "observations": rec_summary.get("raw_observations_scored"),
            "conflicts": rec_summary.get("conflicts_detected"),
            "sources": len(state.sources),
            "open_tasks": plan_summary.get("open_tasks", plan_summary.get("total_tasks")),
            "places": len(places_with_data),
            "series_points": series_point_count,
            **pairs,
        },
        "cell_columns": ["region_index", "value", "first_year", "first_value", "method_index", "counted_year", "score", "flags"],
        "flags": {"inferred": FLAG_INFERRED, "estimate": FLAG_ESTIMATE, "conflict": FLAG_CONFLICT, "stale": FLAG_STALE},
        "methods": methods,
        "method_labels": {k: v.get("label") for k, v in (state.policy.get("methodology_types") or {}).items() if isinstance(v, dict) and v.get("label")},
        "entities": core_entities,
        "regions": core_regions,
        "region_levels": level_counts,
        "by_level": by_level,
        "dimensions": dimensions,
        "series_span": series_span,
        "cells": {eid: pack_rows(by_bk[""]) for eid, by_bk in core_rows.items() if by_bk.get("")},
        "parts": parts_index,
        "series": series_index,
        "packs": packs_index,
        "sub": sub_index,
        "deep": "deep.json",
        # Figures the sense check flagged and a reviewer kept: "entity|region|breakdown" -> [verdict, rule, note].
        **({"checked": checked} if checked else {}),
        # Kinds that count the same sort of thing from different sources (data/comparisons.json):
        # [thing, other thing, how they differ]. Each one's page names the other.
        **({"compare": compare} if (compare := comparison_rows(state)) else {}),
    }
    sink("core.json", core)
    sink("deep.json", {
        "about": "Per thing, the countries with figures below country level: [index into core.json regions, "
                 "first-level regions with a figure, finer places (districts, counties, cities, towns) with one].",
        "things": {eid: sorted([region_index[c], n[0], n[1]] for c, n in by_country.items())
                   for eid, by_country in sorted(deep.items())},
    })

    sink("sources.json", {
        "sources": [
            _prune({
                "id": s["id"], "title": s.get("title"), "publisher": s.get("publisher"), "url": s.get("url"),
                "authority_tier": s.get("authority_tier"), "license": s.get("license"), "published_at": s.get("published_at"),
                # The reuse tags as letters (the site's size budget; legend in agent.json): o, n, s, d, r, u.
                "reuse": reuse_code(effective(s)["reuse"]),
            })
            for s in state.sources.values()
        ]
    })
    # The agent kit: plain tables, llms.txt, agent.json and ideas.json, from rows already in hand.
    build_kit(state, kit, core, as_of, sink)
    del kit, core
    sink("search.json", {
        "model": emb.get("model"),
        "dimensions": emb.get("dimensions"),
        "concept_axes": [{"index": a["index"], "keywords": a["keywords"]} for a in emb.get("concept_axes") or []],
        "entities": [
            {
                "entity_id": rec_["entity_id"], "name": rec_.get("name", ""), "aliases": rec_.get("aliases") or [],
                "breakdowns": rec_.get("breakdowns") or [], "vector": [round(float(x), 4) for x in rec_["vector"]],
            }
            for rec_ in emb.get("entities") or []
        ],
    })
    return files


# Everything under site/data that the build owns (the map shapes in geo/ and geo.json are inputs).
_OWNED_DIRS = ("detail", "cells", "parts", "series", "sub", "tables")


class SiteWriter:
    """A sink that writes each file as it arrives and remembers its size."""

    def __init__(self, out_dir: Path) -> None:
        self.out_dir = out_dir
        self.sizes: dict[str, int] = {}
        out_dir.mkdir(parents=True, exist_ok=True)
        for stale in _OWNED_DIRS:  # things and packs come and go; never leave stale files behind
            if (out_dir / stale).exists():
                shutil.rmtree(out_dir / stale)
        for legacy in ("bundle.json", "frontier.json"):  # frontier.json: the site no longer lists open tasks
            if (out_dir / legacy).exists():
                (out_dir / legacy).unlink()

    def __call__(self, name: str, obj: Any) -> None:
        # Names are relative to site/data; the agent kit's llms.txt, agent.json and ideas.json are
        # "../<name>", beside index.html (agent_kit.ROOT_FILES; nothing else may leave site/data).
        # Text (CSV, llms.txt) is written as it is; agent.json indented for people reading it.
        if ".." in Path(name).parts and name not in ROOT_FILES:
            raise ValueError(f"{name}: site files stay under site/data, apart from {', '.join(ROOT_FILES)}")
        path = self.out_dir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8", newline="\n") as f:
            if isinstance(obj, str):
                f.write(obj)
            elif name.endswith("agent.json"):
                f.write(json.dumps(obj, indent=1, ensure_ascii=False) + "\n")
            else:
                dump_json_compact(obj, f, depth=2)
                f.write("\n")
        self.sizes[name] = path.stat().st_size


def write_site(files: dict[str, Any], out_dir: Path) -> dict[str, int]:
    """Writes already-compiled files under out_dir (site/data). Returns {file name: bytes}."""
    writer = SiteWriter(out_dir)
    for name, obj in files.items():
        writer(name, obj)
    return writer.sizes


def write_sense_report(state: RepositoryState, report: dict[str, Any]) -> None:
    """queue/sense.json: the sense check's summary and every flag, open ones first. Small (a flag is a
    few hundred bytes), so CI keeps it with the site."""
    (state.root / "queue").mkdir(parents=True, exist_ok=True)
    (state.root / "queue" / "sense.json").write_text(
        json.dumps(report, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


def build_site_bundle(state: RepositoryState, as_of: str | None = None, write_derived: bool = True) -> dict[str, Any]:
    """write_derived=False skips derived/ and queue/ (over ten gigabytes at three million counts), for
    CI, which keeps only site/data; the site itself is compiled from memory either way."""
    as_of_date = as_of or state.policy.get("as_of_default", "2026-12-11")
    # The public build leaves out the figures of sources with an excluded reuse tag (data/sources/public_filter.json,
    # default none): in memory, before anything reads them, so no output carries them. The ledger is untouched.
    left_out = apply_public_filter(state, load_public_filter(state.root))
    if left_out["sources"]:
        print(f"Public filter: left out {left_out['sources']} sources and {left_out['observations']} observations")
    # Before reconciliation, which scores the observations in place: the sense check reads the
    # ledger's own figures, withdrawn ones included, so their reviews show (queue/sense.json).
    report = check_sense(state)
    write_sense_report(state, report)
    reviewed = kept_reviews(report)
    del report
    gc.collect()
    emb = build_entity_embeddings(state, write_disk=write_derived)
    rec = reconcile_repository(state, as_of=as_of_date, write_disk=write_derived)
    # The site lists only the first tasks; the rest are on disk (queue/frontier.jsonl).
    plan = generate_frontier(state, reconciled=rec, as_of=as_of_date, write_disk=write_derived, keep_tasks=FRONTIER_TASK_LIMIT)
    gc.collect()
    if not write_derived:  # the queue summary is small and CI keeps it with the site
        (state.root / "queue").mkdir(parents=True, exist_ok=True)
        (state.root / "queue" / "summary.json").write_text(
            json.dumps(plan["summary"], indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    writer = SiteWriter(state.root / "site" / "data")
    compile_site(state, rec, plan, emb, as_of_date, sink=writer, reviewed=reviewed)

    # Shape kept for callers that print a one-line summary (countdb/cli.py).
    return {
        "generated_at": as_of_date,
        "reconciled": {"as_of": rec["as_of"], "summary": rec["summary"]},
        "frontier": {"summary": plan["summary"]},
        "files": writer.sizes,
    }
