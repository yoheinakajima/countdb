# CountWiki recipes

Seven common jobs, step by step. Paths are relative to the folder that holds `index.html` (the site
address). The menu is [llms.txt](llms.txt); the full manifest, with every file, column and address
rule, is [agent.json](agent.json). The code is plain Python 3 (standard library only) and `jq`.

Every Python snippet starts from these three lines. Set `BASE` to the site address, or read local
files instead (`open("site/" + p).read()`) in a checkout with a built site:

```python
import csv, io, json, urllib.request
BASE = "http://localhost:8000/"   # the folder that holds index.html, ending in /
get = lambda p: urllib.request.urlopen(BASE + p).read().decode("utf-8")
table = lambda p: list(csv.DictReader(io.StringIO(get(p))))
```

What each job needs: reading needs nothing (static files). Reporting and contributing need a free
GitHub account, or nothing at all through the submissions API (recipe 6). Checks and merging of data
are automatic; only changes to code wait for a maintainer.

Licence: CountWiki's own data is CC BY 4.0 (credit "CountWiki contributors, https://countwiki.com");
each figure keeps its source's terms. `sources.csv` has `license`, `license_url`, `commercial_use`
(yes, no, unclear) and `reuse` tags (open, non_commercial, share_alike, no_derivatives, restricted, unclear)
for every source, and the latest tables carry the tags as letters (`reuse`: `o n s d r u`, `ns` = both)
per figure (recipe 2 filters them). The code is MIT.

<a id="one-figure"></a>
## 1. One figure and its source (cattle in Brazil)

1. `data/tables/things.csv`: the thing's id (search `name` and `aliases`), its `category`, and its
   `usual_source_id`. `data/tables/places.csv`: the place's id.
2. `data/tables/latest-<category>.csv`: the row (`thing_id`, `place_id`). `source_id` `*` means the
   thing's usual source; empty means CountWiki calculated the figure (method `sum`, `residual`, `share`).
3. `data/tables/sources.csv`: the source's title, publisher, link, licence, `commercial_use` and `reuse`.

```python
things = {r["id"]: r for r in table("data/tables/things.csv")}
t = things["animal.cattle"]
row = next(r for r in table(f"data/tables/latest-{t['category']}.csv")
           if r["thing_id"] == "animal.cattle" and r["place_id"] == "iso:BR")
sid = t["usual_source_id"] if row["source_id"] == "*" else row["source_id"]
src = next((s for s in table("data/tables/sources.csv") if s["id"] == sid), {})
print(row["value"], t["unit"], row["year"], row["quality"], src.get("title"), src.get("url"))
```

