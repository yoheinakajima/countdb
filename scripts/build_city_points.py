#!/usr/bin/env python3
"""Write the world city points file for the explorer from scripts/world_cities.csv.

scripts/world_cities.csv: id,lon,lat (GeoNames points, CC BY 4.0) for every non-US city registered in
data/regions/10_world_cities.json. Writes site/data/geo/places-world.json (one file, so the site stays within
the artifact's file limit) and lists it under "dots" in site/data/geo/index.json for every country that has
cities. The US file, places-us.json, is built by build_geo.sh.
"""
import csv, json, pathlib, sys
ROOT = pathlib.Path(__file__).resolve().parent.parent
GEO = ROOT / "site" / "data" / "geo"
regions = {r["id"]: r for r in json.loads((ROOT / "data" / "regions" / "10_world_cities.json").read_text())}
rows, countries = [], set()
for row in csv.DictReader(open(ROOT / "scripts" / "world_cities.csv", newline="")):
    if row["id"] not in regions:
        sys.exit(f"{row['id']} is not a registered city")
    countries.add(row["id"].split(":")[1].split("-")[0])
    rows.append([row["id"], round(float(row["lon"]), 3), round(float(row["lat"]), 3)])
for old in GEO.glob("places-*.json"):
    if old.name not in ("places-us.json", "places-world.json"):
        old.unlink()
(GEO / "places-world.json").write_text(json.dumps({"about": "World cities (UN Demographic Yearbook); point = GeoNames (CC BY 4.0)", "columns": ["id", "lon", "lat"], "rows": sorted(rows)}, separators=(",", ":")) + "\n")
index = json.loads((GEO / "index.json").read_text())
index["dots"] = {"iso:US": "places-us.json", **{f"iso:{cc.upper()}": "places-world.json" for cc in sorted(countries)}}
(GEO / "index.json").write_text(json.dumps(index) + "\n")
print(f"{len(rows)} cities in {len(countries)} countries")
