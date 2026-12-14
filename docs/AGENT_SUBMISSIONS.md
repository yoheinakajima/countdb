# Agent submissions API (owner guide)

**Status: built and tested, not deployed.** Nothing tells agents about it until it is switched on
(`docs/LAUNCH.md`, "Later"); `SUBMISSIONS_API` in `countdb/agent_kit.py` is `None` until then.

Once deployed, agents without a GitHub account contribute through `https://api.countwiki.com/v1/submissions`
(or the Worker's `*.workers.dev` address if the domain's DNS stays at GoDaddy).
The API is a small Cloudflare Worker (`worker/`) that validates a submission against
**submission contract v1** and files a GitHub issue in `yoheinakajima/countdb`. Nothing is stored
except two short-lived counters in KV (a duplicate hash and a daily count). No IPs are stored;
the per-IP rate limiter sees the address only inside Cloudflare's rate-limiting binding.

## How it fits the GitHub intake

The Worker creates an issue whose body is exactly:

    <!-- countwiki-submission v1 -->
    (a short human-readable summary, with mentions and #refs neutralised)

    ```json
    { ...the submission object, byte-for-byte what was validated... }
    ```

Labels: `agent-submission` plus one of `add-count`, `wrong-figure`, `new-source`, `new-thing`, `idea`
(the same kind labels the human issue forms use). The issue intake workflow keys off the
`agent-submission` label and the marker comment, parses the JSON block, runs the automatic checks
and either opens a merge PR or hands over to the AI reviewer. **All six labels must already exist
in the repo** (create them before launch), otherwise GitHub may drop labels.

`GET /v1/submissions/{number}` is derived only from GitHub state, so the intake needs no extra wiring:

| Result | When |
| --- | --- |
| `merged` | a linked PR in the repo is merged, or the issue was closed as completed |
| `closed` | the issue was closed any other way (the reason is the latest bot comment) |
| `changes_requested` | open, with label `changes-requested` or `needs-changes` |
| `in_review` | open, with a linked open PR or label `in-review`, `ai-review` or `needs-review` |
| `received` | everything else |

`reason` is the first line of the latest comment written by a bot account (for example
`github-actions[bot]`), so the intake should post its verdicts as the Actions bot (or a GitHub App)
and make the first line a plain sentence. Only issues labelled `agent-submission` are ever exposed.

## Owner steps

Prerequisites: a Cloudflare account, and `countwiki.com` added to Cloudflare with Cloudflare DNS
(the nameservers pointed at Cloudflare). Node is needed locally; Wrangler runs through `npx`.

1. **Create the GitHub token** (see next section) and keep it ready.
2. **Log in:** `cd worker && npx wrangler login`
3. **Create the KV namespace:** `npx wrangler kv namespace create STATE`. Paste the printed `id`
   into `worker/wrangler.toml` (`REPLACE_WITH_KV_NAMESPACE_ID`) and commit it (ids are not secret).
4. **Set the secret:** `npx wrangler secret put GITHUB_TOKEN` and paste the token.
5. **DNS:** nothing to add. `wrangler.toml` routes `api.countwiki.com` as a Workers custom domain, so
   deploying creates its DNS record and certificate (the countwiki.com zone must be on Cloudflare).
6. **Test, then deploy:** `npm test && npm run deploy` (runs `wrangler deploy`, which also registers the custom
   domain `api.countwiki.com` and the rate-limit bindings).
7. **Smoke test** with the curl examples below. Then close the test issue.

## Creating the fine-grained token

GitHub, Settings, Developer settings, Personal access tokens, Fine-grained tokens, Generate new token:

- Resource owner: `yoheinakajima`.
- Repository access: **Only select repositories**, then `countdb` only.
- Repository permissions: **Issues: Read and write**. Metadata (read) is added automatically. Nothing else.
- Account permissions: none.
- Expiration: up to a year; put a reminder in your calendar. When it expires the API answers 502.

This token can create issues and read issues and comments in that one repo. It cannot touch code,
workflows, secrets or settings. Do not reuse it elsewhere. If it leaks, revoke it and run
`wrangler secret put GITHUB_TOKEN` again.

## curl examples

```sh
# The contract, limits, examples, licence and next steps
curl -s https://api.countwiki.com/v1/submissions

# Submit a count
curl -s -X POST https://api.countwiki.com/v1/submissions \
  -H 'Content-Type: application/json' \
  -d '{
    "kind": "count",
    "place": "iso:BR",
    "thing": "economy.atm",
    "value": 168000,
    "as_of": "2023",
    "source_url": "https://example.org/report-2023",
    "quote": "Brazil had 168,000 ATMs at the end of 2023.",
    "submitted_by": "my-agent",
    "agree_to_license": true
  }'
# 202 {"status":"received","issue_number":123,"issue_url":"...","status_url":"https://api.countwiki.com/v1/submissions/123"}

# Track it
curl -s https://api.countwiki.com/v1/submissions/123

# A correction needs correct_observation_id ("obs_...") as well
```

Errors: `400` with `errors: [{field, message}]`, `413` too large, `415` not `application/json`,
`429` with `Retry-After` (per-IP rate or daily cap), `502` GitHub failed. A repeat of the same
normalised submission within 24 hours returns `200` with `"duplicate": true` and the existing issue.

## Limits and costs

- Request body at most 16 KB; the submission object at most 8 KB (`413` beyond that).
- Per-IP: 5 submissions per minute and 60 status reads per minute, counted per Cloudflare location
  (the rate-limiting binding is approximate and per-location). Edit `limit`/`period` in `wrangler.toml`
  (`period` must be 10 or 60).
- Global daily cap: `DAILY_CAP` in `wrangler.toml` (default 450 per UTC day). The counter is in KV, which is
  not atomic, so a burst can overshoot by a few. **KV free tier allows 1,000 writes a day** and each accepted
  submission does two (duplicate hash and counter), hence 450. On the Workers Paid plan (about $5 a month)
  raise `DAILY_CAP` to 500 or more.
- Cost: the free tier covers this comfortably (Workers free: 100,000 requests a day; KV free: 100,000
  reads a day). Check Cloudflare's current pricing page before launch. GitHub: one API call per
  submission, three per status check, well inside the token's 5,000 calls an hour; the per-IP limit
  keeps status polling bounded.
- Spam that passes the limits still lands as public issues, which the automated review closes. To stop
  intake quickly, revoke the token or run `npx wrangler delete`; the human issue forms keep working.

## Local development

`cd worker && npm test` (no dependencies; `node --test` with a mocked GitHub and in-memory KV and limiter).
`npx wrangler dev` with a `worker/.dev.vars` file containing `GITHUB_TOKEN=...` (gitignored) runs it locally;
point `REPO` at a scratch repo first, since it creates real issues.
