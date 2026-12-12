"""Schema, referential integrity, geographic DAG, breakdown, and Three-Clock validator."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from countdb.loader import RepositoryState


@dataclass
class ValidationReport:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return len(self.errors) == 0


def _parse_iso_date(val: str, ctx: str, errors: list[str]) -> date | None:
    try:
        return date.fromisoformat(val)
    except ValueError:
        errors.append(f"{ctx}: invalid calendar date '{val}' (expected YYYY-MM-DD)")
        return None


def _validate_with_jsonschema(state: RepositoryState, report: ValidationReport) -> None:
    try:
        from jsonschema import Draft202012Validator
    except ImportError:
        report.warnings.append("jsonschema package not installed; skipped JSON Schema pass.")
        return

    if not state.raw_changesets_kept:
        raise ValueError("validate needs the raw changesets: load the repository with keep_raw=True")
    validators = {
        name: Draft202012Validator(schema)
        for name, schema in state.schemas.items()
    }

    for kind, fp, payload in state.raw_files:
        rel = fp.relative_to(state.root)
        if kind == "region_list":
            v = validators.get("region")
            if v:
                for idx, item in enumerate(payload):
                    for err in v.iter_errors(item):
                        report.errors.append(f"{rel}[{idx}] schema error: {err.message}")
        elif kind == "entity_list":
            v = validators.get("entity")
            if v:
                for idx, item in enumerate(payload):
                    for err in v.iter_errors(item):
                        report.errors.append(f"{rel}[{idx}] schema error: {err.message}")
        elif kind == "source_list":
            v = validators.get("source")
            if v:
                for idx, item in enumerate(payload):
                    for err in v.iter_errors(item):
                        report.errors.append(f"{rel}[{idx}] schema error: {err.message}")
        elif kind == "changeset":
            v = validators.get("changeset")
            if v:
                for err in v.iter_errors(payload):
                    loc = ".".join(str(p) for p in err.path)
                    report.errors.append(f"{rel} ({loc}) schema error: {err.message}")


def validate_repository(state: RepositoryState) -> ValidationReport:
    report = ValidationReport()

    for dup in state.duplicate_ids:
        report.errors.append(f"Duplicate canonical ID: {dup}")

    _validate_with_jsonschema(state, report)

    if "earth" not in state.regions:
        report.errors.append("Missing required root global region 'earth'.")

    for rid, r in state.regions.items():
        pid = r.get("parent_id")
        if rid == "earth":
            if pid is not None:
                report.errors.append("Root region 'earth' must have parent_id = null.")
        else:
            if not pid:
                report.errors.append(f"Region '{rid}' must declare a non-null parent_id.")
            elif pid not in state.regions:
                report.errors.append(f"Region '{rid}' references unknown parent_id '{pid}'.")

        seen: set[str] = {rid}
        curr = pid
        while curr:
            if curr in seen:
                report.errors.append(f"Cycle detected in region hierarchy involving '{rid}'.")
                break
            seen.add(curr)
            curr = state.regions.get(curr, {}).get("parent_id")

        for m in r.get("partition_memberships", []):
            mparent = m["parent_id"]
            mgroup = m["group"]
            if mparent not in state.regions:
                report.errors.append(
                    f"Region '{rid}' partition_membership references unknown parent '{mparent}'."
                )
                continue
            declared = {
                cp["group"] for cp in state.regions[mparent].get("complete_partitions", [])
            }
            if mgroup not in declared:
                report.errors.append(
                    f"Region '{rid}' claims partition group '{mgroup}' under '{mparent}', "
                    f"which is not declared in '{mparent}.complete_partitions'."
                )

    for rid, r in state.regions.items():
        for cp in r.get("complete_partitions", []):
            grp = cp["group"]
            expected = cp["expected_count"]
            members = state.partition_members(rid, grp)
            if len(members) > expected:
                report.errors.append(
                    f"Region '{rid}' partition '{grp}' has {len(members)} registered members, "
                    f"exceeding expected_count={expected}."
                )

    for eid, ent in state.entities.items():
        peid = ent.get("parent_entity_id")
        if peid and peid not in state.entities:
            report.errors.append(f"Entity '{eid}' references unknown parent_entity_id '{peid}'.")
        proxy = ent.get("proxy_entity_id")
        if proxy:
            if proxy not in state.entities:
                report.errors.append(f"Entity '{eid}' references unknown proxy_entity_id '{proxy}'.")
            if proxy == eid:
                report.errors.append(f"Entity '{eid}' cannot use itself as proxy_entity_id.")

        seen_e = {eid}
        curr_e = peid
        while curr_e:
            if curr_e in seen_e:
                report.errors.append(f"Cycle detected in entity parent_entity_id hierarchy at '{eid}'.")
                break
            seen_e.add(curr_e)
            curr_e = state.entities.get(curr_e, {}).get("parent_entity_id")

    for sid, src in state.sources.items():
        cites = src.get("cites_source_id")
        if cites and cites not in state.sources:
            report.errors.append(f"Source '{sid}' references unknown cites_source_id '{cites}'.")
        if not src.get("is_primary") and not cites:
            report.warnings.append(
                f"Secondary source '{sid}' has is_primary=false without cites_source_id."
            )
        if src.get("published_at"):
            _parse_iso_date(src["published_at"], f"Source '{sid}'.published_at", report.errors)

    allowed_empirical_methods = {
        m for m, cfg in state.policy.get("methodology_types", {}).items() if cfg.get("empirical")
    }

    for oid, obs in state.observations.items():
        ctx = f"Observation '{oid}'"
        rid = obs.get("region_id")
        eid = obs.get("entity_id")
        if rid not in state.regions:
            report.errors.append(f"{ctx}: unknown region_id '{rid}'.")
        if eid not in state.entities:
            report.errors.append(f"{ctx}: unknown entity_id '{eid}'.")

        bdown = obs.get("breakdown", {})
        if eid in state.entities and bdown:
            dims = state.entities[eid].get("breakdown_dimensions", {})
            for dim_key, bucket_val in bdown.items():
                if dim_key not in dims:
                    report.errors.append(
                        f"{ctx}: breakdown dimension '{dim_key}' is not defined on entity '{eid}'."
                    )
                elif bucket_val not in dims[dim_key].get("buckets", []):
                    report.errors.append(
                        f"{ctx}: breakdown bucket '{bucket_val}' is not valid for '{eid}.{dim_key}'."
                    )

        val = obs.get("value", 0)
        unc = obs.get("uncertainty", {})
        low = unc.get("low", 0)
        high = unc.get("high", 0)
        if not (low <= val <= high):
            report.errors.append(
                f"{ctx}: uncertainty bounds [{low}, {high}] do not contain value={val}."
            )

        mtype = obs.get("methodology", {}).get("type")
        if mtype not in allowed_empirical_methods:
            report.errors.append(
                f"{ctx}: methodology.type '{mtype}' is not an allowed empirical method "
                f"(inferred_* types are system-generated only)."
            )

        clocks = obs.get("clocks", {})
        c_start = _parse_iso_date(clocks.get("counted_at_start", ""), f"{ctx}.counted_at_start", report.errors)
        c_end = _parse_iso_date(clocks.get("counted_at_end", ""), f"{ctx}.counted_at_end", report.errors)
        r_at = _parse_iso_date(clocks.get("reported_at", ""), f"{ctx}.reported_at", report.errors)
        d_at = _parse_iso_date(clocks.get("discovered_at", ""), f"{ctx}.discovered_at", report.errors)
        if clocks.get("last_verified_at"):
            _parse_iso_date(clocks["last_verified_at"], f"{ctx}.last_verified_at", report.errors)

        if c_start and c_end and c_start > c_end:
            report.errors.append(
                f"{ctx}: counted_at_start ({c_start}) cannot be after counted_at_end ({c_end})."
            )
        if c_end and r_at and c_end > r_at:
            is_proj = bool(clocks.get("is_forward_projection")) and mtype == "model_projection"
            if not is_proj:
                report.errors.append(
                    f"{ctx}: counted_at_end ({c_end}) is after reported_at ({r_at}) "
                    f"without is_forward_projection=true and methodology.type='model_projection'."
                )
        if r_at and d_at and r_at > d_at:
            report.errors.append(
                f"{ctx}: reported_at ({r_at}) cannot be after discovered_at ({d_at})."
            )

        cit = obs.get("citation", {})
        sid = cit.get("source_id")
        if sid not in state.sources:
            report.errors.append(f"{ctx}: unknown citation.source_id '{sid}'.")

        sup = obs.get("supersedes_observation_id")
        if sup:
            if sup not in state.observations:
                report.errors.append(f"{ctx}: supersedes_observation_id '{sup}' does not exist.")
            if sup == oid:
                report.errors.append(f"{ctx}: observation cannot supersede itself.")
            if not obs.get("correction_reason"):
                report.errors.append(
                    f"{ctx}: supersedes_observation_id requires a non-empty correction_reason."
                )

    return report
