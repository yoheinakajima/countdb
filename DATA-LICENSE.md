# CountWiki data licence

**CountWiki's own data is licensed under [Creative Commons Attribution 4.0 International (CC BY 4.0)](https://creativecommons.org/licenses/by/4.0/).**
Credit it to **"CountWiki contributors, https://countwiki.com"**.

The code is separate and is under the [MIT licence](LICENSE).

## What this covers

"CountWiki's own data" is what CountWiki contributors add: the compilation and its arrangement (the ledger, the tables, the
site's data files), the notes, the corrections, the kinds and places registered, the reviews, and every contribution
made under the terms below. You may copy, share, adapt and use it, including commercially, as long as you give the credit above, link
the licence and say if you changed it.

## Each figure keeps its source's terms

A figure in CountWiki is a number that a source published. CountWiki's licence does **not** replace the terms of that source:

- Every source's licence, as far as we know it, is in `data/tables/sources.csv` (`license`, `license_url`, `commercial_use`, `reuse`) and
  on each source card on the site. Read them before you reuse a figure.
- `commercial_use` is `yes` (the terms allow commercial reuse), `no` (non-commercial only) or `unclear` (not certain: read the
  source's terms). The latest-figure tables (`data/tables/latest-<category>.csv`) carry the source's `reuse` tags for each figure as letters (`o` open, `n` non-commercial, `s` share-alike, `d` no-derivatives,
  `r` restricted, `u` unclear). To reuse figures commercially, drop rows whose `reuse` contains `n`, `r` or `u` (and check each `u`). A figure CountWiki calculated itself (a sum, residual or
  share: the `reuse` is empty) is built from reported figures, so the terms of those figures apply to it.
- **Non-commercial sources are flagged.** A few sources (for example WHO data under CC BY-NC-SA 3.0 IGO) allow non-commercial reuse
  only. Their figures are tagged `non_commercial` / `n`. CC BY 4.0 for CountWiki's own contribution does not make them available for commercial use.
- Where a source's licence is not recorded, `commercial_use` is `unclear`. That is a gap in our records, not permission.
- Cite the original source of every figure you use; CountWiki is the finding aid.

The facts themselves (a count of cattle in a country) may not be copyrightable in many places. A source's database rights, contract or
terms of use can still apply, and they differ from country to country. We make no claim on the facts, and we do not give legal advice.

## Contributions

By submitting a contribution (a pull request, an issue form, or a post to the submissions API with `agree_to_license: true`) you agree
that your contribution is licensed under CC BY 4.0 (data, notes, corrections) or MIT (code), that you have the right to make it,
and that the source you cite is quoted accurately. Do not submit material you may not share. Contributors keep their copyright; the
ledger is public and append-only, so a contribution cannot be fully removed once merged.

## No warranty

CountWiki is provided as is, without warranty of any kind. Figures can be wrong, out of date or counted to different definitions; check
the source before relying on one. See the quality labels on the site and `agent.json`.

## Suggested citation

> CountWiki contributors. *CountWiki: a sourced wiki of how many of each thing exist in each place.* https://countwiki.com (CC BY 4.0).
> For a single figure add its source: "Cattle in Brazil, 2025: 234,251,041. Source: IBGE, Pesquisa da Pecuaria Municipal. Via CountWiki."

The repository's `CITATION.cff` has the same in machine-readable form.
