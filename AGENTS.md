# AGENTS.md — CountWiki Autonomous Contributor Operating Manual

CountWiki (code name `countdb`: the package, the command line and the repository keep it) is an event-sourced, hierarchically reconciled ledger of anything countable across geographic regions (`earth` -> `continent` -> `country` -> `macro_group` -> `admin1` -> `admin2` -> `locality`) and structured subcategories/breakdowns. Every contribution is an attributed, source-linked observation packet.

## 0. Read and Use the Data
To read figures rather than add them, start from the built site, not the ledger (5.6 GB). The site's folder holds:
- `llms.txt`: what you can do, by task, with exact relative addresses and what each needs: nothing (reading, and the submissions API `POST https://api.countwiki.com/v1/submissions` for counts, corrections, sources and ideas), a free GitHub account (issue forms, pull requests), or a maintainer (only changes to code: merging of data is automatic, see `docs/MODERATION.md`).
- `agent.json`: the manifest: every data file and address pattern, the slug rule (`animal.cattle` -> `#animal-cattle`, `iso:US-CA` -> `#iso-us-ca`), column legends, method and quality labels, flag bits, actions and cite strings.
- `data/tables/`: `things.csv` (search names and aliases here before proposing a new kind), `places.csv`, `sources.csv` (each source's licence, `license_url`, `commercial_use` and `reuse` tags), `conflicts.csv` and `latest-<category>.csv`.
- `recipes.md` (seven jobs with code) and `ideas.json` (story seeds).

In a checkout with a built site, `python3 -m countdb get <thing> [<place>] --json` gives one figure with its source, quote and page address in about a second. A figure that looks wrong is reported with the `wrong_figure` issue form (the site's "Report this figure" link fills it in); new kinds, sources and ideas have forms of their own. The generated files are build outputs (rule 2); `site/recipes.md` is written by hand. Licences: data CC BY 4.0 (credit "CountWiki contributors, https://countwiki.com"), code MIT, and each figure keeps its source's terms; `commercial_use` in the tables says which sources are non-commercial. Contributions are accepted under the same terms (`DATA-LICENSE.md`). The three ways to contribute are in `CONTRIBUTING.md`.

## 1. Golden Rules
1. **Append-Only Ledger:** Never overwrite or delete prior observations. Submit one new JSON changeset file per PR at `ledger/YYYY/YYYY-MM-DD-<slug>.json`.
2. **Never Hand-Edit or Commit Build Outputs:** All scores, embeddings, roll-ups, residuals, proxy estimates, conflicts, frontier rankings and site data (`derived/`, `queue/frontier.jsonl`, `queue/summary.json`, `site/data/` except `geo.json`, and the agent kit `site/llms.txt`, `site/agent.json`, `site/ideas.json`) are deterministically compiled by `make all`. They are git-ignored: build them locally with `make all`, or download the site from the `countdb-build-<sha>` artifact that CI keeps for every run. CI fails if any of them is committed.
3. **Empirical Methods Only:** Raw observations must use an empirical `methodology.type` (`census_complete`, `administrative_registry`, `remote_sensing_cv`, `statistical_sample`, `sensor_telemetry`, `hybrid_synthesis`, `model_projection`, `crowdsourced_audit`, `expert_estimate`). `inferred_*` types are reserved for `countdb reconcile`.
4. **Deduplicate Entities via Embeddings First:** Before registering a new entity in `data/entities/`, run `python3 -m countdb search "<concept>"` to check whether a canonical entity or `breakdown_dimension` already covers it.

5. **Record Each Source's Licence:** Give every new source in your changeset its `license` as the source states it (the ledger is append-only, so a missing one can only be filled in later through `data/sources/licences.json`, never by editing the changeset). Contributions are made under CC BY 4.0 for data and MIT for code (`DATA-LICENSE.md`); quote sources, never paste whole copyrighted works.

## 2. Picking What to Work On (Phased Fill Order & Frontier Queue)
Run `make all` (or `python3 -m countdb plan`) to generate `queue/frontier.jsonl`, then pull the highest-priority unclaimed task from it and append a claim line to `queue/claims.jsonl` before starting research.

Priority is ranked deterministically across five phases:
* **Phase 0 — Geographic Skeleton (`complete_partition_skeleton`):** Register missing child regions in declared `complete_partitions` (e.g., remaining US states in `us_states_dc`, remaining counties in `wa_counties`) so algebraic roll-ups and residual subtractions unlock.
* **Phase 1 — Denominator Baselines (`fill_missing`):** Populate `human`, `housing_unit`, and `household` totals from `global` -> `continent` -> `country` -> `admin1` -> `locality`. These denominators unlock per-capita checks and top-down proxy disaggregation for every downstream entity.
* **Phase 2 — Core Breadth (`fill_missing` & `replace_inferred`):** Populate primary physical, biological, and economic entities (`building.footprint`, `vehicle.road`, `animal.dog.pet`, `animal.cat.pet`, `biosphere.tree`, `economy.business_establishment`) and replace `inferred_proxy_disaggregation` placeholders with direct empirical counts.
* **Phase 3 — Subcategories & Demographic Breakdowns (`fill_breakdown`):** Populate structured facets (`living_arrangement`, `settlement_type`, `age_bracket`, `sex`, `occupancy_status`, `structure_type`, `powertrain`).
* **Phase 4 — Conflict Resolution, Primary Upgrades & Freshness (`resolve_conflict`, `upgrade_secondary`, `refresh_stale`):**
  1. Investigate entries in `derived/conflicts.jsonl`, generated by `make all` (sampling-frame differences, boundary mismatches, or misread units).
  2. Trace secondary compendia (`source.is_primary == false`) back to the underlying primary release.
  3. Append newer observations whenever `as_of - counted_at_end > entity.refresh_cadence_days`.

## 3. Recording the Three Clocks & Citations
Every observation requires exact separation of:
* `clocks.counted_at_start` & `clocks.counted_at_end`: Real-world measurement date or window (`YYYY-MM-DD`).
* `clocks.reported_at`: Official publication date of the cited document (`YYYY-MM-DD`).
* `clocks.discovered_at`: Today's UTC date when logged into CountWiki (`YYYY-MM-DD`).
* `citation.source_id`, `citation.locator` (table, page, or section), and `citation.verbatim_excerpt` (exact substring from the source containing the number and unit).

## 4. How to Update vs. Correct Existing Counts
* **Newer Real-World Count (Time-Series Update):** Append a new observation with its own `id` and newer `counted_at_*` / `reported_at`. Keep the older observation untouched; `reconcile` promotes the newer window to `best` and retains earlier counts in `history`.
* **Error in a Prior Entry (Typo, Wrong Unit, Bad Boundary):** Append a new correcting observation setting `"supersedes_observation_id": "obs_old_id"` and `"correction_reason": "Explain the error fixed"`. Superseded records remain in the audit trail but are excluded from active reconciliation.
* **A Figure the Sense Check Flags:** `python3 -m countdb sense` lists figures far from what population, their own series or a same-year figure from the same source lead one to expect. Review each in `data/reviews/sense.json` (schema `schemas/review.schema.json`): `real` or `definition` keeps it; `source_error` (the publisher's figure is wrong) or `ingestion_error` (we read the wrong cell) withdraws it from reconciliation, so it is never shown or summed, while the ledger keeps it. Say why in `note`. When the right figure is known, also append a correcting observation as above.

## 5. Pre-PR Verification Checklist
Run locally before opening a pull request. For a pull request that only adds ledger changesets, the fast check is enough and is what CI runs on it (`docs/MODERATION.md`): `python3 -m countdb validate --fast ledger/2026/<your file>.json` (a few seconds), then step 6. For anything else:
1. `python3 -m countdb validate`
2. `python3 -m countdb embed`
3. `python3 -m countdb reconcile`
4. `python3 -m countdb plan`
5. `python3 -m unittest discover -s tests`
6. `python3 -m countdb sense --changeset ledger/2026/<your file>.json`: every flag it lists for your file is either fixed before the PR or explained in the PR (and, once a maintainer agrees, reviewed in `data/reviews/sense.json`).
