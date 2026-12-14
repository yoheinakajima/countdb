## CountWiki changeset

<!-- One or more new files ledger/YYYY/YYYY-MM-DD-<slug>.json, nothing else, merge automatically when the
checks pass and every quote is found at its source (or the automated reviewer approves). Anything else waits
for a maintainer. See docs/MODERATION.md. -->

**What it adds:** <!-- e.g. ATMs in 27 Brazilian states, 2023, from the Banco Central do Brasil -->

**Source(s):** <!-- publisher and link -->

### Checklist
- [ ] Only new files under `ledger/YYYY/` (the ledger is append-only: corrections are new observations with `supersedes_observation_id` and `correction_reason`).
- [ ] At most 500 observations (and 50 corrections) in this pull request; split larger batches.
- [ ] Every `citation.verbatim_excerpt` is copied exactly from the page or file at `citation.direct_url` (or the source's `url`), so the quote check can find it.
- [ ] The three clocks are right: `counted_at_*` is when the count applies, `reported_at` when it was published, `discovered_at` when you logged it.
- [ ] `python -m countdb validate --fast <files>` passes (about a minute; the full `validate` is not needed for data-only changes).
- [ ] I agree that my contribution is published under CC BY 4.0, credited to "CountWiki contributors" (each figure keeps its source's own terms).
