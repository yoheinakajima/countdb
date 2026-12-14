"""Source licences: the overlay in data/sources/licences.json and how a source's terms are worked out.

Most sources are defined inside append-only ledger changesets, which are never edited, and many of them
record no `license`. data/sources/licences.json holds what is known about them afterwards:

    { "<source id>": {"license": "CC BY 4.0", "license_url": "https://...", "commercial_use": "yes",
                      "attribution": "...", "note": "...", "override": false}, ... }

(schemas/licences.schema.json). An entry fills in a source that has no `license` of its own; it replaces
a source's own `license` only when it says `override: true`. The loader applies it (apply_overlay) without
touching the ledger's records; the site build and the agent kit read the result through effective().

`commercial_use` is "yes" (the terms allow commercial reuse), "no" (non-commercial only) or "unclear"
(say nothing certain, read the source's terms). A source with its own `license` and no overlay entry gets
its answer from classify(), which only says "yes" or "no" for licences it knows by name.

check_licences(state_or_sources) lists problems as strings, for `validate` to report; it makes an unknown
source id an error.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Mapping

OVERLAY_PATH = Path("data") / "sources" / "licences.json"
SCHEMA_PATH = Path("schemas") / "licences.schema.json"
COMMERCIAL_VALUES = ("yes", "no", "unclear")
ENTRY_FIELDS = ("license", "license_url", "commercial_use", "attribution", "note", "override")

_CC = "https://creativecommons.org/licenses"
# Licences known by name: (pattern, commercial reuse, address of the licence text or None). First match wins.
_KNOWN: tuple[tuple[re.Pattern[str], str, str | None], ...] = tuple(
    (re.compile(p, re.I), cu, url) for p, cu, url in (
        (r"non-?commercial|\bBY-NC\b|\bNC-(?:SA|ND)\b", "no", None),
        (r"Eurostat reuse policy", "yes", "https://ec.europa.eu/eurostat/about-us/policies/copyright"),
        (r"\bCC0\b", "yes", "https://creativecommons.org/publicdomain/zero/1.0/"),
        (r"\bCC BY-SA 4\.0\b", "yes", f"{_CC}/by-sa/4.0/"),
        (r"\bCC BY 3\.0 IGO\b", "yes", f"{_CC}/by/3.0/igo/"),
        (r"\bCC BY-IGO\b", "yes", f"{_CC}/by/3.0/igo/"),
        (r"\bCC BY 4\.0\b", "yes", f"{_CC}/by/4.0/"),
        (r"\bCC BY 3\.0\b", "yes", f"{_CC}/by/3.0/"),
        (r"Creative Commons Attribution International \(CC BY\)", "yes", f"{_CC}/by/4.0/"),
        (r"\bODbL\b|Open Database License", "yes", "https://opendatacommons.org/licenses/odbl/1-0/"),
        (r"Open Government Licence v3", "yes", "https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/"),
        (r"Licence Ouverte|Etalab", "yes", "https://www.etalab.gouv.fr/licence-ouverte-open-licence/"),
        (r"Datenlizenz Deutschland", "yes", "https://www.govdata.de/dl-de/by-2-0"),
        (r"public domain", "yes", None),
        (r"compatible with CC BY 4\.0", "yes", None),
    ))


def classify(license_text: str | None) -> tuple[str, str | None]:
    """(commercial_use, licence address) for a licence written as text; ("unclear", None) when not known by name."""
    text = (license_text or "").strip()
    if not text:
        return "unclear", None
    for pattern, cu, url in _KNOWN:
        if pattern.search(text):
            return cu, url
    return "unclear", None


def load_overlay(root: Path | str) -> dict[str, dict[str, Any]]:
    """The overlay of a repository checkout, {} when it has none."""
    path = Path(root) / OVERLAY_PATH
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def _applies(source: Mapping[str, Any], entry: Mapping[str, Any]) -> bool:
    return bool(entry.get("override")) or not source.get("license")


def apply_overlay(sources: dict[str, dict[str, Any]], overlay: Mapping[str, Mapping[str, Any]]) -> int:
    """Replace each source the overlay applies to with a copy that carries the entry's terms (the original
    record is shared with the raw ledger files and stays as it is). Unknown ids are skipped (check_licences
    reports them). Returns how many sources changed."""
    n = 0
    for sid, entry in overlay.items():
        src = sources.get(sid)
        if src is None or not _applies(src, entry):
            continue
        merged = dict(src)
        for key in ("license", "license_url", "commercial_use", "attribution"):
            if entry.get(key):
                merged[key] = entry[key]
        if entry.get("note"):
            merged["license_note"] = entry["note"]
        sources[sid] = merged
        n += 1
    return n


def effective(source: Mapping[str, Any]) -> dict[str, str]:
    """A source's terms as shown: license, license_url, commercial_use, attribution, license_note (only the
    ones there are, commercial_use always). Reads what apply_overlay left on the record, and works out the
    rest from the licence text."""
    lic = source.get("license") or ""
    cu, url = classify(lic)
    out = {"license": lic, "license_url": source.get("license_url") or url or "",
           "commercial_use": source.get("commercial_use") or cu,
           "attribution": source.get("attribution") or "", "license_note": source.get("license_note") or ""}
    return {k: v for k, v in out.items() if v or k == "commercial_use"}


def check_licences(sources: Any, overlay: Mapping[str, Any] | None = None, root: Path | str | None = None) -> list[str]:
    """Problems in the overlay, as messages (empty when it is sound). `sources` is a RepositoryState or a
    mapping of source id to source; `overlay` defaults to the one at `root` (or the state's root).
    Errors: unreadable file, an entry that is not an object, unknown source id, unknown or badly typed
    fields, a commercial_use that is not yes/no/unclear, a licence address that is not http(s), an
    `override` on a source with no licence of its own (it would change nothing)."""
    known = getattr(sources, "sources", sources)
    if overlay is None:
        base = root if root is not None else getattr(sources, "root", None)
        if base is None:
            return []
        try:
            overlay = load_overlay(base)
        except (OSError, ValueError) as exc:
            return [f"{OVERLAY_PATH}: cannot read: {exc}"]
    errors: list[str] = []
    if not isinstance(overlay, dict):
        return [f"{OVERLAY_PATH}: must be an object mapping source ids to entries"]
    for sid, entry in sorted(overlay.items()):
        where = f"{OVERLAY_PATH}[{sid}]"
        if sid not in known:
            errors.append(f"{where}: unknown source id")
        if not isinstance(entry, dict):
            errors.append(f"{where}: must be an object")
            continue
        for key in sorted(set(entry) - set(ENTRY_FIELDS)):
            errors.append(f"{where}: unknown field '{key}'")
        lic = entry.get("license")
        if not isinstance(lic, str) or len(lic.strip()) < 2:
            errors.append(f"{where}: license is required (text)")
        if entry.get("commercial_use") not in COMMERCIAL_VALUES:
            errors.append(f"{where}: commercial_use must be one of {', '.join(COMMERCIAL_VALUES)}")
        url = entry.get("license_url")
        if url is not None and not (isinstance(url, str) and re.match(r"^https?://\S+$", url)):
            errors.append(f"{where}: license_url must be an http(s) address")
        for key in ("attribution", "note"):
            if key in entry and not isinstance(entry[key], str):
                errors.append(f"{where}: {key} must be text")
        if "override" in entry and not isinstance(entry["override"], bool):
            errors.append(f"{where}: override must be true or false")
        src = known.get(sid) if hasattr(known, "get") else None
        if entry.get("override") is True and src is not None and not src.get("license"):
            errors.append(f"{where}: override: true on a source with no licence of its own does nothing; drop it")
    return errors


def redundant_entries(sources: Any, overlay: Mapping[str, Any]) -> list[str]:
    """Entries that change nothing: the source has its own licence and the entry does not override it."""
    known = getattr(sources, "sources", sources)
    return sorted(sid for sid, e in overlay.items() if sid in known and known[sid].get("license") and not e.get("override"))
