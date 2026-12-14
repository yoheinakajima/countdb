"""Schema, referential integrity, geographic DAG, breakdown, and Three-Clock validator."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from countdb.licences import check_licences
from countdb.loader import REVIEW_VERDICTS, RepositoryState, iter_data_files, load_structured_file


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


class SchemaChecker:
    """JSON Schema checks for one data file at a time. Pass an instance to load_repository as
    check_file and then to validate_repository: the ledger is checked as it is read, so validation
    never holds a raw copy of every file (at millions of observations that copy alone needs
    gigabytes). Errors and warnings are the same, in the same order, as checking afterwards."""

    def __init__(self, root: Path | str, schemas: dict[str, dict[str, Any]] | None = None) -> None:
        self.root = Path(root)
        self.errors: list[str] = []
        self.warnings: list[str] = []
        self._schemas = schemas
        self._validators: dict[str, Any] | None = None

    @property
    def available(self) -> bool:
        self._prepare()
        return self._validators is not None and self._validators is not False

    def _prepare(self) -> None:
        if self._validators is not None:
            return
        try:
            from jsonschema import Draft202012Validator
        except ImportError:
            self.warnings.append("jsonschema package not installed; skipped JSON Schema pass.")
            self._validators = False  # type: ignore[assignment]
            return
        schemas = self._schemas
        if schemas is None:
            schemas = {sp.name.split(".")[0]: load_structured_file(sp) for sp in iter_data_files(self.root / "schemas")}
        self._validators = {name: Draft202012Validator(schema) for name, schema in schemas.items()}

    def __call__(self, kind: str, fp: Path, payload: Any) -> None:
        self._prepare()
        validators = self._validators
        if not validators:
            return
        rel = fp.relative_to(self.root)
        if kind in ("region_list", "entity_list", "source_list", "review_list", "comparison_list"):
            v = validators.get(kind.split("_")[0])
            if v:
                for idx, item in enumerate(payload):
                    for err in v.iter_errors(item):
                        self.errors.append(f"{rel}[{idx}] schema error: {err.message}")
        elif kind == "changeset":
            v = validators.get("changeset")
            if v:
                for err in v.iter_errors(payload):
                    loc = ".".join(str(p) for p in err.path)
                    self.errors.append(f"{rel} ({loc}) schema error: {err.message}")


def _validate_with_jsonschema(state: RepositoryState, report: ValidationReport) -> None:
    checker = SchemaChecker(state.root, state.schemas)
    if checker.available:
        if not state.raw_changesets_kept:
            raise ValueError("validate needs the raw changesets: load the repository with keep_raw=True")
        for kind, fp, payload in state.raw_files:
            checker(kind, fp, payload)
    report.errors.extend(checker.errors)
    report.warnings.extend(checker.warnings)


def _empirical_methods(state: RepositoryState) -> set[str]:
    return {m for m, cfg in state.policy.get("methodology_types", {}).items() if cfg.get("empirical")}


def _observation_errors(
    state: RepositoryState, oid: str, obs: dict[str, Any], allowed: set[str], known_ids: Any
) -> list[str]:
    """Every problem with one observation, in a fixed order. known_ids: the observation ids of the
    whole ledger (anything supporting `in`), for supersedes_observation_id."""
    errors: list[str] = []
    ctx = f"Observation '{oid}'"
    rid = obs.get("region_id")
    eid = obs.get("entity_id")
    if rid not in state.regions:
        errors.append(f"{ctx}: unknown region_id '{rid}'.")
    if eid not in state.entities:
        errors.append(f"{ctx}: unknown entity_id '{eid}'.")

    bdown = obs.get("breakdown", {})
    if eid in state.entities and bdown:
        dims = state.entities[eid].get("breakdown_dimensions", {})
        for dim_key, bucket_val in bdown.items():
            if dim_key not in dims:
                errors.append(
                    f"{ctx}: breakdown dimension '{dim_key}' is not defined on entity '{eid}'."
                )
            elif bucket_val not in dims[dim_key].get("buckets", []):
                errors.append(
                    f"{ctx}: breakdown bucket '{bucket_val}' is not valid for '{eid}.{dim_key}'."
                )

    val = obs.get("value", 0)
    unc = obs.get("uncertainty", {})
    low = unc.get("low", 0)
    high = unc.get("high", 0)
    if not (low <= val <= high):
        errors.append(
            f"{ctx}: uncertainty bounds [{low}, {high}] do not contain value={val}."
        )

    mtype = obs.get("methodology", {}).get("type")
    if mtype not in allowed:
        errors.append(
            f"{ctx}: methodology.type '{mtype}' is not an allowed empirical method "
            f"(inferred_* types are system-generated only)."
        )

    clocks = obs.get("clocks", {})
    c_start = _parse_iso_date(clocks.get("counted_at_start", ""), f"{ctx}.counted_at_start", errors)
    c_end = _parse_iso_date(clocks.get("counted_at_end", ""), f"{ctx}.counted_at_end", errors)
    r_at = _parse_iso_date(clocks.get("reported_at", ""), f"{ctx}.reported_at", errors)
    d_at = _parse_iso_date(clocks.get("discovered_at", ""), f"{ctx}.discovered_at", errors)
    if clocks.get("last_verified_at"):
        _parse_iso_date(clocks["last_verified_at"], f"{ctx}.last_verified_at", errors)

    if c_start and c_end and c_start > c_end:
        errors.append(
            f"{ctx}: counted_at_start ({c_start}) cannot be after counted_at_end ({c_end})."
        )
    if c_end and r_at and c_end > r_at:
        is_proj = bool(clocks.get("is_forward_projection")) and mtype == "model_projection"
        if not is_proj:
            errors.append(
                f"{ctx}: counted_at_end ({c_end}) is after reported_at ({r_at}) "
                f"without is_forward_projection=true and methodology.type='model_projection'."
            )
    if r_at and d_at and r_at > d_at:
        errors.append(
            f"{ctx}: reported_at ({r_at}) cannot be after discovered_at ({d_at})."
        )

    cit = obs.get("citation", {})
    sid = cit.get("source_id")
    if sid not in state.sources:
        errors.append(f"{ctx}: unknown citation.source_id '{sid}'.")

    sup = obs.get("supersedes_observation_id")
    if sup:
        if sup not in known_ids:
            errors.append(f"{ctx}: supersedes_observation_id '{sup}' does not exist.")
        if sup == oid:
            errors.append(f"{ctx}: observation cannot supersede itself.")
        if not obs.get("correction_reason"):
            errors.append(
                f"{ctx}: supersedes_observation_id requires a non-empty correction_reason."
            )
    return errors


class ObservationChecker:
    """Checks each observation as load_repository reads it (pass it as on_observation, then to
    validate_repository), so `validate` never holds the ledger: at four million observations
    keeping every one cost over six gigabytes. An observation is checked at once when everything
    it refers to is already registered; one whose region, thing or source a later changeset may
    still register, or that supersedes another, is kept and checked at the end. Messages are
    reported in ledger order, as validate_repository reports them for a loaded ledger (an id that
    occurs twice, itself an error, is checked once per copy rather than once)."""

    def __init__(self) -> None:
        self._allowed: set[str] | None = None
        self._ordinal = 0
        self._errors: list[tuple[int, list[str]]] = []
        self._deferred: list[tuple[int, dict[str, Any]]] = []

    def __call__(self, state: RepositoryState, obs: dict[str, Any]) -> None:
        if self._allowed is None:
            self._allowed = _empirical_methods(state)
        self._ordinal += 1
        cit = obs.get("citation", {})
        sid = cit.get("source_id") if isinstance(cit, dict) else None
        if (
            obs.get("supersedes_observation_id")
            or obs.get("region_id") not in state.regions
            or obs.get("entity_id") not in state.entities
            or sid not in state.sources
        ):
            self._deferred.append((self._ordinal, obs))
            return
        errs = _observation_errors(state, obs["id"], obs, self._allowed, state.streamed_ids)
        if errs:
            self._errors.append((self._ordinal, errs))

    def finish(self, state: RepositoryState) -> list[str]:
        allowed = self._allowed if self._allowed is not None else _empirical_methods(state)
        for ordinal, obs in self._deferred:
            errs = _observation_errors(state, obs["id"], obs, allowed, state.streamed_ids)
            if errs:
                self._errors.append((ordinal, errs))
        self._deferred.clear()
        self._errors.sort(key=lambda e: e[0])
        return [msg for _, errs in self._errors for msg in errs]


class ChangedObservationChecker:
    """The fast mode's observation checker (`countdb validate --fast`, countdb/fastcheck.py): checks
    only the observations of the ledger files a pull request adds or changes, with the same rules
    and messages as ObservationChecker, against registries that hold every region, thing and source
    of the whole ledger. known_ids: the observation ids that may be named by
    supersedes_observation_id (the changed observations and every target found in the ledger).
    A changed file is untrusted input, so an observation too malformed to check is reported, not
    raised (its schema errors say why)."""

    def __init__(self, observations: list[tuple[str, dict[str, Any]]], known_ids: Any) -> None:
        self.observations = observations  # (ledger file, observation) in file order
        self.known_ids = known_ids

    def finish(self, state: RepositoryState) -> list[str]:
        allowed = _empirical_methods(state)
        out: list[str] = []
        for rel, obs in self.observations:
            if not isinstance(obs, dict):
                out.append(f"{rel}: an observation is not a JSON object.")
                continue
            try:
                out.extend(_observation_errors(state, obs.get("id"), obs, allowed, self.known_ids))
            except (TypeError, AttributeError, ValueError) as exc:
                out.append(f"{rel}: observation '{obs.get('id')}' could not be checked ({exc}); see its schema errors.")
        return out


def validate_changed(
    state: RepositoryState,
    observations: list[tuple[str, dict[str, Any]]],
    known_ids: Any,
    schema_checker: SchemaChecker | None = None,
) -> ValidationReport:
    """Fast mode: every registry-level check of validate_repository (regions, partitions, things,
    sources, comparisons, over the full registries) plus the observation checks for the given
    observations only. state.duplicate_ids should hold the duplicates that involve a changed file;
    schema_checker, the SchemaChecker that was called on the changed files. Set
    state.observations_filtered so that reviews of observations outside the changed files are not
    reported as missing (the fast mode does not hold the ledger's ids)."""
    return validate_repository(state, schema_checker=schema_checker,
                               observation_checker=ChangedObservationChecker(observations, known_ids))  # type: ignore[arg-type]


def validate_repository(
    state: RepositoryState,
    schema_checker: SchemaChecker | None = None,
    observation_checker: ObservationChecker | None = None,
) -> ValidationReport:
    """schema_checker: the SchemaChecker that load_repository was given as check_file, if any;
    otherwise the raw files kept by load_repository(keep_raw=True) are schema-checked here.
    observation_checker: the ObservationChecker load_repository was given as on_observation, if
    any; otherwise the loaded observations (state.observations) are checked here."""
    report = ValidationReport()

    for dup in state.duplicate_ids:
        report.errors.append(f"Duplicate canonical ID: {dup}")

    if schema_checker is not None:
        schema_checker._prepare()
        report.errors.extend(schema_checker.errors)
        report.warnings.extend(schema_checker.warnings)
    else:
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

    if observation_checker is not None:
        report.errors.extend(observation_checker.finish(state))
    else:
        allowed = _empirical_methods(state)
        for oid, obs in state.observations.items():
            report.errors.extend(_observation_errors(state, oid, obs, allowed, state.observations))

    # Comparison pairs (data/comparisons.json) must name two different known kinds, each pair once.
    seen_pairs: set[frozenset[str]] = set()
    for idx, pair in enumerate(state.comparisons):
        things = list(pair.get("things") or [])
        for eid in things:
            if eid not in state.entities:
                report.errors.append(f"data/comparisons.json[{idx}] names unknown entity '{eid}'.")
        key = frozenset(things)
        if len(things) != 2 or len(key) != 2:
            report.errors.append(f"data/comparisons.json[{idx}] must name two different kinds.")
        elif key in seen_pairs:
            report.errors.append(f"data/comparisons.json[{idx}] repeats the pair {' / '.join(things)}.")
        seen_pairs.add(key)

    # The source licence overlay (data/sources/licences.json) must name known sources with
    # well-formed entries; see countdb/licences.py.
    report.errors.extend(check_licences(state))

    # Sense-check reviews must name observations that exist, with a known verdict.
    for oid in sorted(state.reviews):
        review = state.reviews[oid]
        if oid not in state.observations and oid not in state.streamed_ids and not state.observations_filtered:
            report.errors.append(f"Review ({review.get('verdict')}) names observation '{oid}', which does not exist.")
        if review.get("verdict") not in REVIEW_VERDICTS:
            report.errors.append(f"Review of '{oid}' has unknown verdict '{review.get('verdict')}'.")
        if len(str(review.get("note") or "").strip()) < 20:
            report.errors.append(f"Review of '{oid}' needs a note of at least 20 characters saying why.")

    return report
