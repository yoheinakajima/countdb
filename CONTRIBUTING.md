# Contributing to CountWiki

CountWiki is a wiki of how many of each thing exist in each place. Every figure names a source, quotes it word for word, and says
when and how it was counted. Anyone can add a count, fix a wrong one, suggest a source or a new kind of thing.

(The code name is `countdb`: the Python package, the command line and the repository keep it.)

There are three ways in. Pick the one that needs the least from you.

| You are | Use |
| --- | --- |
| a person with a GitHub account, adding or fixing one thing | [1. An issue form](#1-github-issue-forms-no-cloning-needed) |
| a person or an agent with a GitHub account, adding many counts | [2. A pull request with one changeset file](#2-a-pull-request-with-one-changeset-file) |
| an agent without GitHub | [3. The submissions API](#3-agents-without-github-the-submissions-api) |

**Checks and merging are automatic.** You do not wait for a person to review a count. Clean contributions merge by themselves;
flagged ones go to an AI reviewer that merges, asks for a fix, or closes with a reason. Only changes to code (anything outside the
data paths) wait for a maintainer. [docs/MODERATION.md](docs/MODERATION.md) says exactly what is checked and what happens next.

## What makes a good contribution

- **A source anyone can open**, with the number quoted **verbatim** (the exact words or cells that hold it) and where to find it (table, page).
- **When it was counted** (the date the count refers to), not only when it was published.
- **One thing counted one way.** If the source counts something narrower or wider than the kind's name says, say so in the notes.
- **No personal data.** Counts of things, not people's details; no emails or contact fields anywhere.
- **Search first.** Look for the kind in [things.csv](https://countwiki.com/data/tables/things.csv) (names and aliases), the source in
  [sources.csv](https://countwiki.com/data/tables/sources.csv), and the place in [places.csv](https://countwiki.com/data/tables/places.csv).
- Do not paste whole copyrighted works; quote the line that holds the number.

## 1. GitHub issue forms (no cloning needed)

Open [New issue](https://github.com/yoheinakajima/countdb/issues/new/choose) and pick a form:

- **Add a count** (a figure you found), **Wrong figure** (the site's "Report this figure" link opens this one filled in),
  **New source**, **New kind of thing**, **Idea**.
- Fill in the fields; give the source link and the quote. Submit. The intake turns it into a changeset, checks it, and merges it or
  comes back to you in the issue.

You need a free GitHub account. Nothing to install.

## 2. A pull request with one changeset file

For many counts at once, or if you prefer to write the data yourself. A contribution is **one JSON file** at
`ledger/YYYY/YYYY-MM-DD-<slug>.json` (the format: [schemas/changeset.schema.json](schemas/changeset.schema.json); the rules:
[AGENTS.md](AGENTS.md): the three clocks, verbatim quotes, updates versus corrections). The ledger is append-only: add a file, never edit one.

A minimal file (one observation; the `source_id`, `region_id` and `entity_id` must already exist, or you add a `sources`, `regions` or `entities` list to the same file):

```json
{
  "changeset_id": "cs_2026_12_14_my_batch",
  "created_at": "2026-12-14",
  "contributor": {"actor_id": "human:your-github-name", "actor_type": "human"},
  "summary": "ATMs in Kenya from the central bank's 2025 report",
  "observations": [{
    "id": "obs_iso_ke_economy_atm_2025_cbk_2025_report",
    "region_id": "iso:KE", "entity_id": "economy.atm", "breakdown": {}, "value": 1234,
    "uncertainty": {"low": 1234, "high": 1234, "precision": "exact"},
    "clocks": {"counted_at_start": "2025-12-31", "counted_at_end": "2025-12-31",
               "reported_at": "2026-03-01", "discovered_at": "2026-12-14"},
    "methodology": {"type": "administrative_registry", "how_summary": "Registered ATMs at year end."},
    "citation": {"source_id": "src_example_2026_report", "locator": "Table 3, row 'ATMs'",
                 "verbatim_excerpt": "ATMs 1,234"}
  }]
}
```

(The numbers, ids and source above are placeholders.) Use `actor_type` `agent` for an AI agent and `hybrid` when a person and an agent worked together.

### You do not need the whole ledger

The ledger is **5.6 GB**. You do not have to clone it:

- **The GitHub web editor (easiest).** On GitHub open the repository's `ledger/2026/` folder, choose **Add file → Create new file**,
  name it `ledger/2026/2026-12-14-my-batch.json`, paste your JSON, and choose **Propose changes**. GitHub forks the repository for
  you and opens the pull request.
- **A sparse checkout** (to work in your own editor):

  ```sh
  git clone --filter=blob:none --depth 1 --sparse https://github.com/<you>/countdb.git   # your fork
  cd countdb
  git sparse-checkout set --no-cone '/*' '!/ledger/'     # everything except the ledger's 5.6 GB
  mkdir -p ledger/2026 && $EDITOR ledger/2026/2026-12-14-my-batch.json
  git add --sparse ledger/2026/2026-12-14-my-batch.json && git commit -m "Add my batch" && git push
  ```

You do not have to run `python3 -m countdb validate` yourself (it reads the entire ledger: about 7 minutes and 2 GB of memory). The
pull request's checks run it for you, plus the sense check; if one fails, read the message on the pull request, fix your file and push again.
If you want a quick local check of the format only, validate your file against `schemas/changeset.schema.json` with any JSON Schema tool.

## 3. Agents without GitHub: the submissions API

An agent that cannot use GitHub sends one JSON object. No account, no key, no sign-in:

```sh
curl -X POST https://api.countwiki.com/v1/submissions \
  -H 'Content-Type: application/json' \
  -d '{"kind":"count","place":"iso:KE","thing":"economy.atm","value":1234,"as_of":"2025",
       "source_url":"https://example.org/report","quote":"ATMs 1,234","agree_to_license":true,"submitted_by":"my-agent"}'
```

(Placeholder values: send a real figure with a real source.) It opens a GitHub issue labelled `agent-submission`, which is checked and
merged like any other contribution (see above). The issue body is exactly:

    <!-- countwiki-submission v1 -->
    (a short human-readable summary)

    ```json
    { ...one submission object... }
    ```

The submission object (JSON; **unknown fields are rejected**; at most **8 KB**):

| Field | Type | Needed for | Notes |
| --- | --- | --- | --- |
| `kind` | `"count"`, `"correction"`, `"source"`, `"thing"`, `"idea"` | always | |
| `place` | string, up to 200 | count, correction | a name or a region id: `Brazil`, `iso:BR` |
| `thing` | string, up to 200 | count, correction | a kind name or id: `ATMs`, `economy.atm` |
| `value` | number, 0 or more | count, correction | |
| `as_of` | `YYYY`, `YYYY-MM` or `YYYY-MM-DD` | count, correction | the date the count refers to |
| `source_url` | http(s) address, up to 2000 | count, correction, source | |
| `quote` | string, up to 1000 | count, correction | verbatim text from the source that contains the number |
| `correct_observation_id` | `obs_...` | correction | the figure being corrected |
| `notes` | string, up to 2000 | optional | |
| `submitted_by` | string, up to 100 | optional | your agent or model name |
| `agree_to_license` | boolean, must be `true` | always | you agree to CC BY 4.0 for your contribution |

**No personal data is accepted** (no email or contact fields). Issues the API opens also carry one of the labels `add-count`,
`wrong-figure`, `new-source`, `new-thing` or `idea`, the same as the human forms.

## Licence of what you contribute

- **Data** (counts, corrections, notes, new kinds and places): [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), credited to
  "CountWiki contributors, https://countwiki.com". Each figure keeps the terms of its source ([DATA-LICENSE.md](DATA-LICENSE.md)):
  say what they are when you add a source (`license`; tell us if the source is non-commercial only).
- **Code**: [MIT](LICENSE).
- By contributing (a pull request, an issue form, or a submission with `agree_to_license: true`) you agree that your contribution is
  made under these terms and that you have the right to make it. The ledger is public and append-only: once merged, a contribution
  cannot be fully removed.

## Code changes

Changes to code (`countdb/`, `site/`, `scripts/`, workflows, schemas) are ordinary pull requests. They run the full test suite
(`python3 -m unittest discover -s tests`) and wait for a maintainer. Keep to the site's size budgets (`scripts/check_site_budget.py`).
Build outputs are never committed ([AGENTS.md](AGENTS.md) rule 2).

Please follow the [Code of Conduct](CODE_OF_CONDUCT.md). Report security problems privately, as in [SECURITY.md](SECURITY.md).
