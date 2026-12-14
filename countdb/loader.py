"""Repository loader for the countdb (CountWiki) registries, policies, schemas, and append-only ledger."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from countdb import licences

# The licence overlay lives beside the source lists but is not one (countdb/licences.py).
LICENCES_FILES = (licences.OVERLAY_PATH.name, licences.PUBLIC_FILTER_PATH.name)


def load_structured_file(path: Path) -> Any:
    """Load JSON natively, or YAML if PyYAML is installed."""
    text = path.read_text(encoding="utf-8")
    if path.suffix == ".json":
        return json.loads(text)
    if path.suffix in {".yaml", ".yml"}:
        try:
            import yaml  # type: ignore
        except ImportError as exc:
            raise RuntimeError(f"PyYAML is required to load {path}, or use .json format.") from exc
        return yaml.safe_load(text)
    raise ValueError(f"Unsupported structured file extension: {path}")


def dump_json_compact(obj: Any, f: Any, depth: int = 2) -> None:
    """Writes the same bytes as json.dumps(obj, separators=(",", ":"), ensure_ascii=False), one
    piece at a time down to `depth` levels, so a gigabyte output never sits in memory as one
    string and each piece still goes through the fast C encoder."""
    t = type(obj)
    if depth > 0 and t is dict and obj and all(type(k) is str for k in obj):
        f.write("{")
        for i, (k, v) in enumerate(obj.items()):
            f.write(("," if i else "") + json.dumps(k, ensure_ascii=False) + ":")
            dump_json_compact(v, f, depth - 1)
        f.write("}")
    elif depth > 0 and t is list and obj:
        f.write("[")
        for i, v in enumerate(obj):
            if i:
                f.write(",")
            dump_json_compact(v, f, depth - 1)
        f.write("]")
    else:
        f.write(json.dumps(obj, separators=(",", ":"), ensure_ascii=False))


def canonical_breakdown_key(breakdown: dict[str, str] | None) -> str:
    if not breakdown:
        return ""
    return "&".join(f"{k}={breakdown[k]}" for k in sorted(breakdown))


def parse_breakdown_key(key: str) -> dict[str, str]:
    if not key:
        return {}
    out: dict[str, str] = {}
    for part in key.split("&"):
        k, v = part.split("=", 1)
        out[k] = v
    return out


@dataclass
class RepositoryState:
    root: Path
    policy: dict[str, Any]
    schemas: dict[str, dict[str, Any]]
    regions: dict[str, dict[str, Any]] = field(default_factory=dict)
    entities: dict[str, dict[str, Any]] = field(default_factory=dict)
    sources: dict[str, dict[str, Any]] = field(default_factory=dict)
    changesets: list[dict[str, Any]] = field(default_factory=list)
    observations: dict[str, dict[str, Any]] = field(default_factory=dict)
    superseded_by: dict[str, str] = field(default_factory=dict)
    raw_files: list[tuple[str, Path, Any]] = field(default_factory=list)
    duplicate_ids: list[str] = field(default_factory=list)
    raw_changesets_kept: bool = True
    # True when the quote, locator, link and coverage notes of each observation were left in the
    # ledger files (load_repository(lazy_texts=True)); load_texts reads them back.
    lazy_texts: bool = False
    # Observations passed to load_repository's on_observation instead of being kept: their ids
    # (for supersedes checks) and how many there were.
    streamed_ids: set[str] = field(default_factory=set)
    # Sense-check reviews (data/reviews/), by observation id, and the observations they withdraw.
    reviews: dict[str, dict[str, Any]] = field(default_factory=dict)
    withdrawn: set[str] = field(default_factory=set)
    # True when load_repository(keep_observations=...) read only some changesets' observations, so
    # a review of an observation that was not read is not an error.
    observations_filtered: bool = False
    # Pairs of kinds that count the same sort of thing from different sources (data/comparisons.json):
    # each {"things": [a, b], "note": how they differ}. Each kind's page names the other.
    comparisons: list[dict[str, Any]] = field(default_factory=list)

    def children_of(self, region_id: str) -> list[str]:
        return sorted(
            r_id for r_id, r in self.regions.items() if r.get("parent_id") == region_id
        )

    def descendants_of(self, region_id: str, include_self: bool = True) -> list[str]:
        result: list[str] = [region_id] if include_self else []
        queue = list(self.children_of(region_id))
        seen = set(result)
        while queue:
            curr = queue.pop(0)
            if curr in seen:
                continue
            seen.add(curr)
            result.append(curr)
            queue.extend(self.children_of(curr))
        return result

    def ancestors_of(self, region_id: str) -> list[str]:
        anc: list[str] = []
        seen: set[str] = {region_id}
        curr = self.regions.get(region_id, {}).get("parent_id")
        while curr and curr not in seen:
            anc.append(curr)
            seen.add(curr)
            curr = self.regions.get(curr, {}).get("parent_id")
        return anc

    def partition_members(self, parent_id: str, group: str) -> list[str]:
        members: list[str] = []
        for r_id, r in self.regions.items():
            for m in r.get("partition_memberships", []):
                if m.get("parent_id") == parent_id and m.get("group") == group:
                    members.append(r_id)
                    break
        return sorted(members)

    def active_observations(self) -> list[dict[str, Any]]:
        """The observations reconciliation uses: not superseded, and not withdrawn by a review."""
        return [
            obs for obs_id, obs in self.observations.items()
            if obs_id not in self.superseded_by and obs_id not in self.withdrawn
        ]


# Verdicts of a sense-check review (data/reviews/, see countdb/sense.py), and whether each withdraws
# the figure from reconciliation. The ledger stays append-only: a withdrawn figure is still there,
# and still validated, but never shown, summed or used to infer another.
REVIEW_VERDICTS: dict[str, bool] = {
    "real": False,             # checked: unusual but right
    "definition": False,       # right, but the source counts something narrower or wider here
    "source_error": True,      # the publisher's figure is wrong (a unit slip, a typo)
    "ingestion_error": True,   # we read the wrong cell, column or table
}


def iter_data_files(directory: Path) -> list[Path]:
    if not directory.exists():
        return []
    files: list[Path] = []
    for ext in ("*.json", "*.yaml", "*.yml"):
        files.extend(directory.rglob(ext))
    return sorted(files)


# Keys whose values are (nearly) unique per observation: not worth a slot in the shared-string table.
_UNIQUE_KEYS = frozenset({"id", "verbatim_excerpt"})
# Small nested records that many observations share verbatim (same source, year and method).
_SHARED_RECORDS = ("clocks", "uncertainty", "breakdown", "methodology")


def _leave_texts(obs: dict[str, Any]) -> None:
    """Drops the texts an observation carries only to be quoted (the citation's quote, locator and
    link, the method's coverage notes), keeping what scoring asks of them. Validation never reads
    them and the site shows them for the headline figure of each cell only; kept on four million
    observations they were about 40% of the memory a build needs."""
    cit = obs.get("citation")
    if type(cit) is dict:
        quote = cit.get("verbatim_excerpt", "")
        if type(quote) is str:
            # compute_verifiability_points only asks whether the quote has 10 or 20 characters.
            cit["_quote_len"] = min(len(quote), 20)
            cit.pop("verbatim_excerpt", None)
        cit["_has_locator"] = bool(cit.get("locator"))
        cit.pop("locator", None)
        cit.pop("direct_url", None)
    meth = obs.get("methodology")
    if type(meth) is dict:
        meth.pop("coverage_notes", None)


def load_texts(root: Path | str, wanted: dict[str, set[str]]) -> dict[str, tuple[Any, Any, Any, Any]]:
    """Reads back the texts load_repository(lazy_texts=True) left in the ledger. wanted maps a
    ledger file (an observation's _ledger_file) to the ids wanted from it; returns {id: (quote,
    locator, link, coverage notes)}, each None when the observation has none. As in
    load_repository, a later copy of an id in the same file wins."""
    root = Path(root)
    table: dict[str, str] = {}
    out: dict[str, tuple[Any, Any, Any, Any]] = {}
    for rel in sorted(wanted):
        ids = wanted[rel]
        for obs in load_structured_file(root / rel).get("observations", []):
            oid = obs.get("id")
            if oid not in ids:
                continue
            cit = obs.get("citation") or {}
            meth = obs.get("methodology") or {}
            texts = (cit.get("verbatim_excerpt"), cit.get("locator"), cit.get("direct_url"), meth.get("coverage_notes"))
            out[oid] = tuple(table.setdefault(t, t) if type(t) is str else t for t in texts)  # type: ignore[assignment]
    return out


def _share_strings(d: dict[str, Any], table: dict[str, str]) -> None:
    """Replaces repeated string values with one shared object. At a million observations the
    same dates, source ids and method notes otherwise cost gigabytes as separate copies."""
    for k, v in d.items():
        t = type(v)
        if t is str:
            if k not in _UNIQUE_KEYS and len(v) <= 400:
                d[k] = table.setdefault(v, v)
        elif t is dict:
            _share_strings(v, table)
        elif t is list and v and type(v[0]) is str:
            d[k] = [table.setdefault(x, x) if type(x) is str else x for x in v]


def load_repository(
    root: Path | str | None = None,
    keep_raw: bool = True,
    check_file: Callable[[str, Path, Any], None] | None = None,
    keep_observations: Callable[[str], bool] | None = None,
    lazy_texts: bool = False,
    on_observation: Callable[[RepositoryState, dict[str, Any]], None] | None = None,
) -> RepositoryState:
    """keep_raw=True keeps every file's raw payload so validate_repository can schema-check it
    afterwards. With keep_raw=False observations are enriched in place (no second copy) and
    identical small nested records are shared, which nothing edits in place. check_file, if given,
    is called as check_file(kind, path, payload) for every data file right after it is read and
    before anything is changed, so `validate` can schema-check the ledger without keeping it.
    keep_observations(relative ledger path), if given, picks the changesets whose observations
    are loaded; the regions, entities and sources of every changeset are registered either way
    (the tests use this to run on a few seed changesets with today's registries).
    lazy_texts=True (only with keep_raw=False) leaves each observation's quote, locator, link and
    coverage notes in the ledger files (see _leave_texts); load_texts reads them back.
    on_observation(state, obs), if given, is called for each observation instead of keeping it, so
    `validate` can check a ledger of any size: only the ids are kept (state.streamed_ids), and the
    registries an observation refers to may still be completed by a later changeset."""
    if lazy_texts and keep_raw:
        raise ValueError("lazy_texts needs keep_raw=False: the raw changesets would keep every text anyway")
    repo_root = Path(root) if root is not None else Path.cwd()
    policy = load_structured_file(repo_root / "policy" / "scoring_policy.json")

    schemas: dict[str, dict[str, Any]] = {}
    for sp in iter_data_files(repo_root / "schemas"):
        schemas[sp.name.split(".")[0]] = load_structured_file(sp)

    state = RepositoryState(root=repo_root, policy=policy, schemas=schemas, raw_changesets_kept=keep_raw,
                            lazy_texts=lazy_texts, observations_filtered=keep_observations is not None)
    strings: dict[str, str] = {}
    records: dict[tuple, dict[str, Any]] = {}
    # Without its texts a citation is the source plus two small facts, which most observations of
    # one source share.
    shared_records = _SHARED_RECORDS + ("citation",) if lazy_texts else _SHARED_RECORDS

    for fp in iter_data_files(repo_root / "data" / "regions"):
        items = load_structured_file(fp)
        if check_file:
            check_file("region_list", fp, items)
        state.raw_files.append(("region_list", fp, items))
        for item in items:
            rid = item["id"]
            if rid in state.regions:
                state.duplicate_ids.append(f"region:{rid} in {fp}")
            state.regions[rid] = item

    for fp in iter_data_files(repo_root / "data" / "entities"):
        items = load_structured_file(fp)
        if check_file:
            check_file("entity_list", fp, items)
        state.raw_files.append(("entity_list", fp, items))
        for item in items:
            eid = item["id"]
            if eid in state.entities:
                state.duplicate_ids.append(f"entity:{eid} in {fp}")
            state.entities[eid] = item

    for fp in iter_data_files(repo_root / "data" / "sources"):
        if fp.name in LICENCES_FILES:  # the licence overlay and public filter (countdb/licences.py), not lists of sources
            continue
        items = load_structured_file(fp)
        if check_file:
            check_file("source_list", fp, items)
        state.raw_files.append(("source_list", fp, items))
        for item in items:
            sid = item["id"]
            if sid in state.sources:
                state.duplicate_ids.append(f"source:{sid} in {fp}")
            state.sources[sid] = item

    for fp in iter_data_files(repo_root / "data" / "reviews"):
        items = load_structured_file(fp)
        if check_file:
            check_file("review_list", fp, items)
        state.raw_files.append(("review_list", fp, items))
        for item in items:
            for oid in item.get("observation_ids") or []:
                if oid in state.reviews:
                    state.duplicate_ids.append(f"review:{oid} in {fp}")
                state.reviews[oid] = item
                if REVIEW_VERDICTS.get(item.get("verdict"), False):
                    state.withdrawn.add(oid)

    comparisons_fp = repo_root / "data" / "comparisons.json"
    if comparisons_fp.exists():
        items = load_structured_file(comparisons_fp)
        if check_file:
            check_file("comparison_list", comparisons_fp, items)
        state.raw_files.append(("comparison_list", comparisons_fp, items))
        state.comparisons = list(items)

    seen_cs: set[str] = set()
    for fp in iter_data_files(repo_root / "ledger"):
        cs = load_structured_file(fp)
        if check_file:
            check_file("changeset", fp, cs)
        rel_file = strings.setdefault(str(fp.relative_to(repo_root)), str(fp.relative_to(repo_root)))
        wanted = keep_observations is None or keep_observations(rel_file)
        if keep_raw and wanted:
            state.raw_files.append(("changeset", fp, cs))
        cs_id = cs["changeset_id"]
        if cs_id in seen_cs:
            state.duplicate_ids.append(f"changeset:{cs_id} in {fp}")
        seen_cs.add(cs_id)
        if wanted:
            cs_copy = {k: v for k, v in cs.items() if k != "observations"}
            cs_copy["_file"] = rel_file
            state.changesets.append(cs_copy)

        for r in cs.get("regions", []):
            if r["id"] in state.regions:
                state.duplicate_ids.append(f"region:{r['id']} in {fp}")
            state.regions[r["id"]] = r

        for e in cs.get("entities", []):
            if e["id"] in state.entities:
                state.duplicate_ids.append(f"entity:{e['id']} in {fp}")
            state.entities[e["id"]] = e

        for s in cs.get("sources", []):
            if s["id"] in state.sources:
                state.duplicate_ids.append(f"source:{s['id']} in {fp}")
            state.sources[s["id"]] = s

        contributor = cs.get("contributor", {})
        for obs in (cs.get("observations", []) if wanted else ()):
            oid = obs["id"]
            if on_observation is not None:
                if oid in state.streamed_ids:
                    state.duplicate_ids.append(f"observation:{oid} in {fp}")
                state.streamed_ids.add(oid)
                on_observation(state, obs)
                continue
            if oid in state.observations:
                state.duplicate_ids.append(f"observation:{oid} in {fp}")
            enriched = dict(obs) if keep_raw else obs
            if lazy_texts:
                _leave_texts(enriched)
            _share_strings(enriched, strings)
            if not keep_raw:
                for key in shared_records:
                    sub = enriched.get(key)
                    if type(sub) is dict:
                        try:
                            # Types too: 1 == 1.0 == True, but they print differently in the outputs.
                            sig = (key, tuple((k, v.__class__, v) for k, v in sub.items()))
                            enriched[key] = records.setdefault(sig, sub)
                        except TypeError:  # an unhashable value (nested list or dict): keep its own copy
                            pass
            enriched["_changeset_id"] = cs_id
            enriched["_contributor"] = contributor
            enriched["_ledger_file"] = rel_file
            state.observations[oid] = enriched
            sup = obs.get("supersedes_observation_id")
            if sup:
                state.superseded_by[sup] = oid

    # Terms of sources whose ledger record has none (countdb/licences.py); the ledger is not touched.
    overlay_path = repo_root / licences.OVERLAY_PATH
    if overlay_path.exists():
        licences.apply_overlay(state.sources, load_structured_file(overlay_path))

    return state
