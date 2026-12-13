"""`countdb get THING [PLACE]`: one figure and its source, read from the built site files.

It opens only what the page would fetch for that figure (site/data/core.json, then sub/, parts/ or a
cells/w-<n>.json pack, then one detail/<n>.json and sources.json), so it answers in about a second
without loading the 5.6 GB ledger. The figure is the one the site shows: the latest best figure of
the cell, as of the build date in core.json. Things and places may be named by id (animal.cattle,
iso:BR), by page address (animal-cattle, iso-br), by name or alias (cattle, cows, Brazil) or, for
places, by ISO code (BR, US-CA).
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from countdb.agent_kit import address, quality, slug
from countdb.build_site import detail_bucket, read_detail, unpack_rows


class LookupError_(Exception):
    """A thing, place or figure the site files do not have; the message says what to try."""


def _load(path: Path) -> Any:
    try:
        with path.open(encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        raise LookupError_(f"{path} is missing: build the site first (python3 -m countdb build-site --no-derived)") from None


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip().lower())


def resolve_thing(core: dict[str, Any], query: str) -> dict[str, Any]:
    """By id, page address, name or alias; then by a unique name that contains the query."""
    q = _norm(query)
    ents = core["entities"]
    for test in (lambda e: e["id"].lower() == q, lambda e: slug(e["id"]) == slug(q),
                 lambda e: _norm(e["name"]) == q or q in (_norm(a) for a in e.get("aliases") or []),
                 lambda e: _norm(e["name"]).rstrip("s") == q.rstrip("s")):
        hits = [e for e in ents if test(e)]
        if hits:
            # Several kinds may share a name (pets and all dogs): the one with no parent comes first.
            return sorted(hits, key=lambda e: (e.get("parent_entity_id") is not None, len(e["id"])))[0]
    hits = [e for e in ents if q in _norm(e["name"]) or q in e["id"].lower()]
    if len(hits) == 1:
        return hits[0]
    names = ", ".join(f"{e['id']} ({e['name']})" for e in sorted(hits, key=lambda e: len(e["id"]))[:8])
    raise LookupError_(f"no thing called {query!r}" + (f"; did you mean {names}?" if hits else
                       "; site/data/tables/things.csv lists every kind (id, name, aliases)"))


def resolve_place(core: dict[str, Any], places: dict[str, Any] | None, query: str) -> tuple[dict[str, Any], list[Any] | None]:
    """A core region, or a second-level place or town (its places.json row). Returns (region, row)."""
    q = _norm(query)
    regions = core["regions"]
    iso = q.upper()
    tests = (lambda r: r["id"].lower() == q, lambda r: slug(r["id"]) == slug(q), lambda r: r["id"].upper() == f"ISO:{iso}",
             lambda r: (r.get("iso_code") or "").upper() == iso, lambda r: _norm(r["name"]) == q,
             lambda r: q in (_norm(a) for a in r.get("aliases") or []))
    for test in tests:
        hits = [r for r in regions if test(r)]
        if hits:
            order = {"country": 0, "global": 0, "continent": 1, "admin1": 2, "macro_group": 3}
            return sorted(hits, key=lambda r: order.get(r["level"], 4))[0], None
    rows = (places or {}).get("rows") or []
    for test in (lambda row: row[0].lower() == q, lambda row: slug(row[0]) == slug(q), lambda row: _norm(row[1]) == q,
                 lambda row: _norm(row[1]).split(",")[0] == q):
        hits = [row for row in rows if test(row)]
        if hits:
            row = sorted(hits, key=lambda row: -row[3])[0]
            return {"id": row[0], "name": row[1]}, row
    hits = [r["id"] for r in regions if q in _norm(r["name"])][:8]
    raise LookupError_(f"no place called {query!r}" + (f"; did you mean {', '.join(hits)}?" if hits else
                       "; site/data/tables/places.csv and site/data/places.json list every place"))


def _row_for(rows_block: dict[str, Any] | None, index: int) -> list[Any] | None:
    if not rows_block:
        return None
    return next((r for r in unpack_rows(rows_block) if r[0] == index), None)


def _breakdown_key(bk: str) -> str:
    """dimension=bucket pairs in any order, as the site keys them (sorted by dimension, joined by &)."""
    pairs = dict(p.split("=", 1) for p in bk.replace(",", "&").split("&") if "=" in p)
    return "&".join(f"{d.strip()}={pairs[d].strip()}" for d in sorted(pairs))


def get_figure(site: Path, thing: str, place: str | None = None, breakdown: str = "") -> dict[str, Any]:
    data = site / "data"
    core = _load(data / "core.json")
    e = resolve_thing(core, thing)
    eid = e["id"]
    regions = core["regions"]
    by_id = {r["id"]: r for r in regions}
    places = None
    region, prow = (by_id["earth"], None) if not place else (None, None)
    if region is None:
        try:
            region, prow = resolve_place(core, None, place)
        except LookupError_:
            places = _load(data / "places.json")
            region, prow = resolve_place(core, places, place)
    rid = region["id"]
    bk = _breakdown_key(breakdown)
    row, where = None, None
    if prow is None:
        index = next(i for i, r in enumerate(regions) if r["id"] == rid)
        if not bk:
            row, where = _row_for(core["cells"].get(eid), index), "data/core.json"
        elif eid in (core.get("parts") or {}):
            parts = _load(data / f"parts/{eid}.json")
            row, where = _row_for(parts["cells"].get(bk), index), f"data/parts/{eid}.json"
        if row is None and region["level"] == "admin1":
            cont = _ancestor_id(region, by_id, "continent")
            if cont in (core.get("sub") or {}):
                sub = _load(data / core["sub"][cont])
                row, where = _row_for((sub["cells"].get(eid) or {}).get(bk), index), f"data/{core['sub'][cont]}"
    else:
        # A second-level place or town: walk up places.json to its region in the core, then open its pack.
        chain, ref = [], prow[2]
        while ref <= -2:
            up = places["rows"][-2 - ref]
            chain.append(up)
            ref = up[2]
        anchor = regions[ref]
        country = _ancestor_id(anchor, by_id, "country")
        group = _ancestor_id(anchor, by_id, "admin1") or country
        n = ((core.get("packs") or {}).get(country) or {}).get("groups", {}).get(group)
        if n is None:
            raise LookupError_(f"{rid} has no figures in this build")
        pack = _load(data / f"cells/w-{n}.json")["groups"][group]
        local = {r[0]: i for i, r in enumerate(pack["regions"])}
        for r in pack["regions"]:
            by_id.setdefault(r[0], {"id": r[0], "name": r[1], "level": r[2], "parent_id": r[3]})
        region = by_id[rid]
        row, where = _row_for((pack["cells"].get(eid) or {}).get(bk), local.get(rid, -1)), f"data/cells/w-{n}.json"
    page = address(rid, eid, bk)
    out: dict[str, Any] = {
        "thing": {"id": eid, "name": e["name"], "unit": e.get("unit")},
        "place": {"id": rid, "name": region["name"], "level": region.get("level")},
        "breakdown": bk, "page": f"index.html{page}", "build": core.get("generated_at"),
    }
    if row is None:
        out["found"] = False
        counted = (core.get("by_level") or {}).get(eid) or {}
        out["note"] = (f"no figure for {e['name']} in {region['name']}" + (f" ({bk})" if bk else "") +
                       f" in this build; it has figures for {counted.get('country', 0)} countries and "
                       f"{sum(counted.values())} places in all")
        if rid == "earth" and not bk:
            top = sorted(((r[1], regions[r[0]]) for r in unpack_rows(core["cells"].get(eid) or {"d": [0] * 4, "r": []})
                          if regions[r[0]]["level"] == "country"), key=lambda t: -t[0])[:5]
            out["top_countries"] = [{"id": r["id"], "name": r["name"], "value": v} for v, r in top]
        return out
    method = core["methods"][row[4]]
    flags = row[7]
    out.update({"found": True, "value": row[1], "year": row[5] or None, "method": method,
                "method_label": (core.get("method_labels") or {}).get(method, method.replace("_", " ")),
                "quality": quality(method, flags), "score": row[6],
                "flags": [name for name, bit in (core.get("flags") or {}).items() if flags & bit],
                "first": {"year": row[2], "value": row[3]} if row[2] else None, "file": where})
    idx = _load(data / "detail/index.json")
    dn = (idx.get("groups") or {}).get(eid, {}).get(detail_bucket(region, by_id))
    if dn:
        detail = _load(data / f"detail/{dn}.json")
        prov = read_detail(detail, eid, rid, bk)
        if prov:
            out["value"] = prov["value"]
            src = None
            if prov["source"]:
                reg = _load(data / "sources.json")
                src = next((s for s in reg.get("sources") or [] if s["id"] == prov["source"]), None)
            out["source"] = {"id": prov["source"], "title": (src or {}).get("title"), "publisher": (src or {}).get("publisher"),
                             "url": prov["url"] or (src or {}).get("url"), "license": (src or {}).get("license")} if prov["source"] else None
            out.update({"quote": prov["quote"], "locator": prov["locator"], "how": prov["how"], "formula": prov["formula"],
                        "clocks": prov["clocks"], "range": prov["range"]})
            out["conflicts"] = [{k: v for k, v in c.items() if k not in ("entity_id", "region_id", "bk")}
                                for c in detail.get("conflicts") or [] if c["entity_id"] == eid and c["region_id"] == rid and c["bk"] == bk]
            out["detail_file"] = f"data/detail/{dn}.json"
    return out


def _ancestor_id(region: dict[str, Any], by_id: dict[str, dict[str, Any]], level: str) -> str | None:
    r, hops = region, 0
    while r is not None and hops < 12:
        if r.get("level") == level:
            return r["id"]
        r, hops = by_id.get(r.get("parent_id") or ""), hops + 1
    return None


def _fmt(v: Any) -> str:
    if isinstance(v, (int, float)):
        return f"{v:,}" if isinstance(v, int) or v == int(v) and abs(v) >= 1000 else f"{v:,.6g}"
    return str(v)


def format_figure(fig: dict[str, Any]) -> str:
    t, p = fig["thing"], fig["place"]
    head = f"{t['name']} in {p['name']}" + (f" ({fig['breakdown']})" if fig["breakdown"] else "")
    if not fig["found"]:
        lines = [f"{head}: {fig['note']}."]
        for c in fig.get("top_countries") or []:
            lines.append(f"  {c['name']:<28} {_fmt(c['value'])}")
        lines.append(f"  page     {fig['page']}")
        return "\n".join(lines)
    value = f"{_fmt(fig['value'])} {t.get('unit') or ''}".strip()
    lines = [f"{head}: {value}" + (f" ({fig['year']})" if fig.get("year") else "")]
    lines.append(f"  quality  {fig['quality']} ({fig['method_label']})")
    s = fig.get("source")
    if s:
        lines.append(f"  source   {s.get('title') or s['id']}" + (f", {s['publisher']}" if s.get("publisher") else ""))
        if s.get("url"):
            lines.append(f"           {s['url']}")
        lines.append(f"           id {s['id']}" + (f"; terms: {s['license']}" if s.get("license") else ""))
    elif fig.get("formula"):
        lines.append(f"  formula  {fig['formula']}")
    if fig.get("quote"):
        q = fig["quote"] if len(fig["quote"]) <= 240 else fig["quote"][:237] + "..."
        lines.append(f"  quote    \"{q}\"" + (f" ({fig['locator']})" if fig.get("locator") else ""))
    for c in fig.get("conflicts") or []:
        years = " and ".join(str(y) for y in c.get("years") or [])
        vals = " vs ".join(_fmt(v) for v in c.get("values") or [])
        who = " and ".join(c.get("sources") or [])
        lines.append(f"  {'conflict' if c.get('now') else 'older   '} {round((c.get('divergence') or 0) * 100)}% apart: {vals}"
                     + (f" ({years})" if years else "") + (f", {who}" if who else ""))
    lines.append(f"  page     {fig['page']} (build {fig['build']})")
    return "\n".join(lines)


def main(args: Any) -> int:
    try:
        fig = get_figure(Path(args.site) if args.site else Path(args.root) / "site", args.thing, args.place, args.breakdown or "")
    except LookupError_ as err:
        print(f"countdb get: {err}", file=__import__("sys").stderr)
        return 2
    print(json.dumps(fig, indent=1, ensure_ascii=False) if args.as_json else format_figure(fig))
    return 0 if fig["found"] else 1
