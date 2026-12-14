"""Command-line interface for CountDB validation, embeddings, reconciliation, planning, and queries."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from countdb.build_site import build_site_bundle
from countdb.embed import build_entity_embeddings, search_entities
from countdb.loader import load_repository, load_texts
from countdb.planner import generate_frontier
from countdb.query import query_cells
from countdb.reconcile import reconcile_repository
from countdb.sense import check_sense
from countdb.validate import ObservationChecker, SchemaChecker, validate_repository


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="countdb", description="CountDB CLI")
    p.add_argument("--root", default=".", help="Path to CountDB repository root")
    p.add_argument("--as-of", default=None, help="Reference ISO date (YYYY-MM-DD) for staleness scoring")
    sub = p.add_subparsers(dest="cmd", required=True)

    sp_val = sub.add_parser("validate", help="Validate schemas, region DAG, breakdowns, and Three Clocks")
    sp_val.add_argument("--fast", action="store_true",
                        help="Check only the given (or changed) ledger files against the full registries "
                             "and an id-only scan of the ledger (the contribution pull request check)")
    sp_val.add_argument("files", nargs="*", help="With --fast: the ledger files to check")
    sp_val.add_argument("--base", default=None, help="With --fast: check the ledger files changed since this git ref")
    sp_val.add_argument("--json", dest="json_out", default=None, help="With --fast: write the result to this file")
    sp_val.add_argument("--github", action="store_true", help="With --fast: GitHub annotations and job summary")
    sp_val.add_argument("--no-sense", action="store_true", help="With --fast: skip the sense check")
    sp_val.add_argument("--workers", type=int, default=None, help="With --fast: ledger scan processes")

    # The contribution pipeline (docs/MODERATION.md). None of these loads the whole ledger.
    from countdb import fastcheck, ghops, intake, quotes, review
    fastcheck.build_parser(sub.add_parser("fastcheck", help="Fast check of changed ledger files (validate --fast)"))
    quotes.build_parser(sub.add_parser("quotes", help="Check that each new observation's quote appears at its source"))
    intake.build_parser(sub.add_parser("intake", help="Turn a submission issue into a proposed changeset"))
    review.build_parser(sub.add_parser("review", help="The pull request gate: classify, plan, extract, decide"))
    ghops.build_parser(sub.add_parser("ops", help="Labels, nightly failure issue, weekly summary, review retries"))
    sub.add_parser("embed", help="Build 128-dim entity embedding index in derived/embeddings/entities.json")
    sub.add_parser("reconcile", help="Run scoring, rollups, residuals, proxy inference, and conflict checks")
    sub.add_parser("plan", help="Generate ranked agent fill queue in queue/frontier.jsonl")
    p_site = sub.add_parser("build-site", help="Run full pipeline and write the atlas data files to site/data/")
    p_site.add_argument("--no-derived", action="store_true",
                        help="Write only site/data, not derived/ or queue/ (CI keeps only the site)")

    sp_sense = sub.add_parser("sense", help="Flag figures far from what the rest of the ledger leads one to expect")
    sp_sense.add_argument("--changeset", action="append", default=[], metavar="FILE",
                          help="Report only flags involving this ledger file (repeatable), e.g. a new batch")
    sp_sense.add_argument("--all", action="store_true", help="Also list reviewed flags")
    sp_sense.add_argument("--limit", type=int, default=50, help="Flags to print (default 50; 0 for all)")
    sp_sense.add_argument("--json", action="store_true", dest="as_json", help="Print the report as JSON")
    sp_sense.add_argument("--fail-on-open", action="store_true", help="Exit 1 when any listed flag is open")

    sp_get = sub.add_parser("get", help="One figure and its source, read from the built site (fast; no ledger load)")
    sp_get.add_argument("thing", help="Thing id, page address, name or alias (animal.cattle, cattle, cows)")
    sp_get.add_argument("place", nargs="?", default=None,
                        help="Place id, page address, name or ISO code (iso:BR, brazil, BR); default Earth")
    sp_get.add_argument("--breakdown", default="", help="A part instead of the total, e.g. sex=female")
    sp_get.add_argument("--site", default=None, help="The built site folder (default <root>/site)")
    sp_get.add_argument("--json", action="store_true", dest="as_json", help="Print the figure as JSON")

    sp_search = sub.add_parser("search", help="Semantic + lexical search across countable entities")
    sp_search.add_argument("query", help="Natural-language query (e.g., 'puppies', 'skyscrapers')")
    sp_search.add_argument("--top-k", type=int, default=5)

    sp_q = sub.add_parser("query", help="Filter reconciled counts across region, entity, score, and clocks")
    sp_q.add_argument("--region", default=None)
    sp_q.add_argument("--descendants", action="store_true")
    sp_q.add_argument("--level", default=None)
    sp_q.add_argument("--entity", default=None)
    sp_q.add_argument("--search", default=None)
    sp_q.add_argument("--category", default=None)
    sp_q.add_argument("--breakdown", action="append", default=[], help="Filter dim=bucket (repeatable)")
    sp_q.add_argument("--totals-only", action="store_true")
    sp_q.add_argument("--min-score", type=float, default=0.0)
    sp_q.add_argument("--score-mode", choices=["effective", "intrinsic"], default="effective")
    sp_q.add_argument("--authority-tier", action="append", default=[])
    sp_q.add_argument("--methodology", action="append", default=[])
    sp_q.add_argument("--primary-only", action="store_true")
    sp_q.add_argument("--direct-only", action="store_true")
    sp_q.add_argument("--no-inferred", action="store_true")
    sp_q.add_argument("--conflicts-only", action="store_true")
    sp_q.add_argument("--exclude-conflicts", action="store_true")
    sp_q.add_argument("--counted-after", default=None)
    sp_q.add_argument("--counted-before", default=None)
    sp_q.add_argument("--reported-after", default=None)
    sp_q.add_argument("--max-age-days", type=int, default=None)
    sp_q.add_argument("--exclude-stale", action="store_true")
    sp_q.add_argument("--json", action="store_true", dest="as_json")

    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.cmd == "get":
        # Reads the built site files only, never the ledger (countdb/lookup.py).
        from countdb.lookup import main as get_main
        return get_main(args)
    if args.cmd == "fastcheck" or (args.cmd == "validate" and args.fast):
        from countdb import fastcheck
        return fastcheck.main(args, root=args.root)
    if args.cmd in ("quotes", "intake", "review", "ops"):
        from countdb import ghops, intake, quotes, review
        mod = {"quotes": quotes, "intake": intake, "review": review, "ops": ghops}[args.cmd]
        return mod.main(args) if mod is ghops else mod.main(args, root=args.root)
    # Every command loads lean (see load_repository). validate checks each file and each observation
    # as it is read and keeps none of them; a site build that writes no derived/ files leaves the
    # quotes in the ledger and reads back only those the site shows.
    checker = SchemaChecker(Path(args.root)) if args.cmd == "validate" else None
    obs_checker = ObservationChecker() if args.cmd == "validate" else None
    lazy = (args.cmd == "build-site" and args.no_derived) or args.cmd == "sense"
    state = load_repository(Path(args.root), keep_raw=False, check_file=checker, lazy_texts=lazy,
                            on_observation=obs_checker)

    if args.cmd == "validate":
        report = validate_repository(state, schema_checker=checker, observation_checker=obs_checker)
        for w in report.warnings:
            print(f"[WARN] {w}")
        for e in report.errors:
            print(f"[ERROR] {e}", file=sys.stderr)
        print(
            f"Validation {'PASSED' if report.ok else 'FAILED'}: "
            f"{len(state.regions)} regions, {len(state.entities)} entities, "
            f"{len(state.sources)} sources, {len(state.streamed_ids)} observations, "
            f"{len(report.errors)} errors, {len(report.warnings)} warnings."
        )
        return 0 if report.ok else 1

    if args.cmd == "embed":
        idx = build_entity_embeddings(state, write_disk=True)
        print(f"Embedded {len(idx['entities'])} entities ({idx['dimensions']} dims) -> derived/embeddings/entities.json")
        return 0

    if args.cmd == "reconcile":
        res = reconcile_repository(state, as_of=args.as_of, write_disk=True)
        print(json.dumps(res["summary"], indent=2))
        return 0

    if args.cmd == "plan":
        res = generate_frontier(state, as_of=args.as_of, write_disk=True)
        print(json.dumps(res["summary"], indent=2))
        return 0

    if args.cmd == "build-site":
        bundle = build_site_bundle(state, as_of=args.as_of, write_derived=not args.no_derived)
        print(
            f"Built site bundle: {bundle['reconciled']['summary']['total_reconciled_cells']} cells, "
            f"{bundle['frontier']['summary']['total_tasks']} frontier tasks, "
            f"{sum(bundle['files'].values()) / 1e6:.1f} MB -> site/data/"
        )
        return 0

    if args.cmd == "sense":
        root = Path(args.root).resolve()
        files = []
        for f in args.changeset:
            fp = Path(f)
            fp = fp.resolve() if fp.is_absolute() or fp.exists() else (root / fp).resolve()
            files.append(str(fp.relative_to(root)) if fp.is_relative_to(root) else f)
        report = check_sense(state, only_files=files or None)
        shown = [f for f in report["flags"] if args.all or f["verdict"] is None]
        if args.limit:
            shown = shown[: args.limit]
        if args.as_json:
            print(json.dumps({"summary": report["summary"], "flags": shown}, indent=1, ensure_ascii=False))
        else:
            wanted: dict[str, set[str]] = {}
            for f in shown:
                oid = f["observation_id"] or f["observation_ids"][0]
                wanted.setdefault(state.observations[oid]["_ledger_file"], set()).add(oid)
            texts = load_texts(state.root, wanted)
            for f in shown:
                oid = f["observation_id"] or f["observation_ids"][0]
                exp = "" if f["expected"] is None else f" expected ~{f['expected']:,.0f}"
                print(f"{f['rule']:5} {f['score']:6.1f}  {f['region_id']}  {f['entity_id']}"
                      f"{' [' + f['breakdown'] + ']' if f['breakdown'] else ''}  {f['counted_at_end']}"
                      f"  {f['value']:,.6g}{exp}  ({f['source_id']})"
                      f"{'  reviewed: ' + f['verdict'] if f['verdict'] else ''}")
                print(f"        {oid}  quote: {(texts.get(oid, (None,))[0] or '')[:140]!r}")
            s = report["summary"]
            print(f"Sense check: {s['flags']} flags ({s['open']} open, {s['reviewed']} reviewed; "
                  f"{', '.join(f'{k} {v}' for k, v in s['by_rule'].items()) or 'none'}), "
                  f"{s['withdrawn_observations']} figures withdrawn by review.")
        opened = sum(1 for f in report["flags"] if f["verdict"] is None)
        return 1 if args.fail_on_open and opened else 0

    if args.cmd == "search":
        hits = search_entities(state, args.query, top_k=args.top_k)
        print(json.dumps(hits, indent=2))
        return 0

    if args.cmd == "query":
        b_filter: dict[str, str] = {}
        for item in args.breakdown:
            if "=" not in item:
                print(f"Invalid --breakdown '{item}', expected dim=bucket", file=sys.stderr)
                return 2
            k, v = item.split("=", 1)
            b_filter[k] = v

        rows = query_cells(
            state,
            as_of=args.as_of,
            region_id=args.region,
            include_descendants=args.descendants,
            level=args.level,
            entity_id=args.entity,
            search_query=args.search,
            category=args.category,
            breakdown_filter=b_filter or None,
            totals_only=args.totals_only,
            min_score=args.min_score,
            score_mode=args.score_mode,
            authority_tiers=args.authority_tier or None,
            methodologies=args.methodology or None,
            primary_only=args.primary_only,
            direct_only=args.direct_only,
            include_inferred=not args.no_inferred,
            conflicts_only=args.conflicts_only,
            exclude_conflicts=args.exclude_conflicts,
            counted_after=args.counted_after,
            counted_before=args.counted_before,
            reported_after=args.reported_after,
            max_age_days=args.max_age_days,
            exclude_stale=args.exclude_stale,
        )
        if args.as_json:
            print(json.dumps(rows, indent=2))
        else:
            for c in rows:
                b = c["best"]
                sc = b["score"]
                b_str = f" {c['breakdown']}" if c["breakdown"] else ""
                print(
                    f"{c['region_id']} | {c['entity_id']}{b_str} = {b['value']:,} {c['unit']} "
                    f"[{b['methodology']['type']} | score={sc['effective_score']} | counted={b['clocks']['counted_at_end']}]"
                )
        return 0

    return 1
