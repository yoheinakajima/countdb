"""Register first-level divisions (states, provinces, regions) for every country that has none yet.

Sources (the same files scripts/build_geo.sh draws the map shapes from):
  Natural Earth v5.1.2 admin-1 states/provinces, 1:10m (public domain)
  geoBoundaries gbOpen ADM1 for Kenya, Nepal, Bangladesh and Pakistan, and OCHA's COD-AB for Ghana, where Natural
  Earth still has divisions that were replaced (Kenya's provinces in 2013, Bangladesh's Mymensingh in 2015, Nepal's
  provinces in 2015, Pakistan's FATA merger in 2018, Ghana's six new regions in 2019). See REPLACE.
Region ids are "iso:" + the division's ISO 3166-2 code, as for the divisions already listed.

Writes:
  data/regions/09_world_admin1.json   the new regions
  scripts/admin1_ne_codes.csv         Natural Earth feature (adm1_code) -> region id, read by scripts/build_geo.sh
  scripts/admin1_replace_codes.csv    replacement file + division name -> region id, read by scripts/build_geo.sh

A country is left out when CountDB already lists divisions or NUTS regions under it, when Natural Earth has
fewer than two coded divisions for it, or when it is in SKIP: Natural Earth's units are municipalities, far finer
than the country's first level, in Latvia, Malta and North Macedonia; they predate reforms in Morocco (12 regions
since 2015) and the DR Congo (26 provinces since 2015), for which no openly licensed current boundaries are used yet.

    python scripts/build_world_admin1.py <cache-dir with the files named in build_geo.sh>
"""
from __future__ import annotations

