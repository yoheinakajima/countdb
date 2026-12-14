# Launch checklist: CountWiki at countwiki.com

Everything in the repository is ready. These are the steps only the owner can take, in order, about
30–45 minutes in all. Details are in [MODERATION.md](MODERATION.md) §9 (GitHub) and
[AGENT_SUBMISSIONS.md](AGENT_SUBMISSIONS.md) (the submissions API).

## Before flipping the switch

1. **Commit history and your email (optional).** Every commit so far carries the owner's personal
   email, which becomes public with the repository. Either accept that, or have the history rewritten
   to a GitHub no-reply address *before* making the repository public. A rewrite changes every commit
   id, so it is done once, while the repository is still private.
2. **Anthropic API key:** create one at console.anthropic.com, in its own workspace with a monthly
   spend limit (for example $50). When the limit is reached, AI steps pause and only fully verified
   contributions still merge.

## GitHub (Settings of `yoheinakajima/countdb`)

3. **Secrets and variables > Actions:** add the secret `ANTHROPIC_API_KEY`. Optionally add the
   variable `COUNTWIKI_MODEL` to choose the model (default `claude-opus-5-5`; a cheaper model lowers
   the cost of reviews).
4. **Actions > General:** workflow permissions "Read and write"; tick "Allow GitHub Actions to create
   and approve pull requests"; fork workflows "Require approval for first-time contributors who are new
   to GitHub".
5. **Rules > Rulesets:** a ruleset for `main` that blocks force pushes and deletions and requires a
   pull request with 0 approvals. Do **not** require status checks (bot pull requests get no CI run, so a
   required check would block every automatic merge). Add yourself to the bypass list.
6. **General > Danger Zone > Change visibility:** make the repository public.

## DNS on Cloudflare (free), so the site and the API share countwiki.com

7. Add `countwiki.com` to a free Cloudflare account and change the nameservers at your registrar to
   the two Cloudflare gives you (it can take up to a day; usually minutes).
8. In Cloudflare DNS, add for the site (all **DNS only**, the grey cloud, so GitHub can issue the
   certificate):
   - `countwiki.com` A records `185.199.108.153`, `185.199.109.153`, `185.199.110.153`, `185.199.111.153`;
   - `countwiki.com` AAAA records `2606:50c0:8000::153`, `2606:50c0:8001::153`, `2606:50c0:8002::153`, `2606:50c0:8003::153`;
   - `www` CNAME `yoheinakajima.github.io`.
9. **GitHub Settings > Pages:** Source "GitHub Actions"; custom domain `countwiki.com`; once the
   certificate is issued, tick "Enforce HTTPS".
10. **Actions > Build & Deploy CountWiki > Run workflow**, then open https://countwiki.com.

## The submissions API (api.countwiki.com)

11. Create a fine-grained GitHub token: only the `countdb` repository, Issues read and write, nothing
    else (AGENT_SUBMISSIONS.md, "Creating the fine-grained token").
12. In `worker/`: `npx wrangler login`; `npx wrangler kv namespace create STATE` and paste the id into
    `wrangler.toml`; `npx wrangler secret put GITHUB_TOKEN`; `npm test && npm run deploy`. The route
    `api.countwiki.com` uses a Workers custom domain, which creates its own DNS record.
13. Smoke test with the curl examples in AGENT_SUBMISSIONS.md, then close the test issue it opens.

## After launch

Nothing needs watching. Data contributions are checked and merged automatically, and code changes
wait for a maintainer. One issue labelled `nightly-failure` opens if the nightly full check fails, and
a weekly summary issue arrives on Mondays. The label `hold` on any pull request or issue stops the
automation for it.
