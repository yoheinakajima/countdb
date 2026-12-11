"""Deterministic 128-dim hybrid semantic + n-gram vector embedder & entity search."""

from __future__ import annotations

import json
import math
import re
from typing import Any

from countdb.loader import RepositoryState

EMBED_DIM = 128
CONCEPT_DIM = 32
MIN_PREFIX_LEN = 4  # keep in step with site/app.js embedQuery()

CONCEPT_AXES: list[tuple[str, list[str]]] = [
    ("human_people", ["human", "people", "person", "population", "resident", "inhabitant", "citizen", "demographic", "man", "woman", "child", "adult"]),
    ("age_lifecycle", ["age", "youth", "kid", "child", "minor", "senior", "elderly", "retiree", "working", "bracket", "cohort"]),
    ("gender_sex", ["sex", "gender", "male", "female", "men", "women"]),
    ("household_family", ["household", "family", "homeowner", "renter", "occupant", "domestic", "cohabiting", "living"]),
    ("group_institutional", ["group", "quarter", "dorm", "barracks", "institutional", "nursing", "prison", "military", "overseas", "abroad", "expatriate"]),
    ("settlement_urban_rural", ["urban", "rural", "city", "suburb", "metropolitan", "town", "village", "cluster", "settlement", "unincorporated"]),
    ("housing_dwellings", ["housing", "dwelling", "home", "apartment", "condo", "house", "unit", "shelter", "residential", "single_family", "multifamily", "mobile"]),
    ("occupancy_vacancy", ["occupied", "vacant", "empty", "unoccupied", "occupancy", "vacancy", "tenure"]),
    ("buildings_structures", ["building", "footprint", "structure", "edifice", "rooftop", "skyscraper", "tower", "architecture", "warehouse", "parcel", "polygon", "built"]),
    ("commercial_industrial", ["commercial", "industrial", "factory", "office", "retail", "store", "mall", "shop", "civic", "hospital", "school"]),
    ("vehicles_road", ["vehicle", "car", "automobile", "truck", "suv", "bus", "motorcycle", "fleet", "road", "traffic", "transport", "motor", "registered"]),
    ("powertrain_ev", ["electric", "ev", "bev", "phev", "hybrid", "hev", "ice", "gasoline", "diesel", "battery", "powertrain", "fuel", "charging"]),
    ("animals_general", ["animal", "fauna", "species", "creature", "wildlife", "mammal", "vertebrate", "biological", "organism"]),
    ("pets_companion", ["pet", "companion", "owned", "domestic", "vet", "veterinary", "collar", "shelter", "stray", "feral"]),
    ("canine_dogs", ["dog", "canine", "canis", "puppy", "puppies", "hound", "pooch", "k9", "bark"]),
    ("feline_cats", ["cat", "feline", "felis", "kitten", "kittens", "kitty"]),
    ("livestock_farm", ["livestock", "cattle", "cow", "pig", "swine", "sheep", "chicken", "poultry", "horse", "grazing", "farm", "herd"]),
    ("trees_forests", ["tree", "forest", "wood", "timber", "stem", "canopy", "foliage", "plant", "flora", "vegetation", "woodland", "jungle", "dbh"]),
    ("biosphere_ecology", ["biosphere", "ecology", "biome", "nature", "carbon", "biomass", "ecosystem", "conservation"]),
    ("economy_business", ["economy", "business", "company", "companies", "firm", "establishment", "enterprise", "employer", "startup", "corporation", "workplace"]),
    ("labor_employment", ["worker", "employee", "job", "employment", "labor", "workforce", "payroll"]),
    ("infrastructure_utilities", ["infrastructure", "bridge", "roadway", "power", "grid", "station", "airport", "port", "tower", "utility"]),
    ("land_geography", ["land", "area", "acre", "hectare", "km2", "territory", "boundary", "parcel"]),
    ("health_medical", ["health", "clinic", "bed", "doctor", "physician", "nurse", "patient"]),
    ("education_schools", ["education", "student", "university", "college", "classroom", "teacher"]),
    ("census_official", ["census", "enumeration", "official", "statutory", "apportionment", "count"]),
    ("survey_sample", ["survey", "sample", "poll", "estimate", "panel", "extrapolated"]),
    ("satellite_cv", ["satellite", "aerial", "lidar", "imagery", "vision", "segmentation"]),
    ("water_marine", ["water", "river", "lake", "ocean", "fish", "marine", "vessel", "boat"]),
    ("energy_emissions", ["energy", "solar", "wind", "turbine", "generator", "kilowatt"]),
    ("finance_wealth", ["income", "tax", "revenue", "asset", "bank", "branch"]),
    ("technology_digital", ["device", "server", "computer", "phone", "internet", "sensor"]),
]

_WORD_RE = re.compile(r"[a-z0-9]+")


def normalize_tokens(text: str) -> list[str]:
    raw = _WORD_RE.findall(text.lower().replace("_", " ").replace(".", " "))
    out: list[str] = []
    for tok in raw:
        out.append(tok)
        if len(tok) > 4 and tok.endswith("ies"):
            out.append(tok[:-3] + "y")
        elif len(tok) > 4 and tok.endswith("es"):
            out.append(tok[:-2])
        elif len(tok) > 3 and tok.endswith("s") and not tok.endswith("ss"):
            out.append(tok[:-1])
    return out


