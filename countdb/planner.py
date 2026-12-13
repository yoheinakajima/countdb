"""Deterministic priority planner generating queue/frontier.jsonl & coverage summary."""

from __future__ import annotations

import json
from typing import Any

from countdb.loader import RepositoryState, canonical_breakdown_key
from countdb.reconcile import reconcile_repository


def generate_frontier(
    state: RepositoryState,
    reconciled: dict[str, Any] | None = None,
    as_of: str | None = None,
    write_disk: bool = True,
    keep_tasks: int | None = None,
) -> dict[str, Any]:
    """Returns {"summary", "tasks"}. keep_tasks limits the returned tasks to the first N in queue
    order (the site shows only those); every task is still counted and written to queue/frontier.jsonl."""
    policy = state.policy
    as_of_date = as_of or policy.get("as_of_default", "2026-12-11")
    rec = reconciled or reconcile_repository(state, as_of=as_of_date, write_disk=False)
    level_weights = policy["region_level_weights"]

    # Load existing claims if present
    claimed_tasks: set[str] = set()
    claims_path = state.root / "queue" / "claims.jsonl"
    if claims_path.exists():
        for line in claims_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
                if obj.get("status", "active") == "active" and obj.get("task_id"):
                    claimed_tasks.add(obj["task_id"])
            except json.JSONDecodeError:
                continue

    cell_map: dict[tuple[str, str, str], dict[str, Any]] = {
        (c["region_id"], c["entity_id"], c["breakdown_key"]): c
        for c in rec["cells"]
    }

    # Each task is kept as its finished JSON line plus its sort key: at a million tasks the dicts
    # themselves cost about twice as much memory, and only the first few are ever read back.
    tasks: list[tuple[int, float, str, str]] = []
    # When only the first keep_tasks are wanted and nothing goes to disk (the CI site build), only
    # those are kept. Every task is still counted; holding all of them (1.7 million at four million
    # counts) cost about a gigabyte for a list the site shows 1,500 of. Task ids are unique, so the
    # first keep_tasks in (phase, -priority, id) order are the same whichever way they are found.
    bounded = keep_tasks is not None and not write_disk
    worst: tuple[int, float, str] | None = None  # sort key of the last task kept, once keep_tasks are

    def trim() -> None:
        nonlocal worst
        tasks.sort(key=lambda t: t[:3])
        del tasks[keep_tasks:]
        if keep_tasks and len(tasks) == keep_tasks:
            worst = tasks[-1][:3]
    seen_task_ids: set[str] = set()
    by_phase: dict[int, int] = {}
    by_type: dict[str, int] = {}
    open_count = 0
    members_cache: dict[tuple[str, str], list[str]] = {}

    def partition_members(parent_id: str, group: str) -> list[str]:
        key = (parent_id, group)
        if key not in members_cache:
            members_cache[key] = state.partition_members(parent_id, group)
        return members_cache[key]

    def push_task(
        task_id: str,
        phase: int,
        task_type: str,
        priority_score: float,
        region_id: str | None,
        entity_id: str | None,
        breakdown: dict[str, str],
        reason: str,
        playbook: str,
        extra: dict[str, Any] | None = None,
    ) -> None:
        if task_id in seen_task_ids:
            return
        seen_task_ids.add(task_id)
        item = {
            "task_id": task_id,
            "status": "claimed" if task_id in claimed_tasks else "open",
            "phase": phase,
            "task_type": task_type,
            "priority_score": round(priority_score, 2),
            "region_id": region_id,
            "entity_id": entity_id,
            "breakdown": breakdown,
            "reason": reason,
            "playbook": playbook,
        }
        if extra:
            item.update(extra)
        nonlocal open_count
        by_phase[phase] = by_phase.get(phase, 0) + 1
        by_type[task_type] = by_type.get(task_type, 0) + 1
        if item["status"] == "open":
            open_count += 1
        key = (phase, -item["priority_score"], task_id)
        if bounded:
            if not keep_tasks or (worst is not None and key > worst):
                return  # counted, but it can never be among the first keep_tasks
            tasks.append((*key, json.dumps(item, ensure_ascii=False)))
            if len(tasks) >= 2 * keep_tasks + 1024:
                trim()
            return
        tasks.append((*key, json.dumps(item, ensure_ascii=False)))

    # A. Phase 0: Incomplete regional partitions
    for rid, r in sorted(state.regions.items()):
        for cp in r.get("complete_partitions", []):
            grp = cp["group"]
            expected = int(cp["expected_count"])
            members = partition_members(rid, grp)
            if len(members) < expected:
                missing_n = expected - len(members)
                lvl_w = float(level_weights.get(r["level"], 0.6))
                prio = 100.0 * lvl_w * (1.25 if missing_n == 1 else 1.0)
                push_task(
                    task_id=f"task_p0_partition_{rid}_{grp}".replace(":", "_"),
                    phase=0,
                    task_type="complete_partition_skeleton",
                    priority_score=prio,
                    region_id=rid,
                    entity_id=None,
                    breakdown={},
                    reason=(
                        f"Partition '{grp}' under {rid} ({r['name']}) has {len(members)}/{expected} "
                        f"child regions registered ({missing_n} missing); completing unlocks algebraic roll-ups."
                    ),
                    playbook="tasks/fill-missing.md",
                    extra={"partition_group": grp, "registered_count": len(members), "expected_count": expected},
                )

    # B. Phase 4 (urgent): Unresolved conflicts
    for conf in rec["conflicts"]:
        rid = conf.get("region_id")
        eid = conf.get("entity_id")
        lvl_w = float(level_weights.get(state.regions.get(rid, {}).get("level", "country"), 0.8))
        ent_w = float(state.entities.get(eid, {}).get("priority_weight", 1.0))
        prio = 96.0 * lvl_w * min(1.3, ent_w)
        push_task(
            task_id=f"task_p4_conflict_{conf['conflict_id']}",
            phase=4,
            task_type="resolve_conflict",
            priority_score=prio,
            region_id=rid,
            entity_id=eid,
            breakdown=conf.get("breakdown", {}),
            reason=conf["summary"],
            playbook="tasks/resolve-conflict.md",
            extra={"conflict_id": conf["conflict_id"], "conflict_type": conf["type"]},
        )

    # C. Phase 1 & 2: Missing cells, proxy-only replacements, and stale refreshes
    phase_base = {1: 90.0, 2: 75.0, 3: 60.0, 4: 50.0}
    for rid, r in sorted(state.regions.items()):
        r_level = r["level"]
        lvl_w = float(level_weights.get(r_level, 0.5))

        for eid, ent in sorted(state.entities.items()):
            target_levels = ent.get("target_levels", [])
            if target_levels and r_level not in target_levels:
                continue
            ent_phase = int(ent["fill_phase"])
            ent_w = float(ent["priority_weight"])
            base = phase_base.get(ent_phase, 65.0)

            # Check if filling (rid, eid, "") completes or leaves N-1 of any partition
            leverage = 1.0
            for m in r.get("partition_memberships", []):
                p_id, grp = m["parent_id"], m["group"]
                cp_list = [cp for cp in state.regions[p_id].get("complete_partitions", []) if cp["group"] == grp]
                if cp_list:
                    exp_n = int(cp_list[0]["expected_count"])
                    members = partition_members(p_id, grp)
                    if len(members) == exp_n:
                        known_siblings = sum(
                            1 for mid in members
                            if (mid, eid, "") in cell_map and not cell_map[(mid, eid, "")]["best"]["is_inferred"]
                        )
                        if known_siblings >= exp_n - 2:
                            leverage = 1.35

            cell = cell_map.get((rid, eid, ""))
            if cell is None:
                prio = base * lvl_w * ent_w * leverage
                push_task(
                    task_id=f"task_p{ent_phase}_fill_{rid}_{eid}".replace(":", "_").replace(".", "_"),
                    phase=ent_phase,
                    task_type="fill_missing",
                    priority_score=prio,
                    region_id=rid,
                    entity_id=eid,
                    breakdown={},
                    reason=f"Missing {eid} total for {r['name']} ({rid}, level={r_level}).",
                    playbook="tasks/fill-missing.md",
                )
            else:
                best = cell["best"]
                if best["methodology"]["type"] == "inferred_proxy_disaggregation":
                    prio = 68.0 * lvl_w * ent_w * leverage
                    push_task(
                        task_id=f"task_p2_replace_proxy_{rid}_{eid}".replace(":", "_").replace(".", "_"),
                        phase=2,
                        task_type="replace_inferred",
                        priority_score=prio,
                        region_id=rid,
                        entity_id=eid,
                        breakdown={},
                        reason=(
                            f"{r['name']} ({rid}) {eid} currently relies on top-down proxy estimate "
                            f"({best['value']:,.0f}); replace with direct empirical measurement."
                        ),
                        playbook="tasks/fill-missing.md",
                    )
                elif best["score"]["is_stale"] and not best["is_inferred"]:
                    prio = 56.0 * lvl_w * ent_w
                    push_task(
                        task_id=f"task_p4_refresh_{rid}_{eid}".replace(":", "_").replace(".", "_"),
                        phase=4,
                        task_type="refresh_stale",
                        priority_score=prio,
                        region_id=rid,
                        entity_id=eid,
                        breakdown={},
                        reason=(
                            f"Stale observation ({best['score']['age_days']}d old vs "
                            f"{ent['refresh_cadence_days']}d cadence) for {r['name']} {eid}."
                        ),
                        playbook="tasks/refresh-stale.md",
                    )

            # D. Phase 3: Missing breakdown buckets on regions that already have an entity total
            if cell is not None and r_level in {"country", "admin1", "admin2", "locality"}:
                for dim_key, dim_cfg in sorted(ent.get("breakdown_dimensions", {}).items()):
                    buckets = dim_cfg["buckets"]
                    missing_b = [
                        b for b in buckets
                        if (rid, eid, canonical_breakdown_key({dim_key: b})) not in cell_map
                    ]
                    if 0 < len(missing_b) < len(buckets):
                        # Partially filled breakdown -> high leverage!
                        prio = 66.0 * lvl_w * ent_w * (1.30 if len(missing_b) == 1 else 1.10)
                        push_task(
                            task_id=f"task_p3_bdown_{rid}_{eid}_{dim_key}".replace(":", "_").replace(".", "_"),
                            phase=3,
                            task_type="fill_breakdown",
                            priority_score=prio,
                            region_id=rid,
                            entity_id=eid,
                            breakdown={dim_key: missing_b[0]},
                            reason=(
                                f"Complete '{dim_key}' breakdown for {r['name']} {eid} "
                                f"(missing: {', '.join(missing_b)})."
                            ),
                            playbook="tasks/fill-missing.md",
                        )

    # E. Phase 4: Secondary sources lacking primary source upgrade
    for obs in rec["scored_observations"]:
        cit = obs.get("citation") or {}
        sid = cit.get("source_id")
        src = state.sources.get(sid) if sid else None
        if src and not src.get("is_primary"):
            rid = obs["region_id"]
            eid = obs["entity_id"]
            lvl_w = float(level_weights.get(state.regions.get(rid, {}).get("level", "country"), 0.8))
            prio = 52.0 * lvl_w
            push_task(
                task_id=f"task_p4_upgrade_{obs['id']}",
                phase=4,
                task_type="upgrade_secondary",
                priority_score=prio,
                region_id=rid,
                entity_id=eid,
                breakdown=obs.get("breakdown", {}),
                reason=(
                    f"Observation '{obs['id']}' cites secondary compendium '{sid}'; "
                    f"locate primary source release and append direct primary citation."
                ),
                playbook="tasks/upgrade-source.md",
                extra={"observation_id": obs["id"], "secondary_source_id": sid},
            )

    seen_task_ids.clear()
    members_cache.clear()
    if bounded:
        trim()
    else:
        tasks.sort(key=lambda t: t[:3])

    summary = {
        "as_of": as_of_date,
        "total_tasks": sum(by_phase.values()),
        "open_tasks": open_count,
        "by_phase": {f"phase_{p}": by_phase.get(p, 0) for p in range(5)},
        "by_task_type": {tt: by_type[tt] for tt in sorted(by_type)},
    }

    if write_disk:
        qdir = state.root / "queue"
        qdir.mkdir(parents=True, exist_ok=True)
        # Written line by line: at a million counts the whole file as one string is several hundred MB.
        with (qdir / "frontier.jsonl").open("w", encoding="utf-8") as f:
            f.writelines(t[3] + "\n" for t in tasks)
        (qdir / "summary.json").write_text(
            json.dumps(summary, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

    shown = tasks if keep_tasks is None else tasks[:keep_tasks]
    return {"summary": summary, "tasks": [json.loads(t[3]) for t in shown]}
