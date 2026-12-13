## CountDB Changeset Summary
- **Changeset ID:** `cs_YYYY_MM_DD_...`
- **Frontier Task ID (if applicable):** `task_...`
- **Region(s) & Entity(ies):**

## Verification Checklist
- [ ] `python3 -m countdb validate` passes with 0 errors
- [ ] `python3 -m countdb sense --changeset <new ledger file>` lists no open flags, or each is explained below
- [ ] `counted_at_start <= counted_at_end <= reported_at <= discovered_at` verified
- [ ] Every observation includes a verbatim excerpt and table/page locator
- [ ] No build outputs committed (`derived/`, `queue/frontier.jsonl`, `queue/summary.json`, `site/data/` except the map shapes `geo.json` and `geo/`); CI builds them
