# Atlas: design notes

## For agents: a menu, plain tables and a report link (agent kit)

An agent arriving cold used to get a page built for people: everything drew with JavaScript, the data
was packed JSON whose layout was written down nowhere it could reach, and nothing said what it could
do or what each thing needed. The build now writes, from rows it already holds (`countdb/agent_kit.py`):

| File | What it is |
| --- | --- |
| `site/llms.txt` | The menu, by task: get one figure, a table, a chart or map, cite, report a wrong figure, contribute, find ideas. Exact relative addresses, the address grammar, and what each task needs: nothing (reading; the submissions API is listed only once it is deployed, `SUBMISSIONS_API` in `agent_kit.py`), a free GitHub account, or a maintainer. A Licence section: data CC BY 4.0, code MIT, each figure keeps its source's terms and how to filter non-commercial ones. Live counts and the build date |
| `site/agent.json` | The same for machines: build date, counts, every data file and address pattern, the slug rule, column legends, method and quality labels, flag bits, actions with what they need, recipe ids, cite strings and permalink pattern, licence (`licence`: data CC BY 4.0, code MIT, attribution, how to filter non-commercial sources), the `submissions` contract, and the comparison pairs (`comparisons`) |
| `site/data/tables/things.csv`, `places.csv`, `sources.csv` | Every kind (with its usual source, its ratio, its page, and `compare_with`: the kinds that count the same sort of thing from another source), the core places (with level and continent), every source (with its link, `license`, `license_url` and `commercial_use`) |
| `site/data/tables/latest-<category>.csv` | The latest total of every thing at country level and above (45,969 rows in 9 files): `thing_id, place_id, place, year, value, method, quality, source_id, per_1000_people, reuse` (the reuse tags of the figure's source as letters `o n s d r u`, joined: `ns`; letters because 46,000 rows of words did not fit the budget) |
| `site/data/tables/conflicts.csv` | Every disagreement the build found, with both figures, their years and sources, and whether it is about the latest figure |
| `site/ideas.json` | Per kind: the three largest and smallest countries, the biggest rises and falls since the first yearly figure, the per-person extremes (countries of a million people or more) and the widest disagreements |
| `site/recipes.md` | Written by hand and committed (it is code to copy): seven journeys with standard-library Python and `jq`, each checked against a served site |

`index.html` carries the same menu as plain links in a `<details id="agents">` near the top, readable
without JavaScript; once the page runs it moves to the foot as a closed "For agents" disclosure, so people
see what machines see. The head declares a schema.org `Dataset`, `rel="alternate"` to `llms.txt` and
`rel="describedby"` to `agent.json`. Nothing new loads on the first view.

**Columns, and why not more.** Every readable column on every row (thing name, unit, level, continent,
full method code, source id) measured 7.3 MB, which does not fit beside 245 MB of site data. Thing names
and units live once in `things.csv`, levels and continents in `places.csv`; `method` is a short word
(`census`, `registry`, `tally`, `sum` ...; the codes are in `agent.json`); `source_id` is `*` for the
thing's usual source (92% of rows) and empty for figures CountWiki calculated. That brings the tables to
about 4 MB. Region-level tables (about 190,000 rows, about 13 MB) and yearly tables (about 5 MB) are next,
when the budget allows; until then `recipes.md` decodes `sub/`, `cells/` and `series/`.

**Report this figure.** Every source card links to the repository's `wrong_figure.yml` issue form with
the thing, place, breakdown, value, year, source id, page address and build date filled in: enough for a
maintainer to find the observation, so no observation ids go into the data files. The URL is built with
`URLSearchParams` (spaces as `%20`), must pass `safeUrl`, and reaches the page only through `` html`` ``.
New issue forms cover new kinds, new sources and ideas; `config.yml` links AGENTS.md and `llms.txt`.

**Conflicts say their year.** A conflict record from reconcile now carries the years of its two figures,
their sources, every year the two disagree in, and the latest disagreeing pair. The conflict flag (bit 4)
is set only when the figure shown is one of a disagreeing pair (or, between two sources, its source and
year are among those that disagree); an older disagreement no longer puts "Sources disagree on this
number" on today's figure. The source card lists at most two entries per cell, each with its years: the
one about the figure shown (`now: 1`) and the widest ("In 1975 FAO and IBGE disagreed by 11% (92.5 million
vs 102.5 million)."). On the year scrubber the headline warns when a disagreement covers the year shown.

**Comparison pairs.** `data/comparisons.json` (schema `schemas/comparison.schema.json`; `validate` checks
both ids are kinds) pairs kinds that count the same sort of thing from different sources: GeoNames' named
airports and airfields with the CIA's airports and airfields, OpenStreetMap's ATMs with the IMF's, 21 pairs
in all, each with one sentence on how the two differ. `llms.txt` says tallies have comparison partners;
`things.csv` and `agent.json` carry them. On the site, see "Tallies name their counterpart" below.
Measured with them and the `gn.airfield` correction (3,833,539 observations, 13 December 2026): build 349 s,
peak memory footprint 5.90 GB (unchanged); `core.json` 1.62 MB (+5 KB, of which the pairs are 4.2 KB),
first view 3.96 MB (+6.6 KB with `app.js`), `site/data` 249.86 MB (+0.42 MB, mostly the provenance of the
976 new airfield cells), leaving 0.14 MB under the 250 MB budget.

**`countdb get THING [PLACE]`** reads `core.json`, then `parts/`, `sub/` or one `cells/w-<n>.json`, one
provenance file and `sources.json`, and prints the figure, its year, method, quality, source, quote and
page address (`--json` for all of it) in about 0.1 to 0.2 s, without loading the ledger.

**Budgets.** `scripts/check_site_budget.py` now also counts every file under `site/` against the
artifact's 512 and checks the kit (5 MB, `ideas.json` 300 KB).

**Budgets on the public site (launch, 13 December 2026).** The budgets above keep the site fast and
let it fit the private claude.ai preview. On the public site, which contributions grow without anyone
watching, they are warnings: `pages.yml` prints an exceeded one as a `::warning::` and still deploys.
Only GitHub Pages' own limit stops a deploy (all of `site/` at most 950 MB, under Pages' 1 GB).
`--strict` makes every budget fail, for a preview that must fit. At launch `site/data` is 250.03 MB,
just over its 250 MB budget, after the source licence columns.

