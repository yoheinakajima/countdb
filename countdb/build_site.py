"""Bundles static JSON artifacts into site/data/bundle.json for GitHub Pages."""

from __future__ import annotations

import json
from typing import Any

from countdb.embed import build_entity_embeddings
from countdb.loader import RepositoryState
from countdb.planner import generate_frontier
from countdb.reconcile import reconcile_repository


def build_site_bundle(state: RepositoryState, as_of: str | None = None) -> dict[str, Any]:
    as_of_date = as_of or state.policy.get("as_of_default", "2026-12-11")
    emb = build_entity_embeddings(state, write_disk=True)
    rec = reconcile_repository(state, as_of=as_of_date, write_disk=True)
    plan = generate_frontier(state, reconciled=rec, as_of=as_of_date, write_disk=True)

    bundle = {
        "generated_at": as_of_date,
        "policy": state.policy,
        "regions": list(state.regions.values()),
        "entities": list(state.entities.values()),
        "sources": list(state.sources.values()),
        "embeddings": emb,
        "reconciled": {
            "as_of": rec["as_of"],
            "summary": rec["summary"],
            "cells": rec["cells"],
        },
        "conflicts": rec["conflicts"],
        "frontier": {
            "summary": plan["summary"],
            "tasks": plan["tasks"][:100],
        },
    }

    out_path = state.root / "site" / "data" / "bundle.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    # Compact separators: the explorer downloads this whole file, and indentation alone was a third of it.
    out_path.write_text(json.dumps(bundle, separators=(",", ":"), ensure_ascii=False) + "\n", encoding="utf-8")
    return bundle
