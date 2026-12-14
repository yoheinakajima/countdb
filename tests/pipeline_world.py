"""A tiny repository for the contribution pipeline's tests (fast check, intake, gate): the real schemas
and policy, three places, two things, one source and a small ledger, so each test runs in well under a
second and reads nothing of the real ledger."""

from __future__ import annotations

import copy
import json
import shutil
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent

REGIONS = [
    {"id": "earth", "name": "World (Earth)", "level": "global", "parent_id": None, "aliases": ["World"]},
    {"id": "iso:BR", "name": "Brazil", "level": "country", "parent_id": "earth", "iso_code": "BR", "aliases": ["Brasil"]},
    {"id": "iso:US", "name": "United States", "level": "country", "parent_id": "earth", "iso_code": "US",
     "aliases": ["USA", "United States of America"]},
]
ENTITIES = [
    {"id": "human", "name": "Human Population (Residents)", "category": "demographics", "parent_entity_id": None,
     "unit": "persons", "description": "Total resident human beings.", "aliases": ["people", "population"],
     "proxy_entity_id": None, "fill_phase": 1, "priority_weight": 2.0, "refresh_cadence_days": 730,
     "breakdown_dimensions": {"sex": {"label": "Sex", "mutually_exclusive": True, "exhaustive": False,
                                      "buckets": ["female", "male"], "description": "Sex."}}},
    {"id": "economy.atm", "name": "Automated Teller Machines", "category": "economy_institutions", "parent_entity_id": None,
     "unit": "machines", "description": "Cash machines (ATMs) in service.", "aliases": ["ATMs", "cash machines"],
     "proxy_entity_id": "human", "fill_phase": 2, "priority_weight": 1.0, "refresh_cadence_days": 365},
]
SOURCES = [
    {"id": "src_test_stats_2024", "title": "Test Statistics Yearbook 2024", "publisher": "Test Statistics Office",
     "url": "https://stats.example.org/yearbook-2024", "authority_tier": "tier_1_official", "is_primary": True,
     "published_at": "2024-06-30", "license": "CC BY 4.0"},
]


def obs(oid: str, region: str = "iso:BR", entity: str = "human", value: float = 1000, end: str = "2023-12-31",
        **changes: Any) -> dict[str, Any]:
    o = {
        "id": oid, "region_id": region, "entity_id": entity, "breakdown": {}, "value": value,
        "uncertainty": {"low": value, "high": value, "precision": "exact"},
        "clocks": {"counted_at_start": end, "counted_at_end": end, "reported_at": "2024-06-30", "discovered_at": "2026-12-01"},
        "methodology": {"type": "administrative_registry", "how_summary": "Counted from the national register."},
        "citation": {"source_id": "src_test_stats_2024", "locator": "Table 1",
                     "verbatim_excerpt": f"There were {value:,.0f} of them at the end of the year.",
                     "direct_url": "https://stats.example.org/yearbook-2024"},
    }
    o.update(copy.deepcopy(changes))
    return o


def changeset(cs_id: str, observations: list[dict[str, Any]], **extra: Any) -> dict[str, Any]:
    cs = {"changeset_id": cs_id, "created_at": "2026-12-01",
          "contributor": {"actor_id": "agent:test", "actor_type": "agent", "task_id": "test"},
          "summary": "Test observations for the pipeline tests.", "observations": observations}
    cs.update(extra)
    return cs


BASE_LEDGER = {
    "ledger/2025/2025-01-01-base-population.json": changeset("cs_2025_01_01_base_population", [
        obs("obs_earth_human_2023", region="earth", value=8_000_000_000),
        obs("obs_br_human_2023", region="iso:BR", value=203_000_000),
        obs("obs_us_human_2023", region="iso:US", value=335_000_000),
        obs("obs_br_human_2022", region="iso:BR", value=202_000_000, end="2022-12-31"),
    ]),
    "ledger/2026/2026-02-01-base-atms.json": changeset("cs_2026_02_01_base_atms", [
        obs("obs_br_atm_2022", region="iso:BR", entity="economy.atm", value=180_000, end="2022-12-31"),
        obs("obs_us_atm_2022", region="iso:US", entity="economy.atm", value=470_000, end="2022-12-31"),
    ]),
    # A changeset that registers a place of its own, as 143 real ones do.
    "ledger/2026/2026-03-01-registers-a-region.json": changeset("cs_2026_03_01_registers_a_region", [
        obs("obs_br_sp_human_2023", region="iso:BR-SP", value=44_000_000),
    ], regions=[{"id": "iso:BR-SP", "name": "São Paulo", "level": "admin1", "parent_id": "iso:BR", "iso_code": "BR-SP"}]),
}


def make_world(dest: Path, ledger: dict[str, Any] | None = None) -> Path:
    """Writes the tiny repository into dest and returns dest."""
    for name in ("schemas", "policy"):
        shutil.copytree(REPO_ROOT / name, dest / name)
    shutil.copytree(REPO_ROOT / ".github" / "ISSUE_TEMPLATE", dest / ".github" / "ISSUE_TEMPLATE")
    for kind, items in (("regions", REGIONS), ("entities", ENTITIES), ("sources", SOURCES)):
        (dest / "data" / kind).mkdir(parents=True)
        (dest / "data" / kind / "all.json").write_text(json.dumps(items), encoding="utf-8")
    for rel, cs in (BASE_LEDGER if ledger is None else ledger).items():
        write(dest, rel, cs)
    return dest


def write(root: Path, rel: str, payload: Any) -> str:
    fp = root / rel
    fp.parent.mkdir(parents=True, exist_ok=True)
    fp.write_text(json.dumps(payload, indent=1, ensure_ascii=False), encoding="utf-8")
    return rel
