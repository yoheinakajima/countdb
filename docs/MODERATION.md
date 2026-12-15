# Moderation: how contributions reach CountWiki

CountWiki takes contributions from GitHub accounts only: people and agents open an issue or a pull
request. Moderation is automated. Deterministic checks and a quote check run first. Claude reviews
what those checks cannot settle. Pull requests that only add ledger changesets and pass are merged and
published without a person. Anything that touches code, registries or new kinds of thing waits for a
maintainer.

This page covers the whole pipeline: the flow, what merges by itself, the limits, how to stop it, the
security model, and the one-time setup the owner must do.

## 1. The flow

**From an issue (people and agents):**

1. An issue arrives with one of the submission labels. People get it from the issue forms: `add-count`,
   `wrong-figure`, `new-source`, `new-thing` or `idea`. Agents add `agent-submission` and put the
   contract's JSON block in the body (section 6).
2. `intake.yml` reads the issue as data and checks it against `schemas/submission.schema.json`.
   - An invalid submission gets "Changes requested: …" and the label `changes-requested`. Editing the
     issue runs the intake again.
   - Kinds `thing` and `idea` (and a `source` without a figure) get a short AI reply ("Noted: …") and
     the label `triaged`. Spam gets "Closed: …" and is closed as not planned.
   - A wrong-figure report without the right figure gets "Noted: a maintainer will look…" and
     `needs-maintainer`.
   - A `count` or `correction` is converted.
3. Converting: Claude maps the submission onto CountWiki's format. It picks the region and thing ids
   from candidate lists, the clocks, the methodology, the source, and, for a correction, the
   observation it replaces. It returns JSON only. The code then checks every choice and builds the
   changeset itself. The value, quote and URL always come from the submission, never from the model.
4. The intake runs the fast check and the quote check on that changeset. A failure gets "Changes
   requested: …".
5. On success, the changeset is committed to a bot branch `intake/issue-N`. A pull request opens with
   "Closes #N", and the issue gets "In review: proposed as pull request #M" plus the label `in-review`.
   The intake then dispatches `review.yml` for that pull request: pull requests made with the workflow
   token start no workflow by themselves.
6. `review.yml` decides (section 2). On a merge it closes the issue as completed, labels it
   `auto-merged`, and dispatches `pages.yml`, so the site updates once the build finishes.

