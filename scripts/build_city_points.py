#!/usr/bin/env python3
"""Write per-country city point files for the explorer from scripts/world_cities.csv.

scripts/world_cities.csv: id,lon,lat (GeoNames points, CC BY 4.0) for every non-US city registered in
data/regions/10_world_cities.json. Writes site/data/geo/places-<cc>.json and records them under "dots" in
site/data/geo/index.json (the US file, places-us.json, is built by build_geo.sh).
"""
import csv, json, pathlib, sys
ROOT = pathlib.Path(__file__).resolve().parent.parent
GEO = ROOT / "site" / "data" / "geo"
regions = {r["id"]: r for r in json.loads((ROOT / "data" / "regions" / "10_world_cities.json").read_text())}
by_cc: dict[str, list] = {}
for row in csv.DictReader(open(ROOT / "scripts" / "world_cities.csv", newline="")):
    if row["id"] not in regions:
        sys.exit(f"{row['id']} is not a registered city")
    cc = row["id"].split(":")[1].split("-")[0]
    by_cc.setdefault(cc, []).append([row["id"], round(float(row["lon"]), 3), round(float(row["lat"]), 3)])
index = json.loads((GEO / "index.json").read_text())
dots = {"iso:US": "places-us.json"}
for old in GEO.glob("places-*.json"):
    if old.name != "places-us.json":
        old.unlink()
for cc, rows in sorted(by_cc.items()):
    name = f"places-{cc}.json"
    (GEO / name).write_text(json.dumps({"about": "World cities (UN Demographic Yearbook); point = GeoNames (CC BY 4.0)", "columns": ["id", "lon", "lat"], "rows": sorted(rows)}, separators=(",", ":")) + "\n")
    dots[f"iso:{cc.upper()}"] = name
index["dots"] = dots
(GEO / "index.json").write_text(json.dumps(index) + "\n")
print(f"{sum(len(v) for v in by_cc.values())} cities in {len(by_cc)} countries")
