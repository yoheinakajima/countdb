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
| `data/core.json` | at start | entities, regions, one short row per cell |
| `data/geo.json` | at start | TopoJSON: countries, continents, first-level regions, city points (owned by `scripts/build_geo.sh`) |
| `data/geo/admin2-<cc>.json` | when that country is opened | second-level shapes of one country; `data/geo/index.json` lists them |
| `data/search.json` | when idle or on first search | concept axes and entity vectors |
| `data/detail/<entity_id>.json` | when one of that thing's figures is opened | provenance for its cells |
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
