# CountDB

An event-sourced, agent-native ledger of **anything countable** across geographic regions (`earth` -> `continent` -> `country` -> `macro_group` -> `admin1` -> `admin2` -> `locality`) and structured subcategories/breakdowns.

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
`derived/` (reconciled cells, inferred records, conflicts, scored observations, embeddings), `queue/frontier.jsonl`, `queue/summary.json` and the explorer's data under `site/data/`.
These files are git-ignored: every data change rewrites them, and `derived/reconciled.json` alone would soon pass GitHub's 100 MB file limit.
Only the map shapes, `site/data/geo.json` and `site/data/geo/` (built by `scripts/build_geo.sh`), are committed.

`make build-site` ends with `python3 scripts/check_site_budget.py` (also `make budget`), which prints the size of the explorer's data and fails when it passes its budgets: `core.json` 3 MB, the first view 4 MB, `site/data` 150 MB in 600 files, 1.5 MB a file apart from map shapes. The file layout is in `docs/SITE_DESIGN.md`.

CI (`.github/workflows/ci.yml`) rebuilds them on every pull request and push to `main`, fails if any is committed, and keeps the explorer site from them as the workflow artifact `countdb-build-<sha>` (3 days for pull requests, 14 for `main`). `derived/` and `queue/frontier.jsonl` are not built in CI (`countdb build-site --no-derived`; they run to over ten gigabytes); rebuild them locally with `make all`. To fetch the latest one from `main` into `build/` (git-ignored):
```bash
run=$(gh run list --repo <owner>/countdb --workflow ci.yml --branch main --limit 1 --json databaseId -q '.[0].databaseId')
gh run download "$run" --repo <owner>/countdb --dir build
```
It unpacks to `build/countdb-build-<sha>/`, which holds `queue/summary.json` and the whole `site/` folder, ready to serve with `python3 -m http.server -d build/countdb-build-<sha>/site`.

## GitHub Setup
1. Initialize git and push to GitHub (`gh repo create <owner>/countdb --public --source=. --remote=origin --push`).
2. In **Settings -> Pages**, set **Source** to **GitHub Actions** so `.github/workflows/pages.yml` builds and publishes `site/` on every merge to `main`.
