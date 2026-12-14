# CountWiki

**CountWiki** (https://countwiki.com) is an open wiki of how many of each thing exist in each place: every figure is sourced, quoted from the source and dated, and anyone can add or correct one. The code name is `countdb`: the Python package, the command line (`python -m countdb`), the repository and every id keep it.

Data: **CC BY 4.0** (credit "CountWiki contributors, https://countwiki.com"); each figure keeps its source's own terms ([DATA-LICENSE.md](DATA-LICENSE.md)). Code: **MIT** ([LICENSE](LICENSE)). To add a count or fix one, see [CONTRIBUTING.md](CONTRIBUTING.md); to cite it, [CITATION.cff](CITATION.cff). Please follow the [Code of Conduct](CODE_OF_CONDUCT.md); report vulnerabilities as in [SECURITY.md](SECURITY.md).

CountWiki is an event-sourced, agent-native ledger of **anything countable** across geographic regions (`earth` -> `continent` -> `country` -> `macro_group` -> `admin1` -> `admin2` -> `locality`) and structured subcategories/breakdowns.

## Key Features
* **Append-Only Changeset Ledger (`ledger/YYYY/`):** Each PR adds one isolated JSON changeset—eliminating merge conflicts across parallel human and AI contributors.
* **Three (+1) Clocks:** Explicitly separates `counted_at_start` / `counted_at_end` (real-world measurement), `reported_at` (publication date), `discovered_at` (ledger entry date), and `last_verified_at`.
* **Controlled "How" Taxonomy & 5-Factor Scoring (`0–100`):** Distinguishes `census_complete`, `administrative_registry`, `remote_sensing_cv`, `statistical_sample`, `sensor_telemetry`, `hybrid_synthesis`, `model_projection`, `crowdsourced_audit`, and `expert_estimate`, combined with authority tier, primary/verbatim verifiability, precision bounds, corroboration, and freshness decay.
* **Up/Down Inference & Conflict Detection (`countdb/reconcile.py`):**
  * Bottom-up geographic & breakdown roll-ups (`inferred_geo_rollup`, `inferred_breakdown_rollup`)
  * Residual subtraction (`inferred_geo_residual`, `inferred_breakdown_residual`)
  * Top-down proxy disaggregation (`inferred_proxy_disaggregation`)
  * Automated discrepancy routing to `derived/conflicts.jsonl`
* **Semantic Entity Embeddings (`countdb/embed.py`):** 128-dim hybrid concept + n-gram vectors enabling offline CLI search and zero-backend GitHub Pages search.

## Quickstart
```bash
make all   # validate, build every output, run the tests
python3 -m countdb search "puppies"
python3 -m countdb query --region iso:US --descendants --min-score 60
```

## Build Outputs Are Not Committed
`make all` (`python3 -m countdb validate`, then `build-site`, then the tests) writes everything derived from the ledger:
`derived/` (reconciled cells, inferred records, conflicts, scored observations, embeddings), `queue/frontier.jsonl`, `queue/summary.json`, the sense-check report `queue/sense.json` and the explorer's data under `site/data/`.
These files are git-ignored: every data change rewrites them, and `derived/reconciled.json` alone would soon pass GitHub's 100 MB file limit.
Only the map shapes, `site/data/geo.json` and `site/data/geo/` (built by `scripts/build_geo.sh`), are committed.

`make build-site` ends with `python3 scripts/check_site_budget.py` (also `make budget`), which prints the size of the explorer's data and fails when it passes its budgets: `core.json` 3 MB, the first view 4 MB, `site/data` 250 MB in 480 files, all of `site/` 512 files (what a claude.ai artifact holds), 2 MB a file apart from map shapes, and the agent kit 5 MB (`ideas.json` 300 KB). At 3.83 million observations (build of 13 December) it measured 1.62 MB, 3.96 MB, 249.9 MB in 239 files, 251 files and 4.2 MB. The file layout is in `docs/SITE_DESIGN.md`.

The explorer (`site/`, a static page) has three kinds of page, each with its own address: a thing across the world (`#animal-cattle`), a place and everything counted there (`#iso-cn`), and a thing in a place (`#iso-cn--vehicle-road`) with its rank, shares, ratios, history, parts and source. A bar under the header shows both axes, what and where, and changes one while holding the other. The model and the address scheme are in the "Atlas v5" section of `docs/SITE_DESIGN.md`.

## For Agents
The site carries a menu for agents and plain tables beside the page, all written by the build (`countdb/agent_kit.py`) except the hand-written `site/recipes.md`:
- `site/llms.txt`: what an agent can do, by task (one figure, a table, a chart or map, cite, report a wrong figure, contribute, ideas), with exact relative addresses and what each needs: nothing (reading, and the submissions API), a free GitHub account, or a maintainer (code changes only).
- `site/agent.json`: the same as a manifest: build date, counts, every file and address pattern, column legends, method and quality labels, flag bits, actions, cite strings, licence (data CC BY 4.0, code MIT, each figure's source terms), the submissions API, and the comparison pairs (`comparisons`).
- `site/data/tables/`: `things.csv`, `places.csv`, `sources.csv` (with each source's `license`, `license_url`, `commercial_use` and `reuse`), `conflicts.csv` and the latest total of every thing at country level and above, one `latest-<category>.csv` per category (about 4 MB in all). `things.csv` `compare_with` names each kind's comparison partners.
- `site/recipes.md`: seven common jobs with standard-library Python and `jq`. `site/ideas.json`: story seeds per kind.
- `index.html` lists the same as plain links, readable without JavaScript, and declares a schema.org `Dataset`. Every source card has a "Report this figure" link to a filled-in `wrong_figure.yml` issue form.
- `python3 -m countdb get animal.cattle iso:BR [--json]` answers from the built `site/` files in well under a second, without loading the ledger. Names work too: `countdb get cattle brazil`.

**Comparison pairs.** A tally (GeoNames' named airports, OpenStreetMap's mapped ATMs) is a floor, not a total. `data/comparisons.json` (schema `schemas/comparison.schema.json`, checked by `validate`) pairs such a kind with one that counts the same sort of thing from another source, with a sentence on how they differ; each kind's thing and pair pages show the other's figure in one line ("For comparison: ..."), and the agent kit carries the pairs.

Region-level and yearly tables do not fit the site's budget yet; the same figures are in `site/data/sub/`, `cells/` and `series/` (decoded in `site/recipes.md`). `CITATION.cff` says how to cite the dataset (authors: CountWiki contributors).

CI (`.github/workflows/ci.yml`) rebuilds them on every pull request and push to `main`, fails if any is committed, and keeps the explorer site from them as the workflow artifact `countdb-build-<sha>` (3 days for pull requests, 14 for `main`). `derived/` and `queue/frontier.jsonl` are not built in CI (`countdb build-site --no-derived`; they run to over ten gigabytes); rebuild them locally with `make all`. To fetch the latest one from `main` into `build/` (git-ignored):
```bash
run=$(gh run list --repo <owner>/countdb --workflow ci.yml --branch main --limit 1 --json databaseId -q '.[0].databaseId')
gh run download "$run" --repo <owner>/countdb --dir build
```
It unpacks to `build/countdb-build-<sha>/`, which holds `queue/summary.json`, `queue/sense.json` and the whole `site/` folder, ready to serve with `python3 -m http.server -d build/countdb-build-<sha>/site`.

## Memory on a Large Ledger
CI runs on a machine with about 8 GB of memory, so the commands it runs never hold more of the ledger than they need:
- `countdb validate` checks each observation as it is read and keeps only its id. One whose region, thing or source a later changeset registers, or that supersedes another, is kept and checked at the end, so the report is the same as for a loaded ledger.
- `countdb build-site --no-derived` leaves each observation's quote, locator, link and coverage notes in the ledger files and reads back only those of the headline figure of each cell, which is all the site shows. Scoring keeps the two facts it needs: how long the quote is and whether there is a locator.
- The task planner keeps only the 1,500 tasks the site lists when it writes no `queue/frontier.jsonl`; every task is still counted.

At 3.83 million observations this took validation from about 6 GB to 1.6 GB, and the site build from 8.7 GB to 5.9 GB at its peak (measured on macOS), with byte-identical output. `make all` still loads every text, because `derived/` contains them all. CI prints each step's peak memory at the end of its log.

## Sense Check
`python3 -m countdb sense` flags figures far from what the rest of the ledger leads one to expect, with three rules (`countdb/sense.py`, settings in the policy's `sense_check`):
- **size:** among the places of one level, a kind's latest figure far from what population predicts, after each country's own level (a thousands slip, a wrong column). Kinds population does not predict, crowdsourced tallies and, below country level, farms, herds and nature are left out.
- **jump:** one figure 100x off the neighbouring years of the same source's series, when those years agree.
- **twin:** two figures from the same source for one place and year, 30x apart.

Each flag is reviewed in `data/reviews/sense.json`: `real` or `definition` keeps the figure; `source_error` or `ingestion_error` withdraws it from reconciliation (never shown or summed; the append-only ledger keeps it). Every build writes the report to `queue/sense.json` (open flags first), which CI keeps with the site; on a pull request CI also prints the flags for the ledger files it adds. Check a new batch before it lands with `python3 -m countdb sense --changeset ledger/2026/<file>.json --fail-on-open`.

## Licences
- **Code:** MIT ([LICENSE](LICENSE)).
- **CountWiki's own data** (the compilation, notes, corrections): CC BY 4.0, credited to "CountWiki contributors, https://countwiki.com" ([DATA-LICENSE.md](DATA-LICENSE.md)). Contributions are accepted under the same terms.
- **Each figure keeps its source's terms.** `site/data/tables/sources.csv` has `license`, `license_url`, `commercial_use` (`yes`, `no`, `unclear`) and `reuse` tags (`open`, `non_commercial`, `share_alike`, `no_derivatives`, `restricted`, `unclear`; a source can carry several, e.g. CC BY-NC-SA is `non_commercial;share_alike`; `restricted` and `unclear` stand alone) for every source, and the latest-figure tables carry the tags as letters in a `reuse` column (`o` open, `n` non-commercial, `s` share-alike, `d` no-derivatives, `r` restricted, `u` unclear; `ns` = both), so reusers can filter. Six sources are non-commercial (CC BY-NC*, for example WHO). The public build can leave sources out by tag: `data/sources/public_filter.json` (`{"exclude_reuse": []}`, empty by default) makes `build-site` drop every figure whose source carries an excluded tag from all site outputs and tables (the ledger and `reconcile` are untouched).
- Most sources are defined inside append-only ledger changesets, many without a `license`. `data/sources/licences.json` (schema `schemas/licences.schema.json`, code `countdb/licences.py`) holds the terms found since, by source id; the loader applies it over a source's own `license` only where the source has none, or where the entry says `override: true`. The ledger is not edited. `countdb.licences.check_licences(state)` lists problems (an unknown source id is an error).

## Contributing and Moderation
People and agents contribute through GitHub (issue forms, or a pull request with one changeset file); a submissions API for agents without GitHub is built in `worker/` but not switched on yet. [CONTRIBUTING.md](CONTRIBUTING.md) has the routes. Checks and merging are automatic: clean contributions merge by themselves, flagged ones go to an AI reviewer that merges, asks for a fix or closes with a reason, and only changes outside the data paths wait for a maintainer ([docs/MODERATION.md](docs/MODERATION.md)).

## GitHub Setup
Issue forms in `.github/ISSUE_TEMPLATE/` (wrong figure, new kind of thing, new source, idea, count request, conflict review) feed the same intake as the submissions API.

The site is published with GitHub Pages at https://countwiki.com. `.github/workflows/pages.yml` builds it the way CI does (`build-site --no-derived`, never the ten-gigabyte full build) and publishes `site/` on every merge to `main`. Turning that on, the custom domain, making the repository public, repository secrets and branch rules are steps for the repository owner: [docs/LAUNCH.md](docs/LAUNCH.md) lists them in order, and `docs/MODERATION.md` says what is automatic.
