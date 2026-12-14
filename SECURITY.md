# Security policy

## Reporting a vulnerability

Please report security problems **privately** through GitHub security advisories: open the repository's **Security** tab and choose
**Report a vulnerability** (https://github.com/yoheinakajima/countdb/security/advisories/new). Do not open a public issue or pull
request for a vulnerability, and do not post details anywhere public until a fix is out.

Include what you found, where (a file, an address, a request), how to reproduce it, and what it could let someone do. You will get a
reply through the advisory thread.

## What counts

- The code in this repository (`countdb/`, `scripts/`, `site/`, the workflows in `.github/`) and the submissions API at
  `https://api.countwiki.com/v1/submissions`: injection, script injection through data shown on the site, bypassing the checks that
  guard automatic merging, leaked secrets, abuse of the API.
- Data accuracy problems are not security problems: use the "wrong figure" issue form instead.

## What we do

CountWiki is maintained by volunteers. We aim to acknowledge a report within a few days, fix confirmed problems as quickly as we can,
and credit reporters who want it. Only the latest version on `main` (and the live site) is supported.

## Secrets

Never put tokens, API keys or personal data in an issue, pull request or submission. If you find a secret committed to the
repository, report it as above so it can be rotated.
