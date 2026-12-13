#!/usr/bin/env bash
# Builds the explorer's map shapes, whose feature ids are CountDB region ids
# (iso:JP, iso:US-CA, iso:MX-CMX, nuts:AT13, fips:53033 ...):
#   site/data/geo.json             countries, continents, first-level regions and city points (loaded at start)
#   site/data/geo/admin2-<cc>.json  second-level regions of one country (loaded when that country is opened)
#   site/data/geo/index.json        which countries have an admin2 file, and ("dots") a city points file
#   site/data/geo/places-<cc>.json  world city points, from scripts/world_cities.csv (scripts/build_city_points.py)
#
# Only needed when boundaries change; the outputs are committed. Needs Node (npx).
#   scripts/build_geo.sh [cache-dir]
#
# Sources:
#   Natural Earth v5.1.2  (public domain) admin-0 countries 50m, admin-1 states/provinces 50m (US, Canada,
#                         China) and 10m (Mexico and 17 more countries; France, Italy, Spain and the UK are
#                         dissolved from departments/provinces/counties via scripts/admin1_groups.csv);
#                         10m for the first-level divisions of 149 more countries (scripts/admin1_ne_codes.csv)
#   geoBoundaries gbOpen  ADM1 of Kenya and Pakistan (public domain), Bangladesh (CC0), Nepal (CC BY 3.0 IGO)
#   OCHA COD-AB           Ghana's 16 regions (CC BY-IGO), via the Humanitarian Data Exchange
#   Eurostat GISCO NUTS 2024, 1:10 million (© EuroGeographics for the administrative boundaries)
#                         first-level regions of 17 European countries and NUTS 3 districts of Germany,
#                         France, Italy, Spain and Poland
#   US Census Bureau      2020 cartographic boundary file, counties, 1:5 million (public domain)
#   scripts/places.csv    city points (approximate city-center coordinates)
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
CACHE="${1:-${TMPDIR:-/tmp}/countdb-geo-cache}"
OUT="$ROOT/site/data/geo.json"
OUT2="$ROOT/site/data/geo"
GISCO=https://gisco-services.ec.europa.eu/distribution/v2/nuts/geojson
MS=(npx --yes mapshaper@0.8.22)
NE=https://raw.githubusercontent.com/nvkelso/natural-earth-vector/v5.1.2/geojson
GB=https://www.geoboundaries.org/data/snapshots/1c423398df24ddf6e730b116567d2181c9782778d0459c3f3b76ca2f9f12b6bc/gbOpen
GHA=https://data.humdata.org/dataset/dc4c17cf-59d9-478c-b2b7-acd889241194/resource/5fba52fa-faca-4d06-bafb-6cfc6485c553/download/gha_admin_boundaries.geojson.zip

mkdir -p "$CACHE"; cd "$CACHE"
for f in ne_50m_admin_0_countries ne_50m_admin_1_states_provinces ne_10m_admin_1_states_provinces; do
  [ -s "$f.geojson" ] || curl -sSfL -o "$f.geojson" "$NE/$f.geojson"
done
for l in 2 3; do
  [ -s nuts_l$l.geojson ] || curl -sSfL -o nuts_l$l.geojson "$GISCO/NUTS_RG_10M_2024_4326_LEVL_$l.geojson"
done
for c in KEN NPL BGD PAK; do
  [ -s gb_$c.geojson ] || curl -sSfL -o gb_$c.geojson "$GB/$c/ADM1/geoBoundaries-$c-ADM1.geojson"
done
if [ ! -s gha_admin1.geojson ]; then
  curl -sSfL -o gha_admin_boundaries.geojson.zip "$GHA" && unzip -o -q gha_admin_boundaries.geojson.zip gha_admin1.geojson
fi
if [ ! -s cb_2020_us_county_5m.shp ]; then
  curl -sSfL -o cb_2020_us_county_5m.zip https://www2.census.gov/geo/tiger/GENZ2020/shp/cb_2020_us_county_5m.zip
  unzip -o -q cb_2020_us_county_5m.zip
fi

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

# First-level divisions of 17 more countries from the 10m layer. Codes map straight to region ids, except
# France, Italy, Spain and the UK, whose regions/nations are dissolved from smaller units (admin1_groups.csv),
# and Bogotá, which Natural Earth codes like the surrounding Cundinamarca department.
"${MS[@]}" -i ne_10m_admin_1_states_provinces.geojson \
  -filter '["BRA","ARG","ZAF","IND","AUS","JPN","KOR","DEU","POL","TUR","FRA","ITA","ESP","GBR","CHL","COL","MYS"].indexOf(adm0_a3) > -1 && iso_3166_2.indexOf("~") < 0' \
  -join "$ROOT/scripts/admin1_groups.csv" keys=iso_3166_2,ne_code string-fields=ne_code,region_id \
  -each 'id = region_id ? region_id : (adm1_code == "COL-1399" ? "iso:CO-DC" : "iso:" + iso_3166_2), name = name_en || name' \
  -filter '["FRA","ITA","ESP","GBR"].indexOf(adm0_a3) < 0 || !!region_id' \
  -filter-fields id,name \
  -dissolve id copy-fields=name \
  -simplify 2.2% weighted keep-shapes \
  -o admin1_world.geojson format=geojson