**Measured** (full `build-site --no-derived` at 3.83 million observations, 13 December 2026, under
`/usr/bin/time -l`): 275 s, peak memory footprint 5.89 GB (maximum resident 5.33 GB), the same as before the
kit, which reuses rows the build already holds and frees them before `search.json`. `core.json` 1.61 MB,
first view 3.95 MB (`index.html` 7.8 KB, up 3.4 KB; nothing new loads on it), `site/data` 249.44 MB in
239 files, all of `site/` 251 files, kit 4.24 MB (tables 4.1 MB, `ideas.json` 132 KB, `agent.json` 19 KB,
`llms.txt` 12 KB, `recipes.md` 11 KB). The 0.56 MB left under the 250 MB `site/data` budget is thin:
region-level tables need room freed in `detail/` first.

## Atlas v5: a page for every thing, every place and every pair

Written at 3.83 million observations, 413 things and 1.26 million cells (the agent kit above came after
it). Earlier sections describe the page as it was; where they disagree with this one about pages, addresses, navigation or `core.json`, this one wins.

### The problem

Every page used to be a place page with a thing selected. A thing on the front page opened the Earth
page, and "pandas in China" and "road vehicles in China" led with the same China tiles (things counted,
people, provinces, area). There was nowhere that was simply "cattle" and nowhere whose numbers were about
the pair.

### What a visitor gets

Three kinds of page, told apart by what is held:

| Page | Holds | Leads with | Then |
| --- | --- | --- | --- |
| **Thing** (`#animal-cattle`) | a thing, the whole world | its definition, the world figure and how it was counted, then tiles: countries with a figure (and regions and finer places), who has the most and its share, how many countries hold half, change since the first year, first yearly figure | the line, breakdowns, "where in the world", the ranking by country or continent with the map, "counted below country level in N countries" (doors to those countries' pages for this thing), related things, the source |
| **Place** (`#iso-cn`) | a place, all things | things counted there, people and rank, parts, first year, area | how it has changed, where it stands out against its peers, its parts ranked (people, or how many things each has), everything counted there by family, each row a door to the pair |
| **Thing in a place** (`#iso-cn--vehicle-road`) | both | the figure and how it was counted, then tiles made from the pair: rank among peers, share of the nearest larger place and of the world, the ratio that suits the kind with its rank and how it compares with the median peer, change since the first year, how many parts have their own figure | the line, breakdowns, the place among its peers (top three and its own neighbours in the ranking), its parts ranked with the map, other things counted there in the same family, the source with the verbatim excerpt, conflicts and earlier counts |

- **The ratio fits the kind.** Things bound to land (natural features, mapped places, wild animals) are
  given per 1,000 km²; everything else per 1,000 people. The tile says which, ranks it among the same
  peers and says "1.17× the median country".
- **How it was counted is part of the figure.** The line under the number reads Reported, Mapped so far
  (a volunteers' tally: OpenStreetMap, GeoNames, Wikidata; a floor, with a sentence saying so),
  Estimate (a model or an expert), Calculated here (added up from parts) or Estimated here (a share of a
  larger total). The lists use the same five dots. A ranking made mostly of tallies says that it ranks
  how much has been mapped.
- **Tallies name their counterpart.** Where another kind counts the same sort of thing from another source
  (`data/comparisons.json`), the thing page and the pair page add one quiet line under the figure: on
  `#gn-airfield`, "For comparison: Airports, 47,242 airports on Earth (2025). The CIA World Factbook ...". The
  other kind's name links to the same view of it (this place, or the world when it has no figure here, in
  which case the line says so). The figure comes from rows already loaded (core, `sub/`, `cells/`): a
  partial sum is said to be one, a tally is "mapped so far", and nothing new is fetched. Not shown for a
  breakdown or a past year. The pairs ride in `core.json` as `compare` (about 4 KB).
- **A pair with no figure is still a page.** It says so, shows the nearest things that are counted there
  (a kind of the same thing first: cars in China leads with electric cars and road vehicles), then
  where the thing is counted, and what the place's parts have.
- **The front page** keeps the totals, featured figure, yearly cards, ladder and categories. Every thing
  on it opens the thing page. Under the totals is one honest sentence: pairs of a thing and a place with
  a figure, how many come from a census or registry, how many are volunteers' tallies, how many have ten
  years or more.
- **Gone:** "Wanted, not counted yet" and "Not counted here yet" lists (they promised things with no
  data), the "Mapping ..." button on the map, the front-page crumb, and `frontier.json`.
- **Flagged and kept.** When the sense check flagged a figure and a reviewer kept it (`real` or
  `definition`), the source card says so with the reviewer's note. Costs nothing until a review exists.

### Addresses

Plain `#name` hashes of ASCII letters, digits and hyphens, as a claude.ai artifact requires.

| Address | Page |
| --- | --- |
| (none) | front page |
| `#<thing>` | thing page. Options follow as before: `--per1k`, `--perkm2`, `--share`, `--<breakdown>`, `--y<year>` |
| `#<place>` | place page; `#<place>--coverage` maps how many things each part has instead of people |
| `#<place>--<thing>[--mode][--breakdown][--y<year>]` | thing in a place |

Thing ids and place ids never collide: a place id starts with a scheme (`iso-`, `fips-`, `nuts-`,
`place-`, `city-`, `continent-`) or is `earth`; the first segment is looked up as a place, then as a thing.

Redirects, all with `location.replace` so Back still works:

- `#earth--<thing>...` (the old address of every worldwide view, and what the front page used to link
  to) becomes `#<thing>...`.
- `#<place>--<thing>...` is unchanged: old links to a place with a thing land on the pair page.
- `#earth--coverage` and `#<place>--coverage` (the old "things counted" layer) are now the place page
  with that layer, at the same address.
- An unknown thing in a pair address falls back to the place page, an unknown place to the front page.

### Navigation: two axes, each always visible

The model is a grid: **what** (all things › family › thing) by **where** (Earth › continent › country ›
region › district › town). A page is a cell, a row or a column of the grid. So:

1. **A bar under the header shows both axes at all times**, one trail each, labelled WHAT and WHERE, each
   with one button (Change, or "Pick a thing" / "Pick a place" when that axis is at its top).
   - A crumb moves along its own axis and holds the other. On the pair page, "Asia" is road vehicles in
     Asia; "Earth" is the thing page; "All things" is the place page; a family opens the picker at that
     family.
   - Change opens one dialog for that axis. The thing picker lists every thing by family with the held
     place's figure for each; the place picker lists up, inside and alongside the held place with the
     held thing's figure for each, and filters across all 31,000 places as you type.
2. **The title is the address in words.** "Road vehicles in China": each noun is a link to its own page.
3. **Everything else follows one rule: a control changes one axis and keeps the other.** A map click, a
   ranked row, a peer or a neighbour changes where. A card under "Also counted in China", a row in
   "Everything counted in China" or a related thing changes what. Two exits at the foot of a pair page
   go to the row and the column: "Everything counted in China" and "Road vehicles across the world".
4. **Search is the one control that may change both.** It understands "cars in kenya", "pandas sichuan",
   "how many dogs in new york", in either order, with or without "in"; results are grouped as a thing in
   a place, things, places. A single word matched against the held axis offers the pair too ("kenya"
   while looking at road vehicles).
5. **Phones.** The bar becomes two stacked rows that stick to the top; a long trail scrolls sideways
   inside its row with its end (where you are) in view. The map sits above the page, the year scrubber
   at its top. Pickers and search are full-width.

Options considered and rejected:

- **Prefixed addresses** (`#t-cattle`, `#p-china`, `#tp-...`). Tidy, but every existing link would need
  translating and the prefix carries nothing the ids do not already say.
- **Thing-first pair addresses** (`#cattle--china`). Reads like the title, but breaks every old link;
  the place-first order is already what shared links use.
- **Tabs for the three kinds of page.** Tabs suggest three views of one subject; here the subject itself
  changes. The two trails say where you are in both directions at once.
- **Rows of pills for things or families** on every page. Rejected by the owner once already; at 413
  things it cannot work. Families are jump chips only inside the place page's own list and the picker.
- **One merged crumb** ("Earth › Asia › China › Transport › Road vehicles"). It implies things live
  inside places, and gives no way to step sideways along one axis.
- **A file per pair, or per-pair precomputed stats.** 1.26 million cells; ranks, shares, medians and
  ratios are computed in the browser from rows the page already holds (peers come with the core or the
  continent and country packs).
- **Hiding the far ends of a trail on phones.** A trail that scrolls keeps every step reachable.

### Data files (format `v: 6`)

| File | Change |
| --- | --- |
| `data/core.json` | `summary` gains `pairs` (cells without a breakdown: a thing counted once per place), `pairs_official` (headline figure from `census_complete` or `administrative_registry`), `pairs_tally` (`crowdsourced_audit`) and `pairs_decade` (ten or more yearly figures). `deep` names the file below. `checked` (only when a review exists) maps `"thing|place|breakdown"` to `[verdict, rule, note]` for sense-check flags a reviewer kept |
| `data/core.json` `compare` (added later) | `[thing, other thing, how they differ]` for each pair in `data/comparisons.json` whose two kinds exist; read by the hero's comparison line |
| `data/deep.json` (new, fetched with the first thing page) | `things[thing]` is a list of `[index into core regions, first-level regions with a figure, finer places with a figure]`, one per country where the thing is counted below country level |
| `data/frontier.json` | removed: the site no longer lists open tasks (`queue/summary.json` still has the counts, and `summary.open_tasks` stays in the core) |

Nothing else changed shape. Pair pages read the same rows as before.

### Measured (3,830,705 observations, 1,262,845 cells, macOS, `build-site --no-derived`)

| | Before (v5 format) | Now |
| --- | --- | --- |
| `site/data` | 245.29 MB, 226 files | 245.33 MB, 226 files (`deep.json` 0.20 MB in, `frontier.json` 0.16 MB out) |
| `core.json` | 1.59 MB | 1.59 MB |
| First view | 3.90 MB | 3.92 MB of 4.0 (`app.js` 157 KB to 180 KB, `styles.css` 32.5 KB to 34.1 KB) |
| Largest data file | `detail/79.json` 1.79 MB | the same |
| Build time | about 5 minutes | 271 s wall, 253 s user |
| Build memory (`/usr/bin/time -l`) | about 5.8 to 5.9 GB peak footprint | 5.89 GB peak footprint, 5.45 GB maximum resident |

The honest numbers at this size: 724,784 pairs of a thing and a place with a figure, 137,097 from a
census or registry, 141,515 volunteers' tallies, 29,523 with ten or more yearly figures. The first view
has 80 KB of headroom left; the next feature that grows `app.js` should move something out of the first
view first (the search vectors, 0.4 MB, are the obvious candidate: they are only needed on first search).

### Checked in the browser (1440 × 900 and 375 × 812, no console errors, no sideways scroll)

Front page; `#human`, `#animal-cattle`, `#vehicle-road` (thing pages); `#iso-cn`, `#earth`,
`#earth--coverage`, `#fips-06037`, `#city-ke-184745` (place pages); `#iso-cn--animal-panda-giant-wild`,
`#iso-cn--vehicle-road`, `#iso-cn--vehicle-car` (no figure: nearest things first), `#iso-fr--vehicle-car--per1k`,
`#iso-ke--human--share--sex-female`, `#iso-us-ca--institution-school`, `#fips-06037--human` (US county),
`#place-us-0644000--human` (US town), `#nuts-de212--human` (German district), `#city-ke-184745--human`
and `#city-br-3386496--human` (cities outside the US), `#iso-ke-30--institution-school`;
the redirect `#earth--animal-chicken--y1975` to `#animal-chicken--y1975`. Also: every crumb, both title
links, both pickers (including filtering places for "nairobi"), ranked rows, related cards, the two
exits, the People / Things counted switch, and search for "pandas sichuan", "cars in kenya",
"deer china", "how many dogs in new york", "schools nairobi", "texas cattle", "new york", "munchen".

### Not done

- The map does not yet draw a second, per-person layer on pair pages; the Total / Per 1,000 people /
  Per km² switch does that as before.
- Search by meaning still returns loose thing matches for a bare place name ("kenya" also offers
  Businesses); pairs are only built from words that name a thing.
- No review exists in `data/reviews/` today, so the "flagged and kept" note has only been exercised by
  the test.


## Atlas v4: a million counts, years, towns

Written for about a million observations (measured at 1,109,346; see the table). The earlier sections describe
the page as it was; where they name data files, this section wins.

### What a visitor gets

- **Years.** A thing counted in more than one year gets a line under its headline figure (hover for a
  year, click to put the map on it, and "All N yearly figures and their sources" lists every point with a
  link to its source), a small line in each ranked row, and a scrubber on the map with play. The scrubber
  recolours countries, states, NUTS regions, counties and towns from their own yearly figures; one colour
  scale spans all years so a place darkens or lightens honestly. The year is in the address
  (`#earth--animal-chicken--y1975`). A place with no figure of its own for that year shows the sum of its
  parts that have one, labelled "at least" and with how many are missing. A line that mixes sources says so.
- **Who and what it is made of.** Five-year age groups draw as an age profile (young, working-age and
  older bands in three tones; a two-sided pyramid when a place publishes age crossed with sex). Sex,
  broad age and urban/rural keep the segmented bar and add "how the shares moved" when yearly parts
  exist. Breakdowns with more than six parts (NAICS sectors, NACE sections, fuels) are ranked bars; a
  bar is a button that maps that part, by total or share.
- **Towns.** In a US state or county the 19,479 cities and towns are dots sized by population, labelled
  when there is room, with hover, click and their own pages. Search finds every county and town
  (`places.json`, fetched on first search). A town page shows its figures, its line and its neighbours.
- **Front page.** The four totals, the featured figure, "The world over time" (cards with a real line,
  each a door to the map playing through the years), then the ladder of worldwide figures and the
  categories.
- **Place pages** lead with how many things are counted there, the first year on record, people,
  parts and area, then the figure, its line and its make-up; "Where X stands out" and "How X has changed"
  follow. Nothing is a dead end: a place without the selected thing lists what it does have.

### Data files (format `v: 4`)

| File | Loaded | Contents |
| --- | --- | --- |
| `data/core.json` | at start | things, places above county level, the latest total of every cell down to countries, and indexes: `parts`, `series`, `series_span`, `packs`, `sub`, `dimensions`, `by_level` |
| `data/sub/<continent>.json` | when a country or region in that continent is opened | the first-level regions' figures there, totals and breakdowns, as rows indexed into the core's regions. A region's rows stay in the core (and `parts/`) for a thing its country has no total of its own, so the world map can still show that country as the sum of its regions. `core.sub` maps each continent to its file |
| `data/parts/<thing>.json` | when that thing is mapped | its breakdown cells (sex, age, sector ...) for the places in the core, regions aside (see `sub/`); `core.parts[thing]` lists the dimensions of both |
| `data/series/p-<n>.json`, `series/<thing>[~<dimension>][.n].json` | with the thing, or when a part is opened | yearly values: runs of `[place, source, first year, [values]]`. Small series share `p-<n>` files (keyed `thing|dimension`); a large one keeps its own file(s). The core's `series` index gives the shared file's name or the own files' count |
| `data/cells/w-<n>.json` | when a state or region of that country is opened | its counties, districts and towns: names, latest cells, parts and yearly runs. `core.packs[country].groups` says which file holds which state |
| `data/places.json` | on first search | every county, district and town: id, name, parent, whether it has figures |
| `data/detail/index.json`, `detail/<n>.json` | when a figure's source card opens | provenance for the latest figure of each cell, filed by thing and by parent place |
| `data/geo.json`, `geo/*` | at start / when opened | map shapes and `geo/places-us.json` (town points); inputs, not written by the build |
| `data/search.json`, `sources.json`, `frontier.json` | when idle / with the first source / on entering the explorer | as before |

Rows are packed: a block is `{d: [method, year, score, flags], r: [...]}` and a row is `[place, value]`
when it matches the block's defaults, `[place, value, first year, first value]` when it has a history,
or the full eight fields. Detail files share one row of dates, method, source and scores between cells
that have the same, and store long texts once, as the difference from the previous text when twelve or
more characters repeat (`decode_texts`). `scripts/check_site_budget.py` checks the budgets and runs at
the end of `make build-site`.

### What was dropped, and why

- **Excerpts and locators of earlier counts.** The site keeps each earlier count as value, year and
  source (with the source's link). The verbatim excerpt, locator, dates and method are kept for the
  figure a cell shows today. The ledger still has every excerpt; carrying them for 837,312 yearly
  points would cost more than the rest of the site together.
- **Provenance filed by place, not by thing alone**, so one source card costs at most one file of about
  0.8 MB (about 135 bytes a cell after sharing).
- **No pyramid by sex yet in the data**: `age_group_5yr` is published on its own, so today's profile is
  one-sided. The two-sided drawing switches on by itself when `age_group_5yr=...&sex=...` cells arrive.
- **The year scrubber uses each place's own figures**; it does not interpolate between years, and a
  place counted once stays "no figure" in other years.

### Measured

Full ledger, 12 December 2026: 1,109,346 observations, 502,308 cells (340,322 direct), 837,312 yearly
points, 24,411 places with figures, 202 sources. Same machine and ledger for both columns; the v3
figures are the coordinator's measurement of the previous builder.

| | Budget | v3 | v4 |
| --- | --- | --- | --- |
| `core.json` | 3 MB | | 0.97 MB (0.26 MB gzipped) |
| First view (page, libraries, font, core, world shapes, population parts, search vectors) | 4 MB | | 2.24 MB |
| All of `site/data` | 150 MB (250 MB from 12 December) | 392 MB | 95.4 MB (provenance 77.2, packs 9.1, series 4.4, shapes 2.0, places 1.0, core 1.0, parts 0.4) |
| Files | 600 | | 246 (110 provenance, 90 series, 17 parts, 15 packs) |
| Largest file, map shapes aside | 1.5 MB | | 1.02 MB (`places.json`); largest provenance file 0.91 MB, pack 0.89 MB, series 0.32 MB |
| `countdb build-site` peak memory | 4 GB | 3.9 GB | 3.19 GB |
| `countdb build-site` time | 10 min | | 3 min 6 s |

`make all` (validate, build, budget check, 23 tests) took 17 min 9 s there, most of it the tests
reloading the ledger. At 754,443 observations the same builder wrote 71.5 MB in 190 files in 2 min 41 s
with a 2.73 GB peak, so size grows a little slower than the ledger (yearly points pack well).

At about 2.5 million observations the provenance files alone passed 117 MB, so the total budget is now
250 MB in at most 480 files (a claude.ai artifact holds at most 512). To stay under it, country packs
share files (`cells/w-<n>.json`, numbered across countries), provenance files are about 1.4 MB (no file over 2 MB), and world
city points are one file (`geo/places-world.json`). Nothing the visitor loads changes: the first view, the core and the
largest file keep their budgets, and provenance is still fetched one file of about 0.8 MB at a time.

Checked in a browser at 1440x900 and 375 px against a 82,000-cell sample of the ledger: front page,
`#earth--human` with the scrubber and `--y1975`, `#earth--animal-chicken` playing, `#iso-de--human`,
`#iso-us-al--human` (counties and town dots), `#fips-01001--human` (age profile),
`#fips-01001--economy-business-establishment` (sectors), `#place-us-0107000--human` (a town), search for a
town, a source card from a detail file; no console errors and no sideways scroll at 375 px.

## Atlas v3: counties, composition, 3x data

Written for ~40,000 counts, ~5,000 places and ~100 things; sized for 50,000 and 6,000.

- **Second-level drill-down.** Opening a first-level region of a country that has a pack (US, DE, FR, IT,
  ES, PL) fetches `data/geo/admin2-<cc>.json` and `data/cells/admin2-<cc>.json` once, then draws that
  region's counties or districts with the usual choropleth, hover, click and ranking. The panel shows
  "Loading…" until both arrive. A country view never draws counties (only the opened region's are
  painted: at most 254 shapes, Texas). A shape's parent always comes from the region table; shapes the
  table does not list are ignored below country level. A click beside the open region lands on the
  neighbouring region, not the whole country. Counties are drawn even when none has the selected thing,
  so they stay clickable.
- **Composition** (`compositionOf`, `compsHtml`). Breakdown keys are `dimension=value`. For each
  dimension a place publishes, the hero shows a segmented bar and legend (sex, age, urban/rural, fuel,
  kind ...), driven by whatever cells exist. Shares are of the published parts; if they do not add up to
  the headline figure (beyond 0.5%) the component says so. A lone part (battery-electric vehicles) is set
  against the headline figure and labelled as such. Parts are buttons: clicking one maps it, and
  "Share of total" (a fourth measure, only for parts) maps its share: `#earth--human--share--age-group-broad-age-65-plus`.
  Colours: five categorical steps checked on the navy surface (adjacent CVD ΔE >= 12), a sixth-plus part
  folds into grey "Other"; ordered parts (age) use one hue, light to dark; colour follows the part, not
  its rank. This replaces the old row of breakdown pills.
- **Front page.** Four totals count up under the headline (counts, places, kinds of things, sources).
  The featured card adds the same composition component: up to two breakdowns of the Earth figure plus
  "Where in the world" (the three largest countries' shares). Below, "The world, in counts" puts every
  worldwide figure on one ladder, a rung per three orders of magnitude, each a button.
- **Place pages lead with the place.** A row of tiles under the name: things counted here (of all),
  people and rank, parts and how many have figures, area and density. A place without the selected thing
  says so, points to the nearest figure above and shows "What X does have" as figure cards. A place with
  nothing at all (most US counties until they are counted) gets "An open spot in the ledger": what it is,
  a button to the nearest place with figures, and neighbours that have some.
- **Search.** Header search and the picker (Ctrl/⌘+K) both find places, including all counties and
  districts, ignoring case and accents ("munchen"). One folded key per place, built on first use; ranked
  by where the match falls, then by level. Results say where a place is ("County in Texas, United States").
- **Data split** (see the table below): county and district cells left the core; big provenance files
  are split. Measured at 26,210 cells: core 1,282 KB -> 1,124 KB (233 -> 199 KB gzipped); largest
  provenance file 9,164 KB (`detail/human.json`) -> 433 KB; detail files 85 -> 163.

# Atlas v2: design notes

Scope: `site/**`, `countdb/build_site.py`, `tests/test_build_site.py`. Supersedes the screen layout in the
original explorer rationale; its principles (one "what", one "where"; the map is the place picker; colour
means quantity, hatching means estimated; state lives in the address) still hold.

## What changed and why

### 1. A front page that leads with the numbers
The site used to open on a population map. It now opens on a front page (`body.home`, no hash):

- **Hero**: headline, a one-line count of what the ledger holds, and a featured figure for Earth
  ("Chickens on Earth: 27,680,730,000") with a human-scale line ("3.38 for every person"), its method and
  year, and a button that maps it. The globe beside it is shaded by the featured thing and turns slowly.
  Up to 14 featured things rotate every 6.5 s, alternating between families; the fills cross-fade and the
  number counts up. There are previous / pause / next buttons (WCAG 2.2.2).
- **Catalogue**: four ledger totals, a "from N wild tigers to N trillion trees" line, then one card per
  thing, grouped by family and sorted by size. Each card has the figure in words, unit, place and year, a
  thin order-of-magnitude bar on one log scale across all cards, and how far the thing is mapped
  ("193 countries · 96 regions"). Any card opens the explorer on that thing.
- **Honest figures on cards**: Earth's own figure if there is one; otherwise a partial sum of countries
  (shown as "≥", labelled "partial sum"; needs at least 5 countries); otherwise the biggest place that has
  one, named ("131 million households in United States"). Things registered but not yet counted are
  listed per family as "Wanted, not counted yet" rather than shown as empty cards.
- **Kinds that do not add up** (`additive: false` on the entity, carried in the bundle's entity
  definitions: species, languages): the same item is counted in every place it occurs, so the page never
  adds places up. No partial sums anywhere (world headline, cards, place pages, "added up from the places
  inside"); the worldwide figure is Earth's own, else the biggest place's, labelled "the most of any place".
  No "Share of total", per-1,000-people or per-km² measures (the buttons are hidden and a selected one falls
  back to Total), no ratio lines, no "share of the nearest larger place" and no "Where in the world" bars of
  the biggest countries' share. Ranks among peers and compositions within one place are unchanged.

Credibility rule: nothing on the front page is decorative. Every number is a cell from the ledger or a
labelled sum of cells.

### 2. Navigation that scales: a picker, not pills
The pill row grew by one pill per thing. It is gone. In its place:

- **Thing picker** (`<dialog id="picker">`): every thing, grouped by family, with its figure and reach.
  A filter box matches names and aliases at once and by meaning once `search.json` has loaded
  ("puppies" finds pet dogs). When a place is selected, rows show that place's figure and things with a
  figure there sort first. Opened by "Browse things" in the header, the "Mapping …" button on the map, or
  Ctrl/⌘+K. Arrow keys move through rows, Enter picks, Esc closes, typing returns to the filter. Full
  screen on phones.
- **Header search** (press `/`): places and things together, as before.
- **Family chips** exist only where the count is bounded (families, not things).
- Unknown categories in the data get their own family automatically, named from the category id.

### 3. Drill-downs that do not dead-end
- **Earth is compared by country.** Continents rarely have their own figures, so a continent map was
  mostly blank. Earth's map and ranking now use all countries; one click on a country flies there.
  A "Countries / Continents" switch on the ranking keeps continents reachable, as do breadcrumbs and search.
- **Partial sums.** A place with no figure of its own shows the sum of its parts that have one, computed
  in the browser (`sumParts`), never written back. It is marked everywhere it appears: "at least" and a
  dashed "Partial sum" chip in the hero, with "added up here from 47 of 51 countries · figures from
  2017–2024" and the names of the missing places; "≥" and a dashed bar in rankings, tooltips, the picker
  and cards. If every part has a figure it is labelled "Sum of its parts". Partial sums are only offered
  for totals, not for per-person or per-km² views.
- **Blank maps are replaced.** If a place has parts but none has the selected thing (cattle by Brazilian
  state), the map shows the place among its peers instead, says so in a note on the map, and the panel
  offers the things its parts do have plus links to each part.
- **Parts without outlines** still appear in the ranked list; the map says outlines are missing.
- **Country pages**: share of the nearest larger place with a figure, rank among all countries in total
  and per person, per-1,000 and per-km² ratios, "Where X stands out" (its best ranks, total or per person,
  among at least 8 peers), and "Everything counted in X" with year, rank and value for each thing, plus
  partial sums from the places inside.
- **Empty states** always point somewhere: the nearest figure above, where the thing is counted, what
  this place does have, or the nearest place with any figures.
- **Years are visible wherever figures are compared**: each ranking names its usual year and marks the
  exceptions (’19); "everything counted" rows, tooltips and cards carry the year.
- Fractional published values are shown rounded; full precision is in the provenance card.

### 4. Kept
Canvas D3 globe and fly-to, hash links (`#place--thing`, now with an optional `--per1k` / `--perkm2`),
provenance card, quality score, log colour ramp with hatching for estimates, coverage view ("How much is
known where"), and the escaping helpers: every data value still goes through ``html`...` `` / `setHtml` /
`safeUrl`. No inline styles pass through markup (`data-w`). Same-origin files only; Google Fonts is the
one external request.

### 5. Accessibility
Skip link; the picker is a native modal dialog; all controls are buttons or links with visible focus;
rankings remain the keyboard-reachable twin of the map; `prefers-reduced-motion` turns off the spin,
count-up, cross-fade, auto-rotation and fly animation; the front page lets the page scroll over the globe
(`touch-action: pan-y`, wheel not captured) while the explorer zooms it. Laid out at 375 px.

## Data files (`countdb/build_site.py`)

`bundle.json` (4.5 MB at 1,463 cells, about 3 KB a cell) is replaced by:

| File | Loaded | Contents |
| --- | --- | --- |
| `data/core.json` | at start | entities, every region, one short row per cell except second-level places; `packs` and `detail_split` indexes |
| `data/cells/admin2-<cc>.json` | when one of that country's regions is opened | short rows for the country's counties or districts: `{country, regions: [ids], cells}` with rows indexing `regions` |
| `data/geo.json` | at start | TopoJSON: countries, continents, first-level regions, city points (owned by `scripts/build_geo.sh`) |
| `data/geo/admin2-<cc>.json` | when that country is opened | second-level shapes of one country; `data/geo/index.json` lists them |
| `data/search.json` | when idle or on first search | concept axes and entity vectors |
| `data/detail/<entity_id>.json` | when one of that thing's figures is opened | provenance for its cells (things under 250 KB of provenance) |
| `data/detail/<entity_id>/<n>.json` | when a figure in that group of places is opened | provenance for larger things: cells grouped with their siblings (group = slug of the parent region id, `top` for Earth), neighbouring groups packed to about 200 KB; `core.detail_split[entity][group]` gives `n`. Repeated long strings sit once in `strings` |
| `data/sources.json` | with the first detail file | source registry |
| `data/frontier.json` | on entering the explorer | queue summary and the top 1,500 tasks |

`core.json`:

```
{ "v": 2, "generated_at": "YYYY-MM-DD",
  "summary": { "cells", "direct_cells", "inferred_cells", "observations", "conflicts", "sources", "open_tasks" },
  "cell_columns": ["region_index","value","method_index","counted_year","score","flags"],
  "flags": { "inferred": 1, "estimate": 2, "conflict": 4, "stale": 8 },
  "methods": ["census_complete", ...],          // methodology type, or the inferred origin
  "method_labels": { type: label },             // from policy, a fallback for unknown types
  "entities": [{ id, name, category, unit, description, aliases, parent_entity_id, priority_weight }],
  "regions":  [{ id, name, level, parent_id, iso_code, aliases, member_of }],
  "cells": { "<entity_id>": { "<breakdown_key or ''>": [[region_index, value, method_index, year, score, flags], ...] } } }
```

Values of 100 or more are rounded to whole numbers in the core. `detail/<entity_id>.json` is
`{ entity_id, cells: { "<region_id>|<breakdown_key>": { id, value, range, clocks{start,end,reported,discovered},
method{type,how,notes}, cite{source,locator,quote,url}, formula, score[authority,method,verifiable,precision,
corroboration,effective,inference_discount], by, earlier[[value,start,end,source_id]] } }, conflicts[] }`.
`frontier.json` tasks are `[task_type, phase, region_id, entity_id, reason]`.

Sizes: 7,067 real cells give a 296 KB core (about 27 bytes a cell after 110 KB of regions and entities).
A synthetic 29,401-cell core (83 things × 237 countries, 474 regions) is 830 KB, 228 KB gzipped, and
loads and maps without delay. The 15,000-cell target of 1.5 MB has roughly 3× headroom. The largest
detail file today is 280 KB (`human.json`). File count is 1 per counted thing plus 5, which matters for
artifact publishing (256 files per call).

`build_site_bundle()` keeps its name and still returns `reconciled.summary` and `frontier.summary` for
the CLI. `write_site()` deletes `bundle.json` and the old `detail/` directory before writing.
`tests/test_build_site.py` checks one core row per cell, the size bound, provenance for every cell and
stale-file removal.

## What to verify
- `make all` (validation and 14 tests).
- Front page at desktop and 375 px; with motion allowed, the featured figure rotates, pauses and steps.
- `#earth--animal-cattle` (world by country), `#cont-asia--human-nurse-midwife` (partial sum),
  `#iso-br--animal-cattle` (parts without the thing), `#iso-us--vehicle-road` (states),
  `#iso-us-wa--animal-dog-pet` (estimates, counties), `#place-us-wa-seattle--human` (points),
  `#iso-de-by--human` (a place with nothing yet), `#earth--coverage`.
- Picker: Ctrl/⌘+K, type, arrows, Enter; header search with `/`.
- Provenance appears after a short "Loading the source…" and links open the cited URL.

## Known gaps
  The files are the ones listed above.
- Motion was tested by forcing it on; the test browser reports reduced motion and throttles hidden panes,
  so the spin's frame rate was measured indirectly (about 15–20 ms a frame for a world of countries).
- In the explorer on a phone the map captures touches (drag, pinch), so the page scrolls from the panel
  or header, as before.
- Partial sums add figures from different years and may include a territory that a parent country's own
  figure also covers; the label says "partial sum" and gives the year range, but does not adjust for either.
- Peer ranks for countries are among all countries with a figure, including small territories.
- `SHORT` names in `app.js` cover the common things; new entities fall back to a tidied form of their
  registered name.
- The frontier file carries the top 1,500 of about 40,000 tasks, so "Wanted next here" is empty for
  places whose tasks rank lower.

## Licences and the CountWiki name (launch)

The user-facing brand is **CountWiki** (https://countwiki.com); the package, command line, repository name and ids stay `countdb`.
The licence the site and kit state: data CC BY 4.0 ("CountWiki contributors, https://countwiki.com"), each figure keeps its
source's terms, code MIT.

- **Where it shows.** The site footer (`<footer id="licence">`) and the no-JavaScript "For agents" menu in `index.html` carry the
  line "Data CC BY 4.0, each figure keeps its source's terms · Code MIT" with links; the head's schema.org `Dataset` has `license`,
  `url` and `usageInfo`. Every source card ends its second line with "Licence: ..." (or "not recorded, see the source") and
  the source's reuse tags in words ("non-commercial, share-alike"). `llms.txt` and `agent.json` (`licence`, `submissions`)
  repeat it and say how to filter non-commercial sources.
- **Where the terms come from.** A source's own `license` in the ledger, else `data/sources/licences.json` (countdb/licences.py):
  the loader replaces the source with a copy that carries the overlay's terms, so neither the ledger nor the raw files change.
  `reuse` is the entry's, else worked out from the licence text by `reuse_from_license` (SPDX ids and the common free-text forms):
  open = public domain, CC0, CC BY, open government licences; share_alike = CC BY-SA, ODbL; non_commercial = any NC;
  no_derivatives = any ND; restricted = all rights reserved and the like; anything else `unclear`. `commercial_use` is the entry's,
  else follows from the tags (non_commercial -> no, open/share_alike/no_derivatives -> yes, else unclear).
- **Public filter.** `data/sources/public_filter.json` (`{"exclude_reuse": []}`, empty by default) makes `build-site` leave out, in
  memory before anything reads them, every source carrying an excluded tag and every observation citing one, so no site file or
  agent table has them. The ledger and `reconcile` are untouched; figures derived from left-out ones (sums) are not made.
- **Size.** `sources.json` (loaded lazily) carries `reuse` as letters; `sources.csv` has the full words and
  the licence address; the latest tables have the letters per row, as the words would have passed the 250 MB
  budget. The first view grew by the footer, the licence line and the meta tags (about 2 KB).