4. The verbatim quote and locator: `data/detail/index.json` gives the file number under
   `groups[thing][slug of the parent place]` (Brazil's parent is `cont:south_america`, slug
   `cont-south-america`; Earth's figures are under `top`; a town's under its region's slug). In
   `data/detail/<n>.json`, `cells[thing][place][breakdown]` is `[meta, value, quote, locator, how,
   notes, range?, formula?]`; text fields are 1-based positions in `texts[kind]`, delta-coded:

```python
def texts(entries):  # an entry is a string, or [shared prefix, shared suffix, middle] against the one before
    out, last = [], ""
    for e in entries:
        e = e if isinstance(e, str) else last[:e[0]] + e[2] + (last[len(last) - e[1]:] if e[1] else "")
        out.append(e); last = e if max(e, default="") <= "\uffff" else ""
    return out
n = json.loads(get("data/detail/index.json"))["groups"]["animal.cattle"]["cont-south-america"]
d = json.loads(get(f"data/detail/{n}.json")); c = d["cells"]["animal.cattle"]["iso:BR"][""]
print(texts(d["texts"]["quote"])[c[2] - 1], "|", texts(d["texts"]["locator"])[c[3] - 1])
print([x for x in d["conflicts"] if x["entity_id"] == "animal.cattle" and x["region_id"] == "iso:BR"])
```

(Lengths count UTF-16 units; a text with characters beyond the Basic Multilingual Plane is always
stored whole and is never the base of the next, which is why `last` is reset.) A conflict entry with `now: 1` is about the
figure shown; others are older, with their `years`.

With a checkout: `python3 -m countdb get animal.cattle iso:BR --json` does all of this in about a second.

```sh
jq -r '.groups["animal.cattle"]["cont-south-america"]' data/detail/index.json
```

<a id="table"></a>
## 2. Every country's latest figure, and a yearly series, as a table

Latest figures: filter a `latest-<category>.csv` by `thing_id` and join `places.csv` for `level`
and `continent`.

```python
places = {p["id"]: p for p in table("data/tables/places.csv")}
rows = [r for r in table("data/tables/latest-demographics.csv")
        if r["thing_id"] == "human" and places[r["place_id"]]["level"] == "country"]
w = csv.writer(open("population-latest.csv", "w", newline=""))
w.writerow(["place_id", "place", "continent", "year", "value"])
for r in rows: w.writerow([r["place_id"], r["place"], places[r["place_id"]]["continent"], r["year"], r["value"]])
```

Only figures you may reuse commercially: drop rows whose `reuse` contains `n` (non-commercial) or
`r` (restricted), and look up the `u` ones (terms unclear) in `sources.csv` (`source_id` `*` is the kind's usual source, `usual_source_id` in `things.csv`).

```python
usual = {r["id"]: r["usual_source_id"] for r in table("data/tables/things.csv")}
src = {r["id"]: r for r in table("data/tables/sources.csv")}
for r in rows:
    sid = usual[r["thing_id"]] if r["source_id"] == "*" else r["source_id"]
    if "u" in r["reuse"]: print(r["place"], src[sid]["license"] or "no licence recorded", src[sid]["url"])
```

Yearly values (every country's population, 2000 to 2024): `data/core.json` `series[thing][dims]`
(dims `""` for totals) is the name of a shared file, `"p-<n>"` (key `thing|dims` inside), or the
number of the thing's own files (`series/<thing>.json`, `.2.json` ...). `rows[breakdown key]` (`""`
for the total) is a list of runs `[region index into core.regions, source index into the file's
sources, first year, [values, null where a year is missing]]`; a
country's years can be split over runs from different sources (UN WPP to 1959, World Bank after).

```python
core = json.loads(get("data/core.json")); reg = core["regions"]; ref = core["series"]["human"][""]
files = [f"data/series/{ref}.json"] if isinstance(ref, str) else [f"data/series/human{'' if k == 0 else f'.{k + 1}'}.json" for k in range(ref)]
runs = [r for f in files for r in (lambda j: j["series"]["human|"] if "series" in j else j)(json.loads(get(f)))["rows"][""]]
by = {}
for i, s, first, vals in runs:  # where two runs cover a year, the later one wins here: choose your own rule
    by.setdefault(i, {}).update({first + k: v for k, v in enumerate(vals) if v is not None})
w = csv.writer(open("population-2000-2024.csv", "w", newline="")); w.writerow(["place_id", "place", *range(2000, 2025)])
for i, ys in sorted(by.items()):
    if reg[i]["level"] == "country": w.writerow([reg[i]["id"], reg[i]["name"], *(ys.get(y, "") for y in range(2000, 2025))])
```

```sh
jq -r '.series.human[""]' data/core.json   # "p-2": the file data/series/p-2.json, key "human|"
```

<a id="map"></a>
## 3. A map or chart per 1,000 people (hospital beds in Europe)

The latest tables carry `per_1000_people` (using the place's latest population figure) for kinds
where that ratio fits (`things.csv` `ratio`). Show each country's `year`: they differ.

```python
places = {p["id"]: p for p in table("data/tables/places.csv")}
rows = [r for r in table("data/tables/latest-economy_institutions.csv")
        if r["thing_id"] == "institution.hospital_bed" and r["per_1000_people"]
        and places[r["place_id"]]["continent"] == "cont:europe" and places[r["place_id"]]["level"] == "country"]
for r in sorted(rows, key=lambda r: float(r["per_1000_people"])):
    print(f'{r["place"]:<24} {float(r["per_1000_people"]):6.2f} per 1,000 ({r["year"]}, {r["quality"]})')
```

Shapes: `data/geo.json` is TopoJSON (objects `countries`, `continents`, `admin1`, `places`); each
feature's `id` is the place id (`iso:SE`) and countries carry `properties.cont`. Join on `place_id`
and draw with any TopoJSON library (d3 with topojson-client, or convert with `topo2geo`).

```sh
jq -r '.objects.countries.geometries[] | select(.properties.cont == "cont:europe") | .id' data/geo.json
```

<a id="cite"></a>
## 4. Cite a figure

Cite the original source of each figure; CountWiki is the finding aid. The build date pins the figures
(no DOI yet). Fields come from recipe 1.

```python
build = json.loads(get("agent.json"))["built"]
page = "index.html#iso-br--animal-cattle"   # the slug rule: agent.json addresses.slug_rule
print(f'{t["name"]} in Brazil, {row["year"]}: {int(float(row["value"])):,} {t["unit"]}. '
      f'Source: {src["title"]}, {src["publisher"]} ({src["url"]}). '
      f'Via CountWiki (https://countwiki.com), build {build}, {BASE}{page}.')
```

The dataset itself: `CITATION.cff` in the repository (authors: CountWiki contributors; data CC BY 4.0,
credit "CountWiki contributors, https://countwiki.com"). Each figure keeps its source's own terms
(`license` in `sources.csv`).

<a id="report"></a>
## 5. Report a wrong figure

On the site, every source card has a "Report this figure" link that opens the repository's
wrong-figure issue form with the figure filled in. To build the link yourself (fields: `thing`,
`place`, `breakdown`, `value`, `year`, `source`, `page`, `build`), percent-encode every value:

```python
from urllib.parse import urlencode, quote
fields = {"template": "wrong_figure.yml", "title": "Wrong figure: Cattle in Brazil, 2025",
          "thing": "animal.cattle", "place": "iso:BR", "breakdown": "", "value": "234251041",
          "year": "2025", "source": "src_ibge_2025_ppm_sidra3939",
          "page": "#iso-br--animal-cattle", "build": build}
print("https://github.com/yoheinakajima/countdb/issues/new?" + urlencode(fields, quote_via=quote))
```

Opening it needs a free GitHub account. Without one, `POST` a `correction` to the submissions API
(recipe 6). Agents: say in the issue that you are one.

<a id="contribute"></a>
## 6. Add a kind of thing, a source or counts

1. Check for duplicates: search `name` and `aliases` in `data/tables/things.csv` and `id`,
   `title` in `data/tables/sources.csv`.

```python
q = "wind turbine"
print([(r["id"], r["name"]) for r in table("data/tables/things.csv")
       if q in (r["name"] + "; " + r["aliases"] + "; " + r["description"]).lower()])
```

2. Propose: issue forms `new_thing.yml` (a kind) and `new_source.yml` (a source) at
   `https://github.com/yoheinakajima/countdb/issues/new/choose`. Needs a free GitHub account.
3. Counts: a pull request adding one ledger changeset under `ledger/`, following `AGENTS.md` in the
   repository: one observation per figure with its verbatim quote and locator, the three clocks
   (counted, reported, discovered), then `python3 -m countdb validate` and
   `python3 -m countdb sense --changeset <file>`. Checks and merging are automatic (`docs/MODERATION.md`).
4. No account at all: `POST https://api.countwiki.com/v1/submissions` with one JSON object (`kind`
   `count`, `correction`, `source`, `thing` or `idea`; `place`, `thing`, `value`, `as_of`, `source_url`,
   `quote`, `agree_to_license: true`; at most 8 KB, no personal data). It opens a GitHub issue; the
   contract is in `CONTRIBUTING.md`.

```python
sub = {"kind": "count", "place": "iso:BR", "thing": "economy.atm", "value": 1234, "as_of": "2024",
       "source_url": "https://example.org/report", "quote": "1,234 ATMs", "agree_to_license": True}
req = urllib.request.Request("https://api.countwiki.com/v1/submissions", json.dumps(sub).encode(),
                             {"Content-Type": "application/json"})
print(urllib.request.urlopen(req).read().decode())   # placeholder values: send your own, with a real source
```

<a id="ideas"></a>
## 7. Find ideas for stories

`ideas.json` holds, per kind, the countries with the most and the least, the biggest movers since
their first yearly figure, the per-person extremes and the widest disagreements between sources
(rules inside; place names under `places`). Check each figure in the latest table, and its source,
before you write.

```python
ideas = json.loads(get("ideas.json")); name = ideas["places"]
spread = sorted(((t["per_1000_high"][0][1] / t["per_1000_low"][0][1], eid, t) for eid, t in ideas["things"].items()
                 if t.get("per_1000_low") and t["per_1000_low"][0][1] > 0 and t["countries"] >= 100
                 and not t.get("mostly_tallies")), reverse=True)
for ratio, eid, t in spread[:10]:  # the kinds whose per-person figure varies most between countries
    (hi, a), (lo, b) = t["per_1000_high"][0], t["per_1000_low"][0]
    print(f"{eid}: {name[hi]} {a} vs {name[lo]} {b} per 1,000 people ({ratio:,.0f} times)")
```

```sh
jq '.things["animal.cattle"]' ideas.json
jq -r '.things | to_entries[] | select(.value.disagree) | "\(.key) \(.value.disagree[0])"' ideas.json
```

Things worth knowing: about 141,000 thing-place pairs are volunteers' tallies (quality "Mapped so
far": a floor, not a total), so a ranking of them measures mapping effort; and `conflicts.csv` lists
every disagreement between sources, with its years.
