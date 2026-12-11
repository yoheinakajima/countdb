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
make all
python3 -m countdb search "puppies"
python3 -m countdb query --region iso:US --descendants --min-score 60
```

## GitHub Setup
1. Initialize git and push to GitHub (`gh repo create <owner>/countdb --public --source=. --remote=origin --push`).
2. In **Settings -> Pages**, set **Source** to **GitHub Actions** so `.github/workflows/pages.yml` builds and publishes `site/` on every merge to `main`.
