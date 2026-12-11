"""Repository loader for CountDB registries, policies, schemas, and append-only ledger."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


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
        return [
            obs for obs_id, obs in self.observations.items()
            if obs_id not in self.superseded_by
        ]


def iter_data_files(directory: Path) -> list[Path]:
    if not directory.exists():
        return []
    files: list[Path] = []
    for ext in ("*.json", "*.yaml", "*.yml"):
        files.extend(directory.rglob(ext))
    return sorted(files)


def load_repository(root: Path | str | None = None) -> RepositoryState:
    repo_root = Path(root) if root is not None else Path.cwd()
    policy = load_structured_file(repo_root / "policy" / "scoring_policy.json")

    schemas: dict[str, dict[str, Any]] = {}
    for sp in iter_data_files(repo_root / "schemas"):
        schemas[sp.name.split(".")[0]] = load_structured_file(sp)

    state = RepositoryState(root=repo_root, policy=policy, schemas=schemas)

    for fp in iter_data_files(repo_root / "data" / "regions"):
        items = load_structured_file(fp)
        state.raw_files.append(("region_list", fp, items))
        for item in items:
            rid = item["id"]
            if rid in state.regions:
                state.duplicate_ids.append(f"region:{rid} in {fp}")
            state.regions[rid] = item

    for fp in iter_data_files(repo_root / "data" / "entities"):
        items = load_structured_file(fp)
        state.raw_files.append(("entity_list", fp, items))
        for item in items:
            eid = item["id"]
            if eid in state.entities:
                state.duplicate_ids.append(f"entity:{eid} in {fp}")
            state.entities[eid] = item

    for fp in iter_data_files(repo_root / "data" / "sources"):
        items = load_structured_file(fp)
        state.raw_files.append(("source_list", fp, items))
        for item in items:
            sid = item["id"]
            if sid in state.sources:
                state.duplicate_ids.append(f"source:{sid} in {fp}")
            state.sources[sid] = item

    seen_cs: set[str] = set()
    for fp in iter_data_files(repo_root / "ledger"):
        cs = load_structured_file(fp)
        state.raw_files.append(("changeset", fp, cs))
        cs_id = cs["changeset_id"]
        if cs_id in seen_cs:
            state.duplicate_ids.append(f"changeset:{cs_id} in {fp}")
        seen_cs.add(cs_id)
        cs_copy = dict(cs)
        cs_copy["_file"] = str(fp.relative_to(repo_root))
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

        for obs in cs.get("observations", []):
            oid = obs["id"]
            if oid in state.observations:
                state.duplicate_ids.append(f"observation:{oid} in {fp}")
            enriched = dict(obs)
            enriched["_changeset_id"] = cs_id
            enriched["_contributor"] = cs.get("contributor", {})
            enriched["_ledger_file"] = str(fp.relative_to(repo_root))
            state.observations[oid] = enriched
            sup = obs.get("supersedes_observation_id")
            if sup:
                state.superseded_by[sup] = oid

    return state
