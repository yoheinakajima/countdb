# Launch checklist: CountWiki at countwiki.com

Everything in the repository is ready. These are the remaining steps, in order. Each says who does it:
**owner** (needs the owner's own logins, keys or payment) or **maintainer** (anyone with admin rights on
the repository, including an agent working for the owner). Details: [MODERATION.md](MODERATION.md) §9.

The domain stays at GoDaddy; nothing moves to Cloudflare. The submissions API for agents without GitHub
(`worker/`) is not part of the launch; see "Later" below.

## Before launch day

1. **Owner — Anthropic API key.** Create one at console.anthropic.com in its own workspace, with a monthly
   spend limit (for example $50). When the limit is reached, AI steps pause and only fully verified
   contributions still merge. Store it on the repository yourself; this prompts for it:
   `gh secret set ANTHROPIC_API_KEY --repo yoheinakajima/countdb`
2. **Maintainer — GitHub settings** (Settings > Actions > General, Settings > Rules):
   - workflow permissions "Read and write", and "Allow GitHub Actions to create and approve pull requests";
   - fork pull request workflows: "Require approval for first-time contributors who are new to GitHub";
   - a ruleset for `main`: block force pushes and deletions, require a pull request with 0 approvals, and
     **no** required status checks (bot pull requests get no CI run, so a required check would block every
     automatic merge); the owner on the bypass list;
   - optionally the variable `COUNTWIKI_MODEL` (default `claude-opus-5-5`; a cheaper model lowers review costs);
   - the labels: `python -m countdb ops labels` (or they are created on the first intake run).
3. **Owner — your email in the commit history (optional).** Every commit carries the owner's personal email,
   which becomes public with the repository. GitHub keeps each pull request's original commits on its page,
   so rewriting this repository's history would not remove it from pull requests #1–#16. The clean way is to
   publish the rewritten history as a new public repository and keep this one private as the archive.

## Launch day

4. **Owner or maintainer — make the repository public** (Settings > General > Danger Zone).
5. **Maintainer — turn on GitHub Pages:** Settings > Pages, Source "GitHub Actions", custom domain
   `countwiki.com`. On a free account Pages needs a public repository, so this comes after step 4. Setting
   the domain here before DNS points at GitHub stops anyone else claiming it.
6. **Owner — DNS at GoDaddy** (My Products > countwiki.com > DNS):
   - delete the parking record (`A @ Parked`) and any domain forwarding;
   - add four `A` records for `@`: `185.199.108.153`, `185.199.109.153`, `185.199.110.153`, `185.199.111.153`;
   - optionally four `AAAA` records for `@`: `2606:50c0:8000::153`, `2606:50c0:8001::153`, `2606:50c0:8002::153`, `2606:50c0:8003::153`;
   - change the `CNAME` for `www` to `yoheinakajima.github.io`.

   Changes usually show within an hour.
7. **Maintainer — first deploy and HTTPS:** run Actions > Build & Deploy CountWiki once; when GitHub has issued
   the certificate, tick "Enforce HTTPS"; open https://countwiki.com and check it.

## After launch

Nothing needs watching. Data contributions are checked and merged automatically, and code changes wait
for a maintainer. One issue labelled `nightly-failure` opens if the nightly full check fails, and a
weekly summary issue arrives on Mondays. The label `hold` on any pull request or issue stops the
automation for it.

## Later: the submissions API (optional)

Agents without a GitHub account could submit through a small Cloudflare Worker (`worker/`,
[AGENT_SUBMISSIONS.md](AGENT_SUBMISSIONS.md)). It is built and tested but not deployed, and nothing tells
agents about it. To switch it on:

1. **Owner:** a free Cloudflare account, `npx wrangler login` in `worker/`, and a fine-grained GitHub token
   limited to this repository's issues, stored with `npx wrangler secret put GITHUB_TOKEN`.
2. **Maintainer:** create the KV namespace and put its id in `worker/wrangler.toml`; deploy; smoke test.
3. **Address:** either keep GoDaddy DNS and use the Worker's `*.workers.dev` address (replace the route in
   `wrangler.toml` with `workers_dev = true`), or move the domain's DNS to Cloudflare for `api.countwiki.com`.
4. **Maintainer:** set `SUBMISSIONS_API` in `countdb/agent_kit.py` to the address, so `llms.txt` and
   `agent.json` list it again, and restore the agent route in CONTRIBUTING.md.
