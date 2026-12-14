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

Every source also gets a normalised `reuse` tag list (REUSE_TAGS): open (public domain, CC0, CC BY, OGL,
attribution-only), share_alike (CC BY-SA, ODbL), non_commercial (any NC terms), no_derivatives (any ND), restricted
(no redistribution, permission needed, all rights reserved) or unclear (no terms found). Combinations are
allowed (CC BY-NC-SA: non_commercial + share_alike); restricted and unclear stand alone. An entry may state
`reuse`; otherwise reuse_from_license() works it out from the licence text (SPDX ids and the common free-text
forms), and anything it cannot classify is unclear. data/sources/public_filter.json ({"exclude_reuse": []})
lets the public build leave out the figures of sources carrying an excluded tag (apply_public_filter).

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
PUBLIC_FILTER_PATH = Path("data") / "sources" / "public_filter.json"
ENTRY_FIELDS = ("license", "license_url", "commercial_use", "attribution", "attribution_required", "evidence_url",
                "confidence", "reuse", "note", "override")
# Canonical order of tags in a list; one letter each in the latest tables (their rows are 46,000).
REUSE_TAGS = ("open", "non_commercial", "share_alike", "no_derivatives", "restricted", "unclear")
REUSE_CODE = {"open": "o", "non_commercial": "n", "share_alike": "s", "no_derivatives": "d", "restricted": "r", "unclear": "u"}

_CC = "https://creativecommons.org/licenses"
_RE = lambda p: re.compile(p, re.I)  # noqa: E731
_NC = _RE(r"non-?commercial|\bnc\b")
_ND = _RE(r"\bnd\b|no[- ]?derivs|no[- ]derivatives")
_SA = _RE(r"\bsa\b|share-?alike|\bodbl\b|open database licen[cs]e")
_OPEN = _RE(r"\bcc0\b|\bcc[- ]by\b|creative commons attribution|\bpddl\b|\bodc-by\b|public domain|"
            r"open government licen[cs]e|\bogl\b|licence ouverte|\betalab\b|datenlizenz deutschland|"
            r"\bmit\b|apache-2\.0|compatible with cc by|eurostat reuse policy|us government work|"
            # attribution-only terms in words
            r"data licen[cs]e germany|statistics canada open licen[cs]e|free (re)?use|reuse with attribution|libre uso|"
            r"source (citation required|to be cited)")
_RESTRICTED = _RE(r"^copyright\b|all rights reserved|no redistribution|permission (is )?required|not be redistributed")


def reuse_from_license(text: str | None) -> list[str]:
    """The reuse tags a licence written as text (an SPDX id or free text) stands for; ["unclear"] when it cannot
    be classified. Not a legal reading: it only recognises licences by name."""
    t = (text or "").strip()
    if not t:
        return ["unclear"]
    tags = {tag for tag, pat in (("non_commercial", _NC), ("no_derivatives", _ND), ("share_alike", _SA)) if pat.search(t)}
    if tags:
        return normalise_reuse(tags)
    if _OPEN.search(t):
        return ["open"]
    if _RESTRICTED.search(t):
        return ["restricted"]
    return ["unclear"]


def normalise_reuse(tags: Any) -> list[str]:
    """Tags in canonical order, without repeats; restricted and unclear stand alone (restricted wins)."""
    have = [t for t in REUSE_TAGS if t in set(tags)]
    for alone in ("restricted", "unclear"):
        if alone in have:
            return [alone]
    return have or ["unclear"]


def reuse_code(tags: list[str]) -> str:
    """The tags as letters, in canonical order: "o", "ns", "u"."""
    return "".join(REUSE_CODE[t] for t in tags)


def commercial_from_reuse(tags: list[str]) -> str:
    if "non_commercial" in tags:
        return "no"
    return "yes" if tags and set(tags) <= {"open", "share_alike", "no_derivatives"} else "unclear"


_URLS: tuple[tuple[re.Pattern[str], str], ...] = tuple(
    (re.compile(p, re.I), url) for p, url in (
        (r"Eurostat reuse policy", "https://ec.europa.eu/eurostat/about-us/policies/copyright"),
        (r"\bCC0\b", "https://creativecommons.org/publicdomain/zero/1.0/"),
        (r"\bCC BY-NC-SA 4\.0\b", f"{_CC}/by-nc-sa/4.0/"),
        (r"\bCC BY-NC-ND 4\.0\b", f"{_CC}/by-nc-nd/4.0/"),
        (r"\bCC BY-NC-SA 3\.0 IGO\b", f"{_CC}/by-nc-sa/3.0/igo/"),
        (r"\bCC BY-NC-SA 3\.0\b", f"{_CC}/by-nc-sa/3.0/"),
        (r"\bCC BY-SA 4\.0\b", f"{_CC}/by-sa/4.0/"),
        (r"\bCC BY 3\.0 IGO\b", f"{_CC}/by/3.0/igo/"),
        (r"\bCC BY-IGO\b", f"{_CC}/by/3.0/igo/"),
        (r"\bCC BY 4\.0\b", f"{_CC}/by/4.0/"),
        (r"\bCC BY 3\.0\b", f"{_CC}/by/3.0/"),
        (r"Creative Commons Attribution International \(CC BY\)", f"{_CC}/by/4.0/"),
        (r"\bODbL\b|Open Database License", "https://opendatacommons.org/licenses/odbl/1-0/"),
        (r"Open Government Licence v3", "https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/"),
        (r"Licence Ouverte|Etalab", "https://www.etalab.gouv.fr/licence-ouverte-open-licence/"),
        (r"Datenlizenz Deutschland", "https://www.govdata.de/dl-de/by-2-0"),
    ))


