# Playbook: Refresh Stale Observation (`refresh_stale`)
1. Check `entity.refresh_cadence_days` and the existing observation's `counted_at_end`.
2. Search for the latest official release for `(region_id, entity_id, breakdown)`.
3. Append a new observation with the newer `counted_at_*` and `reported_at`—do NOT set `supersedes_observation_id` unless the earlier historical count itself was erroneous.
