# Atlas: design notes

## Atlas v4: a million counts, years, towns (latest)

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