def classify(license_text: str | None) -> tuple[str, str | None]:
    """(commercial_use, licence address) for a licence written as text; ("unclear", None) when not known by name."""
    text = (license_text or "").strip()
    if not text:
        return "unclear", None
    url = next((u for p, u in _URLS if p.search(text)), None)
    return commercial_from_reuse(reuse_from_license(text)), url


def load_overlay(root: Path | str) -> dict[str, dict[str, Any]]:
    """The overlay of a repository checkout, {} when it has none."""
    path = Path(root) / OVERLAY_PATH
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def _applies(source: Mapping[str, Any], entry: Mapping[str, Any]) -> bool:
    return bool(entry.get("override")) or not source.get("license")


# What apply_overlay may add to a source record beyond the fields the source schema allows (the source's own
# `license` is allowed). Strip these to get a record that is valid against schemas/source.schema.json again.
OVERLAY_KEYS = ("license_url", "commercial_use", "attribution", "attribution_required", "evidence_url", "confidence",
                "reuse", "license_note")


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
        for key in ("license", "license_url", "commercial_use", "attribution", "evidence_url", "confidence"):
            if entry.get(key):
                merged[key] = entry[key]
        if entry.get("reuse"):
            merged["reuse"] = list(entry["reuse"])
        if "attribution_required" in entry:
            merged["attribution_required"] = entry["attribution_required"]
        if entry.get("note"):
            merged["license_note"] = entry["note"]
        sources[sid] = merged
        n += 1
    return n


def effective(source: Mapping[str, Any]) -> dict[str, Any]:
    """A source's terms as shown: license, license_url, commercial_use, reuse (a list of tags, always at least
    ["unclear"]), and attribution, attribution_required, evidence_url, confidence, license_note when there are any.
    Reads what apply_overlay left on the record, and works out the rest from the licence text."""
    lic = source.get("license") or ""
    _, url = classify(lic)
    reuse = normalise_reuse(source["reuse"]) if source.get("reuse") else reuse_from_license(lic)
    cu = source.get("commercial_use")
    if not source.get("reuse") and reuse == ["unclear"] and cu == "no":
        reuse = ["non_commercial"]
    out: dict[str, Any] = {"license": lic, "license_url": source.get("license_url") or url or "",
                           "commercial_use": cu or commercial_from_reuse(reuse), "reuse": reuse,
                           "attribution": source.get("attribution") or "",
                           "attribution_required": source.get("attribution_required"),
                           "evidence_url": source.get("evidence_url") or "", "confidence": source.get("confidence") or "",
                           "license_note": source.get("license_note") or ""}
    return {k: v for k, v in out.items() if v not in ("", None) or k in ("commercial_use", "reuse")}


def load_public_filter(root: Path | str) -> list[str]:
    """The reuse tags the public build leaves out (data/sources/public_filter.json, default none)."""
    path = Path(root) / PUBLIC_FILTER_PATH
    if not path.exists():
        return []
    exclude = json.loads(path.read_text(encoding="utf-8")).get("exclude_reuse") or []
    bad = [t for t in exclude if t not in REUSE_TAGS]
    if bad:
        raise ValueError(f"{PUBLIC_FILTER_PATH}: unknown reuse tags {bad}; use {list(REUSE_TAGS)}")
    return list(exclude)


def apply_public_filter(state: Any, exclude: list[str]) -> dict[str, int]:
    """Leave out of `state` (in memory only: the ledger is not touched) every source carrying an excluded reuse tag
    and every observation citing one, so the figures reach no site output or agent table. Returns what was left out.
    An observation that corrects a left-out one is not left out unless its own source is excluded."""
    if not exclude:
        return {"sources": 0, "observations": 0}
    out = {s for s, rec in state.sources.items() if set(effective(rec)["reuse"]) & set(exclude)}
    gone = [oid for oid, o in state.observations.items() if (o.get("citation") or {}).get("source_id") in out]
    for oid in gone:
        del state.observations[oid]
    for sid in out:
        del state.sources[sid]
    return {"sources": len(out), "observations": len(gone)}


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
        reuse = entry.get("reuse")
        if reuse is not None:
            if not (isinstance(reuse, list) and reuse and all(t in REUSE_TAGS for t in reuse) and len(set(reuse)) == len(reuse)):
                errors.append(f"{where}: reuse must be a list of distinct tags from {', '.join(REUSE_TAGS)}")
            else:
                if len(reuse) > 1 and ({"restricted", "unclear"} & set(reuse)):
                    errors.append(f"{where}: restricted and unclear stand alone in reuse")
                cu = entry.get("commercial_use")
                if cu == "yes" and ({"non_commercial", "restricted"} & set(reuse)):
                    errors.append(f"{where}: commercial_use yes contradicts reuse {reuse}")
                if cu == "no" and not ({"non_commercial", "restricted"} & set(reuse)):
                    errors.append(f"{where}: commercial_use no needs non_commercial or restricted in reuse")
        for key in ("evidence_url",):
            if key in entry and not (isinstance(entry[key], str) and re.match(r"^https?://\S+$", entry[key])):
                errors.append(f"{where}: {key} must be an http(s) address")
        if "confidence" in entry and not isinstance(entry["confidence"], str):
            errors.append(f"{where}: confidence must be text")
        if "attribution_required" in entry and not isinstance(entry["attribution_required"], bool):
            errors.append(f"{where}: attribution_required must be true or false")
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