import csv
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "regions" / "09_world_admin1.json"
CODES = ROOT / "scripts" / "admin1_ne_codes.csv"
REPL_CODES = ROOT / "scripts" / "admin1_replace_codes.csv"
SKIP = {"LV", "MT", "MK", "MA", "CD"}
# Country -> (file in the cache, field with the division name, field with its ISO 3166-2 code or None).
REPLACE = {
    "KE": ("gb_KEN.geojson", "shapeName", "shapeISO"),
    "NP": ("gb_NPL.geojson", "shapeName", None),
    "BD": ("gb_BGD.geojson", "shapeName", "shapeISO"),
    "PK": ("gb_PAK.geojson", "shapeName", "shapeISO"),
    "GH": ("gha_admin1.geojson", "adm1_name", None),
}
# Codes for files without them (ISO 3166-2:NP and ISO 3166-2:GH as revised for the new provinces and regions),
# and English names where the file uses an old or misspelt one.
REPL_CODE = {
    ("NP", "Biratnagar"): "NP-P1", ("NP", "Janakpur"): "NP-P2", ("NP", "Bagmati"): "NP-P3", ("NP", "Gandaki"): "NP-P4",
    ("NP", "Lumbini"): "NP-P5", ("NP", "Karnali"): "NP-P6", ("NP", "Sudurpaschim"): "NP-P7",
    ("GH", "Ashanti"): "GH-AH", ("GH", "Central"): "GH-CP", ("GH", "Eastern"): "GH-EP", ("GH", "Greater Accra"): "GH-AA",
    ("GH", "Upper East"): "GH-UE", ("GH", "Upper West"): "GH-UW", ("GH", "Western"): "GH-WP", ("GH", "Western North"): "GH-WN",
    ("GH", "Ahafo"): "GH-AF", ("GH", "Bono"): "GH-BO", ("GH", "Bono East"): "GH-BE", ("GH", "Northern East"): "GH-NE",
    ("GH", "Savannah"): "GH-SV", ("GH", "Northern"): "GH-NP", ("GH", "Oti"): "GH-OT", ("GH", "Volta"): "GH-TV",
}
REPL_NAME = {
    "NP-P1": "Koshi", "NP-P2": "Madhesh", "NP-P7": "Sudurpashchim", "GH-NE": "North East", "BD-E": "Rajshahi",
    "BD-A": "Barishal", "BD-B": "Chattogram", "KE-41": "Tharaka-Nithi", "PK-JK": "Azad Jammu and Kashmir",
}
# Natural Earth swaps Moscow's two codes: its RU-MOW feature is the oblast and RU-MOS the city.
NE_CODE = {"RU-MOW": "RU-MOS", "RU-MOS": "RU-MOW"}
# Single Natural Earth features (by adm1_code) whose ISO code is wrong or missing:
#   Bosnia and Herzegovina: Posavina canton is coded BA-SRP but lies in the Federation (BA-BIH), and Republika
#   Srpska's seven regions carry placeholder codes (BA-X0n~); they make up BA-SRP.
#   Solomon Islands: Western province is coded SB-CH (Choiseul's code); it is SB-WE.
#   Iran: Alborz (split from Tehran in 2010) is coded IR-07 (Tehran's); it is IR-32 (Natural Earth keeps Iran's
#   pre-2018 numbering, under which Alborz was added as IR-32).
#   Liberia's Gbarpolu and River Gee, Azerbaijan's Shusha and Tajikistan's Districts of Republican Subordination
#   carry placeholder codes.
FEATURE_CODE = {
    "BIH-3153": "BA-BIH", "BIH-4801": "BA-SRP", "BIH-4802": "BA-SRP", "BIH-4804": "BA-SRP", "BIH-4805": "BA-SRP",
    "BIH-4806": "BA-SRP", "BIH-4807": "BA-SRP", "BIH-4808": "BA-SRP", "SLB-3507": "SB-WE", "IRN-5490": "IR-32",
    "LBR-1459": "LR-GP", "LBR-1458": "LR-RG", "AZE-5565": "AZ-SUS", "TJK-368": "TJ-RA",
}
# Names where Natural Earth's English name is wrong or shared by two divisions.
NAME = {
    "RU-AL": "Altai Republic", "RU-ALT": "Altai Krai", "RU-MOW": "Moscow", "RU-MOS": "Moscow Oblast",
    "GY-ES": "Essequibo Islands-West Demerara", "TT-ETO": "Eastern Tobago", "TT-WTO": "Western Tobago",
    "BM-HA": "City of Hamilton", "BM-HAM": "Hamilton Parish", "SC-13": "Grand'Anse Mahé", "SC-14": "Grand'Anse Praslin",
    "YE-SA": "Amanat Al Asimah (Sana'a city)", "YE-SN": "Sana'a Governorate", "UZ-TK": "Tashkent", "UZ-TO": "Tashkent Region",
    "AZ-LA": "Lankaran (city)", "AZ-LAN": "Lankaran District",
    # Natural Earth's English name is a neighbour's, a macro-region's or a fragment, or the code covers several
    # features and the first one's name was taken.
    "BA-BIH": "Federation of Bosnia and Herzegovina", "BA-SRP": "Republika Srpska", "BA-BRC": "Brčko District",
    "SB-CH": "Choiseul", "SB-WE": "Western", "IR-07": "Tehran", "IR-32": "Alborz", "LR-GP": "Gbarpolu",
    "LR-RG": "River Gee", "AZ-SUS": "Shusha", "TJ-RA": "Districts of Republican Subordination", "TJ-SU": "Sughd",
    "PA-1": "Bocas del Toro", "ML-3": "Sikasso", "VN-39": "Dong Nai", "VN-53": "Bac Kan", "VN-66": "Hung Yen",
    "PG-NSB": "Bougainville", "PH-SUN": "Surigao del Norte", "PH-MNL": "Metro Manila", "PH-LAN": "Lanao del Norte",
    "PH-SCO": "South Cotabato", "PH-ZMB": "Zambales", "PH-DAV": "Davao del Norte", "KH-5": "Kampong Speu",
    "LY-TN": "Tajura wa an Nawahi al Arba", "MG-D": "Antsiranana", "MG-F": "Fianarantsoa", "MG-M": "Mahajanga",
    "MG-U": "Toliara", "MG-T": "Antananarivo", "MG-A": "Toamasina", "SD-DS": "South Darfur",
}
QID = re.compile(r"^Q[0-9]+$")


def registered_regions() -> dict[str, dict]:
    """Every region CountDB lists: the registry files plus regions declared inside changesets."""
    out: dict[str, dict] = {}
    for fp in sorted((ROOT / "data" / "regions").glob("*.json")):
        if fp == OUT:
            continue
        for r in json.loads(fp.read_text()):
            out[r["id"]] = r
    for fp in sorted((ROOT / "ledger").rglob("*.json")):
        text = fp.read_text()
        if '"regions"' not in text:
            continue
        for r in json.loads(text).get("regions", []):
            out[r["id"]] = r
    return out


