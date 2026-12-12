#!/usr/bin/env bash
# Builds site/data/geo.json: one TopoJSON of the explorer's map shapes, whose
# feature ids are CountDB region ids (iso:JP, iso:US-CA, iso:MX-CMX, fips:53033 ...).
#
# Only needed when boundaries change; the output is committed. Needs Node (npx).
#   scripts/build_geo.sh [cache-dir]
#
# Sources (all public domain or ISC):
#   Natural Earth v5.1.2  admin-0 countries 50m, admin-1 states/provinces 50m (US, Canada, China)
#                         and 10m (Mexico and 14 more countries; France, Italy, Spain and the UK are
#                         dissolved from departments/provinces/counties via scripts/admin1_groups.csv)
#   us-atlas 3.0.1        Washington counties (Census 2017 cartographic boundaries)
#   scripts/places.csv    city points (approximate city-center coordinates)
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
CACHE="${1:-${TMPDIR:-/tmp}/countdb-geo-cache}"
OUT="$ROOT/site/data/geo.json"
MS=(npx --yes mapshaper@0.8.22)
NE=https://raw.githubusercontent.com/nvkelso/natural-earth-vector/v5.1.2/geojson

mkdir -p "$CACHE"; cd "$CACHE"
for f in ne_50m_admin_0_countries ne_50m_admin_1_states_provinces ne_10m_admin_1_states_provinces; do
  [ -s "$f.geojson" ] || curl -sSfL -o "$f.geojson" "$NE/$f.geojson"
done
[ -s counties-10m.json ] || curl -sSfL -o counties-10m.json https://cdn.jsdelivr.net/npm/us-atlas@3.0.1/counties-10m.json

# Countries (ISO_A2_EH fixes France and Norway, whose ISO_A2 is -99), then continents dissolved from them.
# Australia's outlying islands share its code, so features are merged by id, keeping the largest one's name.
"${MS[@]}" -i ne_50m_admin_0_countries.geojson \
  -each 'id = ISO_A2_EH != "-99" ? "iso:" + ISO_A2_EH : "ne:" + ADM0_A3, name = NAME,
         cont = CONTINENT.indexOf("Seven seas") == 0 ? "" : "cont:" + CONTINENT.toLowerCase().replace(/ /g, "_")' \
  -filter-fields id,name,cont \
  -sort 'this.area' descending -dissolve id copy-fields=name,cont \
  -simplify 14% weighted keep-shapes \
  -o countries.geojson format=geojson
"${MS[@]}" -i countries.geojson -filter 'cont != ""' -dissolve cont -rename-fields id=cont -o continents.geojson format=geojson

# States and provinces: US, Canada, China at 50m; Mexico only exists at 10m.
"${MS[@]}" -i ne_50m_admin_1_states_provinces.geojson \
  -filter '["USA", "CAN", "CHN"].indexOf(adm0_a3) > -1' \
  -each 'id = "iso:" + iso_3166_2, name = name' -filter-fields id,name \
  -simplify 12% weighted keep-shapes \
  -o admin1_50m.geojson format=geojson
"${MS[@]}" -i ne_10m_admin_1_states_provinces.geojson \
  -filter 'adm0_a3 == "MEX" && iso_3166_2.indexOf("~") < 0' \
  -each 'id = "iso:" + (iso_3166_2 == "MX-DIF" ? "MX-CMX" : iso_3166_2), name = name' -filter-fields id,name \
  -simplify 1.5% weighted keep-shapes \
  -o admin1_mx.geojson format=geojson

# First-level divisions of 14 more countries from the 10m layer. Codes map straight to region ids, except
# France, Italy, Spain and the UK, whose regions/nations are dissolved from smaller units (admin1_groups.csv).
"${MS[@]}" -i ne_10m_admin_1_states_provinces.geojson \
  -filter '["BRA","ARG","ZAF","IND","AUS","JPN","KOR","DEU","POL","TUR","FRA","ITA","ESP","GBR"].indexOf(adm0_a3) > -1 && iso_3166_2.indexOf("~") < 0' \
  -join "$ROOT/scripts/admin1_groups.csv" keys=iso_3166_2,ne_code string-fields=ne_code,region_id \
  -each 'id = region_id ? region_id : "iso:" + iso_3166_2, name = name_en || name' \
  -filter '["FRA","ITA","ESP","GBR"].indexOf(adm0_a3) < 0 || !!region_id' \
  -filter-fields id,name \
  -dissolve id copy-fields=name \
  -simplify 2.2% weighted keep-shapes \
  -o admin1_world.geojson format=geojson

# Washington's 39 counties (King County is fips:53033).
"${MS[@]}" -i counties-10m.json id-field=fips \
  -target counties -filter 'fips.indexOf("53") == 0' \
  -each 'id = "fips:" + fips' -filter-fields id,name \
  -simplify 40% weighted keep-shapes \
  -o counties_wa.geojson format=geojson

# City points: CountDB regions have no coordinates, so localities are listed in scripts/places.csv.
"${MS[@]}" -i "$ROOT/scripts/places.csv" -points x=lon y=lat -filter-fields id,name -o places.geojson format=geojson

"${MS[@]}" -i admin1_50m.geojson admin1_mx.geojson admin1_world.geojson combine-files -merge-layers name=admin1 -o admin1.geojson format=geojson
"${MS[@]}" -i countries.geojson continents.geojson admin1.geojson counties_wa.geojson places.geojson combine-files \
  -o "$OUT" format=topojson quantization=100000 id-field=id
echo "wrote $OUT ($(wc -c < "$OUT" | tr -d ' ') bytes)"
