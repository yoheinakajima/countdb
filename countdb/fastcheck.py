"""Fast checks for contribution pull requests (`python -m countdb fastcheck`).

The full `countdb validate` reads and checks all 3.8 million observations (about 40 minutes and
1.6 GB in CI). A contribution adds one or a few ledger files, so this checks only those, but
against everything else:

- schema of each changed file (schemas/changeset.schema.json);
- region, thing and source references, breakdowns, methods and the three clocks, with the same rules
  and messages as `validate` (countdb/validate.py, validate_changed), against registries that hold
  every region, thing and source of data/ *and* of every changeset;
- the registry-level checks of `validate` (region tree, partitions, thing tree, sources,
  comparisons), which also cover regions, things and sources the changed files register;
- duplicate observation ids against the whole ledger, and that every supersedes_observation_id
  names an observation that exists. Both come from one pass over the ledger that keeps no
  observation: most files are only searched for their ids; a file is parsed only when it registers
  regions, things or sources, holds a superseded target, or holds figures the sense check needs;
- the sense check (countdb/sense.py) for the changed files, fitted on every figure of the things
  they touch plus every population total, which is all its rules read for those files, so its
  flags are the ones `countdb sense --changeset` reports on the whole ledger.

The pass over the ledger runs in parallel processes. It prints each step's time and the peak memory.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import resource
import subprocess
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any, Iterable

from countdb import licences
from countdb.loader import LICENCES_FILES, REVIEW_VERDICTS, RepositoryState, iter_data_files, load_structured_file
from countdb.sense import check_sense, settings as sense_settings
from countdb.validate import SchemaChecker, validate_changed

# A ledger changeset a contribution may add: ledger/YYYY/YYYY-MM-DD-<slug>.json, the year folder
# matching the date (every file in the ledger today follows it).
LEDGER_FILE_RE = re.compile(r"^ledger/(\d{4})/(\d{4})-\d{2}-\d{2}-[a-z0-9][a-z0-9-]*\.json$")

_ID_RE = re.compile(rb'"id"\s*:\s*"([^"\\]*)"')
_SUP_RE = re.compile(rb'"supersedes_observation_id"\s*:\s*"([^"\\]*)"')
_SUP_KEY = b'"supersedes_observation_id"'
_REGISTRY_KEYS = (b'"regions"', b'"entities"', b'"sources"')


def is_ledger_file(path: str) -> bool:
    m = LEDGER_FILE_RE.match(path)
    return bool(m) and m.group(1) == m.group(2)


def git_changes(root: Path, base: str) -> list[tuple[str, str]]:
    """(status, path) of every file that differs between the merge base of `base` and HEAD and HEAD
    (renames reported as a deletion and an addition)."""
    out = subprocess.run(
        ["git", "-C", str(root), "diff", "--name-status", "--no-renames", f"{base}...HEAD"],
        check=True, capture_output=True, text=True,
    ).stdout
    changes = []
    for line in out.splitlines():
        if not line.strip():
            continue
        status, _, path = line.partition("\t")
        changes.append((status.strip()[:1], path.strip()))
    return changes


def peak_memory_mb() -> dict[str, float]:
    """Peak resident memory of this process and of its finished children (the scan workers)."""
    scale = 1 / 1e6 if sys.platform == "darwin" else 1 / 1e3  # bytes on macOS, kilobytes on Linux
    return {
        "self": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * scale, 1),
        "children": round(resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss * scale, 1),
    }


# ---------------------------------------------------------------------------------------------
# The pass over the ledger (runs in worker processes)

_W: dict[str, Any] = {}


def _init_worker(root: str, wanted: Iterable[str], needle: bytes | None, sense_entities: Iterable[str],
                 pop_entity: str, keep_all_pop: bool) -> None:
    _W.clear()
    _W.update(
        root=Path(root),
        wanted=frozenset(wanted),
        wanted_b=frozenset(w.encode() for w in wanted),
        needle=re.compile(needle) if needle else None,
        sense_entities=frozenset(sense_entities),
        pop=pop_entity,
        keep_all_pop=keep_all_pop,
    )


def slim_observation(obs: dict[str, Any], rel: str) -> dict[str, Any]:
    """What the sense check reads of an observation (countdb/sense.py, check_sense)."""
    clocks = obs.get("clocks") if isinstance(obs.get("clocks"), dict) else {}
    meth = obs.get("methodology") if isinstance(obs.get("methodology"), dict) else {}
    cit = obs.get("citation") if isinstance(obs.get("citation"), dict) else {}
    return {
        "id": obs.get("id"),
        "region_id": obs.get("region_id"),
        "entity_id": obs.get("entity_id"),
        "breakdown": obs.get("breakdown") if isinstance(obs.get("breakdown"), dict) else {},
        "value": obs.get("value"),
        "clocks": {"counted_at_end": clocks.get("counted_at_end")},
        "methodology": {"type": meth.get("type")},
        "citation": {"source_id": cit.get("source_id")},
        "_ledger_file": rel,
    }


def target_summary(obs: dict[str, Any], rel: str) -> dict[str, Any]:
    """An observation a changed file supersedes, as the reviewer is shown it."""
    cit = obs.get("citation") or {}
    return {
        "id": obs.get("id"),
        "region_id": obs.get("region_id"),
        "entity_id": obs.get("entity_id"),
        "breakdown": obs.get("breakdown") or {},
        "value": obs.get("value"),
        "clocks": obs.get("clocks") or {},
        "methodology_type": (obs.get("methodology") or {}).get("type"),
        "source_id": cit.get("source_id"),
        "locator": cit.get("locator"),
        "verbatim_excerpt": (cit.get("verbatim_excerpt") or "")[:500],
        "direct_url": cit.get("direct_url"),
        "ledger_file": rel,
    }


def _scan_parsed(cs: Any, rel: str) -> dict[str, Any]:
    wanted = _W["wanted"]
    sense_entities = _W["sense_entities"]
    pop, keep_all_pop = _W["pop"], _W["keep_all_pop"]
    out: dict[str, Any] = {"rel": rel, "n": 0, "found": [], "superseded": [], "registries": None,
                           "obs": [], "targets": [], "parsed": True}
    if not isinstance(cs, dict):
        return out
    regs = {k: cs.get(k) for k in ("regions", "entities", "sources") if isinstance(cs.get(k), list) and cs.get(k)}
    if regs:
        out["registries"] = regs
    for obs in cs.get("observations") or []:
        if not isinstance(obs, dict):
            continue
        oid = obs.get("id")
        out["n"] += 1
        if oid in wanted:
            out["found"].append(oid)
            out["targets"].append(target_summary(obs, rel))
        sup = obs.get("supersedes_observation_id")
        if sup:
            out["superseded"].append(sup)
        eid = obs.get("entity_id")
        if eid in sense_entities or (eid == pop and (keep_all_pop or not obs.get("breakdown"))):
            out["obs"].append(slim_observation(obs, rel))
    return out


def scan_file(rel: str) -> dict[str, Any]:
    """Ids, superseded ids, registries and (when wanted) figures of one ledger file."""
    b = (_W["root"] / rel).read_bytes()
    needle = _W["needle"]
    if any(k in b for k in _REGISTRY_KEYS) or (needle is not None and needle.search(b)):
        return _scan_parsed(json.loads(b), rel)
    ids = _ID_RE.findall(b)
    found = sorted(i.decode() for i in _W["wanted_b"].intersection(ids))
    sup = [s.decode() for s in _SUP_RE.findall(b)] if _SUP_KEY in b else []
    return {"rel": rel, "n": len(ids), "found": found, "superseded": sup, "registries": None,
            "obs": [], "targets": [], "parsed": False}


def needle_pattern(entities: Iterable[str], ids: Iterable[str]) -> bytes | None:
    """One regex for the files worth parsing: those naming one of these things as an observation's
    entity_id, or holding one of these observation ids. One regex with a literal prefix is about
    twice as fast over the ledger as a substring search per needle."""
    parts = []
    ents = sorted(set(entities))
    if ents:
        parts.append(rb'"entity_id"\s*:\s*"(?:' + b"|".join(re.escape(e.encode()) for e in ents) + rb')"')
    obs = sorted(i for i in set(ids) if i.startswith("obs_"))
    if obs:
        parts.append(rb'"obs_(?:' + b"|".join(re.escape(i[4:].encode()) for i in obs) + rb')"')
    return b"|".join(parts) if parts else None


def ledger_files(root: Path) -> list[str]:
    return sorted(str(fp.relative_to(root)) for fp in iter_data_files(root / "ledger") if fp.suffix == ".json")


def scan_ledger(root: Path, rels: list[str], wanted: Iterable[str] = (), needle: bytes | None = None,
                entities: Iterable[str] = (), pop: str = "", keep_all_pop: bool = False,
                workers: int | None = None) -> list[dict[str, Any]]:
    """scan_file over these ledger files, in parallel processes when there are many."""
    init = (str(root), sorted(set(wanted)), needle, sorted(set(entities)), pop, keep_all_pop)
    n_workers = workers if workers is not None else min(8, os.cpu_count() or 1)
    if n_workers > 1 and len(rels) > 64:
        with ProcessPoolExecutor(max_workers=n_workers, initializer=_init_worker, initargs=init) as ex:
            return list(ex.map(scan_file, rels, chunksize=32))
    _init_worker(*init)
    return [scan_file(r) for r in rels]


def ledger_state(root: Path | str, wanted: Iterable[str] = (), entities: Iterable[str] = (),
                 workers: int | None = None) -> tuple[RepositoryState, list[dict[str, Any]]]:
    """Every region, thing and source (data/ and the changesets, in ledger order), plus the scan
    results: where the wanted observation ids are, and every figure of the given things. Used by
    the issue intake, which needs the registries before a changeset exists."""
    root = Path(root).resolve()
    state = load_registries(root)
    wanted = set(wanted)
    entities = set(entities)
    results = scan_ledger(root, ledger_files(root), wanted, needle_pattern(entities, wanted), entities, "", False, workers)
    dup: list[str] = []
    seen: dict[tuple[str, str], str] = {}
    for r in results:
        for kind, items in (r["registries"] or {}).items():
            _register(state, kind, items, r["rel"], False, dup, seen)
    return state, results


# ---------------------------------------------------------------------------------------------


def _register(state: RepositoryState, kind: str, items: Any, where: str, involved: bool,
              duplicates: list[str], seen_in: dict[tuple[str, str], str]) -> None:
    store = {"regions": state.regions, "entities": state.entities, "sources": state.sources}[kind]
    label = {"regions": "region", "entities": "entity", "sources": "source"}[kind]
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict) or not isinstance(item.get("id"), str):
            continue
        key = (label, item["id"])
        if item["id"] in store and (involved or seen_in.get(key, "").startswith("*")):
            duplicates.append(f"{label}:{item['id']} in {where}")
        store[item["id"]] = item
        seen_in[key] = ("*" if involved else "") + where


def load_registries(root: Path) -> RepositoryState:
    """Policy, regions, things, sources, reviews and comparisons of data/ (as load_repository reads
    them), without the ledger."""
    policy = load_structured_file(root / "policy" / "scoring_policy.json")
    state = RepositoryState(root=root, policy=policy, schemas={}, raw_changesets_kept=False,
                            observations_filtered=True)
    for kind, sub in (("regions", "regions"), ("entities", "entities"), ("sources", "sources")):
        store = getattr(state, kind)
        for fp in iter_data_files(root / "data" / sub):
            if kind == "sources" and fp.name in LICENCES_FILES:  # the licence overlay and public filter, not source lists
                continue
            for item in load_structured_file(fp):
                store[item["id"]] = item
    overlay_path = root / licences.OVERLAY_PATH
    if overlay_path.exists():
        licences.apply_overlay(state.sources, load_structured_file(overlay_path))
    for fp in iter_data_files(root / "data" / "reviews"):
        for item in load_structured_file(fp):
            for oid in item.get("observation_ids") or []:
                state.reviews[oid] = item
                if REVIEW_VERDICTS.get(item.get("verdict"), False):
                    state.withdrawn.add(oid)
    comparisons_fp = root / "data" / "comparisons.json"
    if comparisons_fp.exists():
        state.comparisons = list(load_structured_file(comparisons_fp))
    return state


def relevant_tokens(payloads: dict[str, Any], pr_obs: list[tuple[str, Any]]) -> set[str]:
    """Strings that tie a validation message to the change: its file paths and the quoted ids it
    registers or refers to."""
    tokens: set[str] = set(payloads)
    ids: set[str] = set()
    for payload in payloads.values():
        if isinstance(payload, dict):
            for k in ("regions", "entities", "sources"):
                ids.update(i["id"] for i in (payload.get(k) or []) if isinstance(i, dict) and isinstance(i.get("id"), str))
    for _, obs in pr_obs:
        if isinstance(obs, dict):
            for v in (obs.get("id"), obs.get("region_id"), obs.get("entity_id"), obs.get("supersedes_observation_id"),
                      (obs.get("citation") or {}).get("source_id") if isinstance(obs.get("citation"), dict) else None):
                if isinstance(v, str) and v:
                    ids.add(v)
    for i in ids:
        tokens.update((f"'{i}'", f":{i} ", f":{i}'", f"{i}:"))
    return tokens


def run_fastcheck(
    root: Path | str,
    changed: list[tuple[str, str]],
    sense: bool = True,
    workers: int | None = None,
    log: Any = None,
) -> dict[str, Any]:
    """changed: (status, path) pairs, as git_changes gives them. Only added or modified ledger
    files are checked; anything else is an error (the full `validate` covers it)."""
    root = Path(root).resolve()
    log = log or (lambda msg: print(msg, file=sys.stderr, flush=True))
    t_start = time.perf_counter()
    timings: dict[str, float] = {}
    errors: list[str] = []
    warnings: list[str] = []

    checked = sorted({p for s, p in changed if s in ("A", "M") and is_ledger_file(p)})
    for status, path in sorted(changed):
        if status in ("A", "M") and path in checked:
            continue
        if path.startswith("ledger/") and status == "D":
            errors.append(f"{path}: the ledger is append-only; a changeset cannot be deleted "
                          "(correct a figure with a new observation that sets supersedes_observation_id).")
        else:
            errors.append(f"{path} ({status}): the fast check covers added or changed ledger changesets "
                          "(ledger/YYYY/YYYY-MM-DD-<slug>.json) only; this change needs the full run.")

    # ---- the changed files ----
    t0 = time.perf_counter()
    state = load_registries(root)
    schema_checker = SchemaChecker(root)
    payloads: dict[str, Any] = {}
    for rel in checked:
        fp = root / rel
        try:
            payload = json.loads(fp.read_bytes())
        except (OSError, ValueError) as exc:
            errors.append(f"{rel}: not readable JSON ({exc}).")
            continue
        schema_checker("changeset", fp, payload)
        payloads[rel] = payload
    pr_obs: list[tuple[str, dict[str, Any]]] = []
    for rel, payload in payloads.items():
        for obs in (payload.get("observations") if isinstance(payload, dict) else None) or []:
            pr_obs.append((rel, obs))
    pr_ids: dict[str, list[str]] = {}
    targets_wanted: set[str] = set()
    touched: set[str] = set()
    for rel, obs in pr_obs:
        if not isinstance(obs, dict):
            continue
        if isinstance(obs.get("id"), str):
            pr_ids.setdefault(obs["id"], []).append(rel)
        if isinstance(obs.get("supersedes_observation_id"), str):
            targets_wanted.add(obs["supersedes_observation_id"])
        if isinstance(obs.get("entity_id"), str):
            touched.add(obs["entity_id"])
    timings["changed_files"] = round(time.perf_counter() - t0, 2)

    # ---- one pass over the rest of the ledger ----
    t0 = time.perf_counter()
    cfg = sense_settings(state)
    pop = cfg["population_entity"]
    sense_entities = touched if sense else set()
    wanted = set(pr_ids) | targets_wanted
    needle = needle_pattern(sense_entities | ({pop} if sense and touched else set()), targets_wanted - set(pr_ids))
    rels = ledger_files(root)
    others = [r for r in rels if r not in payloads]
    results = scan_ledger(root, others, wanted, needle, sense_entities, pop, pop in sense_entities, workers)
    timings["ledger_scan"] = round(time.perf_counter() - t0, 2)

    # ---- registries, ids and figures, in ledger order (as load_repository reads them) ----
    t0 = time.perf_counter()
    by_rel = {r["rel"]: r for r in results}
    duplicates: list[str] = []
    seen_in: dict[tuple[str, str], str] = {}
    found_in: dict[str, list[str]] = {}
    superseded: set[str] = set()
    sense_obs: dict[str, dict[str, Any]] = {}
    targets: dict[str, dict[str, Any]] = {}
    total_ids = 0
    parsed = 0
    for rel in rels:
        if rel in payloads:
            payload = payloads[rel]
            regs = payload if isinstance(payload, dict) else {}
            for kind in ("regions", "entities", "sources"):
                _register(state, kind, regs.get(kind), rel, True, duplicates, seen_in)
            for obs in (regs.get("observations") or []):
                if isinstance(obs, dict):
                    total_ids += 1
                    if obs.get("supersedes_observation_id"):
                        superseded.add(obs["supersedes_observation_id"])
                    if sense:
                        sense_obs[str(obs.get("id"))] = slim_observation(obs, rel)
            continue
        r = by_rel.get(rel)
        if r is None:
            continue
        total_ids += r["n"]
        parsed += r["parsed"]
        for kind, items in (r["registries"] or {}).items():
            _register(state, kind, items, rel, False, duplicates, seen_in)
        for oid in r["found"]:
            found_in.setdefault(oid, []).append(rel)
        superseded.update(r["superseded"])
        for t in r["targets"]:
            targets.setdefault(t["id"], t)
        for o in r["obs"]:
            sense_obs.setdefault(o["id"], o)
    for oid, files in sorted(pr_ids.items()):
        if len(files) > 1:
            duplicates.append(f"observation:{oid} in {files[1]} (also in {files[0]})")
        for other in found_in.get(oid, []):
            duplicates.append(f"observation:{oid} in {files[0]} (also in {other})")
    state.duplicate_ids = duplicates
    timings["registries"] = round(time.perf_counter() - t0, 2)

    # ---- validation (validate --fast) ----
    t0 = time.perf_counter()
    known_ids = set(pr_ids) | set(found_in)
    report = validate_changed(state, pr_obs, known_ids, schema_checker)
    errors.extend(report.errors)
    # validate_repository also reports on the registries as a whole; keep what concerns this change.
    tokens = relevant_tokens(payloads, pr_obs)
    ledger_wide_warnings = 0
    for w in report.warnings:
        if any(t in w for t in tokens):
            warnings.append(w)
        else:
            ledger_wide_warnings += 1
    corrections = []
    pr_superseders: dict[str, list[str]] = {}
    for rel, obs in pr_obs:
        if isinstance(obs, dict) and obs.get("supersedes_observation_id"):
            pr_superseders.setdefault(obs["supersedes_observation_id"], []).append(str(obs.get("id")))
    for rel, obs in pr_obs:
        if not (isinstance(obs, dict) and obs.get("supersedes_observation_id")):
            continue
        tid = obs["supersedes_observation_id"]
        target = targets.get(tid)
        if target is None and tid in pr_ids:
            target = next((target_summary(o, r) for r, o in pr_obs if isinstance(o, dict) and o.get("id") == tid), None)
        corrections.append({"id": obs.get("id"), "file": rel, "supersedes": tid, "target": target,
                            "correction_reason": obs.get("correction_reason")})
        if len(pr_superseders.get(tid, [])) > 1 and pr_superseders[tid][0] == obs.get("id"):
            warnings.append(f"{tid} is superseded by {len(pr_superseders[tid])} observations of this change.")
    timings["validate"] = round(time.perf_counter() - t0, 2)

    # ---- sense check ----
    sense_report: dict[str, Any] | None = None
    if sense and pr_obs:
        t0 = time.perf_counter()
        st = RepositoryState(root=root, policy=state.policy, schemas={}, regions=state.regions,
                             entities=state.entities, sources=state.sources, reviews=state.reviews,
                             withdrawn=state.withdrawn, observations=sense_obs, raw_changesets_kept=False)
        st.superseded_by = {sup: "" for sup in superseded}
        try:
            sense_report = check_sense(st, only_files=list(payloads))
        except (TypeError, ValueError, KeyError, ZeroDivisionError) as exc:
            # Malformed figures are already schema errors; the sense check is then skipped.
            warnings.append(f"sense check skipped: {exc!r}")
        timings["sense"] = round(time.perf_counter() - t0, 2)

    # ---- what the quote check and the reviewer need ----
    cited: dict[str, dict[str, Any]] = {}
    for rel, obs in pr_obs:
        sid = ((obs.get("citation") or {}) if isinstance(obs, dict) else {}).get("source_id")
        if isinstance(sid, str) and sid in state.sources and sid not in cited:
            s = state.sources[sid]
            cited[sid] = {k: s.get(k) for k in ("id", "title", "publisher", "url", "authority_tier",
                                                "is_primary", "license", "published_at")}
    # Regions, things and sources the changed files register (the reviewer looks harder at these).
    registers: dict[str, list[str]] = {"regions": [], "entities": [], "sources": []}
    for payload in payloads.values():
        if isinstance(payload, dict):
            for k in registers:
                registers[k] += sorted(i["id"] for i in (payload.get(k) or [])
                                       if isinstance(i, dict) and isinstance(i.get("id"), str))
    # Names of the places and things involved, for messages and the reviewer.
    names: dict[str, dict[str, Any]] = {"regions": {}, "entities": {}}
    for rel, obs in pr_obs:
        if not isinstance(obs, dict):
            continue
        rid, eid = obs.get("region_id"), obs.get("entity_id")
        if isinstance(rid, str) and rid in state.regions:
            names["regions"][rid] = state.regions[rid].get("name")
        if isinstance(eid, str) and eid in state.entities:
            e = state.entities[eid]
            names["entities"][eid] = {"name": e.get("name"), "unit": e.get("unit")}
    timings["total"] = round(time.perf_counter() - t_start, 2)
    files_out = []
    for status, path in sorted(changed):
        if path in payloads:
            p = payloads[path] if isinstance(payloads[path], dict) else {}
            obs_list = [o for o in (p.get("observations") or []) if isinstance(o, dict)]
            files_out.append({"path": path, "status": status, "changeset_id": p.get("changeset_id"),
                              "observations": len(obs_list),
                              "corrections": sum(1 for o in obs_list if o.get("supersedes_observation_id"))})
    open_flags = [f for f in (sense_report or {}).get("flags", []) if f.get("verdict") is None]
    result = {
        "ok": not errors,
        "mode": "fast",
        "files": files_out,
        "errors": errors,
        "warnings": warnings,
        "observations": sum(f["observations"] for f in files_out),
        "corrections": corrections,
        "registers": registers,
        "sources": cited,
        "names": names,
        "observation_ids": sorted(pr_ids),
        "ledger_wide_warnings": ledger_wide_warnings,
        "sense": None if sense_report is None else {
            "summary": sense_report["summary"], "open": len(open_flags), "flags": sense_report["flags"][:200]},
        "ledger": {"files": len(rels), "files_parsed": parsed, "observation_ids": total_ids,
                   "regions": len(state.regions), "entities": len(state.entities), "sources": len(state.sources)},
        "timings": timings,
        "peak_memory_mb": peak_memory_mb(),
    }
    log(f"Fast check {'PASSED' if result['ok'] else 'FAILED'}: {len(files_out)} changed ledger file(s), "
        f"{result['observations']} observations ({len(corrections)} corrections) against {len(rels)} ledger files, "
        f"{total_ids} observation ids, {len(state.regions)} regions, {len(state.entities)} things, "
        f"{len(state.sources)} sources; {len(errors)} errors, {len(warnings)} warnings, "
        f"{len(open_flags)} open sense flags.")
    log("Time: " + ", ".join(f"{k} {v:.1f}s" for k, v in timings.items())
        + f"; peak memory {result['peak_memory_mb']['self']:.0f} MB (scan workers {result['peak_memory_mb']['children']:.0f} MB each at most).")
    return result


def _gh_escape(s: str) -> str:
    return s.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def print_github_annotations(result: dict[str, Any]) -> None:
    """Errors and open sense flags as GitHub annotations, plus a job summary."""
    first = result["files"][0]["path"] if result["files"] else ""
    for e in result["errors"][:200]:
        f = next((x["path"] for x in result["files"] if x["path"] in e), first)
        print(f"::error file={f}::{_gh_escape(e)}")
    for flag in ((result.get("sense") or {}).get("flags") or [])[:200]:
        if flag.get("verdict") is not None:
            continue
        exp = "" if flag["expected"] is None else f", expected about {flag['expected']:,.0f}"
        ids = flag["observation_id"] or ", ".join(flag["observation_ids"])
        msg = (f"sense {flag['rule']}: {flag['region_id']} {flag['entity_id']} [{flag['breakdown']}] "
               f"{flag['counted_at_end']} = {flag['value']:,.6g}{exp} ({ids})")
        print(f"::warning file={flag['ledger_files'][0]}::{_gh_escape(msg)}")
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as fh:
            fh.write(summary_markdown(result))


def summary_markdown(result: dict[str, Any]) -> str:
    lines = [f"### Fast check: {'passed' if result['ok'] else 'failed'}", ""]
    lines.append(f"{result['observations']} observations in {len(result['files'])} file(s), "
                 f"{len(result['corrections'])} corrections; checked against {result['ledger']['files']} ledger files "
                 f"({result['ledger']['observation_ids']:,} observation ids).")
    lines.append("")
    lines.append("| step | seconds |")
    lines.append("|---|---|")
    for k, v in result["timings"].items():
        lines.append(f"| {k} | {v:.1f} |")
    lines.append(f"\nPeak memory: {result['peak_memory_mb']['self']:.0f} MB (scan workers {result['peak_memory_mb']['children']:.0f} MB).\n")
    if result["errors"]:
        lines.append("**Errors**\n")
        lines += [f"- {e}" for e in result["errors"][:100]]
    sense = result.get("sense")
    if sense:
        lines.append(f"\nSense check: {sense['open']} open flag(s) for these files.")
    return "\n".join(lines) + "\n"


def changes_from_args(root: Path, base: str | None, files: list[str]) -> list[tuple[str, str]]:
    if base:
        return git_changes(root, base)
    out = []
    for f in files:
        fp = Path(f)
        fp = fp.resolve() if fp.is_absolute() or fp.exists() else (root / fp).resolve()
        rel = str(fp.relative_to(root)) if fp.is_relative_to(root) else f
        out.append(("A" if fp.exists() else "D", rel))
    return out


def build_parser(p: argparse.ArgumentParser | None = None) -> argparse.ArgumentParser:
    p = p or argparse.ArgumentParser(prog="countdb fastcheck", description=__doc__.splitlines()[0])
    p.add_argument("files", nargs="*", help="Ledger files to check (default: what --base says changed)")
    p.add_argument("--base", default=None, help="Check what changed since the merge base with this commit-ish (e.g. origin/main, HEAD^1)")
    p.add_argument("--no-sense", action="store_true", help="Skip the sense check")
    p.add_argument("--workers", type=int, default=None, help="Processes for the ledger pass (default: CPUs, at most 8)")
    p.add_argument("--json", dest="json_out", default=None, help="Write the full result as JSON to this file")
    p.add_argument("--github", action="store_true", help="Print GitHub annotations and a job summary")
    return p


def main(args: argparse.Namespace, root: Path | str = ".") -> int:
    root = Path(root).resolve()
    changed = changes_from_args(root, args.base, args.files)
    if not changed:
        print("Fast check: no changed files.", file=sys.stderr)
        return 0
    result = run_fastcheck(root, changed, sense=not args.no_sense, workers=args.workers)
    for e in result["errors"]:
        print(f"[ERROR] {e}", file=sys.stderr)
    for w in result["warnings"]:
        print(f"[WARN] {w}")
    for flag in ((result.get("sense") or {}).get("flags") or [])[:50]:
        if flag.get("verdict") is None:
            exp = "" if flag["expected"] is None else f" expected ~{flag['expected']:,.0f}"
            print(f"[SENSE] {flag['rule']} {flag['region_id']} {flag['entity_id']}"
                  f"{' [' + flag['breakdown'] + ']' if flag['breakdown'] else ''} {flag['counted_at_end']} "
                  f"{flag['value']:,.6g}{exp} ({flag['observation_id'] or ', '.join(flag['observation_ids'])})")
    if args.json_out:
        Path(args.json_out).write_text(json.dumps(result, indent=1, ensure_ascii=False, default=str), encoding="utf-8")
    if args.github:
        print_github_annotations(result)
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main(build_parser().parse_args()))
