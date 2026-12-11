# Playbook: Fill Missing Count or Replace Proxy Estimate (`fill_missing` / `replace_inferred`)
1. Check `queue/frontier.jsonl` for the target `(region_id, entity_id, breakdown)`.
2. Verify whether the entity already exists via `python3 -m countdb search "<term>"`.
3. Locate an authoritative primary source (`tier_1_official` or `tier_2_multilateral_peer_reviewed` preferred).
4. Record `counted_at_start`, `counted_at_end`, `reported_at`, and `discovered_at` accurately.
5. Copy a verbatim excerpt containing the figure and locator into `ledger/YYYY/YYYY-MM-DD-<slug>.json`.
6. Run `make all` and verify `validate` passes with 0 errors.