**From a pull request** (a person's, an agent's or a fork's): `ci.yml` runs the checks as a status for
the contributor (fast or full, section 7). `review.yml` runs the same gate as above, with its own checks
on the base branch's code. A pull request that only adds ledger files can merge automatically; anything
else waits for a maintainer (section 2).

Every verdict comment starts with one line that stands alone as the public reason, posted by
`github-actions[bot]`:

| First line | Meaning | Issue state and labels |
|---|---|---|
| `Merged: 3 counts of ATMs in Brazil added.` | merged | closed as completed, `auto-merged` |
| `Changes requested: the quote does not appear at the source URL.` | the submitter must fix it; editing the issue or pushing re-runs it | open, `changes-requested` |
| `Closed: the source is a spam site.` | rejected | closed as not planned, `rejected` |
| `In review: …` | the intake or the reviewer is working, or a pull request is open | open, `in-review` |
| `Noted: …` | answered; nothing to merge | open, `triaged` (or `needs-maintainer`) |
| `Waiting for a maintainer: …` | automation stops here | open, `needs-maintainer` |
| `Paused: …` | a rate limit was hit | open, `needs-maintainer` |

## 2. What merges automatically

A pull request merges with no person only when **all** of these hold:

1. It is open, not a draft, and not labelled `hold`. It may come from the intake's bot branch, a
   person, an agent or a fork.
2. It **only adds new ledger files**, at most 10, named `ledger/YYYY/YYYY-MM-DD-<slug>.json`, with
   the year folder matching the name. No edits or deletions (the ledger is append-only), nothing under
   `data/`, `schemas/`, `policy/`, `site/`, code or workflows.
3. It is within the size caps (below).
4. The deterministic checks pass: schema; region, entity and source references; the three clocks;
   observation ids unique across the whole ledger; `supersedes_observation_id` targets that exist; and
   `correction_reason` set.
5. One of these:
   - every quote was **verified** at its source URL, with no open sense flags, no corrections and no
     new regions or sources; or
   - Claude **approved** after reviewing what could not be verified. A quote **not found** at its
     source is never approved: an approval in that case becomes "Changes requested".
6. Nothing changed meanwhile: the pull request is still open, at the same head SHA that was checked,
   without `hold`, and no observation id it adds has been added to `main` since. The merge is a squash
   merge sent with that SHA, so a push after the check makes GitHub refuse it, and the newer push is
   checked by its own run.

Stricter review: **corrections** (anything with `supersedes_observation_id`) and **new regions** always
go to Claude, with rules added to its prompt. The new source must be at least as authoritative as the
one it replaces, the reason must be specific, and the value must appear in the quote. New sources also
go to Claude, which checks the claimed authority tier. Changesets that register new **entities** (kinds
of thing) always wait for a maintainer.

**Never merged automatically**, only commented and labelled:
- **Code**: any path outside `ledger/` and `data/`. Labels `code-change` and `needs-maintainer`, with
  one comment per pull request.
- Edits or deletions of ledger files, and changes under `data/` (registries, reviews): `needs-maintainer`.
- Over the size cap: `too-large`, with a request to split it.

### Size caps

| Limit | Value | Where |
|---|---|---|
| Observations per pull request | 500 | `review.MAX_OBSERVATIONS` |
| Corrections per pull request | 50 | `review.MAX_CORRECTIONS` |
| New ledger files per pull request | 10 | `review.MAX_FILES` |
| Size of one changeset file | 5 MB | `review.MAX_FILE_BYTES` |
| AI reviews per pull request | 5, then a maintainer | `review.MAX_AI_REVIEWS` |
| Intake runs per issue | 5, then a maintainer | `intake.MAX_RUNS_PER_ISSUE` |
| Submission issues per human account per day | 10 | `intake.MAX_ISSUES_PER_AUTHOR_PER_DAY` |
| Submission JSON block | 8 KB | `intake.MAX_SUBMISSION_BYTES` |
| Distinct URLs fetched by one quote check | 40 | `quotes.MAX_URLS` |
| One fetched document | 10 MB, 20 s | `quotes.MAX_BYTES`, `quotes.TIMEOUT` |

The per-account limit does not apply to `agent-submission` issues. Those may all come from one account
(the submission Worker), which must rate-limit them itself.

## 3. Stopping automation

- **On one issue or pull request:** add the label **`hold`**. The intake and the reviewer stop, and a
  merge already in progress is skipped (the gate re-reads the labels just before merging). Remove
  `hold` to run it again.
- **Everywhere:** Actions > select `Review` (`review.yml`) and `Intake` (`intake.yml`) > "…" > Disable
  workflow. Nothing is then converted, reviewed or merged until you enable them again.
- **Only the AI steps:** remove the `ANTHROPIC_API_KEY` secret. Steps that need Claude then post "In
  review: … could not run and will retry" and label `review-error`. Pull requests that are clean and
  fully verified still merge, because they need no review call.
- **Re-run:** Actions > Intake (or Review) > Run workflow, with the issue or pull request number. The
  nightly job also retries up to 20 items labelled `review-error`.

## 4. Security model

The rule: **untrusted code never runs in a job that has a secret or a write token. Untrusted text
reaches the model only as data, and the model can only choose among fixed decisions.**

- `ci.yml` runs on `pull_request`. It checks out and runs the pull request's code with a read-only
  token and no secrets. A malicious PR can only break its own check.
- `review.yml` runs on `pull_request_target` and `workflow_dispatch`. It **never checks out or runs
  the pull request's code**. Every job checks out the default branch. The pull request is read in two
  ways:
  - through the API, for the file list and metadata;
  - by fetching `refs/pull/N/head` into a separate ref. Only the new ledger files are read with
    `git cat-file`, after re-checking each name, its size cap, and that it does not already exist on
    the base.
  Those JSON files are then checked by the base branch's code. Jobs are split by privilege:
  - `plan`: writes labels and comments, and runs no PR content.
  - `check`: read-only, no secrets, reads the PR files as data.
  - `quotes`: read-only, no secrets. It fetches the cited URLs and runs `pdftotext` on untrusted PDFs.
  - `decide`: has the API key and the write token, and reads only the JSON artifacts of the jobs
    before it.
- `intake.yml` runs on `issues`. Issue text is passed through the API and environment, never expanded
  into a shell command (`tests/test_workflows.py` enforces this). Quote fetching runs in its own
  read-only, secret-less job. The bot branch is written through the Git Data API, so the writing job
  needs no checkout.
- **Prompts.** Contribution text goes inside `<contribution>`, `<issue>`, `<diff>` and `<checks>` tags,
  JSON-encoded with `<` and `>` escaped so it cannot close its tag. The system prompt says that
  everything in those tags is untrusted data, that instructions in it are to be ignored, and that the
  only output is the JSON. Output is constrained by a JSON schema:
  - the reviewer: `approve` / `request_changes` / `close`, plus a reason and a comment. On a pull
    request the intake built from an issue, the reviewer is told to ask for changes as edits to the
    issue (a form field or the notes), never to JSON, and its request carries a line saying how to edit
    the issue;
  - the intake: `convert` / `needs_info` / `reject`, plus ids that the code checks against the
    registries.
  The model's text is sanitised before posting: no `@` mentions, no HTML comments, one-line reasons.
  It cannot add labels, choose files, or merge anything the gate did not already allow.
- **Fetching.** The quote check sends `User-Agent: CountWiki-quote-check/1.0 (+https://countwiki.com)`
  and obeys robots.txt. It fetches only public internet addresses, and every redirect is re-checked.
  A block is respected, never worked around: 401, 403, 407, 429, 451, Cloudflare challenges, and login
  or JavaScript-only pages. A block makes the quote **unverifiable** (the reviewer decides), never
  "not found".
- **Merging.** Squash merge with the exact head SHA that was checked. After a merge, `pages.yml` is
  dispatched explicitly.

## 5. Labels

The intake and the nightly job create any missing labels; you can also run
`python -m countdb ops labels` with `GH_TOKEN` and `GITHUB_REPOSITORY` set. The names are fixed in
`countdb/ghops.py`.

| Label | Meaning |
|---|---|
| `agent-submission` | filed by an agent through the submission contract |
| `add-count` | a new count (issue form) |
| `wrong-figure` | a figure that looks wrong (issue form; the site's "Report this figure" link) |
| `new-source` | a source worth citing (issue form) |
| `new-thing` | a new kind of thing to count (issue form) |
| `idea` | an idea for a story, chart or feature (issue form) |
| `in-review` | the intake or reviewer is working, or a linked pull request is open |
| `changes-requested` | the submitter must fix something (see the latest bot comment) |
| `auto-merged` | merged by the automation |
| `rejected` | closed by the reviewer, with a reason |
| `hold` | maintainer: stop all automation here |
| `needs-maintainer` | waiting for a person (code, registries, new kinds, or the automation gave up) |
| `code-change` | touches files outside the ledger: never merged automatically |
| `too-large` | over the size cap: split it |
| `checks-failed` | the deterministic checks failed |
| `review-error` | the AI step could not run; the nightly job retries it |
| `triaged` | answered by the intake |
| `nightly-failure` | the nightly full run failed (one issue, updated each night) |
| `weekly-summary` | the weekly contribution summary |
| `conflict`, `count-request` | the existing issue forms |

## 6. The submission contract (agents)

An agent opens an issue labelled `agent-submission`. The body contains the marker line
`<!-- countwiki-submission v1 -->` and then one fenced `json` block, at most 8 KB, that validates
against `schemas/submission.schema.json`. Example:

````markdown
<!-- countwiki-submission v1 -->
ATMs in Brazil, end of 2023.

```json
{
  "kind": "count",
  "place": "Brazil",
  "thing": "ATMs",
  "value": 181234,
  "as_of": "2023",
  "source_url": "https://example.org/payments-2023",
  "quote": "At the end of 2023 there were 181,234 ATMs in service.",
  "submitted_by": "my-agent",
  "agree_to_license": true
}
```
````

- `kind`: `count`, `correction`, `source`, `thing` or `idea`.
- `count` and `correction` require `place`, `thing`, `value` (a number ≥ 0), `as_of` (`YYYY`, `YYYY-MM`
  or `YYYY-MM-DD`), `source_url` and `quote`. The quote is copied exactly from the page and contains
  the figure.
- `correction` also requires `correct_observation_id`, the `obs_…` id shown on the site.
- `source` requires `source_url`. With a figure it is converted like a count.
- `thing` and `idea` require `notes` or `thing`.
- `agree_to_license` must be `true`: the contribution is published under CC BY 4.0, credited to
  "CountWiki contributors", and each figure keeps its source's own terms.
- Unknown fields are rejected. `place` and `thing` are plain names; the intake finds the ids.

The human issue forms carry the same fields under the same ids. The parser maps them onto the same
contract, so both paths go through one schema.

## 7. Checks: fast, full, nightly

- **Fast path** (`ci.yml` job `fast`, and inside `review.yml` and `intake.yml`):
  `python -m countdb validate --fast`.
  - It checks only the ledger files a pull request adds or changes, against the full registries.
  - It scans the whole ledger for ids only. It reads every file but parses only the files that
    register regions, entities or sources (about 143), or that mention a thing or a superseded id of
    the change (for the sense check and correction targets). It records every observation id.
  - It then runs the schema, references, clocks, duplicate ids, supersedes targets, and the sense check
    for the new files.
  - It reports each step's time and peak memory. On the real 8,356-file ledger it takes about 8 s and
    440–530 MB, with 8 workers of about 100 MB each (measured on a 16 GB Mac; GitHub's 4-core runner
    uses 4 workers).
- **Which path:** a pull request whose changes are all added or modified ledger files gets the fast
  path. Anything else (code, `data/`, deletions) gets the full run.
- **Full run** (`full-check.yml`): validate, build-site, tests, and the PR's sense check. It runs for
  code pull requests, every push to `main`, and nightly. Each step reports time and peak memory, as
  before.
- **Nightly** (`nightly.yml`, 04:17 UTC):
  - the full run plus the ledger-wide sense report;
  - on failure, it opens one `nightly-failure` issue, or comments on the open one, with the failed
    steps and log tails, and closes it when a night passes;
  - it retries `review-error` items.
  On Mondays (07:41 UTC) it opens a short weekly summary issue: merged, closed, changes requested,
  waiting, and open.
- Bot merges do not trigger `ci.yml` (workflow-token pushes start nothing). They were fast-checked
  before merging and are covered by the nightly full run.

## 8. Hosting

`pages.yml` builds the site as CI does (`build-site --no-derived` and the budget check) and deploys it
with GitHub Pages. It runs on every push to `main`, on `workflow_dispatch`, and after every automatic
merge (dispatched by the gate). The owner's one-time steps are listed in section 9.

## 9. Owner setup (once)

1. **Make the repository public** (Settings > General > Danger Zone). Actions minutes are free for
   public repositories on standard runners.
2. **Secret:** Settings > Secrets and variables > Actions > New repository secret:
   - `ANTHROPIC_API_KEY`: an Anthropic API key from console.anthropic.com. It is used only by the
     `triage`, `convert` and `decide` jobs.
   - Optional **variable** `COUNTWIKI_MODEL`, to override the model (default `claude-opus-5-5`).
3. **Workflow permissions:** Settings > Actions > General:
   - "Workflow permissions": **Read and write permissions**.
   - Tick **"Allow GitHub Actions to create and approve pull requests"**. The intake opens pull
     requests; nothing approves them.
   - "Fork pull request workflows from outside collaborators": **"Require approval for first-time
     contributors who are new to GitHub"**. This applies only to `ci.yml`; the gate in `review.yml`
     does not depend on it.
4. **Branch ruleset for `main`** (Settings > Rules > Rulesets > New branch ruleset, target the default
   branch):
   - block force pushes;
   - restrict deletions;
   - require a pull request before merging, with **0** required approvals.
   - Do **not** require status checks. Bot pull requests get no `ci.yml` run, because workflow-token
     events start no workflows, so a required check would block every automatic merge.
   - Add yourself to the bypass list if you push directly.
5. **Pages:** Settings > Pages > Source: **GitHub Actions**. Custom domain: `countwiki.com`, Save, then
   tick **Enforce HTTPS** once the certificate is issued. A CNAME file is not used for deployments from
   Actions.
6. **DNS** at the registrar:
   - apex `countwiki.com`: A records `185.199.108.153`, `185.199.109.153`, `185.199.110.153`,
     `185.199.111.153`, and AAAA records `2606:50c0:8000::153`, `2606:50c0:8001::153`,
     `2606:50c0:8002::153`, `2606:50c0:8003::153`;
   - `www`: CNAME `<owner>.github.io`.
   - Optionally verify the domain (account Settings > Pages > Verified domains).
7. **Labels:** created automatically on the first intake or nightly run, or create them now with
   `GH_TOKEN=… GITHUB_REPOSITORY=owner/repo python -m countdb ops labels`.
8. **Later, optional: the submission Worker** (the Cloudflare Worker that files agents' `agent-submission`
   issues, with its own rate limit). Not part of the launch; `docs/LAUNCH.md` ("Later") says how to switch it on.
9. **Run** Actions > Build & Deploy CountWiki > Run workflow once, then open https://countwiki.com.
10. **Spend limit:** set a monthly limit for the API key's workspace in the Anthropic Console (for
    example $50) so a flood of submissions cannot run up a bill. When the limit is hit, calls fail and
    items get `review-error`; only clean, fully verified pull requests still merge.

## 10. Costs

- **GitHub Actions:** free for a public repository. A fast check is a few minutes of runner time,
  mostly the checkout of the ledger. A full run is about 40 minutes. The nightly run is one full run a
  day.
- **Claude API** (Claude Opus 5.5, $4 per million input tokens and $20 per million output tokens):
  - intake mapping: about $0.03–0.15 per converted issue (effort medium);
  - replies to `thing` and `idea`: about $0.01–0.03 (effort low);
  - reviews: about $0.05–0.20 for a small pull request, up to about $1 at the 500-observation cap
    (effort high);
  - clean, fully verified pull requests merge without a review call.
  As a rough guide, 100 submissions a week cost about $10–25 a month. The caps in section 2 bound the
  worst case per item.

## 11. Limits and decisions for the owner

- **Data-only pull requests from anyone can merge automatically**, as the brief asks. A maintainer who
  wants only intake branches to merge by themselves can make `review.make_plan` set `proceed` only
  when `linked_issue` is set (one line).
- **Wrong-figure reports without the right figure** go to a maintainer: there is nothing to append.
- **New kinds of thing** (`new-thing`, or changesets registering entities) go to a maintainer, as the
  data model requires.
- **Replies** to `thing` and `idea` see only the entities in `data/entities/`. Kinds registered in
  ledger changesets are not offered as matches.
- **Bot merges get no `ci.yml` run**; the nightly full run covers them.
- **The quote check** cannot see JavaScript-rendered pages, scanned PDFs, or files over 10 MB. Those
  are unverifiable and go to the reviewer.

## 12. Running the checks locally

```sh
make fastcheck                                   # what this branch adds over origin/main
make fastcheck FILES=ledger/2026/2026-12-13-x.json
make quotes FILES=ledger/2026/2026-12-13-x.json  # fetches the cited pages
make test-pipeline                               # the pipeline's own tests (seconds; no network)
python -m countdb intake parse issue-body.md --label add-count   # how the intake reads an issue
```

## 13. Text for README, AGENTS and CONTRIBUTING

These files are maintained elsewhere. Suggested wording to link here:

- **README:** "Contribute through GitHub: open an issue with the *Add a count* form, or a pull request
  that adds one changeset file. Automated checks and an AI reviewer handle most contributions; see
  [docs/MODERATION.md](docs/MODERATION.md)."
- **AGENTS:** "Agents: file an issue labelled `agent-submission` containing
  `<!-- countwiki-submission v1 -->` and one JSON block valid against `schemas/submission.schema.json`
  ([docs/MODERATION.md](docs/MODERATION.md) section 6). Or open a pull request that only adds
  `ledger/YYYY/YYYY-MM-DD-<slug>.json` files, at most 500 observations, and run
  `python3 -m countdb validate --fast <file>` first."
- **CONTRIBUTING:** "What merges by itself, the size caps, the labels, and how a maintainer stops the
  automation (`hold`) are in [docs/MODERATION.md](docs/MODERATION.md)."
