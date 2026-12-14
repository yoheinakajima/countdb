{
'use strict';
// CountWiki atlas (code name countdb).
// Front page: every thing counted, with its figure for Earth, over a globe that maps one of them.
// Everything else is one of three pages on two axes, what and where (see docs/SITE_DESIGN.md, "Atlas v5"):
//   a thing page   #<thing>            the thing across the world
//   a place page   #<place>            everything counted in the place
//   a pair page    #<place>--<thing>   the thing in the place, with figures that belong to the pair
// The bar under the header names both axes and changes one while holding the other; so do the map and
// every list. Search jumps anywhere, and understands a pair ("cars in kenya").
// Data: data/core.json has every place down to first-level regions and one short row per total down to
// countries. Everything else is fetched when a view needs it: a continent's regions' figures (sub/), a
// thing's breakdowns (parts/) and yearly values (series/), a region's counties, districts and towns (cells/ and geo/), the list of every small place (places.json),
// provenance (detail/), sources, search vectors and the work queue (see docs/SITE_DESIGN.md).

const $ = s => document.querySelector(s);

// ---------- Safe HTML ----------
// Everything in the data comes from contributed changesets, so it is text, never markup.
// html`...` escapes every interpolated value unless that value is itself html`...` output,
// and setHtml() only accepts html`...` output, so an unescaped string can't slip through.
const ESCAPES = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
class SafeHtml { constructor(s) { this.s = s; } }
const esc = v => String(v ?? '').replace(/[&<>"']/g, ch => ESCAPES[ch]);
function interp(v) {
  if (v instanceof SafeHtml) return v.s;
  if (Array.isArray(v)) return v.map(interp).join('');
  return esc(v);
}
function html(strings, ...vals) {
  let out = strings[0];
  vals.forEach((v, i) => { out += interp(v) + strings[i + 1]; });
  return new SafeHtml(out);
}
function setHtml(el, fragment) {
  if (!(fragment instanceof SafeHtml)) throw new TypeError('setHtml expects html`...` output');
  el.innerHTML = fragment.s;
  // Bar widths come from data-w so no inline style ever passes through markup.
  el.querySelectorAll('[data-w]').forEach(i => { i.style.width = i.dataset.w + '%'; });
}
// Only http(s) links are rendered; javascript:, data: or malformed URLs get no link.
function safeUrl(u) {
  try {
    const url = new URL(String(u));
    return url.protocol === 'http:' || url.protocol === 'https:' ? url.href : null;
  } catch { return null; }
}
// "Report this figure": the repository's wrong-figure issue form, filled in with what identifies the figure
// (the same fields and repository as countdb/agent_kit.py). Every value is percent-encoded (spaces as %20),
// the result must pass safeUrl, and it only ever reaches markup through html`...`.
const REPO = 'https://github.com/yoheinakajima/countdb';
const REPORT_FIELDS = ['thing', 'place', 'breakdown', 'value', 'year', 'source', 'page', 'build'];
function reportUrl(title, fields) {
  const q = new URLSearchParams({ template: 'wrong_figure.yml', title });
  for (const k of REPORT_FIELDS) q.set(k, fields[k] == null ? '' : String(fields[k]));
  return safeUrl(`${REPO}/issues/new?${q.toString().replace(/\+/g, '%20')}`);
}

// The plain menu for agents near the top of index.html works without JavaScript. Once the page runs it folds
// into a "For agents" link at the foot, still there for anyone who opens it.
{
  const agents = document.getElementById('agents');
  if (agents) {
    agents.open = false; document.body.appendChild(agents);
    agents.addEventListener('toggle', () => agents.open && agents.scrollIntoView({ block: 'nearest' }));
  }
}

// ---------- Loading ----------
const loadEl = $('#loading');
let received = 0;
async function load(url) {
  const res = await fetch(url);
  if (!res.ok) throw new Error(`${url} returned ${res.status}`);
  if (!res.body || !res.body.getReader) return res.json();
  const reader = res.body.getReader(), parts = [];
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    parts.push(value);
    received += value.length;
    if (loadEl.isConnected) loadEl.textContent = `Loading counts… ${(received / 1048576).toFixed(1)} MB`;
  }
  return JSON.parse(await new Blob(parts).text());
}
// Lazy files: fetched once, on demand. A failure is remembered as null so the page keeps working.
const lazyCache = new Map();
function lazy(url) {
  if (!lazyCache.has(url)) {
    const entry = { data: undefined, promise: null };
    entry.promise = fetch(url).then(r => (r.ok ? r.json() : null)).catch(() => null).then(d => { entry.data = d; return d; });
    lazyCache.set(url, entry);
  }
  return lazyCache.get(url);
}
Promise.all([load('data/core.json'), load('data/geo.json'), fetch('data/geo/index.json').then(r => (r.ok ? r.json() : {})).catch(() => ({}))])
  .then(([core, geo, geoIndex]) => start(core, geo, geoIndex || {}))
  .catch(err => { console.error(err); loadEl.textContent = `Couldn't open the atlas: ${err.message}`; });

// ---------- Words ----------
const COVERAGE = 'coverage';
const FAMILIES = [
  ['demographics', 'People'], ['animals_biosphere', 'Animals & living things'], ['natural_features', 'Natural features'],
  ['housing_built_env', 'Buildings & homes'], ['transport_infrastructure', 'Transport'],
  ['technology_communications', 'Technology & telecoms'], ['economy_institutions', 'Economy & institutions'],
  ['culture_tourism', 'Culture & tourism'], ['defense_security', 'Defence & security'],
];
const SHORT = {
  human: 'Population', household: 'Households', 'human.student.public_k12': 'Public school students',
  'human.overseas_assigned': 'Overseas personnel', 'human.incarcerated': 'Prisoners', 'human.veteran': 'Veterans',
  'human.physician': 'Physicians', housing_unit: 'Housing units', 'building.footprint': 'Buildings', 'built.dam': 'Dams',
  'built.wind_turbine': 'Wind turbines', 'animal.cattle': 'Cattle', 'animal.dog': 'Dogs', 'animal.dog.pet': 'Pet dogs', 'animal.cat.pet': 'Pet cats',
  'animal.pig': 'Pigs', 'animal.sheep': 'Sheep', 'animal.goat': 'Goats', 'animal.chicken': 'Chickens', 'animal.horse': 'Horses',
  'animal.tiger.wild': 'Wild tigers', 'animal.elephant.african': 'African elephants', 'animal.panda.giant.wild': 'Wild giant pandas',
  'animal.lion.wild': 'Wild lions', 'animal.rhino.wild': 'Wild rhinos', 'animal.gorilla.mountain.wild': 'Mountain gorillas',
  'animal.orangutan.wild': 'Wild orangutans', 'animal.snow_leopard.wild': 'Snow leopards', 'animal.bird.wild': 'Wild birds',
  'animal.turkey': 'Turkeys', 'geo.volcano': 'Volcanoes', 'geo.lake': 'Lakes', 'built.nuclear_reactor': 'Nuclear reactors',
  'biosphere.tree': 'Trees', 'vehicle.road': 'Road vehicles', 'infrastructure.bridge': 'Bridges', 'infrastructure.airport': 'Airports',
  'economy.business_establishment': 'Businesses', 'institution.school.public_k12': 'Public schools', 'economy.farm': 'Farms',
  'institution.public_library': 'Libraries', 'institution.hospital': 'Hospitals', 'institution.post_office': 'Post offices',
  'economy.restaurant.mcdonalds': "McDonald's restaurants", 'economy.store.starbucks': 'Starbucks stores',
  'human.student.tertiary': 'University students', 'human.armed_forces': 'Armed forces', 'telecom.mobile_subscription': 'Mobile subscriptions',
  'telecom.fixed_broadband': 'Broadband subscriptions', 'telecom.fixed_telephone_line': 'Landlines', 'tech.secure_internet_server': 'Secure servers',
  'tech.satellite.active': 'Active satellites', 'economy.listed_company': 'Listed companies', 'economy.bank_branch': 'Bank branches',
  'human.prison_population': 'People in prison', 'human.hiv': 'People living with HIV',
  'human.student.primary': 'Primary pupils', 'human.student.secondary': 'Secondary students', 'human.teacher.primary': 'Primary teachers',
  'human.teacher.secondary': 'Secondary teachers', 'human.child.out_of_school': 'Children out of school', 'human.millionaire': 'Millionaires',
  'human.refugee': 'Refugees', 'human.labor_force': 'Labour force', 'human.employed': 'People in work', 'human.unemployed': 'Unemployed people',
  'biosphere.species.threatened.mammal': 'Threatened mammals', 'biosphere.species.threatened.bird': 'Threatened birds',
  'biosphere.species.threatened.fish': 'Threatened fish', 'biosphere.species.threatened.plant': 'Threatened plants',
  'tourism.accommodation_establishment': 'Places to stay', 'tourism.bed_place': 'Tourist beds', 'culture.world_heritage_site': 'World Heritage sites',
  'infrastructure.ev_charger': 'EV charging points', 'transport.aircraft.commercial': 'Airliners', 'telecom.submarine_cable': 'Submarine cables',
  'vehicle.car': 'Cars', 'vehicle.truck': 'Trucks', 'vehicle.bus': 'Buses', 'economy.atm': 'ATMs', 'built.power_plant': 'Power plants',
  'animal.buffalo': 'Buffaloes', 'military.nuclear_warhead': 'Nuclear warheads',
  'economy.nonemployer_business': 'One-person businesses', 'economy.enterprise': 'Enterprises', 'human.refugee_abroad': 'Refugees who fled from here',
  'human.asylum_seeker': 'Asylum seekers', 'human.internally_displaced': 'Internally displaced people', 'human.stateless': 'Stateless people',
  'human.international_migrant': 'International migrants', 'human.student.pre_primary': 'Pre-primary pupils', 'human.teacher.pre_primary': 'Pre-primary teachers',
  'human.teacher.tertiary': 'University teachers', 'human.judge': 'Judges', 'human.nurse_midwife': 'Nurses and midwives',
  'institution.postsecondary': 'Colleges', 'institution.school.private': 'Private schools', 'institution.community_health_center': 'Community health centres',
  'institution.dialysis_facility': 'Dialysis centres', 'institution.home_health_agency': 'Home health agencies', 'institution.hospital_bed': 'Hospital beds',
  'culture.historic_place': 'Historic places', 'culture.biosphere_reserve': 'Biosphere reserves', 'geo.ramsar_site': 'Ramsar wetlands', 'geo.glacier': 'Glaciers',
  'tourism.bedroom': 'Tourist bedrooms', 'animal.mule': 'Mules', 'animal.rabbit': 'Farmed rabbits', 'animal.camelid_other': 'Llamas and alpacas',
  'animal.camel': 'Camels', 'animal.donkey': 'Donkeys', 'animal.duck': 'Ducks', 'animal.goose': 'Geese', 'animal.beehive': 'Beehives', 'animal.ant': 'Ants',
  'machine.tractor': 'Tractors', 'machine.combine_harvester': 'Combine harvesters', 'rail.locomotive': 'Locomotives', 'rail.passenger_car': 'Railway carriages',
  'rail.freight_wagon': 'Freight wagons', 'transport.aircraft.registered': 'Registered aircraft', 'transport.ship.merchant': 'Merchant ships',
  'infrastructure.communication_tower': 'Antenna towers', 'vehicle.motorcycle': 'Motorcycles', 'human.billionaire': 'Billionaires',
  'human.police_officer': 'Police officers', 'human.undernourished': 'Undernourished people', 'human.farm_producer': 'Farmers',
  'device.ct_scanner': 'CT scanners', 'device.mri_unit': 'MRI scanners', 'device.pet_scanner': 'PET scanners', 'device.mammograph': 'Mammography machines',
  'device.radiotherapy_unit': 'Radiotherapy machines', 'built.golf_course': 'Golf courses', 'institution.university': 'Universities',
  'place.city.over_100k': 'Cities over 100,000', 'place.city.over_1m': 'Cities over a million', 'geo.weather_station': 'Weather stations',
  'infrastructure.heliport': 'Heliports', 'geo.meteorite': 'Meteorites found', 'culture.language': 'Languages',
  'human.nobel_laureate': 'Nobel laureates', 'sport.stadium': 'Stadiums', 'culture.zoo': 'Zoos', 'culture.botanical_garden': 'Botanical gardens',
  'geo.waterfall': 'Waterfalls', 'culture.castle': 'Castles', 'transport.lighthouse': 'Lighthouses', 'sport.ski_resort': 'Ski resorts',
  'culture.national_park': 'National parks', 'geo.cave': 'Caves', 'culture.amusement_park': 'Amusement parks', 'culture.cathedral': 'Cathedrals',
};
const METHOD = {
  census_complete: 'Census', administrative_registry: 'Official registry', remote_sensing_cv: 'Satellite imagery',
  statistical_sample: 'Survey sample', sensor_telemetry: 'Sensors', hybrid_synthesis: 'Scientific synthesis',
  model_projection: 'Projection', crowdsourced_audit: 'Crowdsourced tally', expert_estimate: 'Expert estimate',
  inferred_geo_rollup: 'Sum of its parts', inferred_breakdown_rollup: 'Sum of its categories',
  inferred_geo_residual: 'Total minus its other parts', inferred_breakdown_residual: 'Total minus its other categories',
  inferred_proxy_disaggregation: 'Share of a larger total',
};
const KIND = { counted: 'Reported', calculated: 'Calculated here', estimated: 'Estimated here', tally: 'Mapped so far', model: 'Estimate' };
// Reported figures that are not counts of the whole: a volunteers' tally is a floor, a model or an expert's figure is an estimate.
const SOFT = { crowdsourced_audit: 'tally', model_projection: 'model', expert_estimate: 'model' };
// Words a search for a pair can do without: "how many cars in kenya" is cars + kenya.
const STOP = new Set(['in', 'of', 'at', 'for', 'per', 'by', 'the', 'a', 'how', 'many', 'much', 'number', 'count', 'are', 'there', 'is']);
// Reuse tags as letters (sources.json `reuse`; legend in agent.json licence.reuse_tags).
const REUSE = { o: 'open', n: 'non-commercial', s: 'share-alike', d: 'no derivatives', r: 'restricted', u: 'terms unclear' };
const reuseWords = (code) => [...(code || 'u')].map(c => REUSE[c]).filter(Boolean).join(', ') || REUSE.u;
const TIER = {
  tier_1_official: 'Official statistics', tier_2_multilateral_peer_reviewed: 'Multilateral or peer-reviewed',
  tier_3_institutional_research: 'Institutional research', tier_4_industry_news: 'Industry or news',
};
const BUCKET = {
  ice: 'Combustion', bev: 'Battery-electric', phev: 'Plug-in hybrid', hev: 'Hybrid', other: 'Other',
  rural: 'Rural', urban_cluster: 'Urban cluster', urbanized_area: 'Urbanized area', dog_owning: 'Dog-owning',
  occupied: 'Occupied', vacant: 'Vacant', female: 'Female', male: 'Male', urban: 'Urban',
  age_0_14: 'Under 15', age_15_64: '15 to 64', age_65_plus: '65 and over',
  cultural: 'Cultural', natural: 'Natural', mixed: 'Mixed', group_quarters: 'Group quarters', household_population: 'In households',
  single_family: 'Single-family', multifamily: 'Multi-family', mobile_or_special: 'Mobile or other',
  coal: 'Coal', gas: 'Gas', oil: 'Oil', hydro: 'Hydro', nuclear: 'Nuclear', solar: 'Solar', wind: 'Wind', biomass: 'Biomass',
  geothermal: 'Geothermal', waste: 'Waste', storage: 'Storage', cogeneration: 'Cogeneration', petcoke: 'Petroleum coke', wave_and_tidal: 'Wave and tidal',
  agriculture: 'Agriculture', industry: 'Industry', services: 'Services', petrol: 'Petrol', diesel: 'Diesel', battery_electric: 'Battery-electric',
  plug_in_hybrid: 'Plug-in hybrid', hybrid_electric: 'Hybrid', lpg: 'LPG', natural_gas: 'Natural gas', hydrogen_fuel_cell: 'Hydrogen fuel cell',
  hotels_similar: 'Hotels', holiday_short_stay: 'Holiday lets and hostels', campsites: 'Campsites', cat_owning: 'Cat-owning', any_pet_owning: 'Any pet',
  // Industries: NAICS sectors (US) and NACE sections (Europe, keyed without their letter).
  agriculture_forestry_fishing: 'Farming, forestry and fishing', mining_oil_gas: 'Mining, oil and gas', mining_quarrying: 'Mining and quarrying',
  utilities: 'Utilities', electricity_gas_steam: 'Electricity and gas', water_supply_waste: 'Water and waste', construction: 'Construction',
  manufacturing: 'Manufacturing', wholesale_trade: 'Wholesale', retail_trade: 'Retail', wholesale_retail_trade: 'Wholesale and retail',
  transportation_warehousing: 'Transport and warehousing', transportation_storage: 'Transport and storage', information: 'Information',
  information_communication: 'Information and communication', finance_insurance: 'Finance and insurance', financial_insurance: 'Finance and insurance',
  real_estate_rental_leasing: 'Real estate and rental', real_estate: 'Real estate', professional_scientific_technical: 'Professional and technical services',
  management_of_companies: 'Company management', administrative_support_waste_management: 'Administrative and support services',
  administrative_support: 'Administrative and support services', public_administration_defence: 'Public administration and defence',
  educational_services: 'Education', education: 'Education', health_care_social_assistance: 'Health care and social assistance',
  health_social_work: 'Health and social work', arts_entertainment_recreation: 'Arts and recreation', accommodation_food_services: 'Hotels and restaurants',
  accommodation_food: 'Hotels and restaurants', other_services: 'Other services', industries_not_classified: 'Not classified',
  households_as_employers: 'Households as employers', extraterritorial: 'International bodies',
  // ILO labour breakdowns, UNESCO school levels.
  technicians_associate_professionals: 'Technicians', clerical_support: 'Clerical support', service_sales: 'Service and sales',
  skilled_agricultural: 'Skilled farm workers', craft_trades: 'Craft and trades', plant_machine_operators: 'Machine operators',
  elementary_occupations: 'Elementary jobs', armed_forces: 'Armed forces', own_account_workers: 'Self-employed',
  contributing_family_workers: 'Family workers', mining_utilities: 'Mining and utilities',
  trade_transport_business: 'Trade, transport and business', public_social_services: 'Public and social services',
  less_than_basic: 'Less than primary', basic: 'Basic', intermediate: 'Intermediate', advanced: 'Advanced (tertiary)',
  level_not_stated: 'Not stated', months_00_06: 'Under 6 months', months_06_12: '6 to 12 months', months_12_plus: '12 months or more',
  duration_not_stated: 'Not stated', lower_secondary: 'Lower secondary', upper_secondary: 'Upper secondary',
  short_cycle: 'Short-cycle', bachelor: "Bachelor's", master: "Master's", doctoral: 'Doctoral',
  greater_one_horned: 'Greater one-horned', civic_institutional: 'Civic and institutional',
};
// How a breakdown is introduced, and the order its parts read in. Anything not listed is named from its key
// and ordered by size.
const DIM = {
  origin_country: 'By country of origin', sex: 'By sex', age_group_broad: 'By age', age_bracket: 'By age', urbanization: 'Urban and rural', settlement_type: 'By settlement',
  fuel: 'By fuel', primary_fuel: 'By fuel', category: 'By kind', powertrain: 'By powertrain', occupancy_status: 'By occupancy',
  structure_type: 'By building type', living_arrangement: 'By living arrangement', species: 'By species', pet_ownership: 'By pet ownership',
  naics_sector: 'By industry', nace_section: 'By industry', sector_broad: 'By sector', age_group_5yr: 'By age', fuel_type: 'By fuel',
  accommodation_type: 'By kind of place', primary_use: 'By use',
  age_group_labour: 'By age', age_group_migrant: 'By age', age_group_unhcr: 'By age', education_aggregate: 'By education',
  occupation_isco08: 'By occupation', status_in_employment: 'By employment status', sector_aggregate: 'By sector',
  secondary_level: 'By level', tertiary_level: 'By level', unemployment_duration: 'By time out of work',
  sex_age_5yr: 'By sex and age',
};
const DIM_ORDER = {
  sex: ['female', 'male'], age_group_broad: ['age_0_14', 'age_15_64', 'age_65_plus'], urbanization: ['urban', 'rural'],
  settlement_type: ['urbanized_area', 'urban_cluster', 'rural'], category: ['cultural', 'natural', 'mixed'],
};
const DIM_FIRST = ['sex', 'age_group_broad', 'urbanization', 'sector_broad', 'fuel_type', 'fuel', 'category', 'powertrain', 'accommodation_type', 'age_group_5yr', 'naics_sector', 'nace_section'];
const ORDINAL = new Set(['age_group_broad', 'age_bracket']); // ordered parts get one hue, light to dark
const MODES = [['total', 'Total'], ['per1k', 'Per 1,000 people'], ['perkm2', 'Per km²'], ['share', 'Share of total']];
// What a country calls its first-level parts: [one, many].
const ADMIN1 = {
  'iso:US': ['state', 'states'], 'iso:MX': ['state', 'states'], 'iso:BR': ['state', 'states'], 'iso:DE': ['state', 'states'],
  'iso:IN': ['state or territory', 'states and territories'], 'iso:AU': ['state or territory', 'states and territories'],
  'iso:CA': ['province or territory', 'provinces and territories'], 'iso:CN': ['province', 'provinces'],
  'iso:AR': ['province', 'provinces'], 'iso:ZA': ['province', 'provinces'], 'iso:TR': ['province', 'provinces'],
  'iso:KR': ['province or city', 'provinces and cities'], 'iso:JP': ['prefecture', 'prefectures'],
  'iso:FR': ['region', 'regions'], 'iso:IT': ['region', 'regions'], 'iso:ES': ['region', 'regions'],
  'iso:GB': ['nation', 'nations'], 'iso:PL': ['voivodeship', 'voivodeships'],
};
// ...and its second-level parts.
const ADMIN2 = {
  'iso:US': ['county', 'counties'], 'iso:DE': ['district', 'districts'], 'iso:FR': ['department', 'departments'],
  'iso:IT': ['province', 'provinces'], 'iso:ES': ['province', 'provinces'], 'iso:PL': ['subregion', 'subregions'],
};
const LEVEL = {
  continent: ['continent', 'continents'], country: ['country', 'countries'], admin1: ['region', 'regions'],
  admin2: ['district', 'districts'], locality: ['city', 'cities'], macro_group: ['group', 'groups'],
};
// Continents get hand-set views: the data puts all of Russia in Europe, which a plain fit would center on Siberia.
const PRESET = {
  'cont:europe': [15, 52, 2.4], 'cont:asia': [95, 32, 1.45], 'cont:africa': [18, 2, 1.65],
  'cont:north_america': [-98, 42, 1.5], 'cont:south_america': [-60, -20, 1.7],
  'cont:oceania': [150, -22, 1.75], 'cont:antarctica': [0, -85, 1.9],
};
const FLAG = { inferred: 1, estimate: 2, conflict: 4, stale: 8 };

const nf = new Intl.NumberFormat('en-US');
const cfi = new Intl.NumberFormat('en-US', { notation: 'compact', maximumSignificantDigits: 3 });
const lfi = new Intl.NumberFormat('en-US', { notation: 'compact', compactDisplay: 'long', maximumSignificantDigits: 3 });
const sf = new Intl.NumberFormat('en-US', { maximumSignificantDigits: 3 });
const pf = new Intl.NumberFormat('en-US', { maximumSignificantDigits: 2 });
const df = new Intl.DateTimeFormat('en-US', { year: 'numeric', month: 'short', day: 'numeric', timeZone: 'UTC' });
// Intl stops at trillions; ants need quadrillions.
const BIG = [[1e18, 'quintillion', 'Qi'], [1e15, 'quadrillion', 'Qa']];
const cf = { format: v => { for (const [n, , s] of BIG) if (Math.abs(v) >= n) return sf.format(v / n) + s; return cfi.format(v); } };
const lf = { format: v => { for (const [n, w] of BIG) if (Math.abs(v) >= n) return `${sf.format(v / n)} ${w}`; return lfi.format(v); } };
const day = s => (s ? df.format(new Date(s + 'T00:00:00Z')) : '');
function span(a, b) {
  if (!a) return '';
  if (!b || a === b) return day(a);
  if (a.slice(0, 4) === b.slice(0, 4) && a.slice(5) === '01-01' && b.slice(5) === '12-31') return a.slice(0, 4);
  return `${day(a)} – ${day(b)}`;
}
const ordinal = n => { const s = ['th', 'st', 'nd', 'rd'], v = n % 100; return nf.format(n) + (s[(v - 20) % 10] || s[v] || s[0]); };
// Country names for breakdowns keyed by ISO code (migrants by country of origin); set when the atlas starts.
let countryName = () => null;
function partLabel(v, dim) {
  const k = String(v);
  if (dim === 'origin_country') return countryName(k) || k.toUpperCase();
  if (BUCKET[k]) return BUCKET[k];
  const sa = /^(female|male)_age_(\d+)_(\d+|plus)$/.exec(k);
  if (sa) return `${sa[1] === 'female' ? 'Women' : 'Men'}, ${sa[3] === 'plus' ? `${+sa[2]} and over` : `${+sa[2]} to ${+sa[3]}`}`;
  const age = /^age_(\d+)_(\d+|plus)$/.exec(k);
  if (age) return age[2] === 'plus' ? `${+age[1]} and over` : `${+age[1]} to ${+age[2]}`;
  const nace = /^[a-u]_(.+)$/.exec(k);
  if (nace && BUCKET[nace[1]]) return BUCKET[nace[1]];
  return k.replace(/_/g, ' ').replace(/^./, ch => ch.toUpperCase());
}
const bkLabel = bk => bk.split('&').map(p => { const [d, v] = p.split('='); return v === undefined ? partLabel(p) : partLabel(v, d); }).join(', ');
const dimLabel = d => DIM[d] || `By ${d.replace(/_/g, ' ')}`;
// Search ignores case and accents: "munchen" finds München.
const fold = s => String(s ?? '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
const slug = s => s.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');
const push = (m, k, v) => { (m.get(k) || m.set(k, []).get(k)).push(v); };
const byName = (a, b) => a.name.localeCompare(b.name);
const reduceMotion = matchMedia('(prefers-reduced-motion: reduce)').matches;
const PROPER = new Set(['African', 'Asian', 'American', 'European', 'Starbucks', 'Antarctic', 'Arctic', 'World', 'Heritage']);
// Lower-cases a leading common word ("Pet dogs" → "pet dogs") but leaves ATMs, McDonald's and African alone.
const lower = s => { const w = s.split(' ')[0]; return /^[A-Z][a-z]+$/.test(w) && !PROPER.has(w) ? s.charAt(0).toLowerCase() + s.slice(1) : s; };
function tidyName(name) {
  const words = name.replace(/\s*\(.*\)$/, '').split(' ');
  return words.map((w, i) => (i && /^[A-Z][a-z]+$/.test(w) && !PROPER.has(w) ? w.toLowerCase() : w)).join(' ');
}

function start(B, G, GEO2) {
  // ---------- Model ----------
  const R = new Map(B.regions.map(r => [r.id, { ...r }]));
  countryName = code => R.get(`iso:${String(code).toUpperCase()}`)?.name || null;
  const E = new Map(B.entities.map(e => [e.id, e]));
  if (R.has('earth')) { const er = R.get('earth'); er.aliases = [...(er.aliases || []), er.name]; er.name = 'Earth'; }
  // cells: entity -> breakdown key -> region -> { value, y0, v0, method, year, score, flags }
  // (y0 and v0 are the first year and value of the cell's yearly series, 0 when it has one count only).
  const cellsOf = new Map();
  // A block is { d: [method, year, score, flags], r: rows }; a row that matches d is cut to [region, value]
  // or [region, value, first year, first value]. Regions are indexes into the list the block came with.
  function addCells(cells, regionId) {
    for (const [eid, byBk] of Object.entries(cells || {})) {
      if (!E.has(eid)) continue;
      const m = cellsOf.get(eid) || cellsOf.set(eid, new Map()).get(eid);
      for (const [bk, block] of Object.entries(byBk)) {
        const rm = m.get(bk) || m.set(bk, new Map()).get(bk);
        const d = block.d;
        for (const row of block.r) {
          const rid = regionId(row[0]);
          if (!R.has(rid)) continue;
          const full = row.length === 8;
          rm.set(rid, { region_id: rid, entity_id: eid, bk, value: row[1], y0: row[2] || 0, v0: row[3] || 0, method: B.methods[full ? row[4] : d[0]], year: full ? row[5] : d[1], score: full ? row[6] : d[2], flags: full ? row[7] : d[3] });
        }
      }
    }
  }
  addCells(Object.fromEntries(Object.entries(B.cells).map(([eid, block]) => [eid, { '': block }])), i => B.regions[i].id);
  const PACKS = B.packs || {};
  const levelCounts = new Map(Object.entries(B.by_level || {}));
  const cell = (rid, eid, bk = '') => cellsOf.get(eid)?.get(bk)?.get(rid);
  const nCells = eid => Object.values(B.by_level?.[eid] || {}).reduce((a, b) => a + b, 0);
  // Kinds that do not add up across places (a species lives in many countries, a language is spoken in many)
  // carry `additive: false`. They get no sums of places, shares of a larger place or per-capita / per-area ratios.
  const additive = eid => E.get(eid)?.additive !== false;
  const dimsOf = bk => (bk ? bk.split('&').map(p => p.split('=')[0]).join('&') : '');

  // ---------- Data that arrives later ----------
  // Yearly values: `${entity}|${breakdown key}` -> region -> [[year, value, source id], ...], oldest first.
  const seriesOf = new Map();
  function addSeries(byEntity, regionId, sources) {
    for (const [eid, byBk] of Object.entries(byEntity || {})) {
      for (const [bk, runs] of Object.entries(byBk)) {
        const key = `${eid}|${bk}`, m = seriesOf.get(key) || seriesOf.set(key, new Map()).get(key);
        const touched = new Set();
        for (const [ri, si, y0, vals] of runs) {
          const rid = regionId(ri), pts = m.get(rid) || m.set(rid, []).get(rid);
          vals.forEach((v, i) => { if (v != null) pts.push([y0 + i, v, sources[si]]); });
          touched.add(rid);
        }
        for (const rid of touched) m.get(rid).sort((a, b) => a[0] - b[0]);
      }
    }
  }
  const pointsOf = (rid, eid, bk = '') => seriesOf.get(`${eid}|${bk}`)?.get(rid) || null;
  // Whatever arrives may change sums, ranks and what there is to draw: forget what was worked out and redraw once.
  let arrivedTimer = 0;
  function dataArrived() {
    sumCache.clear(); rankCache.clear(); coverageCache.clear(); areas.clear(); partOrder.clear(); domainCache.clear();
    clearTimeout(arrivedTimer);
    arrivedTimer = setTimeout(() => {
      if (pendingHash) { pendingHash = false; applyHash(false); }
      else refresh();
      if (state.home) { renderFeat(false); renderOverTime(); }
      if (!resEl.hidden) renderResults();
      if (picker.open && pq.value.trim()) renderPicker();
    }, 0);
  }
  const fetched = new Map(); // what has been asked for: 'loading' | 'ready'
  function once(key, start) {
    const st = fetched.get(key);
    if (st) return st === 'ready';
    fetched.set(key, 'loading');
    start().catch(err => console.error(err)).then(() => { fetched.set(key, 'ready'); dataArrived(); });
    return false;
  }
  // A thing's breakdown rows for countries and regions. True when there is nothing (more) to wait for.
  const ensureParts = eid => !B.parts?.[eid] || once(`parts/${eid}`, () => lazy(`data/parts/${eid}.json`).promise.then(d => { if (d?.cells) addCells({ [eid]: d.cells }, i => B.regions[i].id); }));
  // A thing's yearly values for countries and regions: the totals (dims '') or one breakdown dimension.
  function ensureSeries(eid, dims = '') {
    const where = B.series?.[eid]?.[dims];
    if (!where) return true;
    // A small series shares a file with others (the index names it; entries are keyed "thing|dims"); a larger one
    // has its own file or files (the index gives how many).
    if (typeof where === 'string') return once(`series/${eid}~${dims}`, () => lazy(`data/series/${where}.json`).promise
      .then(f => { const s = f?.series?.[`${eid}|${dims}`]; if (s?.rows) addSeries({ [eid]: s.rows }, i => B.regions[i].id, s.sources || []); }));
    const base = `data/series/${eid}${dims ? '~' + dims.replace(/&/g, '~') : ''}`;
    return once(`series/${eid}~${dims}`, () => Promise.all(Array.from({ length: where }, (_, i) => lazy(`${base}${i ? `.${i + 1}` : ''}.json`).promise))
      .then(files => { for (const f of files) if (f?.rows) addSeries({ [eid]: f.rows }, i => B.regions[i].id, f.sources || []); }));
  }
  const seriesReady = (eid, dims = '') => !B.series?.[eid]?.[dims] || fetched.get(`series/${eid}~${dims}`) === 'ready';

  // A category the page has never heard of still gets its own family, named from its id.
  for (const e of B.entities) if (!FAMILIES.some(f => f[0] === e.category)) FAMILIES.push([e.category, tidyName(String(e.category).replace(/_/g, ' ').replace(/^./, ch => ch.toUpperCase()))]);
  const famIndex = Object.fromEntries(FAMILIES.map(([c], i) => [c, i]));
  const famOf = e => e.category;
  const things = B.entities.filter(e => nCells(e.id))
    .sort((a, b) => (famIndex[famOf(a)] - famIndex[famOf(b)]) || (b.priority_weight || 0) - (a.priority_weight || 0) || nCells(b.id) - nCells(a.id));
  const thingName = id => (id === COVERAGE ? 'Things counted' : SHORT[id] || tidyName(E.get(id).name));
  const unitName = e => (e.unit === 'persons' ? 'people' : e.unit);
  const isEstimate = c => !!(c.flags & FLAG.estimate);
  const kind = c => (!(c.flags & FLAG.inferred) ? 'counted' : isEstimate(c) ? 'estimated' : 'calculated');
  // How far to trust it, for the dot and the label beside a figure.
  const qual = c => (kind(c) === 'counted' ? SOFT[c.method] || 'counted' : kind(c));
  const isTally = c => c.method === 'crowdsourced_audit' && !(c.flags & FLAG.inferred);
  const methodName = c => METHOD[c.method] || B.method_labels?.[c.method] || String(c.method || '').replace(/_/g, ' ');

  // ---------- Shapes ----------
  const layer = name => (G.objects[name] ? topojson.feature(G, G.objects[name]).features : []);
  const shapes = new Map(), points = new Map();
  for (const name of ['continents', 'countries', 'admin1']) for (const f of layer(name)) { f.layer = name; shapes.set(f.id, f); }
  for (const f of layer('places')) points.set(f.id, f);
  const countries = layer('countries');
  const land = topojson.merge(G, G.objects.countries.geometries);
  const borders = topojson.mesh(G, G.objects.countries, (a, b) => a !== b);
  const graticule = d3.geoGraticule10();

  // Countries CountWiki doesn't list yet become places with nothing counted, so the gaps show on the map.
  // Smaller shapes are only used when the region table lists them: it alone says what a place's parent is.
  for (const [id, f] of shapes) {
    if (R.has(id)) continue;
    const p = f.properties;
    if (f.layer === 'countries' && p.cont && R.has(p.cont) && p.name) R.set(id, { id, name: p.name, level: 'country', parent_id: p.cont, virtual: true });
    else if (f.layer !== 'countries') shapes.delete(id);
  }

  const bySlug = new Map([[COVERAGE, COVERAGE]]);
  for (const id of R.keys()) bySlug.set(slug(id), id);
  for (const e of B.entities) bySlug.set(slug(e.id), e.id);
  let placeKeys = null;
  const kids = new Map(), groupsOf = new Map(), members = new Map();
  for (const r of R.values()) {
    if (r.level === 'macro_group') push(groupsOf, r.parent_id, r.id);
    else if (r.parent_id) push(kids, r.parent_id, r.id);
    for (const g of r.member_of || []) if (R.get(g)?.level === 'macro_group') push(members, g, r.id);
  }
  // Counties, districts and towns are not in the core: they are added when their pack or the list of every
  // place (places.json) arrives.
  function addRegion(id, name, level, parent_id, has) {
    if (R.has(id)) return;
    R.set(id, { id, name, level, parent_id, fine: true, has });
    push(kids, parent_id, id);
    bySlug.set(slug(id), id);
    placeKeys = null;
  }
  const allPlaces = () => once('places', () => lazy('data/places.json').promise.then(d => {
    if (!d?.rows) return;
    const parent = ref => (ref >= 0 ? B.regions[ref]?.id : d.rows[-2 - ref]?.[0]);
    d.rows.forEach((row, i) => addRegion(row[0], row[1], i < d.admin2 ? 'admin2' : 'locality', parent(row[2]), !!row[3]));
  }));
  const allCountries = [...R.values()].filter(r => r.level === 'country').map(r => r.id);
  const continents = (kids.get('earth') || []).filter(id => R.get(id).level === 'continent');
  // Towns are drawn as dots: id -> [lon, lat], from a country's places file (and the few points in geo.json).
  const dotAt = new Map();
  for (const [id, f] of points) dotAt.set(id, f.geometry.coordinates);
  const mappable = id => shapes.has(id) || dotAt.has(id);
  // The parts a place is compared across. Earth's are countries (continents rarely have their own figures).
  function partsOf(id, by) {
    if (id === 'earth') return by === 'continent' ? continents : allCountries;
    return (R.get(id)?.level === 'macro_group' ? members.get(id) : kids.get(id)) || [];
  }
  function lineage(id) {
    const out = [];
    for (let r = R.get(id), n = 0; r && n < 12; r = R.get(r.parent_id), n++) out.unshift(r);
    return out;
  }
  const countryCache = new Map();
  function countryOf(id) {
    if (!countryCache.has(id)) countryCache.set(id, lineage(id).find(x => x.level === 'country')?.id || null);
    return countryCache.get(id);
  }
  const nounOf = id => { const r = R.get(id); return (r?.level === 'admin1' && ADMIN1[r.parent_id]) || (r?.level === 'admin2' && ADMIN2[countryOf(id)]) || (r?.level === 'locality' && countryOf(id) === 'iso:US' && ['city or town', 'cities and towns']) || LEVEL[r?.level] || ['place', 'places']; };
  // "Los Angeles County, CA" and "München, Kreisfreie Stadt" are long for a map label or a ranked row.
  const shortName = r => (r.level === 'admin2' ? r.name.replace(/ County, [A-Z]{2}$|, [A-Z]{2}$|, (Kreisfreie Stadt|Landkreis|Stadtkreis|Stadt)$/, '') : r.level === 'locality' ? r.name.replace(/, [A-Z]{2}$/, '') : r.name);

  // ---------- Packs: a region's counties, districts and towns, with their figures ----------
  // A country's fine places are filed by first-level region and packed into a few files. The file holding
  // a region is fetched (with the country's outlines and town coordinates) the first time it is opened.
  const DOTS = GEO2.dots || { 'iso:US': 'places-us.json' };
  const geoFeatures = new Map();
  const packGroupsDone = new Set();
  // [country, group, file number] for a place whose counties (or which itself) live in a pack, or null.
  function groupOf(id) {
    const r = R.get(id);
    if (!r) return null;
    const cid = countryOf(id), P = PACKS[cid];
    if (!P) return null;
    const gid = r.level === 'admin2' || r.level === 'locality' ? lineage(id).find(x => x.level === 'admin1')?.id || cid : r.level === 'admin1' || r.level === 'country' ? id : null;
    return gid && P.groups[gid] ? [cid, gid, P.groups[gid]] : null;
  }
  // The pack this place still needs, or null.
  function packNeeded(id) {
    const g = groupOf(id);
    return g && fetched.get(`pack/${g[0]}/${g[2]}`) !== 'ready' ? g : null;
  }
  function loadPack([cid, , n]) {
    return once(`pack/${cid}/${n}`, () => Promise.all([
      lazy(`data/${PACKS[cid].prefix}${n}.json`).promise,
      GEO2[cid] ? lazy(`data/geo/${GEO2[cid]}`).promise : null,
      DOTS[cid] ? lazy(`data/geo/${DOTS[cid]}`).promise : null,
    ]).then(([c, g, d]) => {
      // Small countries share pack files, so a file may hold groups another country already added.
      for (const [gid, grp] of Object.entries(c?.groups || {})) {
        if (packGroupsDone.has(gid)) continue;
        packGroupsDone.add(gid);
        const ids = grp.regions.map(row => { addRegion(row[0], row[1], row[2], row[3]); return row[0]; });
        addCells(grp.cells, i => ids[i]);
        addSeries(grp.series, i => ids[i], grp.sources || []);
      }
      if (g?.objects?.admin2) {
        if (!geoFeatures.has(cid)) geoFeatures.set(cid, topojson.feature(g, g.objects.admin2).features);
        for (const f of geoFeatures.get(cid)) if (R.has(f.id) && !shapes.has(f.id)) { f.layer = 'admin2'; shapes.set(f.id, f); }
      }
      if (d?.rows && !dotAt.has(d.rows[0]?.[0])) for (const [id, lon, lat] of d.rows) dotAt.set(id, [lon, lat]);
    }));
  }
  // ---------- First-level regions' figures: one file per continent ----------
  // The core keeps every region's name and outline but not its figures (except where its country has no
  // total of its own). A continent's file is fetched the first time a country or region in it is opened.
  const SUB = B.sub || {};
  const continentOf = id => lineage(id).find(x => x.level === 'continent')?.id || null;
  // The continent whose regions' figures this place still needs, or null.
  function subNeeded(id) {
    const lv = R.get(id)?.level;
    if (!lv || lv === 'global' || lv === 'continent' || lv === 'macro_group') return null;
    const c = continentOf(id);
    return c && SUB[c] && fetched.get(`sub/${c}`) !== 'ready' ? c : null;
  }
  const loadSub = c => once(`sub/${c}`, () => lazy(`data/${SUB[c]}`).promise.then(d => { if (d?.cells) addCells(d.cells, i => B.regions[i].id); }));
  const plural = (n, [one, many]) => (n === 1 ? one : many);

  // Largest polygons of a shape, for fitting views and placing labels (drops far-flung islands).
  const mainCache = new Map();
  function mainPart(f) {
    if (mainCache.has(f.id)) return mainCache.get(f.id);
    let g = f;
    if (f.geometry.type === 'MultiPolygon') {
      const polys = f.geometry.coordinates.map(c => ({ c, a: d3.geoArea({ type: 'Polygon', coordinates: c }) }));
      const max = d3.max(polys, p => p.a);
      g = { type: 'Feature', id: f.id, properties: f.properties, geometry: { type: 'MultiPolygon', coordinates: polys.filter(p => p.a >= max * 0.25).map(p => p.c) } };
    }
    const big = g.geometry.type === 'MultiPolygon'
      ? { type: 'Polygon', coordinates: g.geometry.coordinates.reduce((a, c) => (d3.geoArea({ type: 'Polygon', coordinates: c }) > d3.geoArea({ type: 'Polygon', coordinates: a }) ? c : a)) }
      : g;
    g = { ...g, labelAt: d3.geoCentroid(big) };
    mainCache.set(f.id, g);
    return g;
  }
  // Bounding boxes make hit-testing 240 countries cheap.
  const boundsCache = new Map();
  function inBounds(f, ll) {
    let b = boundsCache.get(f.id);
    if (!b) { b = d3.geoBounds(f); boundsCache.set(f.id, b); }
    const [[w, s], [e, n]] = b;
    if (ll[1] < s || ll[1] > n) return false;
    return w <= e ? ll[0] >= w && ll[0] <= e : ll[0] >= w || ll[0] <= e;
  }
  const contains = (f, ll) => inBounds(f, ll) && d3.geoContains(f, ll);

  const KM2 = 6371.0088 ** 2, areas = new Map();
  function area(id) {
    if (areas.has(id)) return areas.get(id);
    let a = null;
    if (shapes.has(id)) a = d3.geoArea(shapes.get(id)) * KM2;
    else if (id === 'earth') a = d3.geoArea(land) * KM2;
    else if (R.get(id)?.level === 'macro_group') a = (members.get(id) || []).reduce((s, m) => s + (area(m) || 0), 0) || null;
    areas.set(id, a);
    return a;
  }
  const coverageCache = new Map();
  function coverage(id) {
    if (coverageCache.has(id)) return coverageCache.get(id);
    let direct = 0, est = 0;
    for (const e of things) { const c = cell(id, e.id); if (c) isEstimate(c) ? est++ : direct++; }
    const k = { direct, est };
    coverageCache.set(id, k);
    return k;
  }

  // ---------- Derived figures ----------
  // A place with no figure of its own still has a floor: the sum of its parts that do have one.
  // It is computed here, labelled as partial everywhere it appears, and never written back.
  const sumCache = new Map();
  function sumParts(rid, eid, bk = '') {
    if (!additive(eid)) return null;
    const key = `${rid}|${eid}|${bk}`;
    if (sumCache.has(key)) return sumCache.get(key);
    const ids = partsOf(rid).filter(id => !R.get(id).virtual);
    let sum = 0, n = 0, est = 0, y0 = Infinity, y1 = 0;
    const missing = [];
    for (const id of ids) {
      const c = cell(id, eid, bk);
      if (!c) { missing.push(id); continue; }
      sum += c.value; n++;
      if (isEstimate(c)) est++;
      if (c.year) { y0 = Math.min(y0, c.year); y1 = Math.max(y1, c.year); }
    }
    const out = n ? { sum, n, total: ids.length, missing, est, y0: y1 ? y0 : 0, y1, noun: nounOf(ids[0]) } : null;
    sumCache.set(key, out);
    return out;
  }
  const yearsText = p => (p.y1 ? (p.y0 === p.y1 ? `${p.y1}` : `${p.y0}–${p.y1}`) : '');

  // The figure to show for "the world": Earth's own, else a partial sum of countries, else the biggest place that has one.
  const worldCache = new Map();
  function worldFigure(eid) {
    if (worldCache.has(eid)) return worldCache.get(eid);
    let out = null;
    const c = cell('earth', eid);
    if (c) out = { v: c.value, where: 'on Earth', year: c.year, c, type: 'direct' };
    else {
      const p = sumParts('earth', eid);
      if (p && p.n >= 5) out = { v: p.sum, where: `across ${p.n} countries`, year: p.y1, type: 'partial', p };
      else {
        let top = null;
        for (const x of cellsOf.get(eid)?.get('')?.values() || []) if (!top || x.value > top.value) top = x;
        // A kind that does not add up has no sum to offer: the biggest place's own figure, said to be just that.
        if (top) out = { v: top.value, where: additive(eid) ? `in ${R.get(top.region_id).name}` : `in ${R.get(top.region_id).name}, the most of any place`, year: top.year, c: top, type: 'place', place: top.region_id };
      }
    }
    worldCache.set(eid, out);
    return out;
  }
  function reachText(eid) {
    const m = levelCounts.get(eid) || {}, out = [];
    if (m.country) out.push(`${nf.format(m.country)} ${plural(m.country, LEVEL.country)}`);
    const sub = m.admin1 || 0, fine = m.admin2 || 0, towns = m.locality || 0;
    if (sub) out.push(`${nf.format(sub)} ${sub === 1 ? 'region' : 'regions'}`);
    if (fine) out.push(`${nf.format(fine)} ${fine === 1 ? 'county or district' : 'counties and districts'}`);
    if (towns) out.push(`${nf.format(towns)} ${towns === 1 ? 'town' : 'cities and towns'}`);
    if (!out.length && m.continent) out.push(`${m.continent} ${plural(m.continent, LEVEL.continent)}`);
    return out.join(' · ') || 'Earth only';
  }
  const worldPop = cell('earth', 'human')?.value;
  function perPerson(e, v) {
    if (!worldPop || e.id === 'human' || !(v > 0)) return '';
    const r = v / worldPop;
    if (e.unit === 'persons') return r < 1 ? `1 in every ${cf.format(Math.round(1 / r))} people` : '';
    if (r >= 0.95) return `${sf.format(r >= 10 ? Math.round(r) : r)} for every person`;
    return `1 for every ${r > 0.1 ? pf.format(1 / r) : cf.format(Number((1 / r).toPrecision(2)))} people`;
  }

  // ---------- Composition: the parts a figure is published in ----------
  // Breakdown keys are "dimension=value". For one thing, each dimension's values in a fixed order, so a
  // part keeps its colour from place to place: the listed order, or else by how much is counted worldwide.
  const partOrder = new Map();
  function partsFor(eid) {
    if (partOrder.has(eid)) return partOrder.get(eid);
    const dims = new Map();
    for (const [bk, rm] of cellsOf.get(eid) || []) {
      if (!bk || bk.includes('&') || !bk.includes('=')) continue;
      const [dim, val] = bk.split('=');
      let sum = 0;
      for (const c of rm.values()) sum += c.value;
      push(dims, dim, { bk, val, sum });
    }
    for (const [dim, list] of dims) {
      const fixed = DIM_ORDER[dim] || B.dimensions?.[dim]?.buckets || [];
      const at = x => { const i = fixed.indexOf(x.val); return i < 0 ? fixed.length : i; };
      list.sort((a, b) => at(a) - at(b) || b.sum - a.sum || a.val.localeCompare(b.val));
    }
    const order = d => { const i = DIM_FIRST.indexOf(d); return i < 0 ? DIM_FIRST.length : i; };
    const out = [...dims].sort((a, b) => order(a[0]) - order(b[0]) || a[0].localeCompare(b[0]));
    partOrder.set(eid, out);
    return out;
  }
  // What one place publishes for one dimension. Shares are of the published parts, never of a total worked
  // out here; a lone part is set against the place's own headline figure instead.
  function compositionOf(rid, eid) {
    const total = cell(rid, eid), out = [];
    for (const [dim, list] of partsFor(eid)) {
      const got = list.map((p, i) => ({ ...p, i, c: cell(rid, eid, p.bk) })).filter(p => p.c && p.c.value >= 0);
      if (!got.length) continue;
      const sum = got.reduce((s, p) => s + p.c.value, 0);
      const lone = got.length === 1;
      if (lone && !(total?.value > 0 && total.value >= got[0].c.value)) continue;
      const base = lone ? total.value : sum;
      if (!(base > 0)) continue;
      const yrs = [...new Set(got.map(p => p.c.year).filter(Boolean))];
      const drift = !lone && total?.value > 0 && Math.abs(sum - total.value) / total.value > 0.005 ? (100 * sum) / total.value : 0;
      // Long breakdowns are not a stacked bar: ages read as a profile, industries as ranked bars.
      const long = dim === 'age_group_5yr' ? 'profile' : list.length > 6 ? 'ranked' : '';
      if (long && !lone) {
        out.push({ dim, kind: long, lone: false, sum, year: yrs.length === 1 ? yrs[0] : 0, off: drift,
          parts: got.map(p => ({ bk: p.bk, val: p.val, label: partLabel(p.val, dim), v: p.c.value, share: (100 * p.c.value) / base, cls: 'c0', est: isEstimate(p.c) })) });
        continue;
      }
      // More parts than colours: the smallest here fold into "Other".
      const MAXP = 5;
      let parts = got.map(p => ({ bk: p.bk, label: partLabel(p.val, dim), v: p.c.value, share: (100 * p.c.value) / base, cls: ORDINAL.has(dim) ? `o${Math.min(p.i, 4)}` : p.i < MAXP ? `c${p.i}` : 'cx', est: isEstimate(p.c) }));
      const tail = parts.filter(p => p.cls === 'cx');
      if (tail.length > 1) {
        const v = tail.reduce((s, p) => s + p.v, 0);
        parts = [...parts.filter(p => p.cls !== 'cx'), { bk: null, label: `Other (${tail.length} kinds)`, v, share: (100 * v) / base, cls: 'cx' }];
      }
      if (lone) parts.push({ bk: null, label: 'Everything else', v: base - got[0].c.value, share: 100 - parts[0].share, cls: 'rest' });
      out.push({ dim, parts, lone, sum, year: yrs.length === 1 ? yrs[0] : 0, off: drift });
    }
    return out;
  }
  const pct = v => (v >= 99.95 ? '100' : v >= 10 ? v.toFixed(1) : v >= 1 ? v.toFixed(1) : v > 0 ? pf.format(v) : '0') + '%';
  // One part as a share of its dimension at one place (for the "Share of total" map).
  function shareOf(rid, eid, bk) {
    const k = compositionOf(rid, eid).find(d => d.parts.some(p => p.bk === bk));
    return k ? k.parts.find(p => p.bk === bk).share : null;
  }
  // The biggest countries' share of a worldwide figure, in the same shape as a breakdown.
  function whereOf(eid, max = 3) {
    if (!additive(eid)) return null;
    const w = worldFigure(eid);
    if (!w || w.type === 'place') return null;
    const top = allCountries.map(id => cell(id, eid)).filter(c => c && c.value > 0).sort((a, b) => b.value - a.value);
    if (top.length < max + 1) return null;
    const sum = top.reduce((s, c) => s + c.value, 0);
    // Against Earth's own published figure when the countries fit inside it; otherwise among the countries counted.
    const base = w.type === 'direct' && sum <= w.v * 1.02 ? w.v : sum;
    const parts = top.slice(0, max).map((c, i) => ({ place: c.region_id, label: R.get(c.region_id).name, v: c.value, share: (100 * c.value) / base, cls: `c${i}` }));
    const rest = base - parts.reduce((s, p) => s + p.v, 0);
    if (rest > 0) parts.push({ label: base === sum ? `The other ${top.length - max} countries` : 'Rest of the world', v: rest, share: (100 * rest) / base, cls: 'rest' });
    return { title: base === sum && w.type !== 'direct' ? `Where, of ${top.length} countries` : 'Where in the world', parts };
  }
  // One component for every composition: a segmented bar and its legend. A part that can be mapped (a
  // breakdown) or visited (a place) is a button; text stays in text colours, the swatch carries identity.
  function compsHtml(dims, eid, rid) {
    if (!dims.length) return '';
    const e = E.get(eid);
    const attrs = p => (p.bk ? html` data-bk="${p.bk}"` : html` data-place="${p.place}"`);
    const tipOf = p => `${p.label}: ${nf.format(Math.round(p.v))} ${unitName(e)}, ${pct(p.share)}`;
    const note = d => (d.lone ? html`<p class="cnote">Share of the headline figure; the other parts aren't published here.</p>` : d.off ? html`<p class="cnote">Shares of the published parts: they add up to ${cf.format(d.sum)}, ${sf.format(d.off)}% of the headline figure.</p>` : '');
    const head = (d, hint) => html`<p class="ct">${d.title || dimLabel(d.dim)}${d.year ? html` <small>${d.year}</small>` : ''}${hint ? html`<span class="pick">${hint}</span>` : ''}</p>`;
    const stack = d => html`<div class="comp">${head(d)}
      <div class="stack">${d.parts.map(p => (p.bk || p.place
        ? html`<button type="button" class="sg ${p.cls}${p.bk && state.bk === p.bk ? ' on' : ''}"${attrs(p)} data-w="${Math.max(0.6, p.share).toFixed(2)}" title="${tipOf(p)}" aria-label="${p.label}, ${pct(p.share)}"></button>`
        : html`<i class="sg ${p.cls}" data-w="${Math.max(0.6, p.share).toFixed(2)}" title="${tipOf(p)}"></i>`))}</div>
      <ul class="cl">${d.parts.filter(p => p.cls !== 'rest').map(p => html`<li>${p.bk || p.place
        ? html`<button type="button"${attrs(p)}${p.bk ? html` aria-pressed="${state.bk === p.bk}"` : ''} title="${p.bk ? `Map ${p.label.toLowerCase()}` : `Go to ${p.label}`}"><i class="cs ${p.cls}"></i><span class="n">${p.label}</span><b>${pct(p.share)}</b><span class="v">${cf.format(p.v)}</span></button>`
        : html`<span class="row0"><i class="cs ${p.cls}"></i><span class="n">${p.label}</span><b>${pct(p.share)}</b><span class="v">${cf.format(p.v)}</span></span>`}</li>`)}</ul>
      ${rid ? shareTrendHtml(rid, eid, d) : ''}${note(d)}</div>`;
    // Many parts (industries, fuels): ranked bars, largest first. Each one maps that part.
    const ranked = d => {
      const parts = [...d.parts].sort((a, b) => b.v - a.v), max = parts[0]?.v || 1;
      const li = p => html`<li><button type="button" data-bk="${p.bk}" aria-pressed="${state.bk === p.bk}" title="Map ${p.label.toLowerCase()}: ${tipOf(p)}"><span class="n">${p.label}</span><span class="bar"><i data-w="${Math.max(1, (100 * p.v) / max).toFixed(1)}"></i></span><b>${pct(p.share)}</b><span class="v">${cf.format(p.v)}</span></button></li>`;
      const top = parts.slice(0, 8), rest = parts.slice(8);
      return html`<div class="comp wide">${head(d, 'Pick one to map it')}<ol class="bars">${top.map(li)}</ol>
        ${rest.length ? html`<details${rest.some(p => p.bk === state.bk) ? html` open` : ''}><summary>${rest.length} more</summary><ol class="bars">${rest.map(li)}</ol></details>` : ''}${note(d)}</div>`;
    };
    // Five-year age groups, oldest at the top. With both sexes published it is a pyramid; otherwise a profile.
    const profile = d => {
      const both = rid && d.parts.every(p => cell(rid, eid, `${p.bk}&sex=female`) && cell(rid, eid, `${p.bk}&sex=male`));
      const rows = [...d.parts].reverse();
      const startAge = p => Number(/^age_(\d+)/.exec(p.val)?.[1] ?? NaN);
      const young = d.parts.filter(p => startAge(p) < 15).reduce((t, p) => t + p.share, 0), old = d.parts.filter(p => startAge(p) >= 65).reduce((t, p) => t + p.share, 0);
      const peak = d.parts.reduce((a, p) => (p.v > a.v ? p : a));
      const lab = p => partLabel(p.val).replace(' to ', '–').replace(' and over', '+');
      let body;
      if (both) {
        const f = p => cell(rid, eid, `${p.bk}&sex=female`).value, m = p => cell(rid, eid, `${p.bk}&sex=male`).value;
        const max = Math.max(...rows.map(p => Math.max(f(p), m(p)))) || 1;
        body = html`<p class="pyrk"><span>Male</span><span>Female</span></p><ol class="pyr two">${rows.map(p => html`<li><button type="button" data-bk="${p.bk}" aria-pressed="${state.bk === p.bk}" title="${tipOf(p)}"><span class="bar l"><i data-w="${((100 * m(p)) / max).toFixed(1)}"></i></span><span class="n">${lab(p)}</span><span class="bar"><i class="f" data-w="${((100 * f(p)) / max).toFixed(1)}"></i></span></button></li>`)}</ol>`;
      } else {
        const max = Math.max(...rows.map(p => p.v)) || 1;
        body = html`<ol class="pyr">${rows.map(p => html`<li><button type="button" data-bk="${p.bk}" aria-pressed="${state.bk === p.bk}" title="Map ages ${lab(p)}: ${tipOf(p)}"><span class="n">${lab(p)}</span><span class="bar"><i class="${startAge(p) < 15 ? 'y' : startAge(p) >= 65 ? 'o' : ''}" data-w="${Math.max(1, (100 * p.v) / max).toFixed(1)}"></i></span><b>${pct(p.share)}</b></button></li>`)}</ol>`;
      }
      return html`<div class="comp wide">${head(d, 'Pick an age group to map it')}
        <p class="pyrs"><span><b>${pct(young)}</b> under 15</span><span><b>${pct(Math.max(0, 100 - young - old))}</b> 15 to 64</span><span><b>${pct(old)}</b> 65 and over</span><span>largest group: <b>${lab(peak)}</b></span></p>
        ${body}${note(d)}</div>`;
    };
    return html`<div class="comps">${dims.map(d => (d.kind === 'ranked' ? ranked(d) : d.kind === 'profile' ? profile(d) : stack(d)))}</div>`;
  }
  // How a breakdown's shares have moved: a 100% stacked area over the years every part was published.
  function shareTrendHtml(rid, eid, d) {
    const parts = d.parts.filter(p => p.bk);
    if (d.lone || parts.length < 2 || parts.length !== d.parts.length) return '';
    if (!ensureSeries(eid, d.dim)) return '';
    const maps = parts.map(p => new Map((pointsOf(rid, eid, p.bk) || []).map(q => [q[0], q[1]])));
    const years = [...maps[0].keys()].filter(y => maps.every(m => m.get(y) >= 0)).sort((a, b) => a - b);
    if (years.length < 3) return '';
    const SW = 240, SH = 46, y0 = years[0], y1 = years[years.length - 1];
    const X = y => ((y - y0) / (y1 - y0)) * SW;
    const shares = years.map(y => { const vs = maps.map(m => m.get(y)), t = vs.reduce((a, b) => a + b, 0) || 1; return vs.map(v => v / t); });
    const polys = parts.map((p, k) => {
      const top = years.map((y, i) => `${X(y).toFixed(1)},${(SH * shares[i].slice(0, k).reduce((a, b) => a + b, 0)).toFixed(1)}`);
      const bottom = years.map((y, i) => `${X(y).toFixed(1)},${(SH * shares[i].slice(0, k + 1).reduce((a, b) => a + b, 0)).toFixed(1)}`).reverse();
      return html`<polygon class="sa ${p.cls}" points="${[...top, ...bottom].join(' ')}"/>`;
    });
    const move = parts.map((p, k) => ({ p, a: shares[0][k] * 100, b: shares[shares.length - 1][k] * 100 })).sort((u, v) => Math.abs(v.b - v.a) - Math.abs(u.b - u.a))[0];
    return html`<figure class="strend"><svg viewBox="0 0 ${SW} ${SH}" preserveAspectRatio="none" role="img" aria-label="Shares from ${y0} to ${y1}">${polys}</svg>
      <figcaption><span>${y0}</span><span class="mv">${move.p.label} ${pct(move.a)} → ${pct(move.b)}</span><span>${y1}</span></figcaption></figure>`;
  }
  const compositionHtml = (rid, eid, max = 9) => compsHtml(compositionOf(rid, eid).slice(0, max), eid, rid);

  // ---------- Time: one figure over the years ----------
  let sourceMap = null;
  const sourcesFile = () => lazy('data/sources.json');
  function sourceOf(id) {
    const d = sourcesFile().data;
    if (!d) return null;
    sourceMap = sourceMap || new Map((d.sources || []).map(x => [x.id, x]));
    return sourceMap.get(id) || null;
  }
  function changeOf(v0, v1) {
    if (!(v0 > 0) || !(v1 >= 0)) return null;
    const r = v1 / v0;
    return { r, flat: Math.abs(r - 1) < 0.005, text: Math.abs(r - 1) < 0.005 ? 'no change' : r >= 2 ? `${sf.format(r)}×` : r >= 1 ? `+${pf.format((r - 1) * 100)}%` : `−${pf.format((1 - r) * 100)}%` };
  }
  const arrow = ch => (ch.flat ? '→' : ch.r > 1 ? '▲' : '▼');
  let trend = null; // the chart now in the hero, for hovering and clicking
  function trendHtml(rid, eid, bk) {
    trend = null;
    const c = cell(rid, eid, bk);
    if (!c?.y0) return '';
    const pts = pointsOf(rid, eid, bk);
    if (!pts || pts.length < 2) return html`<p class="cnote">Counted in more than one year since ${c.y0}: loading the series…</p>`;
    if (sourcesFile().data === undefined) { const place = state.place; sourcesFile().promise.then(() => { if (!state.home && state.place === place) renderHero(R.get(place)); }); }
    const TW = 520, TH = 124, L = 6, RM = 8, T = 16, BM = 20;
    const y0 = pts[0][0], y1 = pts[pts.length - 1][0], vmax = d3.max(pts, q => q[1]), vmin = d3.min(pts, q => q[1]);
    // Counts start at zero unless the whole series moves within a quarter of its peak; then the axis says so.
    const zero = vmin >= 0 && (vmax - vmin) / (vmax || 1) >= 0.25;
    const lo = zero ? 0 : vmin - (vmax - vmin) * 0.2, hi = vmax + (vmax - lo) * 0.06 || 1;
    const X = y => L + ((y - y0) / Math.max(1, y1 - y0)) * (TW - L - RM), Y = v => T + (1 - (v - lo) / (hi - lo || 1)) * (TH - T - BM);
    const line = pts.map((q, i) => `${i ? 'L' : 'M'}${X(q[0]).toFixed(1)},${Y(q[1]).toFixed(1)}`).join('');
    const first = pts[0], last = pts[pts.length - 1], ch = changeOf(first[1], last[1]);
    const peak = pts.reduce((a, q) => (q[1] > a[1] ? q : a));
    const nsrc = new Set(pts.map(q => q[2])).size;
    const sel = state.year ? atYear(rid, eid, bk, state.year) : null;
    const span = y1 - y0, step = span > 80 ? 20 : span > 30 ? 10 : span > 12 ? 5 : span > 6 ? 2 : 1, ticks = [];
    for (let y = Math.ceil(y0 / step) * step; y <= y1; y += step) if (y - y0 >= step * 0.7 && y1 - y >= step * 0.7) ticks.push(y);
    const unit = unitName(E.get(eid));
    const summary = `${ch ? `${arrow(ch)} ${ch.text} since ${y0}` : `Since ${y0}`}${peak !== last && peak[1] > last[1] * 1.05 ? ` · peaked in ${peak[0]} at ${cf.format(peak[1])}` : ''} · ${pts.length} yearly figures${nsrc > 1 ? ` from ${nsrc} sources${first[2] !== last[2] ? ', so some of the change may be how they count' : ''}` : ''}`;
    trend = { pts, X, Y, TW, unit, summary };
    return html`<figure class="trendbox">
      <svg class="trend" viewBox="0 0 ${TW} ${TH}" role="img" aria-label="${thingName(eid)} from ${y0} to ${y1}: ${cf.format(first[1])} to ${cf.format(last[1])}. Click a year to map it.">
        ${ticks.map(y => html`<line class="tick" x1="${X(y).toFixed(1)}" x2="${X(y).toFixed(1)}" y1="${T}" y2="${TH - BM}"/><text class="tl" x="${X(y).toFixed(1)}" y="${TH - 5}" text-anchor="middle">${y}</text>`)}
        <line class="base" x1="${L}" x2="${TW - RM}" y1="${TH - BM}" y2="${TH - BM}"/>
        ${zero ? html`<path class="area" d="${line}L${X(y1).toFixed(1)},${TH - BM}L${X(y0).toFixed(1)},${TH - BM}Z"/>` : ''}
        <path class="line" d="${line}"/>
        <text class="tl" x="${L}" y="${TH - 5}">${y0}</text><text class="tl" x="${TW - RM}" y="${TH - 5}" text-anchor="end">${y1}</text>
        <text class="tv" x="${L}" y="11">${cf.format(vmax)} at most${zero ? '' : ` · axis starts at ${cf.format(lo)}`}</text>
        <circle class="end" cx="${X(y1).toFixed(1)}" cy="${Y(last[1]).toFixed(1)}" r="3.5"/>
        ${sel ? html`<line class="selx" x1="${X(sel.year).toFixed(1)}" x2="${X(sel.year).toFixed(1)}" y1="${T}" y2="${TH - BM}"/><circle class="seld" cx="${X(sel.year).toFixed(1)}" cy="${Y(sel.v).toFixed(1)}" r="4.5"/>` : ''}
        <line class="hov" y1="${T}" y2="${TH - BM}" visibility="hidden"/><circle class="hovd" r="4" visibility="hidden"/>
      </svg>
      <figcaption class="readout">${summary}</figcaption>
      <details class="years"><summary>All ${pts.length} yearly figures and their sources</summary><ol>${[...pts].reverse().map(q => {
        const src = sourceOf(q[2]), link = safeUrl(src?.url);
        return html`<li><button type="button" data-year="${q[0]}" aria-pressed="${state.year === q[0]}" title="Show ${q[0]} on the map"><span>${q[0]}</span><b>${nf.format(q[1])}</b></button>${link ? html`<a href="${link}" target="_blank" rel="noopener noreferrer">${src.publisher || src.title}</a>` : html`<span class="muted">${src?.publisher || q[2] || ''}</span>`}</li>`;
      })}</ol></details>
    </figure>`;
  }
  function sparkHtml(id) {
    const pts = pointsOf(id, state.entity, state.bk);
    if (!pts || pts.length < 2) return html`<span class="spark"></span>`;
    const y0 = pts[0][0], y1 = pts[pts.length - 1][0], lo = d3.min(pts, q => q[1]), hi = d3.max(pts, q => q[1]);
    const xy = pts.map(q => `${(1 + ((q[0] - y0) / Math.max(1, y1 - y0)) * 54).toFixed(1)},${(14.5 - ((q[1] - lo) / (hi - lo || 1)) * 13).toFixed(1)}`).join(' ');
    const ch = changeOf(pts[0][1], pts[pts.length - 1][1]);
    return html`<svg class="spark${ch && ch.r < 1 ? ' down' : ''}" viewBox="0 0 56 16" aria-hidden="true"><title>${y0}–${y1}${ch ? `: ${ch.text}` : ''}</title><polyline points="${xy}"/></svg>`;
  }

  // Ranks among peers: countries against all countries, anything else against its siblings.
  const rankCache = new Map();
  function peersOf(rid) {
    const r = R.get(rid);
    if (!r || !r.parent_id) return null;
    if (r.level === 'country') return { key: 'L:country', ids: allCountries, noun: LEVEL.country, among: '' };
    if (r.level === 'macro_group') return null;
    const ids = (kids.get(r.parent_id) || []).filter(id => R.get(id).level === r.level);
    return { key: `P:${r.parent_id}|${r.level}`, ids, noun: nounOf(rid), among: r.level === 'continent' ? '' : ` in ${R.get(r.parent_id).name}` };
  }
  function rankOf(rid, eid, mode = 'total', bk = '') {
    const peers = peersOf(rid);
    if (!peers) return null;
    const key = `${peers.key}|${eid}|${mode}|${bk}`;
    let table = rankCache.get(key);
    if (!table) {
      const vals = [];
      for (const id of peers.ids) {
        const c = cell(id, eid, bk);
        if (!c) continue;
        let v = c.value;
        if (mode === 'per1k') { const h = cell(id, 'human'); if (!h?.value) continue; v = v / h.value; }
        if (mode === 'perkm2') { const a = area(id); if (!a) continue; v = v / a; }
        vals.push([id, v]);
      }
      vals.sort((a, b) => b[1] - a[1]);
      table = { n: vals.length, rank: new Map(vals.map(([id], i) => [id, i + 1])), vals, med: vals.length ? vals[vals.length >> 1][1] : 0 };
      rankCache.set(key, table);
    }
    const rank = table.rank.get(rid);
    return rank ? { rank, n: table.n, noun: peers.noun, among: peers.among, v: table.vals[rank - 1][1], med: table.med } : null;
  }

  // ---------- State ----------
  // `any` is the place page: no thing chosen, and `entity` is then only what the map is shaded by
  // (people, or how many things are counted when `layer` says so or nobody has counted people there).
  const state = { home: true, place: 'earth', entity: 'human', any: false, layer: null, bk: '', mode: 'total', year: null, hover: null, earthBy: 'country' };
  const viewOf = () => (state.home ? 'home' : state.any ? 'place' : state.place === 'earth' ? 'thing' : 'pair');
  const hasPeople = id => !!cell(id, 'human') || partsOf(id).some(x => cell(x, 'human'));
  const modeOK = m => m === 'total' || (state.entity !== COVERAGE && additive(state.entity) && (m === 'share' ? !!state.bk : m === 'perkm2' || state.entity !== 'human'));
  const modeSuffix = () => (state.mode === 'per1k' ? ' per 1,000 people' : state.mode === 'perkm2' ? ' per km²' : state.mode === 'share' ? ', share of total' : '');
  const fmtM = v => (state.entity === COVERAGE ? String(v) : state.mode === 'total' ? cf.format(v) : state.mode === 'share' ? pct(v) : sf.format(v));
  const fmtRow = m => (m.part ? '≥ ' : '') + fmtM(m.v);

  // The figure for one year: that year's point in the series, or the latest one before it when it is at most
  // three years older (a census stands in until the next estimate).
  function atYear(rid, eid, bk, year) {
    const pts = pointsOf(rid, eid, bk);
    if (pts) {
      let best = null;
      for (const p of pts) { if (p[0] > year) break; best = p; }
      return best && year - best[0] <= 3 ? { v: best[1], year: best[0], src: best[2] } : null;
    }
    const c = cell(rid, eid, bk);
    return c && c.year && c.year <= year && year - c.year <= 3 ? { v: c.value, year: c.year } : null;
  }
  // A place with no figure of its own for a year still has a floor: its parts that have one.
  function sumAtYear(rid, eid, bk, year) {
    if (!additive(eid)) return null;
    const ids = partsOf(rid).filter(id => !R.get(id).virtual);
    let sum = 0, n = 0;
    const missing = [];
    for (const id of ids) { const a = atYear(id, eid, bk, year); if (a) { sum += a.v; n++; } else missing.push(id); }
    return n ? { sum, n, total: ids.length, missing, est: 0, y0: year, y1: year, noun: nounOf(ids[0]) } : null;
  }
  // The years the map can be scrubbed through: those of the yearly series of the places in view.
  function timeExtent() {
    if (!E.has(state.entity) || state.mode === 'share' || state.any) return null;
    let lo = Infinity, hi = 0, n = 0;
    for (const id of new Set([...focus.ids, state.place])) {
      const pts = pointsOf(id, state.entity, state.bk);
      if (pts && pts.length > 1) { lo = Math.min(lo, pts[0][0]); hi = Math.max(hi, pts[pts.length - 1][0]); n++; }
    }
    return n && hi - lo >= 2 ? { lo, hi, n } : null;
  }
  // One colour scale for every year, so a place visibly darkens or lightens as the years go by.
  const domainCache = new Map();
  function allYearValues() {
    const key = `${focus.parent}|${focus.ids.length}|${state.entity}|${state.bk}|${state.mode}`;
    if (domainCache.has(key)) return domainCache.get(key);
    let lo = Infinity, hi = 0;
    for (const id of focus.ids) {
      const a = state.mode === 'perkm2' ? area(id) : 1;
      if (!a) continue;
      for (const p of pointsOf(id, state.entity, state.bk) || []) { const v = p[1] / a; if (v > 0) { if (v < lo) lo = v; if (v > hi) hi = v; } }
    }
    const out = hi > 0 ? [lo, hi] : null;
    domainCache.set(key, out);
    return out;
  }

  function metric(id) {
    if (state.entity === COVERAGE) { const k = coverage(id); return k.direct || k.est ? { v: k.direct, est: false } : null; }
    if (state.year) {
      const a = state.mode === 'share' ? null : atYear(id, state.entity, state.bk, state.year);
      if (!a) {
        const p = state.mode === 'total' ? sumAtYear(id, state.entity, state.bk, state.year) : null;
        return p ? { v: p.sum, part: p, est: false } : null;
      }
      let v = a.v;
      if (state.mode === 'per1k') { const h = atYear(id, 'human', '', state.year); if (!h?.v) return null; v = (v / h.v) * 1000; }
      if (state.mode === 'perkm2') { const ar = area(id); if (!ar) return null; v /= ar; }
      return { v, c: cell(id, state.entity, state.bk), at: a, est: false };
    }
    const c = cell(id, state.entity, state.bk);
    if (!c) {
      if (state.mode !== 'total') return null;
      const p = sumParts(id, state.entity, state.bk);
      return p ? { v: p.sum, part: p, est: false } : null;
    }
    let v = c.value;
    if (state.mode === 'per1k') { const h = cell(id, 'human'); if (!h?.value) return null; v = (v / h.value) * 1000; }
    if (state.mode === 'perkm2') { const a = area(id); if (!a) return null; v /= a; }
    if (state.mode === 'share') { v = shareOf(id, state.entity, state.bk); if (v == null) return null; }
    return { v, c, est: isEstimate(c) };
  }

  function focusOf(id) {
    const f = focusOf0(id);
    // Towns are dots, which need a ground to stand on: the outlines around their county.
    if (f.ids.length && !f.ids.some(x => shapes.has(x)) && f.ids.some(x => dotAt.has(x))) f.backdrop = (kids.get(R.get(f.parent)?.parent_id) || []).filter(x => shapes.has(x));
    return f;
  }
  function focusOf0(id) {
    // Counties and districts arrive with their country's pack; until then there is nothing honest to draw.
    if (packNeeded(id)) return { ids: [], parent: R.get(id).fine ? R.get(id).parent_id : id, leaf: false, pending: 'pack' };
    // A country's or region's map is coloured by its regions' figures: wait for them rather than draw it blank.
    if (subNeeded(id)) return { ids: [], parent: R.get(id).level === 'country' ? id : countryOf(id) || id, leaf: false, pending: 'sub' };
    const c = partsOf(id, state.earthBy);
    // If none of the parts has this thing, a map of them would be blank: show the place among its peers instead.
    // (Counties and districts are drawn regardless: someone who opened a state came to see them, and can click through.)
    const blank = c.length && id !== 'earth' && state.entity !== COVERAGE && E.has(state.entity) && !c.some(x => cell(x, state.entity, state.bk) || sumParts(x, state.entity, state.bk))
      && !c.some(x => R.get(x).level === 'admin2' && shapes.has(x)) && !(state.year && c.some(x => cell(x, state.entity, state.bk)));
    if (c.length && !blank) return { ids: c, parent: id, leaf: false };
    const p = R.get(id)?.parent_id;
    if (blank) return { ids: R.get(id).level === 'country' ? allCountries : partsOf(p), parent: R.get(id).level === 'country' ? 'earth' : p, leaf: true, blank: c };
    // A leaf country sits among every country, so the world stays coloured around it.
    return { ids: p ? (R.get(id).level === 'country' ? allCountries : partsOf(p)) : [], parent: R.get(id)?.level === 'country' ? 'earth' : p, leaf: true };
  }

  // ---------- Colour ----------
  const ramp = d3.interpolateRgbBasis(['#3184d1', '#5fb4f2', '#9bd9ff', '#eaf8ff']);
  const COL = { land: '#16406a', none: '#1f5285', edge: 'rgba(8,29,51,.9)', border: 'rgba(143,211,255,.2)', pink: '#ff5c8a' };
  function makeScale(vals) {
    const pos = vals.filter(v => v > 0);
    if (!pos.length) return () => ramp(0);
    const lo = d3.min(pos), hi = d3.max(pos);
    if (lo === hi) return () => ramp(0.6);
    if (state.entity === COVERAGE || state.mode === 'share') { const s = d3.scaleSequential(ramp).domain([lo, hi]).clamp(true); return v => s(v); }
    const s = d3.scaleSequentialLog(ramp).domain([lo, hi]).clamp(true);
    return v => (v > 0 ? s(v) : ramp(0));
  }

  // ---------- Globe ----------
  const canvas = $('#globe'), ctx = canvas.getContext('2d'), stage = $('#stage');
  const proj = d3.geoOrthographic().clipAngle(90).precision(0.5);
  const path = d3.geoPath(proj, ctx), pathB = d3.geoPath(proj);
  const view = { rot: [-10, -22, 0], k: 1 };
  let W = 1, H = 1, dpr = 1, base = 1;
  const hatch = (() => {
    const c = document.createElement('canvas'); c.width = c.height = 8;
    const x = c.getContext('2d');
    x.strokeStyle = 'rgba(8,29,51,.62)'; x.lineWidth = 2.2; x.beginPath();
    x.moveTo(-2, 10); x.lineTo(10, -2); x.moveTo(-2, 2); x.lineTo(2, -2); x.moveTo(6, 10); x.lineTo(10, 6); x.stroke();
    return ctx.createPattern(c, 'repeat');
  })();

  let focus = { ids: [], parent: null, leaf: false }, focusSet = new Set(), shown = [], metrics = new Map(), colorOf = () => COL.none;
  // Dots: towns in view, biggest first: { id, ll, r, over } (over = drawn on top of a shaded map of counties).
  let dots = [], dotHits = [], extent = null;
  const dotR = new Map();
  let fills = new Map(), fade = null;
  const center = () => [-view.rot[0], -view.rot[1]];
  const onSide = (ll, lim = Math.PI / 2 - 0.01) => d3.geoDistance(ll, center()) < lim;

  function resize() {
    const r = stage.getBoundingClientRect();
    const k0 = view.k;
    W = Math.max(1, r.width); H = Math.max(1, r.height); dpr = Math.min(2, window.devicePixelRatio || 1);
    canvas.width = Math.round(W * dpr); canvas.height = Math.round(H * dpr);
    canvas.style.width = W + 'px'; canvas.style.height = H + 'px';
    base = Math.min(W, H) * (state.home ? 0.41 : 0.44);
    view.k = k0;
    requestDraw();
  }

  function draw(labels, now) {
    const r = base * view.k, cx = W / 2, cy = H / 2;
    proj.rotate(view.rot).scale(r).translate([cx, cy]).clipExtent([[-4, -4], [W + 4, H + 4]]);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, W, H);
    if (r < 2.5 * Math.max(W, H)) {
      const g = ctx.createRadialGradient(cx, cy, r * 0.96, cx, cy, r * 1.16);
      g.addColorStop(0, 'rgba(143,211,255,.30)'); g.addColorStop(1, 'rgba(143,211,255,0)');
      ctx.fillStyle = g; ctx.beginPath(); ctx.arc(cx, cy, r * 1.16, 0, 2 * Math.PI); ctx.fill();
    }
    const og = ctx.createRadialGradient(cx - r * 0.35, cy - r * 0.4, r * 0.05, cx, cy, r);
    og.addColorStop(0, '#184c7c'); og.addColorStop(1, '#0b2a4a');
    ctx.beginPath(); path({ type: 'Sphere' }); ctx.fillStyle = og; ctx.fill();
    ctx.beginPath(); path(graticule); ctx.lineWidth = 0.6; ctx.strokeStyle = 'rgba(143,211,255,.08)'; ctx.stroke();
    // When every country is about to be painted, the land underneath is wasted work.
    if (focus.ids !== allCountries) { ctx.beginPath(); path(land); ctx.fillStyle = COL.land; ctx.fill(); }

    if (focus.backdrop) {
      ctx.fillStyle = COL.none; ctx.strokeStyle = COL.edge; ctx.lineWidth = 0.8;
      for (const id of focus.backdrop) { ctx.beginPath(); path(shapes.get(id)); ctx.fill(); ctx.stroke(); }
    }
    if (focus.ids.some(id => dotAt.has(id)) && shapes.has(focus.parent)) {
      ctx.beginPath(); path(shapes.get(focus.parent)); ctx.fillStyle = focus.backdrop ? '#2a6aa5' : 'rgba(143,211,255,.10)'; ctx.fill();
    }
    // Changing the featured thing cross-fades the fills rather than snapping.
    const fp = fade ? Math.min(1, (now - fade.t0) / fade.dur) : 1;
    if (fade && fp >= 1) fade = null;
    for (const id of shown) {
      const m = metrics.get(id);
      ctx.beginPath(); path(shapes.get(id));
      const to = fills.get(id);
      ctx.fillStyle = fade ? d3.interpolateRgb(fade.from.get(id) || COL.none, to)(fp) : to; ctx.fill();
      if (m?.est && !fade) { ctx.fillStyle = hatch; ctx.fill(); }
    }
    ctx.beginPath(); path(borders); ctx.lineWidth = 0.6; ctx.strokeStyle = COL.border; ctx.stroke();
    if (shown.length <= 320) {
      ctx.lineWidth = 0.8; ctx.strokeStyle = COL.edge;
      for (const id of shown) { ctx.beginPath(); path(shapes.get(id)); ctx.stroke(); }
    }
    const outline = (id, color, width) => { const f = shapes.get(id); if (!f) return; ctx.beginPath(); path(f); ctx.lineWidth = width; ctx.strokeStyle = color; ctx.stroke(); };
    if (focus.parent && focus.parent !== 'earth') outline(focus.parent, 'rgba(255,255,255,.75)', 1.3);
    if (state.hover && state.hover !== state.place) outline(state.hover, '#ffffff', 1.8);
    if (focus.leaf) outline(state.place, COL.pink, 2.4);

    dotHits = [];
    for (const d of dots) {
      if (!onSide(d.ll)) continue;
      const [x, y] = proj(d.ll);
      if (x < -20 || y < -20 || x > W + 20 || y > H + 20) continue;
      const m = metrics.get(d.id), here = d.id === state.place, hot = d.id === state.hover;
      ctx.beginPath(); ctx.arc(x, y, d.r, 0, 2 * Math.PI);
      ctx.fillStyle = d.over ? 'rgba(255,255,255,.86)' : m ? colorOf(m.v) : COL.none; ctx.fill();
      if (m?.est && !d.over) { ctx.fillStyle = hatch; ctx.fill(); }
      ctx.lineWidth = here ? 2.8 : hot ? 2 : d.over ? 0.9 : 1.4;
      ctx.strokeStyle = here ? COL.pink : hot || !d.over ? '#ffffff' : 'rgba(8,29,51,.9)'; ctx.stroke();
      dotHits.push([d.id, x, y, d.r]);
    }
    if (labels && !state.home) drawLabels();
    return !!fade;
  }

  let labelOrder = [];
  function drawLabels() {
    ctx.textBaseline = 'middle'; ctx.lineJoin = 'round';
    // Biggest figures get first claim on space; a label that would overlap one already drawn is skipped.
    const taken = [], free = (x0, y0, x1, y1) => !taken.some(t => x0 < t[2] && x1 > t[0] && y0 < t[3] && y1 > t[1]);
    let tried = 0;
    for (const id of labelOrder) {
      const r = R.get(id), m = metrics.get(id);
      const name = shortName(r);
      const value = m ? fmtRow(m) : !focusSet.has(id) && cell(id, 'human') ? cf.format(cell(id, 'human').value) : '';
      const over = !focusSet.has(id);
      if (!m && !over && focus.ids.length > 60) continue; // a world of bare names is clutter
      let x, y, align = 'center';
      if (!shapes.has(id) || over) {
        const ll = dotAt.get(id);
        if (!ll || !onSide(ll)) continue;
        [x, y] = proj(ll);
        if (x < 0 || y < 0 || x > W || y > H) continue;
        x += (dotR.get(id) || 7) + 5; align = 'left';
      } else {
        const g = mainPart(shapes.get(id));
        if (!onSide(g.labelAt, 1.4)) continue;
        if (++tried > 70) break; // measuring a shape is the costly part; 70 visible candidates is plenty
        const [[x0, y0], [x1, y1]] = pathB.bounds(g);
        ctx.font = '500 13px "Hanken Grotesk", system-ui, sans-serif';
        if (x1 - x0 < ctx.measureText(name).width + 10 || y1 - y0 < 20) continue;
        [x, y] = proj(g.labelAt);
        if (value && y1 - y0 > 44) y -= 8;
      }
      ctx.textAlign = align;
      ctx.font = '500 13px "Hanken Grotesk", system-ui, sans-serif';
      const tw = Math.max(ctx.measureText(name).width, value ? ctx.measureText(value).width : 0) + 4;
      const bx = align === 'left' ? x - 2 : x - tw / 2, box = [bx, y - 9, bx + tw, y + (value ? 24 : 9)];
      if (!free(...box)) continue;
      taken.push(box);
      ctx.lineWidth = 3.5; ctx.strokeStyle = 'rgba(8,29,51,.85)'; ctx.fillStyle = '#ffffff';
      ctx.strokeText(name, x, y); ctx.fillText(name, x, y);
      if (value) {
        ctx.font = '400 12px "Hanken Grotesk", system-ui, sans-serif';
        ctx.fillStyle = '#cdeeff';
        const vy = y + 15;
        ctx.strokeText(value, x, vy); ctx.fillText(value, x, vy);
      }
    }
  }

  // ---------- Motion ----------
  let anim = null, queued = false, lastT = 0, lastTouch = 0, spinTimer = 0, drag = null;
  function requestDraw() { if (!queued) { queued = true; requestAnimationFrame(frame); } }
  // Only the front page turns by itself; in the explorer the globe stays where you put it.
  const spinning = now => !reduceMotion && state.home && !drag && !anim && !document.hidden && now - lastTouch > 2500;
  function frame(now) {
    queued = false;
    let more = false;
    if (anim) {
      const p = anim.dur ? Math.min(1, (now - anim.t0) / anim.dur) : 1;
      anim.step(d3.easeCubicInOut(p));
      if (p < 1) more = true; else anim = null;
    } else if (spinning(now)) {
      view.rot = [view.rot[0] + Math.min(50, now - (lastT || now)) * 0.006, view.rot[1], 0];
      more = true;
    }
    lastT = now;
    if (draw(!anim && !drag, now)) more = true;
    if (more) requestDraw();
  }
  function touched() {
    lastTouch = performance.now();
    clearTimeout(spinTimer);
    spinTimer = setTimeout(requestDraw, 2600);
  }
  const clampK = k => Math.max(0.6, Math.min(1500, k));

  // Fly along the great circle between the two centres, pulling back mid-flight on long hops.
  function flyTo(t) {
    const c0 = center(), c1 = [-t.rot[0], -t.rot[1]];
    const dist = d3.geoDistance(c0, c1), gi = d3.geoInterpolate(c0, c1);
    const l0 = Math.log(view.k), l1 = Math.log(t.k), mid = (l0 + l1) / 2;
    const dip = dist > 0.3 ? Math.max(0, mid - Math.log(Math.min(view.k, t.k, 1.15))) : 0;
    const dur = reduceMotion ? 0 : Math.min(2100, 650 + 520 * dist + 110 * Math.abs(l1 - l0));
    anim = {
      t0: performance.now(), dur,
      step: e => {
        const c = gi(e);
        view.rot = [-c[0], -c[1], 0];
        view.k = Math.exp(l0 + (l1 - l0) * e - dip * Math.sin(Math.PI * e));
      },
    };
    requestDraw();
  }
  function fit(g, fill) {
    const c = d3.geoCentroid(g);
    const p = d3.geoOrthographic().rotate([-c[0], -c[1]]).scale(1).translate([0, 0]).clipAngle(90).precision(1);
    const [[x0, y0], [x1, y1]] = d3.geoPath(p).bounds(g);
    const mid = p.invert([(x0 + x1) / 2, (y0 + y1) / 2]) || c;
    const s = fill * Math.min((W - 40) / Math.max(1e-9, x1 - x0), (H - 130) / Math.max(1e-9, y1 - y0));
    return { rot: [-mid[0], -mid[1]], k: Math.max(1, Math.min(900, s / base)) };
  }
  function targetFor(id) {
    if (id === 'earth') return { rot: [view.rot[0], -22], k: 1 };
    if (PRESET[id]) { const [lon, lat, k] = PRESET[id]; return { rot: [-lon, -lat], k }; }
    const r = R.get(id);
    if (!shapes.has(id) && dotAt.has(id)) return targetFor(r.parent_id);
    if (r.level === 'macro_group') {
      const fs = (members.get(id) || []).filter(m => shapes.has(m)).map(m => mainPart(shapes.get(m)));
      return fs.length ? fit({ type: 'FeatureCollection', features: fs }, 0.85) : targetFor(r.parent_id);
    }
    if (!shapes.has(id)) return r.parent_id ? targetFor(r.parent_id) : { rot: view.rot, k: view.k };
    return fit(mainPart(shapes.get(id)), focus.blank && id === state.place ? 0.5 : partsOf(id).some(mappable) || packNeeded(id) ? 0.88 : r.level === 'admin2' ? 0.2 : 0.42);
  }

  // ---------- Picking ----------
  function pick(x, y) {
    // Small dots are drawn last, on top, so they win a click over the big one they sit on.
    for (let i = dotHits.length - 1; i >= 0; i--) { const [id, px, py, r] = dotHits[i]; if (Math.hypot(px - x, py - y) < Math.max(r, 5) + 3) return id; }
    const ll = proj.invert([x, y]);
    if (!ll || !isFinite(ll[0]) || !onSide(ll, Math.PI / 2)) return null;
    for (const id of shown) { if (contains(shapes.get(id), ll)) return id; }
    // Inside a country, a click beside the place in view lands on the neighbouring region, not the whole country.
    const here = R.get(state.place);
    if (here && (here.level === 'admin1' || here.level === 'admin2')) {
      for (const id of kids.get(countryOf(here.id)) || []) { const f = shapes.get(id); if (f && contains(f, ll)) return id; }
    }
    for (const f of countries) if (contains(f, ll)) return R.has(f.id) ? f.id : null;
    return null;
  }

  const tip = $('#tip');
  function tipHtml(id) {
    const r = R.get(id), m = metrics.get(id);
    if (!focusSet.has(id)) {
      const h = r.level === 'locality' && cell(id, 'human');
      return html`<b>${r.name}</b>${h ? html`<span>${nf.format(h.value)} people${h.year ? ` · ${h.year}` : ''}</span>` : ''}<span class="k">Click to go there</span>`;
    }
    if (!m) return html`<b>${r.name}</b><span class="k">${r.virtual ? 'Not in CountWiki yet' : 'No figure yet'}</span>`;
    const unit = state.entity === COVERAGE ? ` of ${things.length} things counted` : state.mode === 'total' ? ` ${unitName(E.get(state.entity))}` : state.mode === 'share' ? ` of ${lower(thingName(state.entity))} are ${bkLabel(state.bk).toLowerCase()}` : modeSuffix();
    return html`<b>${r.name}</b><span>${fmtRow(m)}${unit}</span>${m.at ? html`<span class="k">${m.at.year}${m.at.year !== state.year ? ` (latest by ${state.year})` : ''} · from the yearly series</span>` : m.c ? html`<span class="k">${KIND[qual(m.c)]} · ${methodName(m.c)}${m.c.year ? ` · ${m.c.year}` : ''}</span>` : ''}${m.part ? html`<span class="k">Partial sum of ${m.part.n} of ${m.part.total} ${plural(m.part.total, m.part.noun)}</span>` : ''}`;
  }
  function setHover(id, x, y) {
    if (id !== state.hover) {
      state.hover = id;
      requestDraw();
      document.querySelectorAll('.row.hot').forEach(b => b.classList.remove('hot'));
      if (id) document.querySelectorAll('.row').forEach(b => { if (b.dataset.place === id) b.classList.add('hot'); });
    }
    if (!id || x == null) { tip.hidden = true; canvas.style.cursor = drag ? 'grabbing' : 'grab'; return; }
    canvas.style.cursor = 'pointer';
    setHtml(tip, tipHtml(id));
    tip.hidden = false;
    const tw = tip.offsetWidth, th = tip.offsetHeight;
    tip.style.left = Math.max(4, Math.min(W - tw - 8, x + 16)) + 'px';
    tip.style.top = (y + 16 + th > H ? y - th - 12 : y + 16) + 'px';
  }

  // ---------- Pointer, wheel and buttons ----------
  const ptrs = new Map();
  let hoverQueued = null;
  function startDrag() { drag = { p0: [...ptrs.values()].map(q => q.slice()), rot: view.rot.slice(), k: view.k, moved: drag ? drag.moved : 0 }; }
  canvas.addEventListener('pointerdown', e => {
    canvas.setPointerCapture(e.pointerId);
    ptrs.set(e.pointerId, [e.offsetX, e.offsetY]);
    anim = null; touched(); startDrag(); tip.hidden = true;
    canvas.style.cursor = 'grabbing';
  });
  canvas.addEventListener('pointermove', e => {
    if (!ptrs.has(e.pointerId)) {
      // Hit-testing is the expensive part of hovering, so do it at most once a frame.
      const first = !hoverQueued;
      hoverQueued = [e.offsetX, e.offsetY];
      if (first) requestAnimationFrame(() => { const [x, y] = hoverQueued; hoverQueued = null; if (!drag) setHover(pick(x, y), x, y); });
      return;
    }
    ptrs.set(e.pointerId, [e.offsetX, e.offsetY]);
    const p = [...ptrs.values()];
    if (p.length > 1 && drag.p0.length > 1) {
      const d0 = Math.hypot(drag.p0[0][0] - drag.p0[1][0], drag.p0[0][1] - drag.p0[1][1]);
      const d1 = Math.hypot(p[0][0] - p[1][0], p[0][1] - p[1][1]);
      view.k = clampK((drag.k * d1) / Math.max(1, d0));
      drag.moved = 99;
    } else {
      const dx = p[0][0] - drag.p0[0][0], dy = p[0][1] - drag.p0[0][1];
      drag.moved = Math.max(drag.moved, Math.hypot(dx, dy));
      const s = (base * view.k * Math.PI) / 180;
      view.rot = [drag.rot[0] + dx / s, Math.max(-90, Math.min(90, drag.rot[1] - dy / s)), 0];
    }
    touched(); requestDraw();
  });
  function endPointer(e) {
    if (!ptrs.has(e.pointerId)) return;
    ptrs.delete(e.pointerId);
    if (ptrs.size) { startDrag(); return; }
    const click = drag && drag.moved < 6 && e.type === 'pointerup';
    drag = null;
    canvas.style.cursor = 'grab';
    requestDraw();
    if (click) { const id = pick(e.offsetX, e.offsetY); if (id) select(id); }
  }
  canvas.addEventListener('pointerup', endPointer);
  canvas.addEventListener('pointercancel', endPointer);
  canvas.addEventListener('pointerleave', () => { if (!drag) setHover(null); });
  canvas.addEventListener('wheel', e => {
    if (state.home) return; // the front page scrolls; the explorer zooms
    e.preventDefault();
    anim = null;
    view.k = clampK(view.k * Math.exp(-e.deltaY * (e.deltaMode ? 0.05 : 0.0015)));
    touched(); requestDraw();
  }, { passive: false });
  $('#zin').addEventListener('click', () => { touched(); flyTo({ rot: view.rot, k: clampK(view.k * 1.8) }); });
  $('#zout').addEventListener('click', () => { touched(); flyTo({ rot: view.rot, k: clampK(view.k / 1.8) }); });

  // ---------- Refresh ----------
  let flyAfterLoad = null;
  function refresh(crossfade, light) {
    if (state.any && !state.home) state.entity = state.layer !== COVERAGE && E.has('human') && hasPeople(state.place) ? 'human' : COVERAGE;
    const sub = subNeeded(state.place);
    if (sub) loadSub(sub);
    const need = packNeeded(state.place);
    if (need) { flyAfterLoad = state.place; loadPack(need); }
    else if (flyAfterLoad) { const to = flyAfterLoad; flyAfterLoad = null; if (to === state.place && !state.home) setTimeout(() => flyTo(targetFor(to)), 0); }
    if (E.has(state.entity)) {
      ensureParts(state.entity);
      // Yearly values are for the explorer; the front page fetches the few it charts when they scroll into view.
      if (!state.home) { ensureSeries(state.entity); if (state.bk) ensureSeries(state.entity, dimsOf(state.bk)); }
    }
    focus = focusOf(state.place);
    focusSet = new Set(focus.ids);
    shown = focus.ids.filter(id => shapes.has(id));
    extent = state.home ? null : timeExtent();
    // A year named in the address waits for its series; a year outside what there is falls back to the latest.
    if (state.year && !focus.pending && E.has(state.entity) && seriesReady(state.entity, dimsOf(state.bk)) && (!extent || state.year < extent.lo || state.year >= extent.hi)) state.year = null;
    if (state.year && state.mode === 'per1k') ensureSeries('human');
    metrics = new Map(focus.ids.map(id => [id, metric(id)]));
    const vals = [...metrics.values()].filter(Boolean).map(m => m.v);
    const fixed = extent && state.entity !== COVERAGE && (state.mode === 'total' || state.mode === 'perkm2') ? allYearValues() : null;
    colorOf = makeScale(fixed || vals);
    const before = fills;
    fills = new Map(shown.map(id => { const m = metrics.get(id); return [id, m ? colorOf(m.v) : COL.none]; }));
    fade = crossfade && !reduceMotion && before.size ? { from: before, t0: performance.now(), dur: 700 } : null;
    // Towns: the place's own parts when they are towns, or laid over a state's counties.
    const pr = R.get(focus.parent);
    const over = !state.home && pr?.level === 'admin1' && shown.length ? focus.ids.flatMap(c => (kids.get(c) || []).filter(t => dotAt.has(t) && !shapes.has(t))) : [];
    const own = focus.ids.filter(id => dotAt.has(id) && !shapes.has(id));
    const pop = id => cell(id, 'human')?.value || 0;
    const maxPop = Math.max(1, ...own.map(pop), ...over.map(pop));
    dotR.clear();
    dots = [...own.map(id => ({ id, over: false })), ...over.map(id => ({ id, over: true }))].map(d => {
      const p = pop(d.id), r = p ? 1.3 + 13 * Math.sqrt(p / maxPop) : own.length <= 12 && !d.over ? 7.5 : 2.5;
      dotR.set(d.id, r);
      return { ...d, ll: dotAt.get(d.id), r, p };
    }).sort((a, b) => b.r - a.r);
    const byValue = (a, b) => (metrics.get(b)?.v || 0) - (metrics.get(a)?.v || 0);
    labelOrder = [...over.sort((a, b) => pop(b) - pop(a)).slice(0, 7), ...[...focus.ids].filter(mappable).sort(byValue)];
    renderLegend(fixed || vals);
    renderMapNote(vals);
    renderTime();
    if (!state.home) {
      renderBar();
      if (light && !focus.pending) { renderHero(R.get(state.place)); renderRank(); } else renderPanel();
    }
    const where = R.get(focus.parent)?.name || 'the world';
    canvas.setAttribute('aria-label', `Map of ${thingName(state.entity).toLowerCase()}${modeSuffix()} across ${where}. The ranked list has the same figures.`);
    requestDraw();
  }

  function renderLegend(vals) {
    const pos = vals.filter(v => v > 0);
    const lo = d3.min(pos), hi = d3.max(pos);
    const title = thingName(state.entity) + (state.bk ? ` (${bkLabel(state.bk)})` : '') + modeSuffix() + (state.year ? `, ${state.year}` : '');
    setHtml($('#legend'), html`<p class="lt">${title}</p>${pos.length ? html`<div class="ramp"></div><div class="ends"><span>${fmtM(lo)}</span><span>${fmtM(hi)}</span></div>` : html`<p class="muted">No figures on this map yet.</p>`}<p class="keys"><span class="sw est"></span>Estimated<span class="sw none"></span>No figure${dots.some(d => d.over) ? html`<span class="sw dot"></span>Cities and towns, sized by population` : ''}</p>${layerSeg()}`);
    const el = $('#legend .ramp');
    if (el) el.style.background = `linear-gradient(90deg, ${[0, 0.25, 0.5, 0.75, 1].map(ramp).join(', ')})`;
  }
  // When the map can't show what the list can, say so on the map.
  function renderMapNote(vals) {
    const el = $('#mapnote');
    let text = '';
    if (!state.home && focus.pending) {
      text = focus.pending === 'sub' ? `Loading the figures for the ${(ADMIN1[countryOf(state.place)] || LEVEL.admin1)[1]} of ${R.get(focus.parent)?.name || 'this place'}…`
        : `Loading the ${ADMIN2[countryOf(state.place)]?.[1] || LEVEL.admin2[1]} of ${R.get(focus.parent)?.name || 'this place'}…`;
    } else if (!state.home && focus.blank) {
      text = `No ${nounOf(focus.blank[0])[0]} in ${R.get(state.place).name} has a figure for ${lower(thingName(state.entity))} yet, so the map shows ${R.get(state.place).name} among its neighbours.`;
    } else if (!state.home && focus.ids.length) {
      const noun = plural(2, nounOf(focus.ids[0]));
      if (!shown.length && !focus.ids.some(id => dotAt.has(id))) text = `No map outlines for these ${noun} yet. The list beside the map has every figure.`;
      else if (!vals.length && state.entity !== COVERAGE) {
        const here = cell(state.place, state.entity, state.bk);
        text = here ? `There is one figure for ${lower(thingName(state.entity))} ${here.region_id === 'earth' ? 'on Earth as a whole' : `in ${R.get(state.place).name}`}; no ${noun} have their own yet.` : '';
      }
    }
    el.textContent = text;
    el.hidden = !text;
  }
  // The year scrubber: shown when the places in view have yearly figures for the thing being mapped.
  const tyear = $('#tyear');
  let playTimer = 0;
  function stopPlay() {
    if (!playTimer) return;
    clearInterval(playTimer); playTimer = 0;
    $('#tplay').textContent = '▶'; $('#tplay').setAttribute('aria-label', 'Play through the years');
    writeHash();
  }
  function renderTime() {
    const el = $('#time');
    el.hidden = !extent;
    if (!extent) { stopPlay(); return; }
    tyear.min = extent.lo; tyear.max = extent.hi; tyear.value = state.year || extent.hi;
    tyear.setAttribute('aria-valuetext', state.year ? String(state.year) : `Latest, ${extent.hi}`);
    $('#tout').textContent = state.year || 'Latest';
    $('#tspan').textContent = `${extent.lo}–${extent.hi}`;
    $('#tnow').hidden = !state.year;
    // A card on the front page asked for the film: start it once the series is here.
    if (autoPlay && !playTimer) { autoPlay = false; setTimeout(() => $('#tplay').click(), 900); }
  }
  let autoPlay = false;
  function setYear(y, playing) {
    if (!playing) stopPlay();
    state.year = extent && y && y >= extent.lo && y < extent.hi ? y : null;
    refresh(false, true);
    if (!playTimer) writeHash();
  }
  tyear.addEventListener('input', () => setYear(Number(tyear.value)));
  $('#tnow').addEventListener('click', () => setYear(null));
  $('#tplay').addEventListener('click', () => {
    if (playTimer) { stopPlay(); return; }
    if (!extent) return;
    let y = state.year && state.year < extent.hi - 1 ? state.year : extent.lo - 1;
    const step = Math.max(1, Math.round((extent.hi - extent.lo) / 80));
    $('#tplay').textContent = '❙❙'; $('#tplay').setAttribute('aria-label', 'Pause');
    playTimer = setInterval(() => {
      y += step;
      if (!extent || y >= extent.hi) { setYear(null); return; }
      setYear(y, true);
    }, reduceMotion ? 600 : 170);
  });

  // On a place page the map is shaded by people, or by how much is counted: the visitor's choice.
  const layerSeg = () => (state.any && !state.home && E.has('human') && hasPeople(state.place) ? html`<div class="seg small" role="group" aria-label="Shade the map by"><button type="button" data-layer="" aria-pressed="${state.entity !== COVERAGE}">People</button><button type="button" data-layer="${COVERAGE}" aria-pressed="${state.entity === COVERAGE}">Things counted</button></div>` : '');

  // ---------- Panel ----------
  function levelNoun(r) {
    if (r.id === 'earth') return 'Planet';
    const n = nounOf(r.id)[0];
    return n.charAt(0).toUpperCase() + n.slice(1);
  }

  // ---------- The bar: what and where ----------
  // Two rows of crumbs, one per axis. A crumb on one axis keeps the other: "Asia" on a page about pandas in
  // China is pandas in Asia, and "All things" there is everything counted in China.
  const barEl = $('#bar');
  const hashFor = (place, thing) => `#${thing ? (place === 'earth' ? slug(thing) : `${slug(place)}--${slug(thing)}`) : slug(place)}`;
  const thingLabel = () => thingName(state.entity) + (state.bk ? ` (${bkLabel(state.bk).toLowerCase()})` : '');
  function renderBar() {
    const r = R.get(state.place), e = state.any ? null : E.get(state.entity), trail = lineage(r.id);
    const fam = e && FAMILIES[famIndex[famOf(e)]], sep = html`<span aria-hidden="true">›</span>`;
    const what = e ? html`<button type="button" data-clear="thing" title="${r.id === 'earth' ? 'The front page: every thing' : `Everything counted in ${r.name}`}">All things</button>${sep}<button type="button" data-clear="thing" data-fam="${fam[0]}">${fam[1]}</button>${sep}<b aria-current="page">${thingLabel()}</b>`
      : html`<b aria-current="page">All things</b>`;
    const where = trail.map((x, i) => (i === trail.length - 1 ? html`<b aria-current="page">${x.name}</b>` : html`<button type="button" data-place="${x.id}" title="${e ? `${thingName(e.id)} in ${x.name}` : `Everything counted in ${x.name}`}">${x.name}</button>${sep}`));
    setHtml(barEl, html`<div class="ax"><span class="axk">What</span><div class="axc">${what}</div><button type="button" class="axb" data-open="picker" aria-haspopup="dialog">${e ? 'Change' : 'Pick a thing'}</button></div>
      <div class="ax"><span class="axk">Where</span><div class="axc">${where}</div><button type="button" class="axb" data-open="places" aria-haspopup="dialog">${r.id === 'earth' ? 'Pick a place' : 'Change'}</button></div>`);
    // Long trails scroll sideways inside their row; the end (where you are) stays in sight.
    barEl.querySelectorAll('.axc').forEach(x => { x.scrollLeft = x.scrollWidth; });
  }

  // ---------- Panel ----------
  // What each kind of page shows, in reading order.
  const SECTIONS = ['glance', 'hero', 'peers', 'rank', 'deeper', 'standout', 'related', 'here', 'source'];
  const ORDER = { place: ['glance', 'hero', 'standout', 'rank', 'here'], thing: ['hero', 'rank', 'deeper', 'related', 'source'], pair: ['hero', 'peers', 'rank', 'related', 'source'] };
  function renderPanel() {
    const r = R.get(state.place), view = viewOf(), e = state.any ? null : E.get(state.entity), panelEl = $('#panel');
    document.body.dataset.view = view;
    // The two nouns of a pair's title are doors to their own pages.
    setHtml($('#place'), view === 'pair' ? html`<a href="${hashFor('earth', e.id)}" title="${thingName(e.id)} across the world">${thingLabel()}</a> <span>in</span> <a href="${hashFor(r.id)}" title="Everything counted in ${r.name}">${r.name}</a>` : html`${view === 'thing' ? thingLabel() : r.name}`);
    const k = coverage(r.id);
    // Places with few figures of their own (North America has none) still add up many things from their parts.
    const parts = view !== 'place' || r.virtual ? [] : things.map(x => (cell(r.id, x.id) ? null : sumParts(r.id, x.id))).filter(Boolean);
    const partText = parts.length ? ` · ${parts.length} more added up from its ${plural(2, parts[0].noun)}` : '';
    const kindLine = r.id === 'earth' ? 'The whole planet' : `${levelNoun(r)} in ${R.get(r.parent_id)?.name || ''}`;
    $('#meta').textContent = view === 'thing' ? e.description || `Counted in ${unitName(e)}.`
      : view === 'pair' ? `${kindLine} · ${FAMILIES[famIndex[famOf(e)]][1]}`
      : `${kindLine}${r.virtual ? ' · not in CountWiki yet' : ` · ${k.direct + k.est} things counted${partText}`}`;
    for (const id of SECTIONS) $('#' + id).hidden = !ORDER[view].includes(id);
    const foot = panelEl.querySelector('.foot');
    for (const id of ORDER[view]) panelEl.insertBefore($('#' + id), foot);
    if (focus.pending) {
      // The place's parts and their figures are on their way; a half-filled panel would mislead.
      for (const s of SECTIONS) setHtml($('#' + s), html``);
      setHtml($('#hero'), html`<p class="big none">Loading…</p><p class="sub">${focus.pending === 'sub' ? `Fetching the figures for the ${(ADMIN1[countryOf(r.id)] || LEVEL.admin1)[1]} of ${R.get(R.get(r.id).level === 'country' ? r.id : countryOf(r.id))?.name || 'this country'}.` : `Fetching the ${ADMIN2[countryOf(r.id)]?.[1] || LEVEL.admin2[1]} of ${R.get(countryOf(r.id))?.name || 'this country'} and their figures.`}</p>`);
      $('#hero').hidden = false;
      return;
    }
    renderHero(r); renderRank();
    if (view === 'place') { renderGlance(r); renderStandout(r); renderHere(r); }
    else { renderRelated(r); renderSource(r); if (view === 'pair') renderPeers(r); else renderDeeper(); }
  }

  // The place at a glance, whatever thing is selected: how much is known, how many people, its parts, its size.
  function renderGlance(r) {
    const tiles = [];
    if (!r.virtual) {
      const k = coverage(r.id), n = k.direct + k.est;
      tiles.push(html`<button type="button" class="tile" data-jump="here" title="See them all"><b>${n}<small> of ${things.length}</small></b><span>things counted here</span></button>`);
      const h = cell(r.id, 'human'), rk = h && rankOf(r.id, 'human');
      if (h) tiles.push(html`<button type="button" class="tile" data-entity="human" title="Population of ${r.name}"><b>${cf.format(h.value)}</b><span>people${rk && rk.n > 1 ? ` · ${ordinal(rk.rank)} of ${rk.n} ${plural(rk.n, rk.noun)}` : h.year ? ` · ${h.year}` : ''}</span></button>`);
      const ps = partsOf(r.id).filter(id => !R.get(id).virtual);
      if (ps.length) {
        const known = ps.filter(id => { const c = coverage(id); return c.direct + c.est > 0; }).length;
        tiles.push(html`<button type="button" class="tile" data-jump="rank"><b>${nf.format(ps.length)}</b><span>${plural(ps.length, nounOf(ps[0]))} · ${known === ps.length ? 'all' : nf.format(known)} with figures</span></button>`);
      }
      const hist = things.map(e => cell(r.id, e.id)).filter(c => c?.y0);
      if (hist.length) tiles.push(html`<div class="tile"><b>${Math.min(...hist.map(c => c.y0))}</b><span>first yearly figure · ${hist.length} ${hist.length === 1 ? 'thing has' : 'things have'} a history</span></div>`);
      const a = area(r.id);
      if (a) tiles.push(html`<div class="tile"><b>${cf.format(a)}<small> km²</small></b><span>${h?.value ? `${sf.format(h.value / a)} people per km²` : 'land area, from the map outline'}</span></div>`);
    }
    setHtml($('#glance'), html`${tiles}`);
  }

  function placeList(ids, max = 6) {
    const rs = ids.map(id => R.get(id)).sort(byName);
    return html`${rs.slice(0, max).map((m, i) => html`${i ? ', ' : ''}<button type="button" class="link" data-place="${m.id}">${m.name}</button>`)}${rs.length > max ? ` and ${rs.length - max} more` : ''}`;
  }

  function toggles() {
    return html`<div class="seg" role="group" aria-label="Measure">${state.bk ? html`<button type="button" class="back" data-bk="">← All ${lower(thingName(state.entity))}</button>` : ''}${MODES.filter(([m]) => (m === 'total' || additive(state.entity)) && (m !== 'share' || state.bk)).map(([m, t]) => html`<button type="button" data-mode="${m}" aria-pressed="${state.mode === m}"${modeOK(m) ? '' : html` disabled`}>${t}</button>`)}</div>`;
  }
  // What the place does have, as figures worth clicking: people first, then the selected thing's family.
  // How close two things are: one is a kind of the other (cattle, dairy cows), or they share a stem (vehicle.*).
  const kinOf = (e, x) => (x.id.startsWith(e.id + '.') || e.id.startsWith(x.id + '.') ? 2 : x.id.split('.')[0] === e.id.split('.')[0] ? 1 : 0);
  function haveCards(r, e, max = 6) {
    const fam = e ? famOf(e) : null;
    const have = things.filter(x => x.id !== e?.id && cell(r.id, x.id))
      .map(x => ({ x, c: cell(r.id, x.id) }))
      .sort((a, b) => (e ? kinOf(e, b.x) - kinOf(e, a.x) : 0) || isEstimate(a.c) - isEstimate(b.c) || (famOf(b.x) === fam) - (famOf(a.x) === fam) || (b.x.id === 'human') - (a.x.id === 'human') || (b.x.priority_weight || 0) - (a.x.priority_weight || 0) || b.c.value - a.c.value)
      .slice(0, max);
    if (!have.length) return '';
    return html`<h3>${e ? `The nearest things counted in ${r.name}` : `What ${r.name} does have`}</h3><ul class="have">${have.map(o => html`<li><button type="button" data-entity="${o.x.id}"><b>${cf.format(o.c.value)}</b><span>${thingName(o.x.id)}${o.c.year ? html` <small>${o.c.year}</small>` : ''}</span></button></li>`)}</ul>`;
  }

  // Nothing here: point at the nearest figure above, where the thing is counted, and what this place does have.
  function emptyHints(r, e) {
    const out = [];
    for (let p = R.get(r.parent_id); p; p = R.get(p.parent_id)) {
      const c = cell(p.id, e.id, state.bk);
      if (c) { out.push(html`<p class="hint">Nearest figure: <button type="button" data-place="${p.id}">${p.id === 'earth' ? 'Earth' : p.name}, ${lf.format(c.value)}</button></p>`); break; }
    }
    const w = worldFigure(e.id);
    if (!out.length && w?.type === 'place' && w.place !== r.id) out.push(html`<p class="hint">The largest figure so far is ${w.where}: <button type="button" data-place="${w.place}">${lf.format(w.v)}</button></p>`);
    if (!out.length && !w) out.push(html`<p class="hint">Nobody has added a figure for this anywhere yet.</p>`);
    const cards = haveCards(r, e);
    out.push(cards || upHint(r));
    return out;
  }

  // A place with no figure of any kind, its own or added up: most counties, until someone counts there.
  const isBare = r => r.id !== 'earth' && !coverage(r.id).direct && !coverage(r.id).est && !things.some(e => sumParts(r.id, e.id));
  function bareHtml(r) {
    const noun = nounOf(r.id), sibs = (peersOf(r.id)?.ids || []).filter(id => !R.get(id).virtual);
    const known = sibs.filter(id => id !== r.id && (coverage(id).direct || coverage(id).est)).map(id => ({ id, n: coverage(id).direct + coverage(id).est })).sort((a, b) => b.n - a.n);
    let up = null;
    for (let p = R.get(r.parent_id); p && !up; p = R.get(p.parent_id)) { const k = coverage(p.id); if (k.direct + k.est) up = { p, n: k.direct + k.est }; }
    const parent = R.get(r.parent_id);
    return html`<p class="what">${r.virtual ? 'Not in CountWiki yet' : 'An open spot in the ledger'}</p>
      <p class="big none">Nothing counted here yet</p>
      <p class="sub">${r.name} is ${sibs.length > 1 && parent ? `one of ${nf.format(sibs.length)} ${noun[1]} in ${parent.name}` : `a ${noun[0]}${parent ? ` in ${parent.name}` : ''}`}. No count of any kind has been recorded for it so far${known.length ? `; ${nf.format(known.length)} of its neighbours ${known.length === 1 ? 'has' : 'have'} figures` : ''}.</p>
      ${up ? html`<p class="cta"><button type="button" class="primary small" data-place="${up.p.id}">See ${up.p.id === 'earth' ? 'Earth' : up.p.name} · ${up.n} things counted</button></p>` : ''}
      ${known.length ? html`<h3>${noun[1].replace(/^./, ch => ch.toUpperCase())} nearby with figures</h3><p class="chips">${known.slice(0, 8).map(o => html`<button type="button" class="chip" data-place="${o.id}">${shortName(R.get(o.id))} <b>${o.n}</b></button>`)}</p>` : ''}`;
  }

  function renderHero(r) {
    const el = $('#hero'), open = el.querySelector('details.years')?.open;
    renderHero0(r);
    if (open) { const d = el.querySelector('details.years'); if (d) d.open = true; }
  }
  const heroEl = $('#hero');
  function trendAt(e) {
    const svg = e.target.closest?.('svg.trend');
    if (!svg || !trend) return null;
    const b = svg.getBoundingClientRect(), x = ((e.clientX - b.left) / b.width) * trend.TW;
    let best = trend.pts[0];
    for (const q of trend.pts) if (Math.abs(trend.X(q[0]) - x) < Math.abs(trend.X(best[0]) - x)) best = q;
    return { svg, q: best };
  }
  heroEl.addEventListener('pointermove', e => {
    const t = trendAt(e), out = heroEl.querySelector('.readout');
    if (!t || !out) return;
    const x = trend.X(t.q[0]).toFixed(1), hov = t.svg.querySelector('.hov'), dot = t.svg.querySelector('.hovd');
    hov.setAttribute('x1', x); hov.setAttribute('x2', x); hov.setAttribute('visibility', 'visible');
    dot.setAttribute('cx', x); dot.setAttribute('cy', trend.Y(t.q[1]).toFixed(1)); dot.setAttribute('visibility', 'visible');
    const src = sourceOf(t.q[2]);
    out.textContent = `${t.q[0]}: ${nf.format(t.q[1])} ${trend.unit}${src ? ` · ${src.publisher || src.title}` : ''} · click to map this year`;
  });
  heroEl.addEventListener('pointerout', e => {
    if (!e.target.closest?.('svg.trend') || e.relatedTarget?.closest?.('svg.trend')) return;
    heroEl.querySelectorAll('.hov,.hovd').forEach(x => x.setAttribute('visibility', 'hidden'));
    const out = heroEl.querySelector('.readout');
    if (out && trend) out.textContent = trend.summary;
  });
  heroEl.addEventListener('click', e => { const t = trendAt(e); if (t) setYear(t.q[0]); });
  // The words beside a figure that say how it was arrived at.
  const qualHtml = c => html`<span class="kind"><i class="dot ${qual(c)}"></i>${KIND[qual(c)]}</span> · ${methodName(c)}${c.year ? ` · ${c.year}` : ''} · score ${c.score}${c.flags & FLAG.stale ? ' · due a refresh' : ''}`;
  const softNote = c => (isTally(c) ? html`<p class="cnote">A tally of what volunteers have mapped so far. It is a floor: the true number is higher, most of all where few people map.</p>`
    : qual(c) === 'model' ? html`<p class="cnote">An estimate from a model or an expert, not a count of each one.</p>` : '');
  // Kinds that count the same sort of thing from another source (data/comparisons.json): one quiet line with the
  // other one's figure for this place, or the world, from rows already here, so a tally is not read as a total.
  const COMPARE = new Map();
  for (const [a, b, note] of B.compare || []) if (E.has(a) && E.has(b)) { push(COMPARE, a, [b, note]); push(COMPARE, b, [a, note]); }
  function compareHtml(r, e) {
    if (state.bk || state.year || !COMPARE.has(e.id)) return '';
    return html`${COMPARE.get(e.id).filter(([o]) => nCells(o)).map(([o, note]) => {
      const w = r.id === 'earth' ? worldFigure(o) : null, c = w ? null : cell(r.id, o), p = w || c ? null : sumParts(r.id, o);
      const f = w ? { v: w.v, min: w.type === 'partial', where: ` ${w.where}`, year: w.year, c: w.c }
        : c ? { v: c.value, where: '', year: c.year, c }
        : p ? { v: p.sum, min: p.n < p.total, where: `, added up from ${p.n} of ${p.total} ${plural(p.total, p.noun)}`, year: p.y1 } : null;
      if (!f) return html`<p class="cnote">For comparison: there is no figure for <a href="${hashFor('earth', o)}">${lower(thingName(o))}</a> in ${r.name} yet. ${note}</p>`;
      return html`<p class="cnote">For comparison: <a href="${hashFor(r.id, o)}">${thingName(o)}</a>, ${f.min ? 'at least ' : ''}${nf.format(Math.round(f.v))} ${unitName(E.get(o))}${f.where}${f.c && isTally(f.c) ? ', mapped so far' : ''}${f.year ? ` (${f.year})` : ''}. ${note}</p>`;
    })}`;
  }
  const tile = (big, text, attrs, cls = '') => (attrs ? html`<button type="button" class="tile${cls}"${attrs}><b>${big}</b><span>${text}</span></button>` : html`<div class="tile${cls}"><b>${big}</b><span>${text}</span></div>`);
  // A ratio in the unit that keeps it readable: 0.000199 per km² is 199 per million km².
  const scaled = (v, steps) => { const [k, u] = steps.find(s => v * s[0] >= 0.1) || steps[steps.length - 1]; return [sf.format(v * k), u]; };
  const perPeople = v => (v >= 1 ? [sf.format(v), 'per person'] : scaled(v, [[1e3, 'per 1,000 people'], [1e6, 'per million people'], [1e9, 'per billion people']]));
  const perArea = v => scaled(v, [[1, 'per km²'], [1e3, 'per 1,000 km²'], [1e6, 'per million km²']]);
  // The ratio that suits the kind: things that belong to the land per km², everything else per person.
  const basisOf = e => (!additive(e.id) ? null : e.id === 'human' || e.category === 'natural_features' || /^(gn|geo|biosphere)\.|\.wild$/.test(e.id) ? 'perkm2' : 'per1k');
  const versus = (v, med, noun) => { const x = med > 0 ? v / med : 0; return !x ? '' : x >= 1.15 ? ` · ${sf.format(x >= 10 ? Math.round(x) : x)}× the median ${noun}` : x <= 0.87 ? ` · ${x < 0.01 ? 'under 1' : pf.format(x * 100)}% of the median ${noun}` : ` · close to the median ${noun}`; };
  const changeTile = c => { const ch = c?.y0 && c.year > c.y0 ? changeOf(c.v0, c.value) : null; return ch ? tile(html`<i class="${ch.flat ? '' : ch.r > 1 ? 'up' : 'down'}">${arrow(ch)}</i> ${ch.text}`, `since ${c.y0}, when it was ${cf.format(c.v0)}`) : ''; };
  // What belongs to this thing in this place and to no other page: its rank among peers, its share of the
  // places it sits in, its ratio against the median peer, how it has moved, and how far down it is counted.
  function pairTiles(r, e, c) {
    const out = [], bk = state.bk, v = c.value;
    const rk = rankOf(r.id, e.id, 'total', bk);
    if (rk && rk.n > 1) out.push(tile(ordinal(rk.rank), `of ${nf.format(rk.n)} ${plural(rk.n, rk.noun)}${rk.among}`, html` data-jump="${focus.leaf ? 'rank' : 'peers'}" title="See the ${rk.noun[1]} around it"`));
    if (additive(e.id)) {
      // Its share of the nearest larger place with a figure, and of the world.
      let n = 0;
      for (let p = R.get(r.parent_id); p && n < 2; p = R.get(p.parent_id)) {
        const pc = cell(p.id, e.id, bk);
        if (!pc || !(pc.value >= v) || !(pc.value > 0) || (n && p.id !== 'earth')) continue;
        out.push(tile(pct((100 * v) / pc.value), p.id === 'earth' ? `of the world's ${cf.format(pc.value)}` : `of ${p.name}'s ${cf.format(pc.value)}`, html` data-place="${p.id}"`));
        n++;
      }
      const b = basisOf(e), rb = rankOf(r.id, e.id, b, bk), h = cell(r.id, 'human'), a = area(r.id);
      const raw = b === 'per1k' ? (h?.value ? v / h.value : null) : a ? v / a : null;
      if (raw != null) {
        const [num, unit] = (b === 'per1k' ? perPeople : perArea)(raw);
        out.push(tile(num, `${unit}${rb && rb.n > 2 ? ` · ${ordinal(rb.rank)} of ${nf.format(rb.n)}${versus(rb.v, rb.med, rb.noun[0])}` : ''}`, modeOK(b) ? html` data-mode="${b}" title="Shade the map by this"` : null));
      }
    }
    out.push(changeTile(c));
    const ps = partsOf(r.id).filter(id => !R.get(id).virtual), have = ps.filter(id => cell(id, e.id, bk)).length;
    if (have) out.push(tile(html`${nf.format(have)}<small> of ${nf.format(ps.length)}</small>`, `${plural(ps.length, nounOf(ps[0]))} have their own figure`, html` data-jump="rank"`));
    return html`<div class="tiles">${out}</div>`;
  }
  // The same for a thing across the world: how widely it is counted, who has the most, how concentrated it is.
  function thingTiles(e, w) {
    const out = [], m = levelCounts.get(e.id) || {}, bk = state.bk;
    const finer = [[m.admin1, 'regions'], [m.admin2, 'counties and districts'], [m.locality, 'cities and towns']].filter(x => x[0]).map(x => `${nf.format(x[0])} ${x[1]}`).join(', ');
    if (m.country) out.push(tile(nf.format(m.country), `${plural(m.country, LEVEL.country)} have a figure${finer ? `, and ${finer}` : ''}`, html` data-jump="rank"`));
    const top = allCountries.map(id => cell(id, e.id, bk)).filter(c => c && c.value > 0).sort((a, b) => b.value - a.value);
    if (top.length > 1) {
      const sum = top.reduce((s, c) => s + c.value, 0), own = w?.type === 'direct' && !bk && sum <= w.v * 1.02;
      out.push(tile(R.get(top[0].region_id).name, `has the most: ${cf.format(top[0].value)}${additive(e.id) ? `, ${pct((100 * top[0].value) / (own ? w.v : sum))} of ${own ? 'the world' : 'the countries counted'}` : ''}`, html` data-place="${top[0].region_id}"`, ' name'));
      if (additive(e.id) && top.length >= 8) {
        let acc = 0, n = 0;
        while (acc < sum / 2) acc += top[n++].value;
        out.push(tile(nf.format(n), `${plural(n, LEVEL.country)} hold half of what the ${top.length} counted have`));
      }
    }
    out.push(changeTile(cell('earth', e.id, bk)));
    const sp = !bk && B.series_span?.[e.id];
    if (sp) out.push(tile(String(sp[0]), `first yearly figure · ${nf.format(sp[2])} places have a history`));
    return html`<div class="tiles">${out}</div>`;
  }
  const allComps = (r, e) => (r.id === 'earth' && !state.bk ? compsHtml([whereOf(e.id), ...compositionOf('earth', e.id)].filter(Boolean).slice(0, 9), e.id, 'earth') : compositionHtml(r.id, e.id));

  function renderHero0(r) {
    const el = $('#hero'), world = r.id === 'earth';
    if (state.any) { setHtml(el, isBare(r) ? bareHtml(r) : html``); return; }
    const e = E.get(state.entity), c = cell(r.id, e.id, state.bk);
    if (isBare(r)) { setHtml(el, bareHtml(r)); return; }
    if (!c) {
      const p = sumParts(r.id, e.id, state.bk), w = world && !state.bk ? worldFigure(e.id) : null;
      if (p && !(w && w.type === 'place')) {
        const all = p.n === p.total;
        setHtml(el, html`<p class="big"><small>${all ? '' : 'at least '}</small>${nf.format(Math.round(p.sum))}<span> ${unitName(e)}</span></p>
          <p class="sub"><span class="kind"><i class="dot partial"></i>${all ? 'Sum of its parts' : 'Partial sum'}</span> · added up here from ${p.n} of ${p.total} ${plural(p.total, p.noun)}${yearsText(p) ? ` · figures from ${yearsText(p)}` : ''}</p>
          <p class="note">${r.name} has no figure of its own for this yet. ${all ? `Every ${p.noun[0]} has one, so this is their sum` : html`${p.missing.length} ${plural(p.missing.length, p.noun)} ${p.missing.length === 1 ? 'has' : 'have'} none, so the true total is higher: ${placeList(p.missing)}`}.${p.est ? ` ${p.est} of the figures are estimates.` : ''}</p>
          ${compareHtml(r, e)}${world ? thingTiles(e, w) : ''}${toggles()}`);
        return;
      }
      if (w) {
        // Nothing for the planet and too little to add up: the largest figure there is, said to be just that.
        setHtml(el, html`<p class="big">${nf.format(Math.round(w.v))}<span> ${unitName(e)} ${w.where}</span></p>
          <p class="sub">${qualHtml(w.c)}</p>
          <p class="note">There is no figure for the whole world${additive(e.id) ? ' yet, and too few countries have one to add them up' : ': the same one can be counted in several places, so places are never added up'}. This is the largest so far, <button type="button" class="link" data-place="${w.place}">${R.get(w.place).name}'s</button>.</p>
          ${compareHtml(r, e)}${thingTiles(e, w)}`);
        return;
      }
      setHtml(el, html`<p class="big none">Not counted here yet</p>${compareHtml(r, e)}${emptyHints(r, e)}${state.bk ? toggles() : ''}`);
      return;
    }
    const at = state.year ? atYear(r.id, e.id, state.bk, state.year) : null;
    const py = state.year && !at ? sumAtYear(r.id, e.id, state.bk, state.year) : null;
    if (py) {
      setHtml(el, html`<p class="what">In <b class="yr">${state.year}</b></p>
        <p class="big"><small>${py.n === py.total ? '' : 'at least '}</small>${nf.format(Math.round(py.sum))}<span> ${unitName(e)}</span></p>
        <p class="sub"><span class="kind"><i class="dot partial"></i>${py.n === py.total ? 'Sum of its parts' : 'Partial sum'}</span> · added up here from the ${py.n} of ${py.total} ${plural(py.total, py.noun)} with a figure for ${state.year} · <button type="button" class="link" data-year="">Back to the latest, ${cf.format(c.value)}</button></p>
        ${trendHtml(r.id, e.id, state.bk)}${toggles()}`);
      return;
    }
    if (state.year && !at) {
      setHtml(el, html`<p class="what">In ${state.year}</p><p class="big none">No figure for ${state.year}</p>
        <p class="sub">${c.y0 ? `The yearly figures here start in ${c.y0}.` : `The one count here is for ${c.year || 'another year'}.`} <button type="button" class="link" data-year="">Back to the latest, ${cf.format(c.value)}</button></p>
        ${trendHtml(r.id, e.id, state.bk)}${toggles()}`);
      return;
    }
    const v = at ? at.v : c.value, one = world && additive(e.id) && !state.bk ? perPerson(e, v) : '';
    const yc = at ? yearConflict(r, e.id, state.bk, at.year) : null;
    setHtml(el, html`${at ? html`<p class="what">In <b class="yr">${at.year}</b></p>` : ''}
      <p class="big">${nf.format(Math.round(v))}<span> ${unitName(e)}${!at && isTally(c) ? ', mapped so far' : ''}</span></p>
      ${at ? html`<p class="sub">${v >= 1e4 ? `${lf.format(v)} · ` : ''}<span class="kind"><i class="dot counted"></i>From the yearly series</span>${sourceOf(at.src) ? ` · ${sourceOf(at.src).publisher}` : ''}${at.year !== state.year ? ` · the latest figure by ${state.year}` : ''} · <button type="button" class="link" data-year="">Back to the latest</button></p>`
        : html`<p class="sub">${v >= 1e4 ? `${lf.format(v)} · ` : ''}${qualHtml(c)}</p>${softNote(c)}${compareHtml(r, e)}`}
      ${one ? html`<p class="ratios">${one}</p>` : ''}
      ${at ? '' : world ? thingTiles(e, worldFigure(e.id)) : pairTiles(r, e, c)}
      ${!at && c.flags & FLAG.conflict ? html`<p class="warn">Sources disagree on this number. The details are under “Where this number comes from”.</p>` : ''}
      ${yc ? html`<p class="warn">${yc.years?.includes(at.year) ? conflictText({ ...yc, now: false, n: 0, pairs: 0, years: [at.year] }) : `Sources disagree about the figures for ${spanText(yc)}, ${at.year} among them (by up to ${Math.round((yc.divergence || 0) * 100)}%). The details are under “Where this number comes from”.`}</p>` : ''}
      ${trendHtml(r.id, e.id, state.bk)}
      ${toggles()}
      ${allComps(r, e)}`);
  }

  // Where the place stands among its peers for this thing: the leaders, then the places just above and below it.
  const rowHtml = (x, i, max, extra) => html`<li><button type="button" class="row${x.id === state.place ? ' sel' : ''}${x.m.est ? ' est' : ''}${x.m.part ? ' part' : ''}" data-place="${x.id}"><span class="i">${i + 1}</span><span class="n">${shortName(R.get(x.id))}</span><span class="bar"><i data-w="${Math.max(1.5, (100 * x.m.v) / max).toFixed(1)}"></i></span>${extra || ''}<span class="v">${fmtRow(x.m)}</span></button></li>`;
  function renderPeers(r) {
    const el = $('#peers'), peers = !focus.leaf && peersOf(r.id);
    const rows = peers ? peers.ids.map(id => ({ id, m: metric(id) })).filter(x => x.m).sort((a, b) => b.m.v - a.m.v) : [];
    const at = rows.findIndex(x => x.id === r.id);
    if (at < 0 || rows.length < 2) { setHtml(el, html``); return; }
    const keep = [...new Set([0, 1, 2, at - 2, at - 1, at, at + 1, at + 2])].filter(i => i >= 0 && i < rows.length).sort((a, b) => a - b);
    const up = r.level === 'country' ? 'earth' : r.parent_id;
    setHtml(el, html`<h2>${r.name} among ${nf.format(rows.length)} ${plural(rows.length, peers.noun)}${peers.among}</h2>
      <ol class="rank">${keep.map((i, n) => html`${n && i > keep[n - 1] + 1 ? html`<li class="gap" aria-hidden="true">⋯</li>` : ''}${rowHtml(rows[i], i, rows[0].m.v)}`)}</ol>
      <p class="exits"><button type="button" class="chip" data-place="${up}">All ${nf.format(rows.length)} ${peers.noun[1]}, with the map</button></p>`);
  }

  function renderRank() {
    const el = $('#rank'), ids = focus.ids;
    if (!ids.length) { setHtml(el, html``); return; }
    const pid = focus.parent, parent = R.get(pid), noun = nounOf(ids[0]);
    const rows = ids.map(id => ({ id, m: metrics.get(id) })).filter(x => x.m).sort((a, b) => b.m.v - a.m.v);
    const missing = ids.filter(id => !metrics.get(id) && !R.get(id).virtual);
    const max = rows[0]?.m.v || 1;
    // Figures in one list can come from different years; name the usual year and mark the exceptions.
    const yc = new Map();
    const yOf = x => (x.m.at ? x.m.at.year : x.m.c?.year);
    for (const x of rows) if (yOf(x)) yc.set(yOf(x), (yc.get(yOf(x)) || 0) + 1);
    const usual = [...yc].sort((a, b) => b[1] - a[1])[0]?.[0];
    const yr = x => (yOf(x) && yOf(x) !== usual ? html`<sup title="Counted in ${yOf(x)}">’${String(yOf(x)).slice(2)}</sup>` : '');
    const sp = state.entity !== COVERAGE && rows.some(x => pointsOf(x.id, state.entity, state.bk)?.length > 1);
    const title = `${thingName(state.entity)}${state.bk ? ` (${bkLabel(state.bk).toLowerCase()})` : ''}${modeSuffix()} by ${noun[0]}${pid && pid !== 'earth' ? ` in ${parent.name}` : ''}${state.year ? `, ${state.year}` : ''}`;
    const row = (x, i) => html`<li><button type="button" class="row${x.id === state.place ? ' sel' : ''}${x.m.est ? ' est' : ''}${x.m.part ? ' part' : ''}" data-place="${x.id}"><span class="i">${i + 1}</span><span class="n">${shortName(R.get(x.id))}</span><span class="bar"><i data-w="${Math.max(1.5, (100 * x.m.v) / max).toFixed(1)}"></i></span>${sp ? sparkHtml(x.id) : ''}<span class="v">${fmtRow(x.m)}${yr(x)}</span></button></li>`;
    const tallies = rows.filter(x => x.m.c && isTally(x.m.c)).length;
    const top = rows.slice(0, 10), rest = rows.slice(10);
    // Keep the selected place visible even when it ranks below the fold.
    const selAt = rows.findIndex(x => x.id === state.place);
    const groups = (groupsOf.get(focus.blank ? state.place : pid) || []).map(g => R.get(g));
    const by = state.place === 'earth' ? html`<div class="seg small" role="group" aria-label="Compare by"><button type="button" data-by="country" aria-pressed="${state.earthBy === 'country'}">Countries</button><button type="button" data-by="continent" aria-pressed="${state.earthBy === 'continent'}">Continents</button></div>` : '';
    const anyPart = rows.some(x => x.m.part);
    let empty = '';
    if (!rows.length) {
      const w = state.entity !== COVERAGE && worldFigure(state.entity);
      const alt = state.entity !== COVERAGE ? things.filter(x => x.id !== state.entity && famOf(x) === famOf(E.get(state.entity)) && ids.some(id => cell(id, x.id))).slice(0, 4) : [];
      empty = html`<p class="muted">No ${noun[0]} has ${state.mode === 'total' ? 'a figure' : 'this ratio'} for ${lower(thingName(state.entity))} yet${w?.type === 'direct' && pid === 'earth' ? '; it is counted for the planet as a whole' : ''}.</p>${alt.length ? html`<p class="hint">Mapped by ${noun[0]}:</p><p class="chips">${alt.map(x => html`<button type="button" class="chip" data-entity="${x.id}">${thingName(x.id)}</button>`)}</p>` : ''}`;
    }
    setHtml(el, html`<h2>${title}</h2>${by}
      ${rows.length ? html`<ol class="rank${sp ? ' sp' : ''}">${top.map(row)}${selAt >= 10 ? html`<li class="gap" aria-hidden="true">⋯</li>${row(rows[selAt], selAt)}` : ''}</ol>${rest.length ? html`<details><summary>Show all ${rows.length}</summary><ol class="rank${sp ? ' sp' : ''}" start="11">${rest.map((x, i) => row(x, i + 10))}</ol></details>` : ''}` : empty}
      ${sp ? html`<p class="muted small">The small line in each row is that place's own history, drawn to its own scale.</p>` : ''}
      ${usual && rows.length ? html`<p class="muted small">Figures are for ${usual}${yc.size > 1 ? html`, except where marked with another year (’${String([...yc.keys()].find(y => y !== usual)).slice(2)})` : ''}.</p>` : ''}
      ${anyPart ? html`<p class="muted small">≥ marks a partial sum of the places inside that have a figure.</p>` : ''}
      ${tallies > rows.length / 2 ? html`<p class="muted small">These are tallies of what volunteers have mapped so far, so a low figure can mean few mappers rather than few ${lower(thingName(state.entity))}.</p>` : ''}
      ${missing.length && rows.length ? html`<details class="gaps"><summary>No figure yet for ${missing.length} ${plural(missing.length, noun)}</summary><p>${placeList(missing, 400)}</p></details>` : ''}
      ${focus.blank ? blankHelp() : ''}
      ${groups.length ? html`<p class="groups">Groups:${groups.map(g => html` <button type="button" class="chip" data-place="${g.id}">${g.name}</button>`)}</p>` : ''}`);
  }

  // The place has parts, but none with this thing: say what the parts do have, and keep them reachable.
  function blankHelp() {
    const ids = focus.blank, noun = nounOf(ids[0]), r = R.get(state.place);
    const fam = famOf(E.get(state.entity));
    const alt = things.map(x => ({ x, n: ids.filter(id => cell(id, x.id)).length })).filter(o => o.n)
      .sort((a, b) => (famOf(a.x) === fam ? 0 : 1) - (famOf(b.x) === fam ? 0 : 1) || b.n - a.n).slice(0, 5);
    return html`<div class="note"><b>${r.name}'s ${ids.length} ${plural(ids.length, noun)}</b> ${ids.length === 1 ? "has" : "have"} no figure for ${lower(thingName(state.entity))} yet.${alt.length ? html` Counted by ${noun[0]} so far:<span class="chips">${alt.map(o => html`<button type="button" class="chip" data-entity="${o.x.id}">${thingName(o.x.id)} <b>${o.n}</b></button>`)}</span>` : ''}
      <details class="gaps"><summary>Go to a ${noun[0]}</summary><p>${placeList(ids, 400)}</p></details></div>`;
  }

  // Where this place ranks highest among its peers, in total or per person.
  function renderStandout(r) {
    const el = $('#standout');
    const peers = !r.virtual && peersOf(r.id);
    const found = [];
    if (peers) for (const e of things) {
      const c = cell(r.id, e.id);
      if (!c || isEstimate(c)) continue;
      const opts = [['total', rankOf(r.id, e.id, 'total')]];
      if (e.id !== 'human' && additive(e.id)) opts.push(['per1k', rankOf(r.id, e.id, 'per1k')]);
      const best = opts.filter(o => o[1] && o[1].n >= 8).sort((a, b) => a[1].rank / a[1].n - b[1].rank / b[1].n)[0];
      if (best && (best[1].rank <= 10 || best[1].rank / best[1].n <= 0.1)) found.push({ e, mode: best[0], rk: best[1] });
    }
    found.sort((a, b) => a.rk.rank - b.rk.rank || b.rk.n - a.rk.n);
    const top = found.slice(0, 6);
    // What has grown or shrunk most here, from the first and latest year of each thing's own series.
    const moved = r.virtual ? [] : things.map(e => ({ e, c: cell(r.id, e.id) })).filter(x => x.c?.y0 && x.c.v0 > 0 && x.c.year - x.c.y0 >= 5)
      .map(x => ({ ...x, ch: changeOf(x.c.v0, x.c.value) })).filter(x => x.ch && !x.ch.flat);
    const ups = moved.filter(x => x.ch.r > 1).sort((a, b) => b.ch.r - a.ch.r).slice(0, 3), downs = moved.filter(x => x.ch.r < 1).sort((a, b) => a.ch.r - b.ch.r).slice(0, 3);
    const name = r.id === 'earth' ? 'Earth' : r.name;
    setHtml(el, html`${ups.length + downs.length ? html`<h2>How ${name} has changed</h2>
      <ul class="standout chg">${[...ups, ...downs].map(x => html`<li><button type="button" data-entity="${x.e.id}"><b class="${x.ch.r > 1 ? 'up' : 'down'}">${arrow(x.ch)} ${x.ch.text}</b><span class="n">${thingName(x.e.id)}</span><span class="v">${cf.format(x.c.v0)} in ${x.c.y0} → ${cf.format(x.c.value)} in ${x.c.year}</span></button></li>`)}</ul>` : ''}
      ${top.length ? html`<h2>Where ${name} stands out</h2>
      <ul class="standout">${top.map(x => html`<li><button type="button" data-entity="${x.e.id}" data-setmode="${x.mode}"><b>#${x.rk.rank}</b><span class="n">${thingName(x.e.id)}${x.mode === 'per1k' ? ' per person' : ''}</span><span class="v">of ${x.rk.n} ${plural(x.rk.n, x.rk.noun)}</span></button></li>`)}</ul>` : ''}`);
  }

  function renderHere(r) {
    const el = $('#here');
    const title = r.id === 'earth' ? 'Everything counted for Earth' : `Everything counted in ${r.name}`;
    if (r.virtual) {
      setHtml(el, html`<p class="muted">${r.name} isn't in CountWiki's list of places yet, so no count can be recorded for it. Adding the place is the first step.</p>`);
      return;
    }
    if (isBare(r)) { setHtml(el, html``); return; }
    const fams = FAMILIES.map(([cat, label]) => ({
      cat, label,
      items: things.filter(e => famOf(e) === cat).map(e => ({ e, c: cell(r.id, e.id) })).filter(x => x.c).sort((a, b) => b.c.value - a.c.value),
    })).filter(f => f.items.length);
    // Things with no figure here but a floor from the parts inside.
    const partial = things.map(e => ({ e, p: cell(r.id, e.id) ? null : sumParts(r.id, e.id) })).filter(x => x.p).sort((a, b) => b.p.sum - a.p.sum);
    const seen = new Set(fams.flatMap(f => f.items.map(x => qual(x.c))));
    const item = x => {
      const rk = isEstimate(x.c) ? null : rankOf(r.id, x.e.id);
      return html`<li><button type="button" data-entity="${x.e.id}"><i class="dot ${qual(x.c)}"></i><span class="n">${thingName(x.e.id)}${x.c.year ? html` <small>${x.c.year}</small>` : ''}</span>${rk && rk.n > 2 ? html`<span class="rk" title="Rank among ${rk.n} ${plural(rk.n, rk.noun)}">#${rk.rank}</span>` : ''}<span class="v">${cf.format(x.c.value)}</span></button></li>`;
    };
    setHtml(el, html`<h2>${title}</h2>
      ${fams.length ? html`<p class="muted small">Each one opens its own page for ${r.name}.</p>
      ${fams.length > 2 ? html`<nav class="chips" aria-label="Jump to a category">${fams.map(f => html`<button type="button" class="chip" data-jump="hf-${f.cat}">${f.label} <b>${f.items.length}</b></button>`)}</nav>` : ''}
      <p class="key">${['counted', 'tally', 'model', 'calculated', 'estimated'].filter(q => seen.has(q)).map(q => html`<span><i class="dot ${q}"></i>${q === 'counted' ? 'Reported by a source' : q === 'model' ? 'Model or expert estimate' : KIND[q]}</span>`)}${partial.length ? html`<span><i class="dot partial"></i>Partial sum</span>` : ''}</p>
      ${fams.map(f => html`<h3 id="hf-${f.cat}" tabindex="-1">${f.label}</h3><ul class="here">${f.items.map(item)}</ul>`)}` : html`<p class="muted">No direct counts here yet.</p>${upHint(r)}`}
      ${partial.length ? html`<h3>Added up from the places inside (partial sums)</h3><ul class="here">${partial.map(x => html`<li><button type="button" data-entity="${x.e.id}"><i class="dot partial"></i><span class="n">${thingName(x.e.id)}</span><span class="rk">${x.p.n}/${x.p.total}</span><span class="v">≥ ${cf.format(x.p.sum)}</span></button></li>`)}</ul>` : ''}`);
  }

  // Sideways on the "what" axis: kindred things with a figure in the same place, then the two ways up.
  function renderRelated(r) {
    const el = $('#related'), e = E.get(state.entity), fam = famOf(e), world = r.id === 'earth';
    const fig = x => { if (!world) return hereFigure(r.id, x.id); const w = worldFigure(x.id); return w && { v: w.v, part: w.type === 'partial', where: w.type === 'place' ? w.where : '' }; };
    const all = things.filter(x => x.id !== e.id && famOf(x) === fam).map(x => ({ x, f: fig(x) })).filter(o => o.f);
    const list = [...all].sort((a, b) => kinOf(e, b.x) - kinOf(e, a.x) || (b.x.priority_weight || 0) - (a.x.priority_weight || 0) || b.f.v - a.f.v).slice(0, 8);
    const famName = FAMILIES[famIndex[fam]][1];
    const shown = world || cell(r.id, e.id, state.bk) || sumParts(r.id, e.id, state.bk);
    setHtml(el, html`${list.length && shown ? html`<h2>${world ? 'Related things' : `Also counted in ${r.name}`}</h2>
      <ul class="have">${list.map(o => html`<li><button type="button" data-entity="${o.x.id}"><b>${o.f.part ? '≥ ' : ''}${cf.format(o.f.v)}</b><span>${thingName(o.x.id)}${o.f.where ? html` <small>${o.f.where}</small>` : ''}</span></button></li>`)}</ul>` : ''}
      <p class="exits">${world ? html`<button type="button" class="chip" data-open="picker" data-fam="${fam}">All ${all.length + 1} in ${famName}</button>`
        : html`<button type="button" class="chip" data-clear="thing" data-fam="${fam}">Everything counted in ${r.name}</button><button type="button" class="chip" data-place="earth">${thingName(e.id)} across the world</button>`}</p>`);
  }

  // Down on the "where" axis from a thing page: the countries where it is counted below country level.
  // data/deep.json lists them per thing; it is fetched with the first thing page.
  function renderDeeper() {
    const el = $('#deeper'), eid = state.entity;
    setHtml(el, html``);
    if (!B.deep) return;
    const f = lazy(`data/${B.deep}`);
    if (f.data === undefined) { f.promise.then(() => { if (viewOf() === 'thing' && state.entity === eid) renderDeeper(); }); return; }
    const rows = (f.data?.things?.[eid] || []).map(([i, a, b]) => ({ r: B.regions[i], a, b })).filter(x => x.r && R.has(x.r.id)).sort((x, y) => y.a + y.b - (x.a + x.b));
    if (!rows.length) return;
    const chip = x => html`<button type="button" class="chip" data-place="${x.r.id}">${x.r.name} <b>${nf.format(x.a + x.b)}</b></button>`;
    setHtml(el, html`<h2>Counted below country level in ${rows.length} ${plural(rows.length, LEVEL.country)}</h2>
      <p class="muted small">The number is how many regions, districts, cities and towns inside have their own figure.</p>
      <p class="chips">${rows.slice(0, 14).map(chip)}</p>
      ${rows.length > 14 ? html`<details><summary>${rows.length - 14} more</summary><p class="chips">${rows.slice(14).map(chip)}</p></details>` : ''}`);
  }

  // An empty place points at the nearest place above it that has something.
  function upHint(r) {
    for (let p = R.get(r.parent_id); p; p = R.get(p.parent_id)) {
      const k = coverage(p.id), n = k.direct + k.est;
      if (n) return html`<p class="hint">The nearest place with figures is <button type="button" data-place="${p.id}">${p.name}, with ${n} ${n === 1 ? 'thing' : 'things'} counted</button>.</p>`;
    }
    return '';
  }

  // Provenance: detail/index.json says which numbered file holds a thing's figures for a set of sibling places.
  // In a file, texts are stored once per kind, each as its difference from the one before (see build_site.py).
  function detailTexts(d, kind) {
    d.decoded = d.decoded || {};
    if (!d.decoded[kind]) {
      const out = [];
      let last = '';
      for (const e of d.texts?.[kind] || []) {
        const t = typeof e === 'string' ? e : last.slice(0, e[0]) + e[2] + (e[1] ? last.slice(last.length - e[1]) : '');
        out.push(t);
        last = /[\ud800-\udfff]/.test(t) ? '' : t;
      }
      d.decoded[kind] = out;
    }
    return d.decoded[kind];
  }
  // The provenance file that holds a thing's figure for a place: { data } once loaded, { promise } until then.
  function detailFor(r, eid) {
    const idx = lazy('data/detail/index.json');
    if (idx.data === undefined) return { data: undefined, promise: idx.promise };
    let up = R.get(r.parent_id);
    while (up && up.level === 'admin2') up = R.get(up.parent_id);
    const n = idx.data?.groups?.[eid]?.[up ? slug(up.id) : 'top'];
    return n ? lazy(`data/detail/${n}.json`) : { data: null, promise: Promise.resolve(null) };
  }
  // Disagreements kept for a cell (see cell_conflicts in build_site.py): the one about the figure shown has now = 1;
  // the others are older, and say their year. A source is named by the short form in its publisher's brackets.
  const cellConflicts = (d, rid, eid, bk) => (d?.conflicts || []).filter(x => x.entity_id === eid && x.region_id === rid && x.bk === bk);
  function srcShort(id) {
    const s = id && sourceOf(id), pub = s?.publisher || '', m = /\(([A-Z][\w&.\- ]{1,13})\)/.exec(pub);
    return s ? (m ? m[1] : pub || s.title) : null;  // "FAO", "IBGE"; null until sources.json is here
  }
  const spanText = x => (x.spans?.length ? x.spans.map(([a, b]) => (a === b ? `${a}` : `${a}–${b}`)).join(', ') : (x.years || []).join(' and '));
  const inYears = (x, y) => (x.spans?.length ? x.spans.some(([a, b]) => y >= a && y <= b) : (x.years || []).includes(y));
  // Two figures that differ by a few percent need four digits to tell apart (92.5 million vs 102.5 million).
  const lf4 = new Intl.NumberFormat('en-US', { notation: 'compact', compactDisplay: 'long', maximumSignificantDigits: 4 });
  function conflictText(x) {
    const pct = x.divergence != null ? `${Math.round(x.divergence * 100)}%` : '';
    const when = (x.years || []).join(' and ');
    if (x.kind) {
      const [total, parts] = x.values || [];
      return `${x.now ? 'Its parts' : `In ${when || 'an earlier year'}, its parts`} added up to ${parts != null ? nf.format(Math.round(parts)) : 'a different number'} against ${x.now ? 'this' : 'a'} total of ${total != null ? nf.format(Math.round(total)) : '?'}${pct ? ` (${pct} apart)` : ''}.`;
    }
    const [a, b] = x.values || [], [na, nb] = (x.sources || []).map(srcShort);
    const same = na && na === nb;
    if (x.now) return `${same ? `Two figures from ${na}` : 'Sources'} disagree on this figure by ${pct}: ${nf.format(a)}${na && !same ? ` (${na})` : ''} vs ${nf.format(b)}${nb && !same ? ` (${nb})` : ''}${when ? `, for ${when}` : ''}.${x.pairs > 1 ? ` It is the widest of ${x.pairs} disagreements here.` : ''}`;
    const who = na && nb ? (same ? `two figures from ${na}` : `${na} and ${nb}`) : 'two sources';
    return `In ${when || 'an earlier year'} ${who} disagreed by ${pct} (${lf4.format(a)} vs ${lf4.format(b)}).${x.n > 1 ? ` They disagree in ${x.n} comparisons, ${spanText(x)}.` : ''}${x.pairs > 1 ? ` It is the widest of ${x.pairs} disagreements here.` : ''}`;
  }
  // On the year scrubber: a disagreement that covers the year shown, if the provenance file is already here
  // (renderSource fetches it; the hero is drawn again when it arrives).
  function yearConflict(r, eid, bk, year) {
    const d = detailFor(r, eid);
    if (d.data === undefined) { const place = state.place; d.promise.then(() => { if (!state.home && state.place === place && state.year) renderHero(R.get(place)); }); return null; }
    return cellConflicts(d.data, r.id, eid, bk).find(x => !x.kind && inYears(x, year)) || null;
  }
  let sourceToken = 0;
  function renderSource(r) {
    const el = $('#source');
    const c = state.entity !== COVERAGE && cell(r.id, state.entity, state.bk);
    const token = ++sourceToken;
    if (!c) { setHtml(el, html``); return; }
    const again = () => { if (token === sourceToken && !state.home) renderSource(R.get(state.place)); };
    const wait = () => setHtml(el, html`<h2>Where this number comes from</h2><p class="muted">Loading the source…</p>`);
    const idx = lazy('data/detail/index.json'), s = sourcesFile();
    if (idx.data === undefined || s.data === undefined) { wait(); Promise.all([idx.promise, s.promise]).then(again); return; }
    const d = detailFor(r, state.entity);
    if (d.data === undefined) { wait(); d.promise.then(again); return; }
    const row = d.data?.cells?.[state.entity]?.[r.id]?.[state.bk];
    if (!row) { setHtml(el, html`<h2>Where this number comes from</h2><p class="muted">The source record for this figure couldn't be loaded. ${KIND[qual(c)]} · ${methodName(c)}${c.year ? ` · ${c.year}` : ''}.</p>`); return; }
    const m = d.data.meta[row[0]], text = (kind, i) => (i ? detailTexts(d.data, kind)[i - 1] : '');
    const b = { value: row[1], quote: text('quote', row[2]), locator: text('locator', row[3]), how: text('how', row[4]), notes: text('notes', row[5]),
      range: row[6] || null, formula: row.length > 7 ? text('formula', row[7]) : '', clocks: { start: m[0], end: m[1], reported: m[2], discovered: m[3] },
      url: text('url', m[6]), score: m.slice(7, 14), by: m[14] };
    const src = sourceOf(m[5]);
    const link = safeUrl(b.url || src?.url);
    const ranged = b.range && (b.range[1] - b.range[0]) / Math.max(1, b.value) > 0.01;
    const sc = b.score;
    const bars = [['Authority', sc[0], 30], ['Method', sc[1], 30], ['Verifiable', sc[2], 15], ['Precision', sc[3], 10], ['Corroborated', sc[4], 15]];
    const disputes = cellConflicts(d.data, r.id, state.entity, state.bk);
    const report = reportUrl(`Wrong figure: ${thingLabel()} in ${r.name}${c.year ? `, ${c.year}` : ''}`,
      { thing: state.entity, place: r.id, breakdown: state.bk, value: b.value, year: c.year, source: m[5], page: hashFor(r.id, state.entity) + (state.bk ? `--${slug(state.bk)}` : ''), build: B.generated_at });
    const RULE_WHY = { size: 'far from what places of its size usually have', jump: 'far from the years either side of it', twin: 'far from another figure the same source gives for that year' };
    const cl = b.clocks, checked = B.checked?.[`${state.entity}|${r.id}|${state.bk}`];
    const at = state.year ? atYear(r.id, state.entity, state.bk, state.year) : null, asrc = at && sourceOf(at.src), alink = safeUrl(asrc?.url);
    setHtml(el, html`<h2>Where ${at ? 'these numbers come' : 'this number comes'} from</h2>
      ${at ? html`<p class="note">The ${at.year} figure, ${nf.format(at.v)}, is from ${alink ? html`<a href="${alink}" target="_blank" rel="noopener noreferrer">${asrc.title}</a>` : asrc?.title || 'the yearly series'}${asrc ? ` (${asrc.publisher})` : ''}. Earlier years keep their value, date and source here; their excerpts stay in the ledger. The record below is for the latest figure${c.year ? `, ${c.year}` : ''}.</p>` : ''}
      ${src ? html`<p class="src">${link ? html`<a href="${link}" target="_blank" rel="noopener noreferrer">${src.title}</a>` : src.title}<br><span class="muted">${src.publisher} · ${TIER[src.authority_tier] || src.authority_tier} · Licence: ${src.license || 'not recorded, see the source'} · ${reuseWords(src.reuse)}</span></p>` : ''}
      ${b.quote ? html`<blockquote>“${b.quote}”</blockquote>` : ''}
      ${checked ? html`<p class="note">An automatic check flagged this figure as unusual${RULE_WHY[checked[1]] ? `: ${RULE_WHY[checked[1]]}` : ''}. A reviewer looked at it and kept it${checked[0] === 'definition' ? ': it is counted to a different definition' : ' as real'}.${checked[2] ? ` ${checked[2]}` : ''}</p>` : ''}
      ${disputes.map(x => html`<p class="${x.now ? 'warn' : 'note'}">${conflictText(x)}</p>`)}
      <dl class="facts">
        ${b.locator ? html`<dt>Found in</dt><dd>${b.locator}</dd>` : ''}
        <dt>How</dt><dd>${b.how || methodName(c)}</dd>
        ${b.notes ? html`<dt>Notes</dt><dd>${b.notes}</dd>` : ''}
        ${b.formula ? html`<dt>Formula</dt><dd><code>${b.formula}</code></dd>` : ''}
        ${ranged ? html`<dt>Range</dt><dd>${nf.format(Math.round(b.range[0]))} to ${nf.format(Math.round(b.range[1]))}</dd>` : ''}
        ${cl.start ? html`<dt>Counted</dt><dd>${span(cl.start, cl.end)}</dd>` : ''}
        ${cl.reported ? html`<dt>Published</dt><dd>${day(cl.reported)}</dd>` : ''}
        ${cl.discovered ? html`<dt>Logged</dt><dd>${day(cl.discovered)}${b.by ? ` by ${b.by}` : ''}</dd>` : ''}
      </dl>
      <div class="score"><p><b>${Math.round(sc[5])}</b> of 100 quality score${sc[6] < 1 ? html` <span class="muted">after a ${Math.round((1 - sc[6]) * 100)}% cut for being estimated</span>` : ''}</p>
      <ul>${bars.map(([nm, v, mx]) => html`<li><span>${nm}</span><span class="bar"><i data-w="${Math.min(100, (100 * v) / mx).toFixed(0)}"></i></span><span class="v">${Math.round(v * 10) / 10}/${mx}</span></li>`)}</ul></div>
      ${c.y0 && !at ? html`<p class="muted small">Counted in more than one year since ${c.y0}: every yearly figure and its source is listed under the chart at the top.</p>` : ''}
      ${report ? html`<p class="report"><a href="${report}" target="_blank" rel="noopener noreferrer">Report this figure</a> <span class="muted small">opens a filled-in form on GitHub (needs an account with access to the repository)</span></p>` : ''}`);
  }

  // ---------- Front page ----------
  const nPlaces = B.summary.places || 0;
  const countriesWithData = allCountries.filter(id => { const k = coverage(id); return k.direct + k.est > 0; }).length;
  // Featured things: an Earth figure and a map worth looking at, alternating between families.
  const featured = (() => {
    const pool = things.map(e => ({ e, w: worldFigure(e.id), n: levelCounts.get(e.id)?.country || 0 }))
      .filter(x => x.w && x.w.type !== 'place').sort((a, b) => b.n - a.n || b.w.v - a.w.v);
    const byFam = new Map();
    for (const x of pool) push(byFam, famOf(x.e), x);
    const out = [];
    for (let i = 0; out.length < Math.min(14, pool.length) && i < 14; i++) for (const list of byFam.values()) if (list[i] && out.length < 14) out.push(list[i].e.id);
    const pop = out.indexOf('human');
    if (pop > 0) { out.splice(pop, 1); out.unshift('human'); }
    return out.length ? out : things.slice(0, 1).map(e => e.id);
  })();
  const feat = { i: 0, playing: !reduceMotion, timer: 0 };

  function animateNumber(el, v) {
    const text = nf.format(Math.round(v));
    if (reduceMotion || !(v > 0)) { el.textContent = text; return; }
    const t0 = performance.now(), dur = 900, lv = Math.log10(v + 1);
    (function tick(now) {
      if (!el.isConnected) return;
      const p = Math.min(1, (now - t0) / dur);
      // Ease in log space so both 1,864 and 20 quadrillion feel like counting up.
      el.textContent = p >= 1 ? text : nf.format(Math.round(10 ** (lv * d3.easeCubicOut(p)) - 1));
      if (p < 1) requestAnimationFrame(tick);
    })(t0);
  }

  function renderIntro() {
    const L = B.region_levels || {};
    const since = Math.min(...Object.values(B.series_span || {}).map(x => x[0]));
    const S = B.summary, stats = [[S.observations || S.cells, 'sourced counts'], [nPlaces, 'places'], [things.length, 'kinds of things'], [S.sources, 'sources cited']];
    setHtml($('#intro'), html`<p class="eyebrow">An open ledger of sourced counts</p>
      <h1 class="headline">How many of everything, <em>everywhere.</em></h1>
      <div class="stats">${stats.map(([n, t]) => html`<div><b data-n="${n || 0}">${nf.format(n || 0)}</b><span>${t}</span></div>`)}</div>
      <p class="lede">From the planet down to ${countriesWithData} ${plural(countriesWithData, LEVEL.country)}, ${nf.format(L.admin1 || 0)} states and regions, ${nf.format(L.admin2 || 0)} counties and districts and ${nf.format(L.locality || 0)} cities and towns${isFinite(since) ? `, with yearly figures back to ${since}` : ''}. Every figure is traced to its source.</p>
      ${S.pairs ? html`<p class="honest">Counting each thing once per place, <b>${nf.format(S.pairs)}</b> pairs of a thing and a place have a figure: <b>${nf.format(S.pairs_official)}</b> from a census or an official registry, <b>${nf.format(S.pairs_tally)}</b> tallied by volunteers and still filling in, and <b>${nf.format(S.pairs_decade)}</b> followed for ten years or more.</p>` : ''}
      <div id="feat" role="group" aria-label="Featured count"></div>
      <p class="cta"><button type="button" class="primary" data-go="explore">Explore the globe</button><button type="button" class="ghost" data-open="picker">Browse all ${things.length} things</button></p>`);
    document.querySelectorAll('#intro .stats b').forEach(b => animateNumber(b, Number(b.dataset.n)));
    renderFeat(false);
  }
  function renderFeat(animate) {
    const el = $('#feat');
    if (!el) return;
    const id = featured[feat.i], e = E.get(id), w = worldFigure(id);
    const n = levelCounts.get(id)?.country || 0;
    const facts = [additive(id) ? perPerson(e, w.v) : '', w.c ? `${methodName(w.c)}${w.year ? `, ${w.year}` : ''}` : `Partial sum of ${w.p.n} countries`, n ? `mapped in ${n} ${plural(n, LEVEL.country)}` : 'one figure for the whole planet'].filter(Boolean);
    setHtml(el, html`<p class="what">${thingName(id)} ${w.where}</p>
      <p class="big"><span class="num">${nf.format(Math.round(w.v))}</span></p>
      <p class="sub">${lf.format(w.v)} ${unitName(e)} · ${facts.join(' · ')}</p>
      ${compsHtml([...compositionOf('earth', id).filter(d => !d.kind).slice(0, 2), whereOf(id)].filter(Boolean).slice(0, 3), id)}
      <div class="featnav">
        <button type="button" class="primary small" data-entity="${id}">${thingName(id)} across the world →</button>
        <span class="steps"><button type="button" data-feat="prev" aria-label="Previous featured count">‹</button><button type="button" data-feat="toggle" aria-pressed="${!feat.playing}" aria-label="${feat.playing ? 'Pause the rotation' : 'Resume the rotation'}">${feat.playing ? '❙❙' : '▶'}</button><button type="button" data-feat="next" aria-label="Next featured count">›</button><span class="muted" aria-hidden="true">${feat.i + 1} / ${featured.length}</span></span>
      </div>`);
    if (animate) animateNumber(el.querySelector('.num'), w.v);
  }
  function setFeat(i, user) {
    feat.i = (i + featured.length) % featured.length;
    state.entity = featured[feat.i]; state.bk = ''; state.mode = 'total';
    refresh(true);
    renderFeat(true);
    if (user) schedule();
  }
  function schedule() {
    clearInterval(feat.timer);
    if (state.home && feat.playing && featured.length > 1) feat.timer = setInterval(() => { if (!document.hidden && !$('#picker').open) setFeat(feat.i + 1); }, 6500);
  }

  function renderCatalog() {
    const figs = things.map(e => ({ e, w: worldFigure(e.id) })).filter(x => x.w);
    const earth = figs.filter(x => x.w.type === 'direct' && x.w.v > 0).sort((a, b) => a.w.v - b.w.v);
    const maxLog = Math.log10(Math.max(10, ...figs.map(x => x.w.v)));
    const lo = earth[0], hi = earth[earth.length - 1];
    // Every worldwide figure on one ladder, a rung per three orders of magnitude.
    const BANDS = [[1e15, 'Quadrillions'], [1e12, 'Trillions'], [1e9, 'Billions'], [1e6, 'Millions'], [1e3, 'Thousands'], [0, 'Hundreds']];
    const global = figs.filter(x => x.w.type !== 'place').sort((a, b) => b.w.v - a.w.v);
    const rungs = BANDS.map(([min, label], i) => ({ label, items: global.filter(x => x.w.v >= min && (i === 0 || x.w.v < BANDS[i - 1][0])) })).filter(b => b.items.length);
    const card = x => {
      const { e, w } = x;
      return html`<li><button type="button" class="card" data-entity="${e.id}">
        <span class="cn">${thingName(e.id)}</span>
        <span class="cv">${w.type === 'partial' ? html`<small>≥ </small>` : ''}${lf.format(w.v)}</span>
        <span class="cu">${unitName(e)} ${w.where}${w.year ? ` · ${w.year}` : ''}${w.type === 'partial' ? ' · partial sum' : ''}</span>
        <span class="mag" aria-hidden="true"><i data-w="${Math.max(2, (100 * Math.log10(Math.max(1, w.v))) / maxLog).toFixed(1)}"></i></span>
        <span class="cc">${reachText(e.id)}${B.series_span?.[e.id] ? ` · yearly since ${B.series_span[e.id][0]}` : ''}</span></button></li>`;
    };
    const fams = FAMILIES.map(([cat, label]) => ({ cat, label, items: figs.filter(x => famOf(x.e) === cat).sort((a, b) => b.w.v - a.w.v) })).filter(f => f.items.length);
    setHtml($('#catalog'), html`<section id="overtime" class="ladder" aria-label="The world over time"></section>
      <section class="ladder" aria-label="The scale of things"><h2>The world, in counts</h2>
      ${lo && hi && lo !== hi ? html`<p class="range">From <button type="button" class="link" data-entity="${lo.e.id}">${nf.format(Math.round(lo.w.v))} ${lower(thingName(lo.e.id))}</button> to <button type="button" class="link" data-entity="${hi.e.id}">${lf.format(hi.w.v)} ${lower(thingName(hi.e.id))}</button>: ${global.length} worldwide figures, largest first. Each opens that thing's own page.</p>` : ''}
      <ol>${rungs.map(b => html`<li><p class="lb">${b.label}<small>${b.items.length}</small></p><p class="lc">${b.items.map(x => html`<button type="button" class="lchip" data-entity="${x.e.id}" title="${thingName(x.e.id)} ${x.w.where}${x.w.year ? `, ${x.w.year}` : ''}${x.w.type === 'partial' ? ' (partial sum)' : ''}"><b>${x.w.type === 'partial' ? '≥ ' : ''}${cf.format(x.w.v)}</b> ${lower(thingName(x.e.id))}</button>`)}</p></li>`)}</ol></section>
      <nav class="catnav" aria-label="Jump to a category">${fams.map(f => html`<button type="button" class="chip" data-jump="cat-${f.cat}">${f.label} <b>${f.items.length}</b></button>`)}<button type="button" class="chip" data-entity="${COVERAGE}">How much is known where</button></nav>
      ${fams.map(f => html`<section class="fam" id="cat-${f.cat}" tabindex="-1"><h2>${f.label} <span>${f.items.length} counted</span></h2>
        <ul class="cards">${f.items.map(card)}</ul></section>`)}
      <p class="foot">The bar under each figure is its order of magnitude, on one scale for every card. “≥” marks a partial sum of the countries that have a figure. Generated ${day(B.generated_at)}.</p>`);
    renderOverTime();
    // The yearly files behind the charts are fetched when the section comes near the screen.
    const el = $('#overtime');
    if (el && overTime.length) {
      const go = () => overTime.forEach(id => ensureSeries(id));
      if ('IntersectionObserver' in window) { const io = new IntersectionObserver(es => { if (es.some(x => x.isIntersecting)) { io.disconnect(); go(); } }, { rootMargin: '150px' }); io.observe(el); } else go();
    }
  }

  // ---------- The world over time: things counted every year, as doors into the scrubber ----------
  const overTime = (() => {
    const prefer = ['human', 'animal.chicken', 'telecom.mobile_subscription', 'human.refugee', 'animal.cattle', 'human.student.tertiary', 'vehicle.car', 'human.physician', 'machine.tractor', 'telecom.fixed_telephone_line', 'animal.horse', 'human.employed'];
    const span = B.series_span || {};
    const ok = id => E.has(id) && span[id] && span[id][1] - span[id][0] >= 15 && span[id][2] >= 20;
    const weight = id => (span[id][1] - span[id][0]) * span[id][2];
    return [...prefer.filter(ok), ...Object.keys(span).filter(id => ok(id) && !prefer.includes(id)).sort((a, b) => weight(b) - weight(a))].slice(0, 8);
  })();
  // A worldwide line: Earth's own yearly figures, or else the countries added up for the years nearly all of them report.
  function worldSeries(eid) {
    const own = pointsOf('earth', eid), sum = new Map(), cnt = new Map();
    if (!additive(eid)) return own && own.length >= 3 ? { pts: own, label: 'Earth' } : null;
    for (const id of allCountries) for (const [y, v] of pointsOf(id, eid) || []) { sum.set(y, (sum.get(y) || 0) + v); cnt.set(y, (cnt.get(y) || 0) + 1); }
    const most = Math.max(0, ...cnt.values());
    const pts = [...sum.keys()].filter(y => cnt.get(y) >= most * 0.85).sort((a, b) => a - b).map(y => [y, sum.get(y)]);
    if (own && own.length >= Math.max(3, pts.length * 0.6)) return { pts: own, label: 'Earth' };
    return pts.length > 2 ? { pts, label: `${most} countries added up` } : null;
  }
  function renderOverTime() {
    const el = $('#overtime');
    if (!el || !overTime.length) return;
    const CW = 260, CH = 64;
    const card = id => {
      const sp = B.series_span[id], w = seriesReady(id) && fetched.has(`series/${id}~`) ? worldSeries(id) : null;
      let chart = html`<span class="oph" aria-hidden="true"></span>`, fig = html`<span class="ov"><b>${sp[0]}–${sp[1]}</b></span>`;
      if (w) {
        const y0 = w.pts[0][0], y1 = w.pts[w.pts.length - 1][0], hi = d3.max(w.pts, q => q[1]) || 1;
        const X = y => ((y - y0) / Math.max(1, y1 - y0)) * CW, Y = v => 3 + (1 - v / hi) * (CH - 5);
        const line = w.pts.map((q, i) => `${i ? 'L' : 'M'}${X(q[0]).toFixed(1)},${Y(q[1]).toFixed(1)}`).join('');
        const first = w.pts[0], last = w.pts[w.pts.length - 1], ch = changeOf(first[1], last[1]);
        chart = html`<svg viewBox="0 0 ${CW} ${CH}" preserveAspectRatio="none" aria-hidden="true"><path class="area" d="${line}L${CW},${CH}L0,${CH}Z"/><path class="line" d="${line}"/></svg>`;
        fig = html`<span class="ov"><small>${cf.format(first[1])} in ${y0}</small><b>${cf.format(last[1])}</b><small>in ${y1}${ch ? ` · ${arrow(ch)} ${ch.text}` : ''}</small></span>`;
      }
      return html`<li><button type="button" class="otc" data-entity="${id}" data-play="1" title="Play ${lower(thingName(id))} on the map, year by year">
        <span class="cn">${thingName(id)}</span>${chart}${fig}
        <span class="cc">${w ? `${w.label} · ` : ''}${nf.format(sp[2])} places with yearly figures · <b>▶ play on the map</b></span></button></li>`;
    };
    const n = Object.keys(B.series_span || {}).length;
    setHtml(el, html`<h2>The world over time</h2>
      <p class="range">${n} kinds of things are counted year after year, some since ${Math.min(...Object.values(B.series_span).map(x => x[0]))}: ${nf.format(B.summary.series_points || 0)} yearly figures in all. Pick one to watch the map change.</p>
      <ul class="ot">${overTime.filter(id => { const w = seriesReady(id) && fetched.has(`series/${id}~`) ? worldSeries(id) : null; return !w || w.pts[w.pts.length - 1][1] > 0; }).map(card)}</ul>`);
  }

  // ---------- Search (entity matching mirrors countdb/embed.py; vectors load when first needed) ----------
  const search = () => lazy('data/search.json');
  function fnv1a(str) {
    let h = 0x811c9dc5;
    for (let i = 0; i < str.length; i++) { h ^= str.charCodeAt(i); h = Math.imul(h, 0x01000193) >>> 0; }
    return h >>> 0;
  }
  function normalizeTokens(text) {
    const raw = text.toLowerCase().replace(/[_.]/g, ' ').match(/[a-z0-9]+/g) || [];
    const out = [];
    for (const tok of raw) {
      out.push(tok);
      if (tok.length > 4 && tok.endsWith('ies')) out.push(tok.slice(0, -3) + 'y');
      else if (tok.length > 4 && tok.endsWith('es')) out.push(tok.slice(0, -2));
      else if (tok.length > 3 && tok.endsWith('s') && !tok.endsWith('ss')) out.push(tok.slice(0, -1));
    }
    return out;
  }
  function embedQuery(text, conceptAxes) {
    const vec = new Array(128).fill(0);
    const tokens = normalizeTokens(text), tokenSet = new Set(tokens);
    conceptAxes.forEach(ax => {
      let hits = 0;
      for (const kw of ax.keywords) {
        if (tokenSet.has(kw)) hits += 1;
        else for (const t of tokenSet) {
          // MIN_PREFIX_LEN = 4 on both sides, as in countdb/embed.py
          if (kw.length >= 4 && t.length >= 4 && (t.startsWith(kw) || kw.startsWith(t))) { hits += 0.5; break; }
        }
      }
      if (hits > 0) vec[ax.index] = Math.min(2.5, 1 + Math.log1p(hits)) * 1.6;
    });
    const feats = [];
    tokens.forEach(tok => {
      feats.push([`w:${tok}`, 1.2]);
      if (tok.length >= 3) { const p = `^${tok}$`; for (let i = 0; i < p.length - 2; i++) feats.push([`c:${p.slice(i, i + 3)}`, 0.35]); }
    });
    for (let i = 0; i < tokens.length - 1; i++) feats.push([`b:${tokens[i]}_${tokens[i + 1]}`, 0.8]);
    feats.forEach(([f, w]) => { const h = fnv1a(f); vec[32 + (h % 96)] += (((h >>> 16) & 1) === 0 ? 1 : -1) * w; });
    const norm = Math.sqrt(vec.reduce((a, v) => a + v * v, 0));
    return norm > 1e-12 ? vec.map(v => Math.round((v / norm) * 1e6) / 1e6) : vec;
  }
  function semanticScores(q, minScore = 0.22) {
    const idx = search().data, out = {};
    if (!idx?.entities || !idx.concept_axes) return out;
    const qVec = embedQuery(q, idx.concept_axes), qTokens = new Set(normalizeTokens(q)), qLow = q.trim().toLowerCase();
    for (const rec of idx.entities) {
      const sim = qVec.reduce((a, v, i) => a + v * rec.vector[i], 0);
      const docTokens = new Set(normalizeTokens(`${rec.entity_id} ${rec.name} ${rec.aliases.join(' ')} ${rec.breakdowns.join(' ')}`));
      let shared = 0;
      for (const t of qTokens) if (docTokens.has(t)) shared += 1;
      const overlap = shared / Math.max(1, qTokens.size);
      const exact = qLow === rec.entity_id.toLowerCase() || rec.aliases.some(a => a.toLowerCase() === qLow) ? 0.2 : 0;
      const score = Math.round(Math.min(1, Math.max(0, 0.72 * sim + 0.28 * overlap + exact)) * 1e4) / 1e4;
      if (score >= minScore) out[rec.entity_id] = score;
    }
    return out;
  }
  // Names and aliases match at once; meaning ("puppies" → pet dogs) joins in when the vectors have loaded.
  function findThings(q, limit) {
    const lq = q.trim().toLowerCase();
    if (!lq) return [];
    const sc = semanticScores(q);
    const literal = e => { const n = thingName(e.id).toLowerCase(); return n.startsWith(lq) ? 2 : n.includes(lq) || e.name.toLowerCase().includes(lq) || (e.aliases || []).some(a => String(a).toLowerCase().includes(lq)) ? 1 : 0; };
    return things.map(e => ({ e, s: literal(e) + (sc[e.id] || 0) })).filter(x => x.s > 0).sort((a, b) => b.s - a.s).slice(0, limit).map(x => x.e);
  }

  // ~25,000 places once the list of counties and towns has arrived: one folded key each, built on the first search, then a plain scan per keystroke.
  const LEVEL_RANK = { global: 0, continent: 0, country: 1, macro_group: 2, admin1: 2, locality: 3, admin2: 4 };
  function scorePlaces(q, limit) {
    const fq = fold(q.trim());
    if (!fq) return [];
    if (!placeKeys) placeKeys = [...R.values()].map(r => ({ r, name: fold(r.name), rest: fold([...(r.aliases || []), r.iso_code || ''].join('|')) }));
    const out = [];
    for (const k of placeKeys) {
      // Best first: the name starts with it, a word in the name starts with it, it is in the name, it is in an alias.
      const at = k.name.indexOf(fq);
      const s = at === 0 ? 0 : at > 0 && /[^a-z0-9]/.test(k.name[at - 1]) ? 1 : at > 0 ? 2 : k.rest.includes(fq) ? 3 : -1;
      if (s >= 0) out.push({ r: k.r, s: s + (k.r.virtual ? 4 : 0) + (k.r.has === false ? 0.5 : 0) });
    }
    return out.sort((a, b) => a.s - b.s || (LEVEL_RANK[a.r.level] ?? 5) - (LEVEL_RANK[b.r.level] ?? 5) || a.r.name.length - b.r.name.length || byName(a.r, b.r)).slice(0, limit);
  }
  const findPlaces = (q, limit) => scorePlaces(q, limit).map(x => x.r);
  // The thing a few words name outright: each word starts a word of its name or of an alias ("cars", "pandas").
  let thingKeys = null;
  function thingNamed(words) {
    thingKeys = thingKeys || things.map(e => ({ e, names: [thingName(e.id), e.name, ...(e.aliases || [])].map(n => fold(n)) }));
    const whole = words.join(' ');
    let best = null;
    for (const k of thingKeys) {
      let s = 0;
      k.names.forEach((n, i) => {
        const ws = n.split(/[^a-z0-9]+/);
        const hit = words.every(w => ws.some(x => x.startsWith(w) || (w.length > 3 && w.endsWith('s') && x.startsWith(w.slice(0, -1)))));
        s = Math.max(s, hit ? (i ? 2 : 3) + (ws.length === words.length ? 2 : 0) : whole.length > 3 && n.includes(whole) ? 0.5 : 0);
      });
      if (s && (!best || s > best.s || (s === best.s && nCells(k.e.id) > nCells(best.e.id)))) best = { e: k.e, s };
    }
    return best?.e || null;
  }
  // "cars in kenya", "pandas sichuan", "nairobi schools": every way of cutting the words into a thing and a place.
  function findPairs(q) {
    const words = fold(q).split(/\s+/).filter(w => w && !STOP.has(w)).slice(0, 6), out = [];
    for (let i = 1; i < words.length; i++) for (const [tw, pw] of [[words.slice(0, i), words.slice(i)], [words.slice(i), words.slice(0, i)]]) {
      const e = thingNamed(tw.map(w => w.replace(/[^a-z0-9]/g, '')).filter(Boolean));
      if (!e) continue;
      // A place named in full ("china", "new york") shuts out the ones that merely start with it (Chinandega).
      const pq = pw.join(' '), got = scorePlaces(pq, 6).filter(x => x.s < 2 && x.r.id !== 'earth'), full = got.filter(x => fold(x.r.name).split(',')[0] === pq);
      for (const x of (full.length ? full : got).slice(0, 2)) out.push({ r: x.r, e, s: x.s + (x.r.name.length - pq.length) * 0.01 });
    }
    return out.sort((a, b) => a.s - b.s);
  }
  function placeKind(r) {
    if (!['admin1', 'admin2', 'locality'].includes(r.level)) return levelNoun(r);
    const up = lineage(r.id).slice(0, -1).filter(x => x.level === 'admin1' || x.level === 'country').reverse().map(x => x.name);
    return `${levelNoun(r)} in ${up.join(', ')}`;
  }
  const qEl = $('#q'), resEl = $('#results');
  function closeResults() { resEl.hidden = true; }
  // Search jumps anywhere: a thing's page, a place's page, or a pair. A pair comes from the words typed, or
  // from what was typed joined to the thing or place already on screen ("kenya" while looking at cars).
  function renderResults() {
    const q = qEl.value.trim();
    if (!q) { closeResults(); return; }
    const places = scorePlaces(q, 8), found = findThings(q, 5);
    const heldThing = !state.home && !state.any ? E.get(state.entity) : null, heldPlace = !state.home && state.place !== 'earth' ? R.get(state.place) : null;
    const pairs = [], seen = new Set([`${state.place}|${heldThing?.id}`]);
    const add = (r, e, typed) => { const k = `${r.id}|${e.id}`, c = cell(r.id, e.id); if (seen.has(k) || (!typed && !c && !R.get(r.id).fine && r.level !== 'admin1')) return; seen.add(k); pairs.push({ r, e, c }); };
    for (const x of findPairs(q)) add(x.r, x.e, true);
    const typed = pairs.length;
    if (!typed && heldThing) for (const x of places.slice(0, 2)) if (x.s < 2 && x.r.id !== 'earth') add(x.r, heldThing);
    // Only a thing named in the words is paired with the held place; a match by meaning alone is too loose.
    const named = !typed && heldPlace ? thingNamed(fold(q).split(/[^a-z0-9]+/).filter(w => w && !STOP.has(w))) : null;
    if (named) add(heldPlace, named);
    const pairHtml = pairs.length ? html`<p>A thing in a place</p>${pairs.slice(0, 4).map(x => html`<button type="button" data-pp="${x.r.id}" data-pt="${x.e.id}"><span>${thingName(x.e.id)} in ${x.r.name}</span><small>${x.c ? cf.format(x.c.value) : x.r.level === 'country' || x.r.level === 'continent' ? 'no figure yet' : placeKind(x.r)}</small></button>`)}` : '';
    // Words that are a place or a thing by themselves ("new york") come before a pair read into them.
    const plain = places[0]?.s === 0 || found.some(e => fold(thingName(e.id)).startsWith(fold(q)));
    const rest = html`${found.length ? html`<p>Things</p>${found.map(e => { const w = worldFigure(e.id); return html`<button type="button" data-jt="${e.id}"><span>${thingName(e.id)}</span><small>${w ? `${cf.format(w.v)} ${w.where}` : ''}</small></button>`; })}` : ''}${places.length ? html`<p>Places</p>${places.map(x => html`<button type="button" data-jp="${x.r.id}"><span>${x.r.name}</span><small>${placeKind(x.r)}</small></button>`)}` : ''}`;
    setHtml(resEl, html`${plain ? rest : pairHtml}${plain ? pairHtml : rest}${found.length || places.length || pairs.length ? '' : html`<p>Nothing matches “${q}”.</p>`}`);
    resEl.hidden = false;
  }
  qEl.addEventListener('input', renderResults);
  qEl.addEventListener('focus', () => { allPlaces(); search().promise.then(() => { if (document.activeElement === qEl && qEl.value.trim()) renderResults(); }); if (qEl.value.trim()) renderResults(); });
  qEl.addEventListener('keydown', e => {
    if (e.key === 'Escape') { qEl.value = ''; closeResults(); }
    else if (e.key === 'Enter') { e.preventDefault(); resEl.querySelector('button')?.click(); }
    else if (e.key === 'ArrowDown') { e.preventDefault(); resEl.querySelector('button')?.focus(); }
  });
  resEl.addEventListener('keydown', e => {
    const list = [...resEl.querySelectorAll('button')], i = list.indexOf(document.activeElement);
    if (e.key === 'ArrowDown') { e.preventDefault(); list[Math.min(list.length - 1, i + 1)]?.focus(); }
    else if (e.key === 'ArrowUp') { e.preventDefault(); (i > 0 ? list[i - 1] : qEl).focus(); }
    else if (e.key === 'Escape') { closeResults(); qEl.focus(); }
  });
  document.addEventListener('pointerdown', e => { if (!e.target.closest('.search')) closeResults(); });

  // ---------- Thing picker ----------
  // One dialog holds every thing, grouped by family and filtered as you type. It replaces the pill row,
  // which grew by one pill per thing.
  const hereFigure = (rid, eid) => { const c = cell(rid, eid); if (c) return { v: c.value }; const p = sumParts(rid, eid); return p ? { v: p.sum, part: true } : null; };
  const picker = $('#picker'), pq = $('#pq'), plist = $('#plist'), pcats = $('#pcats');
  let pickMode = 'thing';
  // The "where" picker: up, inside and alongside the place on screen, each with the figure of the thing held.
  function renderPlacePicker() {
    const q = pq.value.trim(), here = state.home ? 'earth' : state.place, r = R.get(here);
    const e = state.home || state.any ? null : E.get(state.entity);
    const val = id => (e ? hereFigure(id, e.id)?.v : cell(id, 'human')?.value) ?? -1;
    const item = id => {
      const x = R.get(id), f = e ? hereFigure(id, e.id) : null, h = e ? null : cell(id, 'human');
      return html`<li><button type="button" class="pi${e && !f ? ' off' : ''}" data-place="${id}" aria-current="${!state.home && id === here ? 'true' : 'false'}"><span class="n">${x.name}</span><span class="v">${f ? (f.part ? '≥ ' : '') + cf.format(f.v) : h ? cf.format(h.value) : e ? '–' : ''}</span><span class="d">${placeKind(x)}${h ? ' · people' : ''}</span></button></li>`;
    };
    const ranked = ids => ids.filter(id => !R.get(id).virtual).sort((a, b) => val(b) - val(a) || byName(R.get(a), R.get(b)));
    const peers = peersOf(here);
    const secs = q ? [['res', 'Places', findPlaces(q, 40).map(x => x.id)]] : [
      ['up', 'Up', lineage(here).slice(0, -1).reverse().map(x => x.id)],
      ['in', here === 'earth' ? 'Countries' : `Inside ${r.name}`, ranked(partsOf(here))],
      here === 'earth' ? ['co', 'Continents', continents] : ['by', `Alongside ${r.name}`, peers ? ranked(peers.ids) : []],
    ].filter(s => s[2].length);
    setHtml(pcats, html`${secs.length > 1 ? secs.map(s => html`<button type="button" class="chip" data-jump="pk-${s[0]}">${s[1]} <b>${s[2].length}</b></button>`) : ''}`);
    setHtml(plist, html`${secs.map(s => html`<section id="pk-${s[0]}" tabindex="-1"><h2>${s[1]}</h2><ul class="pl">${s[2].slice(0, 300).map(item)}</ul>${s[2].length > 300 ? html`<p class="muted pad">The first 300 of ${nf.format(s[2].length)}. Type a name to find the rest.</p>` : ''}</section>`)}
      ${secs.length ? '' : html`<p class="muted pad">${q ? `No place matches “${q}”.` : 'Type a name to find a place.'}</p>`}`);
  }
  function renderPicker() {
    if (pickMode === 'place') { renderPlacePicker(); return; }
    const q = pq.value.trim();
    const where = state.home || state.place === 'earth' ? null : R.get(state.place);
    const match = q ? new Set(findThings(q, 200).map(e => e.id)) : null;
    const item = e => {
      const w = worldFigure(e.id), f = where && hereFigure(where.id, e.id);
      return html`<li><button type="button" class="pi${where && !f ? ' off' : ''}" data-entity="${e.id}" aria-current="${!state.home && !state.any && state.entity === e.id ? 'true' : 'false'}"><span class="n">${thingName(e.id)}</span><span class="v">${where ? (f ? (f.part ? '≥ ' : '') + cf.format(f.v) : '–') : w ? (w.type === 'partial' ? '≥ ' : '') + cf.format(w.v) : ''}</span><span class="d">${where ? (f ? `in ${where.name}${f.part ? ', partial sum' : ''}` : `no figure in ${where.name} yet`) : w ? `${unitName(e)} ${w.where}` : ''} · ${reachText(e.id)}</span></button></li>`;
    };
    const fams = FAMILIES.map(([cat, label]) => ({ cat, label, items: things.filter(e => famOf(e) === cat && (!match || match.has(e.id))) })).filter(f => f.items.length);
    if (where) for (const f of fams) f.items.sort((a, b) => (hereFigure(where.id, b.id) ? 1 : 0) - (hereFigure(where.id, a.id) ? 1 : 0));
    setHtml(pcats, html`${fams.filter(f => f.items.length).map(f => html`<button type="button" class="chip" data-jump="pk-${f.cat}">${f.label} <b>${f.items.length}</b></button>`)}`);
    const total = fams.reduce((s, f) => s + f.items.length, 0);
    const spots = q ? findPlaces(q, 8) : [];
    setHtml(plist, html`${fams.map(f => html`<section id="pk-${f.cat}" tabindex="-1"><h2>${f.label}</h2><ul class="pl">${f.items.map(item)}</ul></section>`)}
      ${spots.length ? html`<section><h2>Places</h2><ul class="pl">${spots.map(r => html`<li><button type="button" class="pi" data-place="${r.id}"><span class="n">${r.name}</span><span class="d">${placeKind(r)}</span></button></li>`)}</ul></section>` : ''}
      ${total || spots.length ? '' : html`<p class="muted pad">Nothing matches “${q}”. Try a plainer word, or clear the filter to browse every thing.</p>`}`);
  }
  function openPicker(mode = 'thing', fam) {
    if (picker.open) return;
    closeResults();
    allPlaces();
    pickMode = mode;
    pq.value = '';
    const r = state.home || state.place === 'earth' ? null : R.get(state.place), e = state.home || state.any ? null : thingName(state.entity);
    // Say which axis is being changed and which is held.
    $('#phold').textContent = mode === 'place' ? (e ? `Pick a place · ${e} stays, with its figure for each place` : 'Pick a place')
      : r ? `Pick a thing · ${r.name} stays, with its figure for each thing` : 'Pick a thing';
    pq.placeholder = mode === 'place' ? 'Filter places, e.g. Bavaria, Nairobi, Cook County' : 'Filter things or places, e.g. sheep, schools, Bavaria';
    pq.setAttribute('aria-label', mode === 'place' ? 'Filter places' : 'Filter things');
    renderPicker();
    picker.showModal();
    pq.focus();
    plist.scrollTop = 0;
    if (mode !== 'place') (fam ? document.getElementById(`pk-${fam}`) : plist.querySelector('[aria-current=true]'))?.scrollIntoView({ block: fam ? 'start' : 'center' });
    search().promise.then(() => { if (picker.open && pq.value.trim()) renderPicker(); });
  }
  pq.addEventListener('input', () => { renderPicker(); plist.scrollTop = 0; });
  $('#pclose').addEventListener('click', () => picker.close());
  picker.addEventListener('click', e => { if (e.target === picker) picker.close(); }); // click on the backdrop
  picker.addEventListener('keydown', e => {
    const list = [...plist.querySelectorAll('button.pi')], i = list.indexOf(document.activeElement);
    if (e.key === 'ArrowDown') { e.preventDefault(); list[Math.min(list.length - 1, i + 1)]?.focus(); }
    else if (e.key === 'ArrowUp') { e.preventDefault(); (i > 0 ? list[i - 1] : pq).focus(); }
    else if (e.key === 'Enter' && document.activeElement === pq) { e.preventDefault(); if (pq.value.trim()) list[0]?.click(); }
    else if (e.key.length === 1 && !e.ctrlKey && !e.metaKey && !e.altKey && i >= 0) pq.focus(); // keep typing to filter
  });
  document.addEventListener('keydown', e => {
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); picker.open ? picker.close() : openPicker(); return; }
    const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement?.tagName || '');
    if (e.key === '/' && !typing && !picker.open && !e.metaKey && !e.ctrlKey) { e.preventDefault(); qEl.focus(); }
  });

  // ---------- Actions ----------
  function writeHash() {
    const mods = `${state.mode !== 'total' ? `--${state.mode}` : ''}${state.bk ? `--${slug(state.bk)}` : ''}${state.year ? `--y${state.year}` : ''}`;
    const h = state.home ? '' : state.any ? hashFor(state.place) + (state.layer === COVERAGE ? `--${COVERAGE}` : '') : hashFor(state.place, state.entity) + mods;
    if (location.hash === h || (!h && !location.hash)) return;
    if (h) location.hash = h; else history.pushState(null, '', location.pathname + location.search);
  }
  function setHome(on) {
    if (state.home === on) return;
    state.home = on;
    document.body.classList.toggle('home', on);
    barEl.hidden = on;
    fade = null;
    if (on) {
      state.place = 'earth'; state.earthBy = 'country'; state.hover = null; tip.hidden = true;
      state.entity = featured[feat.i]; state.any = false; state.layer = null; state.bk = ''; state.mode = 'total'; state.year = null; stopPlay();
      delete document.body.dataset.view;
      renderFeat(false);
    }
    schedule();
    resize();
    window.scrollTo(0, 0);
    $('#panel').scrollTop = 0;
  }
  // Every move ends here. A thing with a place is a pair (or the thing's own page when the place is Earth);
  // no thing is the place's page. Moving along one axis keeps the measure, part and year chosen on the other.
  function openPage(place, thing, mode) {
    if (!R.has(place)) return;
    const moved = state.home || place !== state.place;
    setHome(false);
    state.place = place; state.hover = null; tip.hidden = true;
    if (thing) {
      if (state.any || thing !== state.entity) { state.bk = ''; state.year = null; }
      state.entity = thing; state.any = false; state.layer = null;
      if (MODES.some(m => m[0] === mode)) state.mode = mode;
    } else if (!state.any) { state.any = true; state.bk = ''; state.year = null; state.mode = 'total'; }
    if (!modeOK(state.mode)) state.mode = 'total';
    stopPlay();
    refresh();
    touched();
    if (moved) flyTo(targetFor(place));
    writeHash();
    $('#panel').scrollTop = 0;
    if (!panelScrolls.matches) window.scrollTo(0, 0);
  }
  const panelScrolls = matchMedia('(min-width: 861px)');
  // From the map, a list or the "where" picker: go to the place, keeping the thing if there is one.
  const select = id => openPage(id, state.home || state.any ? null : state.entity);
  // From a list or the "what" picker: go to the thing, keeping the place (the world, from the front page).
  const setThing = (id, mode) => openPage(state.home ? 'earth' : state.place, id, mode || (state.home ? 'total' : undefined));
  function jump(id) {
    const t = document.getElementById(id);
    if (!t) return;
    t.scrollIntoView({ behavior: reduceMotion ? 'auto' : 'smooth', block: 'start' });
    t.focus({ preventScroll: true });
  }
  document.addEventListener('click', e => {
    const b = e.target.closest('button');
    if (!b || b.disabled) return;
    const d = b.dataset;
    const inResults = !!b.closest('#results'), inPicker = !!b.closest('#picker');
    if (d.jump) { jump(d.jump); return; }
    if (d.feat) { if (d.feat === 'toggle') { feat.playing = !feat.playing; schedule(); renderFeat(false); $('#feat [data-feat=toggle]')?.focus(); } else { setFeat(feat.i + (d.feat === 'next' ? 1 : -1), true); $(`#feat [data-feat=${d.feat}]`)?.focus(); } return; }
    if (d.open === 'picker' || b.id === 'browse') { openPicker('thing', d.fam); return; }
    if (d.open === 'places') { openPicker('place'); return; }
    if (d.go === 'explore') { openPage('earth', null); return; }
    if (d.layer !== undefined) { state.layer = d.layer || null; refresh(); writeHash(); return; }
    if (d.clear) {
      // Drop the thing: the place's own page, or the front page when the place is the whole world.
      if (state.place === 'earth') { setHome(true); refresh(); flyTo(targetFor('earth')); writeHash(); if (d.fam) jump(`cat-${d.fam}`); }
      else { openPage(state.place, null); if (d.fam) jump(`hf-${d.fam}`); }
      return;
    }
    if (d.pp) openPage(d.pp, d.pt);
    else if (d.jt) openPage('earth', d.jt, 'total');
    else if (d.jp) openPage(d.jp, null);
    else if (d.entity) {
      if (inPicker) picker.close();
      if (d.entity === COVERAGE) { state.layer = COVERAGE; openPage(state.home ? 'earth' : state.place, null); }
      else {
        if (d.play) { autoPlay = true; state.place = 'earth'; }
        setThing(d.entity, d.setmode);
      }
    } else if (d.place) {
      if (inPicker) picker.close();
      // On the front page a country's share of the featured figure opens that pair.
      if (state.home && b.closest('#feat')) openPage(d.place, state.entity); else select(d.place);
    }
    else if (d.year !== undefined) setYear(d.year ? Number(d.year) : null);
    else if (d.mode) { state.mode = d.mode; if (d.mode === 'share') state.year = null; refresh(); writeHash(); }
    else if (d.bk !== undefined) {
      // From the front page a part opens the featured thing's page, mapped by that part's share.
      const fromHome = state.home;
      if (fromHome) setThing(state.entity);
      state.bk = state.bk === d.bk ? '' : d.bk;
      state.year = null; stopPlay();
      if (fromHome && state.bk) state.mode = 'share';
      if (!modeOK(state.mode)) state.mode = 'total';
      refresh(); writeHash();
    }
    else if (d.by) { state.earthBy = d.by; refresh(); }
    if (inResults) { qEl.value = ''; closeResults(); }
  });
  $('.skip').addEventListener('click', e => {
    e.preventDefault();
    const t = state.home ? $('#catalog') : $('#panel');
    t.setAttribute('tabindex', '-1'); t.focus(); t.scrollIntoView();
  });
  const panel = $('#panel');
  panel.addEventListener('pointerover', e => {
    const id = e.target.closest('.row')?.dataset.place || null;
    if (id !== state.hover) { state.hover = id; requestDraw(); }
  });
  panel.addEventListener('pointerleave', () => { if (state.hover) { state.hover = null; requestDraw(); } });
  document.addEventListener('visibilitychange', () => { if (!document.hidden) requestDraw(); });

  let pendingHash = false;
  // Breakdown keys are known from the rows already loaded, or else from the registry's dimensions.
  function bkFromSlug(eid, sl) {
    for (const k of cellsOf.get(eid)?.keys() || []) if (k && slug(k) === sl) return k;
    for (const [dim, spec] of Object.entries(B.dimensions || {})) for (const b of spec.buckets || []) if (slug(`${dim}=${b}`) === sl) return `${dim}=${b}`;
    return '';
  }
  // #<thing>, #<place>, #<place>--<thing>, then the measure, part and year. The address used before the three
  // pages existed, #<place>--<thing>, is still a pair; #earth--<thing> is sent on to the thing's own page.
  function applyHash(first) {
    if (picker.open) picker.close();
    closeResults();
    const toks = decodeURIComponent(location.hash.slice(1)).split('--');
    const a = bySlug.get(toks[0]), b = bySlug.get(toks[1]);
    let place = null, thing = null, extra = [];
    if (a && E.has(a)) { place = 'earth'; thing = a; extra = toks.slice(1); }
    else if (a && R.has(a)) { place = a; thing = b === COVERAGE || E.has(b) ? b : null; extra = toks.slice(thing ? 2 : 1); }
    // A county or town named in the address is only known once the list of every place has arrived.
    if (toks[0] && !place && !allPlaces()) pendingHash = true;
    if (!place) {
      const was = state.home;
      setHome(true);
      if (!was || first) { refresh(); if (!first) flyTo(targetFor('earth')); }
      return;
    }
    if (place === 'earth' && E.has(thing) && toks[0] !== slug(thing)) { location.replace(hashFor('earth', thing) + extra.map(x => `--${x}`).join('')); return; }
    setHome(false);
    const moved = place !== state.place;
    state.place = place;
    state.any = !E.has(thing);
    state.layer = thing === COVERAGE ? COVERAGE : null;
    if (!state.any) state.entity = thing;
    const m = extra.find(x => MODES.some(y => y[0] === x)), yr = extra.find(x => /^y\d{4}$/.test(x)), bkSlug = extra.find(x => x !== m && x !== yr);
    // A breakdown named in the address (…--sex-female); one this page doesn't know yet is dropped.
    state.bk = !state.any && bkSlug ? bkFromSlug(state.entity, bkSlug) : '';
    state.mode = !state.any && m ? m : 'total';
    state.year = !state.any && yr ? Number(yr.slice(1)) : null;
    if (!modeOK(state.mode)) state.mode = 'total';
    refresh();
    if (moved || first) flyTo(targetFor(place));
  }
  window.addEventListener('hashchange', () => applyHash(false));
  window.addEventListener('popstate', () => { if (!location.hash) applyHash(false); });

  // ---------- Go ----------
  $('#browseN').textContent = things.length;
  if (matchMedia('(max-width: 620px)').matches) qEl.placeholder = 'Search';
  state.entity = featured[0];
  new ResizeObserver(resize).observe(stage);
  resize();
  renderIntro();
  renderCatalog();
  loadEl.remove();
  applyHash(true);
  schedule();
  requestDraw();
  // Warm the search vectors once the page is idle, so the first query can match by meaning.
  (window.requestIdleCallback || (f => setTimeout(f, 1500)))(() => search());
}
}