# First-level divisions of every other country, from the same 10m layer, as listed by
# scripts/admin1_ne_codes.csv (written by scripts/build_world_admin1.py with data/regions/09_world_admin1.json).
"${MS[@]}" -i ne_10m_admin_1_states_provinces.geojson \
  -join "$ROOT/scripts/admin1_ne_codes.csv" keys=adm1_code,adm1_code string-fields=adm1_code,region_id \
  -filter '!!region_id' \
  -each 'id = region_id, name = name_en || name' -filter-fields id,name \
  -dissolve id copy-fields=name \
  -simplify 1.2% weighted keep-shapes \
  -o admin1_rest.geojson format=geojson

# Where Natural Earth still has replaced divisions, current ones from geoBoundaries (Kenya, Nepal, Bangladesh,
# Pakistan) and OCHA's COD-AB (Ghana), clipped to the country's outline (scripts/admin1_replace_codes.csv).
REPL=()
for f in gb_KEN gb_NPL gb_BGD gb_PAK gha_admin1; do
  cc=$(grep -m1 "^$f.geojson," "$ROOT/scripts/admin1_replace_codes.csv" | cut -d, -f3 | sed -E 's/^iso:([A-Z]{2}).*/\1/')
  name=shapeName; [ $f = gha_admin1 ] && name=adm1_name
  "${MS[@]}" -i countries.geojson -filter "id == 'iso:$cc'" -o clip_$cc.geojson format=geojson
  "${MS[@]}" -i $f.geojson \
    -join "$ROOT/scripts/admin1_replace_codes.csv" keys=$name,source_name string-fields=source_name,region_id,name where="file == '$f.geojson'" \
    -filter '!!region_id' -each 'id = region_id' -filter-fields id,name \
    -simplify 3% weighted keep-shapes -clip clip_$cc.geojson \
    -o repl_$f.geojson format=geojson
  REPL+=(repl_$f.geojson)
done

# First-level regions of 17 European countries from Eurostat's NUTS 2024 (ids nuts:<code>, as in
# data/regions/06_europe_nuts.json): NUTS 2 for five countries, NUTS 3 for twelve. Åland, Jan Mayen and
# Svalbard are separate places in CountDB, so they are left out.
NUTS2_C='["AT","BE","NL","DK","EL"]'
NUTS3_C='["CZ","SE","HU","RO","BG","HR","SK","LT","FI","CH","SI","NO"]'
for l in 2 3; do
  list=$NUTS2_C; [ $l = 3 ] && list=$NUTS3_C
  "${MS[@]}" -i nuts_l$l.geojson \
    -filter "$list.indexOf(CNTR_CODE) > -1 && ['FI200','NO0B1','NO0B2'].indexOf(NUTS_ID) < 0" \
    -each 'id = "nuts:" + NUTS_ID, name = NAME_LATN' -filter-fields id,name \
    -simplify 35% weighted keep-shapes \
    -o admin1_nuts$l.geojson format=geojson
done

# Second-level regions, one file per country. US counties of the 50 states (DC has none; Puerto Rico and the
# island areas are separate places in CountDB):
mkdir -p "$OUT2"
"${MS[@]}" -i cb_2020_us_county_5m.shp \
  -filter '["11","60","66","69","72","78"].indexOf(STATEFP) < 0' \
  -each 'id = "fips:" + GEOID, name = NAME' -filter-fields id,name \
  -simplify 5% weighted keep-shapes -rename-layers admin2 \
  -o "$OUT2/admin2-us.json" format=topojson quantization=20000 id-field=id
# NUTS 3 districts under the first-level regions CountDB already lists (overseas France, Ceuta and Melilla
# are themselves first-level regions, so they are left out).
for cc in DE FR IT ES PL; do
  "${MS[@]}" -i nuts_l3.geojson \
    -filter "CNTR_CODE == '$cc' && NUTS_ID.indexOf('FRY') < 0 && ['ES630','ES640'].indexOf(NUTS_ID) < 0" \
    -each 'id = "nuts:" + NUTS_ID, name = NAME_LATN' -filter-fields id,name \
    -simplify 40% weighted keep-shapes -rename-layers admin2 \
    -o "$OUT2/admin2-$(echo $cc | tr A-Z a-z).json" format=topojson quantization=100000 id-field=id
done
printf '{"iso:US": "admin2-us.json", "iso:DE": "admin2-de.json", "iso:FR": "admin2-fr.json", "iso:IT": "admin2-it.json", "iso:ES": "admin2-es.json", "iso:PL": "admin2-pl.json"}\n' > "$OUT2/index.json"
# World city points (site/data/geo/places-<cc>.json) and their entry in index.json.
python3 "$ROOT/scripts/build_city_points.py"

# City points: CountDB regions have no coordinates, so localities are listed in scripts/places.csv.
"${MS[@]}" -i "$ROOT/scripts/places.csv" -points x=lon y=lat -filter-fields id,name -o places.geojson format=geojson

"${MS[@]}" -i admin1_50m.geojson admin1_mx.geojson admin1_world.geojson admin1_rest.geojson "${REPL[@]}" admin1_nuts2.geojson admin1_nuts3.geojson combine-files -merge-layers name=admin1 -o admin1.geojson format=geojson
"${MS[@]}" -i countries.geojson continents.geojson admin1.geojson places.geojson combine-files \
  -o "$OUT" format=topojson quantization=100000 id-field=id
echo "wrote $OUT ($(wc -c < "$OUT" | tr -d ' ') bytes)"
for f in "$OUT2"/admin2-*.json; do echo "wrote $f ($(wc -c < "$f" | tr -d ' ') bytes)"; done