def fnv1a_32(s: str) -> int:
    h = 0x811C9DC5
    for ch in s.encode("utf-8"):
        h ^= ch
        h = (h * 0x01000193) & 0xFFFFFFFF
    return h


def embed_text(text: str) -> list[float]:
    vec = [0.0] * EMBED_DIM
    tokens = normalize_tokens(text)
    token_set = set(tokens)

    for idx, (_axis_name, keywords) in enumerate(CONCEPT_AXES):
        hits = 0.0
        for kw in keywords:
            if kw in token_set:
                hits += 1.0
            else:
                for t in token_set:
                    # Both sides need MIN_PREFIX_LEN chars, or short words such as
                    # "a" or "in" prefix-match unrelated keywords ("animal", "income").
                    if (
                        len(kw) >= MIN_PREFIX_LEN
                        and len(t) >= MIN_PREFIX_LEN
                        and (t.startswith(kw) or kw.startswith(t))
                    ):
                        hits += 0.5
                        break
        if hits > 0:
            vec[idx] = min(2.5, 1.0 + math.log1p(hits)) * 1.6

    hash_span = EMBED_DIM - CONCEPT_DIM
    features: list[tuple[str, float]] = []
    for tok in tokens:
        features.append((f"w:{tok}", 1.2))
        if len(tok) >= 3:
            padded = f"^{tok}$"
            for i in range(len(padded) - 2):
                features.append((f"c:{padded[i:i+3]}", 0.35))
    for i in range(len(tokens) - 1):
        features.append((f"b:{tokens[i]}_{tokens[i+1]}", 0.8))

    for feat, weight in features:
        h = fnv1a_32(feat)
        slot = CONCEPT_DIM + (h % hash_span)
        sign = 1.0 if ((h >> 16) & 1) == 0 else -1.0
        vec[slot] += sign * weight

    norm = math.sqrt(sum(v * v for v in vec))
    if norm > 1e-12:
        vec = [round(v / norm, 6) for v in vec]
    return vec


def cosine_similarity(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b))


def entity_document_text(entity: dict[str, Any]) -> str:
    parts = [
        entity["id"],
        entity["name"],
        entity["category"],
        entity["unit"],
        entity.get("description", ""),
        entity.get("inclusion_criteria", ""),
        " ".join(entity.get("aliases", [])),
    ]
    for dim_key, dim in entity.get("breakdown_dimensions", {}).items():
        parts.append(dim_key)
        parts.append(dim.get("label", ""))
        parts.append(dim.get("description", ""))
        parts.extend(dim.get("buckets", []))
    return " ".join(p for p in parts if p)


def build_entity_embeddings(state: RepositoryState, write_disk: bool = True) -> dict[str, Any]:
    records: list[dict[str, Any]] = []
    for eid in sorted(state.entities):
        ent = state.entities[eid]
        doc = entity_document_text(ent)
        vec = embed_text(doc)
        active_concepts = [
            CONCEPT_AXES[i][0]
            for i in range(CONCEPT_DIM)
            if vec[i] > 0.12
        ]
        records.append({
            "entity_id": eid,
            "name": ent["name"],
            "category": ent["category"],
            "unit": ent["unit"],
            "aliases": ent.get("aliases", []),
            "description": ent["description"],
            "breakdowns": list(ent.get("breakdown_dimensions", {}).keys()),
            "active_concepts": active_concepts,
            "vector": vec,
        })

    payload = {
        "model": "countdb-hybrid-concept-ngram-128d-v2",
        "dimensions": EMBED_DIM,
        "concept_axes": [
            {"index": i, "name": name, "keywords": kws}
            for i, (name, kws) in enumerate(CONCEPT_AXES)
        ],
        "entities": records,
    }

    if write_disk:
        out_path = state.root / "derived" / "embeddings" / "entities.json"
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

    return payload


def search_entities(
    state: RepositoryState,
    query: str,
    top_k: int = 5,
    embedding_index: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    idx = embedding_index or build_entity_embeddings(state, write_disk=False)
    q_vec = embed_text(query)
    q_tokens = set(normalize_tokens(query))
    q_low = query.strip().lower()

    results: list[dict[str, Any]] = []
    for rec in idx["entities"]:
        sim = cosine_similarity(q_vec, rec["vector"])
        doc_tokens = set(normalize_tokens(
            f"{rec['entity_id']} {rec['name']} {' '.join(rec['aliases'])} {' '.join(rec['breakdowns'])}"
        ))
        overlap = len(q_tokens & doc_tokens) / max(1, len(q_tokens))
        exact_bonus = (
            0.20
            if (q_low == rec["entity_id"].lower() or q_low in [a.lower() for a in rec["aliases"]])
            else 0.0
        )
        hybrid_score = min(1.0, max(0.0, 0.72 * sim + 0.28 * overlap + exact_bonus))
        results.append({
            "entity_id": rec["entity_id"],
            "name": rec["name"],
            "category": rec["category"],
            "unit": rec["unit"],
            "cosine_similarity": round(sim, 4),
            "hybrid_score": round(hybrid_score, 4),
            "active_concepts": rec["active_concepts"],
            "breakdowns": rec["breakdowns"],
        })

    results.sort(key=lambda r: (r["hybrid_score"], r["cosine_similarity"]), reverse=True)
    return results[:top_k]
