# Playbook: Resolve Reconciliation Conflict (`resolve_conflict`)
1. Run `make all`, then inspect `derived/conflicts.jsonl` for the `conflict_id` (build outputs are not committed).
2. Diagnose the root cause:
   - **Definition / Universe Mismatch:** e.g., resident population vs apportionment population (which includes overseas federal staff), or probability panel vs opt-in panel.
   - **Clock Mismatch:** Observations separated by rapid growth/annexation.
   - **Extraction Error:** Misread unit (thousands vs units) or wrong geographic boundary.
3. If one entry contains an extraction error, append a correcting observation with `supersedes_observation_id` and `correction_reason`. If both reflect distinct valid methodologies, add clarifying `coverage_notes` and source metadata.