def main(cache: str) -> None:
    ne_path = Path(cache) / "ne_10m_admin_1_states_provinces.geojson"
    regions = registered_regions()
    countries = {rid for rid, r in regions.items() if r["level"] == "country"}
    covered = {r["parent_id"] for r in regions.values() if r["level"] in ("admin1", "admin2") and r.get("parent_id")}
    covered |= {"iso:" + rid[5:7] for rid in regions if rid.startswith("nuts:")} | {"iso:GR"}  # Eurostat writes Greece EL

    features = json.loads(Path(ne_path).read_text())["features"]
    groups: dict[str, list[dict]] = defaultdict(list)
    for f in features:
        p = f["properties"]
        code, a2 = FEATURE_CODE.get(p.get("adm1_code"), p.get("iso_3166_2") or ""), p.get("iso_a2") or ""
        if "~" in code or not re.fullmatch(r"[A-Z]{2}-[A-Z0-9]{1,3}", code) or not code.startswith(a2 + "-"):
            continue
        cid = "iso:" + a2
        if cid not in countries or cid in covered or a2 in SKIP or a2 in REPLACE:
            continue
        groups[NE_CODE.get(code, code) if p.get("adm1_code") not in FEATURE_CODE else code].append(p)

    by_country: dict[str, list[str]] = defaultdict(list)
    for code in groups:
        by_country[code[:2]].append(code)
    new, rows = [], []
    for a2, codes in sorted(by_country.items()):
        if len(codes) < 2:
            continue
        mains = {c: sorted(groups[c], key=lambda p: -(p.get("area_sqkm") or 0))[0] for c in codes}
        english = {c: (p.get("name_en") or p.get("name") or c).strip() for c, p in mains.items()}
        seen = defaultdict(int)
        for n in english.values():
            seen[n] += 1
        for code in sorted(codes):
            ps = sorted(groups[code], key=lambda p: -(p.get("area_sqkm") or 0))
            main_p = ps[0]
            rid = "iso:" + code
            if rid in regions:
                continue
            # English names, as for the divisions already listed; two divisions sharing one are told apart by
            # their type unless NAME settles it.
            name = NAME.get(code) or english[code]
            if code not in NAME and seen[name] > 1 and main_p.get("type_en"):
                name = f"{name} {main_p['type_en'].split('|')[0]}"
            aliases = []
            for p in ps:
                for a in [p.get("name"), p.get("name_en"), p.get("name_local"), *(str(p.get("name_alt") or "").split("|"))]:
                    a = (a or "").strip()
                    if a and a != name and a not in aliases:
                        aliases.append(a)
            r = {"id": rid, "name": name, "level": "admin1", "parent_id": "iso:" + a2, "iso_code": code}
            qid = str(main_p.get("wikidataid") or "")
            if QID.match(qid):
                r["wikidata_qid"] = qid
            if aliases:
                r["aliases"] = aliases[:6]
            new.append(r)
            rows.extend((p["adm1_code"], rid) for p in ps)

    repl_rows = []
    for a2, (fname, name_f, code_f) in sorted(REPLACE.items()):
        if "iso:" + a2 not in countries or "iso:" + a2 in covered:
            continue
        for f in json.loads((Path(cache) / fname).read_text())["features"]:
            p = f["properties"]
            src_name = p[name_f]
            code = (p.get(code_f) if code_f else None) or REPL_CODE[(a2, src_name)]
            rid = "iso:" + code
            name = REPL_NAME.get(code, src_name)
            r = {"id": rid, "name": name, "level": "admin1", "parent_id": "iso:" + a2, "iso_code": code}
            if name != src_name:
                r["aliases"] = [src_name]
            new.append(r)
            repl_rows.append((fname, src_name, rid, name))
    new.sort(key=lambda r: (r["parent_id"], r["id"]))

    OUT.write_text(json.dumps(new, indent=2, ensure_ascii=False) + "\n")
    with REPL_CODES.open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["file", "source_name", "region_id", "name"])
        w.writerows(sorted(repl_rows))
    with CODES.open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["adm1_code", "region_id"])
        w.writerows(sorted(rows))
    print(f"wrote {OUT.relative_to(ROOT)}: {len(new)} regions in {len({r['parent_id'] for r in new})} countries")


if __name__ == "__main__":
    main(sys.argv[1])
