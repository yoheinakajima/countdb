{
'use strict';
// CountDB atlas: one "what" (a thing to count) and one "where" (a place) drive the whole screen.
// The globe shows the place's children shaded by the thing; the panel shows the place in full.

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

// ---------- Loading, with bytes received ----------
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
    loadEl.textContent = `Loading counts… ${(received / 1048576).toFixed(1)} MB`;
  }
  return JSON.parse(await new Blob(parts).text());
}
Promise.all([load('data/bundle.json'), load('data/geo.json')])
  .then(([bundle, geo]) => start(bundle, geo))
  .catch(err => { console.error(err); loadEl.textContent = `Couldn't open the atlas: ${err.message}`; });

// ---------- Words ----------
const COVERAGE = 'coverage';
const FAMILIES = [
  ['demographics', 'People'], ['housing_built_env', 'Buildings & homes'], ['animals_biosphere', 'Animals & nature'],
  ['transport_infrastructure', 'Transport'], ['economy_institutions', 'Economy & institutions'],
];
const SHORT = {
  human: 'Population', household: 'Households', 'human.student.public_k12': 'Public school students',
  'human.overseas_assigned': 'Overseas personnel', 'human.incarcerated': 'Prisoners', 'human.veteran': 'Veterans',
  'human.physician': 'Physicians', housing_unit: 'Housing units', 'building.footprint': 'Buildings', 'built.dam': 'Dams',
  'built.wind_turbine': 'Wind turbines', 'animal.cattle': 'Cattle', 'animal.dog.pet': 'Pet dogs', 'animal.cat.pet': 'Pet cats',
  'animal.pig': 'Pigs', 'animal.sheep': 'Sheep', 'animal.goat': 'Goats', 'animal.chicken': 'Chickens', 'animal.horse': 'Horses',
  'animal.tiger.wild': 'Wild tigers', 'animal.elephant.african': 'African elephants', 'animal.panda.giant.wild': 'Wild giant pandas',
  'biosphere.tree': 'Trees', 'vehicle.road': 'Road vehicles', 'infrastructure.bridge': 'Bridges', 'infrastructure.airport': 'Airports',
  'economy.business_establishment': 'Businesses', 'institution.school.public_k12': 'Public schools', 'economy.farm': 'Farms',
  'institution.public_library': 'Libraries', 'institution.hospital': 'Hospitals', 'institution.post_office': 'Post offices',
};
const METHOD = {
  census_complete: 'Census', administrative_registry: 'Official registry', remote_sensing_cv: 'Satellite imagery',
  statistical_sample: 'Survey sample', sensor_telemetry: 'Sensors', hybrid_synthesis: 'Scientific synthesis',
  model_projection: 'Projection', crowdsourced_audit: 'Crowdsourced', expert_estimate: 'Expert estimate',
  inferred_geo_rollup: 'Sum of its parts', inferred_breakdown_rollup: 'Sum of its categories',
  inferred_geo_residual: 'Total minus its other parts', inferred_breakdown_residual: 'Total minus its other categories',
  inferred_proxy_disaggregation: 'Share of a larger total',
};
const KIND = { counted: 'Reported', calculated: 'Calculated', estimated: 'Estimated' };
const TIER = {
  tier_1_official: 'Official statistics', tier_2_multilateral_peer_reviewed: 'Multilateral or peer-reviewed',
  tier_3_institutional_research: 'Institutional research', tier_4_industry_news: 'Industry or news',
};
const BUCKET = {
  ice: 'Combustion', bev: 'Battery-electric', phev: 'Plug-in hybrid', hev: 'Hybrid', other: 'Other',
  rural: 'Rural', urban_cluster: 'Urban cluster', urbanized_area: 'Urbanized area', dog_owning: 'Dog-owning',
  occupied: 'Occupied', vacant: 'Vacant',
};
const MODES = [['total', 'Total'], ['per1k', 'Per 1,000 people'], ['perkm2', 'Per km²']];
// Continents get hand-set views: the data puts all of Russia in Europe, which a plain fit would center on Siberia.
const PRESET = {
  'cont:europe': [15, 52, 2.4], 'cont:asia': [95, 32, 1.45], 'cont:africa': [18, 2, 1.65],
  'cont:north_america': [-98, 42, 1.5], 'cont:south_america': [-60, -20, 1.7],
  'cont:oceania': [150, -22, 1.75], 'cont:antarctica': [0, -85, 1.9],
};

const nf = new Intl.NumberFormat('en-US');
const cf = new Intl.NumberFormat('en-US', { notation: 'compact', maximumSignificantDigits: 3 });
const lf = new Intl.NumberFormat('en-US', { notation: 'compact', compactDisplay: 'long', maximumSignificantDigits: 3 });
const sf = new Intl.NumberFormat('en-US', { maximumSignificantDigits: 3 });
const df = new Intl.DateTimeFormat('en-US', { year: 'numeric', month: 'short', day: 'numeric', timeZone: 'UTC' });
const day = s => (s ? df.format(new Date(s + 'T00:00:00Z')) : '');
function span(a, b) {
  if (!a) return '';
  if (!b || a === b) return day(a);
  if (a.slice(0, 4) === b.slice(0, 4) && a.slice(5) === '01-01' && b.slice(5) === '12-31') return a.slice(0, 4);
  return `${day(a)} – ${day(b)}`;
}
const bkLabel = bk => bk.split(',').map(p => { const v = p.split('=')[1] || p; return BUCKET[v] || v.replace(/_/g, ' '); }).join(', ');
const slug = s => s.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');
const push = (m, k, v) => { (m.get(k) || m.set(k, []).get(k)).push(v); };
const byName = (a, b) => a.name.localeCompare(b.name);
const reduceMotion = matchMedia('(prefers-reduced-motion: reduce)').matches;

function start(B, G) {
  // ---------- Model ----------
  const R = new Map(B.regions.map(r => [r.id, { ...r }]));
  const E = new Map(B.entities.map(e => [e.id, e]));
  const S = new Map(B.sources.map(s => [s.id, s]));
  const cellAt = new Map(B.reconciled.cells.map(c => [`${c.region_id}|${c.entity_id}|${c.breakdown_key}`, c]));
  const cell = (rid, eid, bk = '') => cellAt.get(`${rid}|${eid}|${bk}`);
  const nCells = new Map(), bkCount = new Map();
  for (const c of B.reconciled.cells) {
    if (!c.breakdown_key) nCells.set(c.entity_id, (nCells.get(c.entity_id) || 0) + 1);
    else bkCount.set(`${c.entity_id}|${c.breakdown_key}`, (bkCount.get(`${c.entity_id}|${c.breakdown_key}`) || 0) + 1);
  }
  const famIndex = Object.fromEntries(FAMILIES.map(([c], i) => [c, i]));
  const things = B.entities.filter(e => nCells.get(e.id))
    .sort((a, b) => (famIndex[a.category] - famIndex[b.category]) || nCells.get(b.id) - nCells.get(a.id));
  const thingName = id => (id === COVERAGE ? 'Things counted' : SHORT[id] || E.get(id).name.replace(/\s*\(.*\)$/, ''));
  const unitName = e => (e.unit === 'persons' ? 'people' : e.unit);
  const isEstimate = c => c.best.origin === 'inferred_proxy_disaggregation';
  const kind = c => (!c.best.is_inferred ? 'counted' : isEstimate(c) ? 'estimated' : 'calculated');
  const breakdownsFor = (eid, rid) => ['', ...[...bkCount.keys()]
    .filter(k => k.startsWith(eid + '|') && (bkCount.get(k) >= 3 || cell(rid, eid, k.slice(eid.length + 1))))
    .map(k => k.slice(eid.length + 1))];

  // ---------- Shapes ----------
  const layer = name => (G.objects[name] ? topojson.feature(G, G.objects[name]).features : []);
  const shapes = new Map(), points = new Map();
  for (const name of ['continents', 'countries', 'admin1', 'counties_wa']) for (const f of layer(name)) { f.layer = name; shapes.set(f.id, f); }
  for (const f of layer('places')) points.set(f.id, f);
  const countries = layer('countries');
  const land = topojson.merge(G, G.objects.countries.geometries);
  const borders = topojson.mesh(G, G.objects.countries, (a, b) => a !== b);
  const graticule = d3.geoGraticule10();

  // Shapes CountDB doesn't list yet become places with nothing counted, so the gaps show on the map.
  for (const [id, f] of shapes) {
    if (R.has(id)) continue;
    const p = f.properties;
    let parent = null, level, name = p.name;
    if (f.layer === 'countries') { parent = p.cont; level = 'country'; }
    else if (f.layer === 'admin1') { parent = id.slice(0, 6); level = 'admin1'; }
    else if (f.layer === 'counties_wa') { parent = 'iso:US-WA'; level = 'admin2'; name = `${p.name} County, WA`; }
    if (parent && R.has(parent)) R.set(id, { id, name, level, parent_id: parent, virtual: true });
  }

  const kids = new Map(), groupsOf = new Map(), members = new Map();
  for (const r of R.values()) {
    if (r.level === 'macro_group') push(groupsOf, r.parent_id, r.id);
    else if (r.parent_id) push(kids, r.parent_id, r.id);
    for (const m of r.partition_memberships || []) if (R.get(m.parent_id)?.level === 'macro_group') push(members, m.parent_id, r.id);
  }
  const mappable = id => shapes.has(id) || points.has(id);
  const childrenOf = id => ((R.get(id)?.level === 'macro_group' ? members.get(id) : kids.get(id)) || []).filter(mappable);
  function lineage(id) {
    const out = [];
    for (let r = R.get(id), n = 0; r && n < 12; r = R.get(r.parent_id), n++) out.unshift(r);
    return out;
  }
  function focusOf(id) {
    const c = childrenOf(id);
    if (c.length) return { ids: c, parent: id, leaf: false };
    const p = R.get(id)?.parent_id;
    return { ids: p ? childrenOf(p) : [], parent: p, leaf: true };
  }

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
  function coverage(id) {
    let direct = 0, est = 0;
    for (const e of things) { const c = cell(id, e.id); if (c) isEstimate(c) ? est++ : direct++; }
    return { direct, est };
  }

  // ---------- State ----------
  const state = { place: 'earth', entity: 'human', bk: '', mode: 'total', hover: null };
  const bySlug = new Map([[COVERAGE, COVERAGE]]);
  for (const id of R.keys()) bySlug.set(slug(id), id);
  for (const e of things) bySlug.set(slug(e.id), e.id);
  const modeOK = m => m === 'total' || (state.entity !== COVERAGE && (m === 'perkm2' || state.entity !== 'human'));
  const modeSuffix = () => (state.mode === 'per1k' ? ' per 1,000 people' : state.mode === 'perkm2' ? ' per km²' : '');
  const fmtM = v => (state.entity === COVERAGE ? String(v) : state.mode === 'total' ? cf.format(v) : sf.format(v));

  function metric(id) {
    if (state.entity === COVERAGE) { const k = coverage(id); return k.direct || k.est ? { v: k.direct, est: false } : null; }
    const c = cell(id, state.entity, state.bk);
    if (!c) return null;
    let v = c.best.value;
    if (state.mode === 'per1k') { const h = cell(id, 'human'); if (!h?.best.value) return null; v = (v / h.best.value) * 1000; }
    if (state.mode === 'perkm2') { const a = area(id); if (!a) return null; v /= a; }
    return { v, c, est: isEstimate(c) };
  }

  // ---------- Colour ----------
  const ramp = d3.interpolateRgbBasis(['#3184d1', '#5fb4f2', '#9bd9ff', '#eaf8ff']);
  const COL = { land: '#16406a', none: '#1f5285', edge: 'rgba(8,29,51,.9)', border: 'rgba(143,211,255,.2)', pink: '#ff5c8a' };
  function makeScale(vals) {
    const pos = vals.filter(v => v > 0);
    if (!pos.length) return () => ramp(0);
    const lo = d3.min(pos), hi = d3.max(pos);
    if (lo === hi) return () => ramp(0.6);
    if (state.entity === COVERAGE) { const s = d3.scaleSequential(ramp).domain([lo, hi]).clamp(true); return v => s(v); }
    const s = d3.scaleSequentialLog(ramp).domain([lo, hi]).clamp(true);
    return v => (v > 0 ? s(v) : ramp(0));
  }

  // ---------- Globe ----------
  const canvas = $('#globe'), ctx = canvas.getContext('2d');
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

  let focus = { ids: [], parent: null, leaf: false }, focusSet = new Set(), metrics = new Map(), colorOf = () => COL.none;
  const center = () => [-view.rot[0], -view.rot[1]];
  const onSide = (ll, lim = Math.PI / 2 - 0.01) => d3.geoDistance(ll, center()) < lim;

  function resize() {
    const r = canvas.parentElement.getBoundingClientRect();
    const k0 = view.k;
    W = Math.max(1, r.width); H = Math.max(1, r.height); dpr = Math.min(2, window.devicePixelRatio || 1);
    canvas.width = Math.round(W * dpr); canvas.height = Math.round(H * dpr);
    canvas.style.width = W + 'px'; canvas.style.height = H + 'px';
    base = Math.min(W, H) * 0.44;
    view.k = k0;
    requestDraw();
  }

  function draw(labels) {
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
    ctx.beginPath(); path(land); ctx.fillStyle = COL.land; ctx.fill();

    const shown = focus.ids.filter(id => shapes.has(id));
    if (focus.ids.some(id => points.has(id)) && shapes.has(focus.parent)) {
      ctx.beginPath(); path(shapes.get(focus.parent)); ctx.fillStyle = 'rgba(143,211,255,.10)'; ctx.fill();
    }
    for (const id of shown) {
      const m = metrics.get(id);
      ctx.beginPath(); path(shapes.get(id));
      ctx.fillStyle = m ? colorOf(m.v) : COL.none; ctx.fill();
      if (m?.est) { ctx.fillStyle = hatch; ctx.fill(); }
    }
    ctx.beginPath(); path(borders); ctx.lineWidth = 0.6; ctx.strokeStyle = COL.border; ctx.stroke();
    ctx.lineWidth = 0.8; ctx.strokeStyle = COL.edge;
    for (const id of shown) { ctx.beginPath(); path(shapes.get(id)); ctx.stroke(); }
    const outline = (id, color, width) => { const f = shapes.get(id); if (!f) return; ctx.beginPath(); path(f); ctx.lineWidth = width; ctx.strokeStyle = color; ctx.stroke(); };
    if (focus.parent && focus.parent !== 'earth') outline(focus.parent, 'rgba(255,255,255,.75)', 1.3);
    if (state.hover && state.hover !== state.place) outline(state.hover, '#ffffff', 1.8);
    if (focus.leaf) outline(state.place, COL.pink, 2.4);

    for (const id of focus.ids) {
      const f = points.get(id);
      if (!f || !onSide(f.geometry.coordinates)) continue;
      const [x, y] = proj(f.geometry.coordinates), m = metrics.get(id);
      ctx.beginPath(); ctx.arc(x, y, 7.5, 0, 2 * Math.PI);
      ctx.fillStyle = m ? colorOf(m.v) : COL.none; ctx.fill();
      if (m?.est) { ctx.fillStyle = hatch; ctx.fill(); }
      ctx.lineWidth = id === state.place ? 3 : 1.8;
      ctx.strokeStyle = id === state.place ? COL.pink : '#ffffff'; ctx.stroke();
    }
    if (labels) drawLabels();
  }

  function drawLabels() {
    ctx.textBaseline = 'middle'; ctx.lineJoin = 'round';
    // Biggest figures get first claim on space; a label that would overlap one already drawn is skipped.
    const taken = [], free = (x0, y0, x1, y1) => !taken.some(t => x0 < t[2] && x1 > t[0] && y0 < t[3] && y1 > t[1]);
    const order = [...focus.ids].sort((a, b) => (metrics.get(b)?.v || 0) - (metrics.get(a)?.v || 0));
    for (const id of order) {
      const r = R.get(id), m = metrics.get(id);
      const name = r.name.replace(/ County, [A-Z]{2}$|, [A-Z]{2}$/, '');
      const value = m ? fmtM(m.v) : '';
      let x, y, align = 'center';
      if (points.has(id)) {
        const ll = points.get(id).geometry.coordinates;
        if (!onSide(ll)) continue;
        [x, y] = proj(ll); x += 13; align = 'left';
      } else {
        const g = mainPart(shapes.get(id));
        if (!onSide(g.labelAt, 1.4)) continue;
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
  const spinning = now => !reduceMotion && state.place === 'earth' && !drag && !anim && now - lastTouch > 2500;
  function frame(now) {
    queued = false;
    let more = false;
    if (anim) {
      const p = anim.dur ? Math.min(1, (now - anim.t0) / anim.dur) : 1;
      anim.step(d3.easeCubicInOut(p));
      if (p < 1) more = true; else anim = null;
    } else if (spinning(now)) {
      view.rot = [view.rot[0] + Math.min(50, now - (lastT || now)) * 0.005, view.rot[1], 0];
      more = true;
    }
    lastT = now;
    draw(!anim);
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
    if (points.has(id)) return targetFor(r.parent_id);
    if (r.level === 'macro_group') {
      const fs = (members.get(id) || []).filter(m => shapes.has(m)).map(m => mainPart(shapes.get(m)));
      return fs.length ? fit({ type: 'FeatureCollection', features: fs }, 0.85) : targetFor(r.parent_id);
    }
    if (!shapes.has(id)) return r.parent_id ? targetFor(r.parent_id) : { rot: view.rot, k: view.k };
    return fit(mainPart(shapes.get(id)), childrenOf(id).length ? 0.88 : 0.42);
  }

  // ---------- Picking ----------
  function pick(x, y) {
    for (const id of focus.ids) {
      const f = points.get(id);
      if (f && onSide(f.geometry.coordinates)) { const [px, py] = proj(f.geometry.coordinates); if (Math.hypot(px - x, py - y) < 13) return id; }
    }
    const ll = proj.invert([x, y]);
    if (!ll || !isFinite(ll[0]) || !onSide(ll, Math.PI / 2)) return null;
    for (const id of focus.ids) { const f = shapes.get(id); if (f && d3.geoContains(f, ll)) return id; }
    for (const f of countries) if (d3.geoContains(f, ll)) return R.has(f.id) ? f.id : null;
    return null;
  }

  const tip = $('#tip');
  function tipHtml(id) {
    const r = R.get(id), m = metrics.get(id);
    if (!focusSet.has(id)) return html`<b>${r.name}</b><span class="k">Click to fly there</span>`;
    if (!m) return html`<b>${r.name}</b><span class="k">${r.virtual ? 'Not in CountDB yet' : 'No figure yet'}</span>`;
    const unit = state.entity === COVERAGE ? ` of ${things.length} things counted` : state.mode === 'total' ? ` ${unitName(E.get(state.entity))}` : modeSuffix();
    return html`<b>${r.name}</b><span>${fmtM(m.v)}${unit}</span>${m.c ? html`<span class="k">${KIND[kind(m.c)]} · ${METHOD[m.c.best.methodology.type] || ''}</span>` : ''}`;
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
    tip.style.left = Math.min(W - tw - 8, x + 16) + 'px';
    tip.style.top = (y + 16 + th > H ? y - th - 12 : y + 16) + 'px';
  }

  // ---------- Pointer, wheel and buttons ----------
  const ptrs = new Map();
  function startDrag() { drag = { p0: [...ptrs.values()].map(q => q.slice()), rot: view.rot.slice(), k: view.k, moved: drag ? drag.moved : 0 }; }
  canvas.addEventListener('pointerdown', e => {
    canvas.setPointerCapture(e.pointerId);
    ptrs.set(e.pointerId, [e.offsetX, e.offsetY]);
    anim = null; touched(); startDrag(); tip.hidden = true;
    canvas.style.cursor = 'grabbing';
  });
  canvas.addEventListener('pointermove', e => {
    if (!ptrs.has(e.pointerId)) { setHover(pick(e.offsetX, e.offsetY), e.offsetX, e.offsetY); return; }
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
    const click = drag && drag.moved < 6;
    drag = null;
    canvas.style.cursor = 'grab';
    if (click) { const id = pick(e.offsetX, e.offsetY); if (id) select(id); }
  }
  canvas.addEventListener('pointerup', endPointer);
  canvas.addEventListener('pointercancel', endPointer);
  canvas.addEventListener('pointerleave', () => { if (!drag) setHover(null); });
  canvas.addEventListener('wheel', e => {
    e.preventDefault();
    anim = null;
    view.k = clampK(view.k * Math.exp(-e.deltaY * (e.deltaMode ? 0.05 : 0.0015)));
    touched(); requestDraw();
  }, { passive: false });
  $('#zin').addEventListener('click', () => { touched(); flyTo({ rot: view.rot, k: clampK(view.k * 1.8) }); });
  $('#zout').addEventListener('click', () => { touched(); flyTo({ rot: view.rot, k: clampK(view.k / 1.8) }); });

  // ---------- Panel ----------
  function refresh() {
    focus = focusOf(state.place);
    focusSet = new Set(focus.ids);
    metrics = new Map(focus.ids.map(id => [id, metric(id)]));
    const vals = [...metrics.values()].filter(Boolean).map(m => m.v);
    colorOf = makeScale(vals);
    markThings();
    renderLegend(vals);
    renderPanel();
    const where = R.get(focus.parent)?.name || 'the world';
    canvas.setAttribute('aria-label', `Map of ${thingName(state.entity).toLowerCase()}${modeSuffix()} across ${where}. The ranked list beside it has the same figures.`);
    requestDraw();
  }

  function renderThings() {
    setHtml($('#things'), html`<button type="button" class="chip" data-entity="${COVERAGE}">Coverage</button>${FAMILIES.map(([cat, label]) => {
      const list = things.filter(e => e.category === cat);
      return list.length ? html`<span class="fam">${label}</span>${list.map(e => html`<button type="button" class="chip" data-entity="${e.id}">${thingName(e.id)}</button>`)}` : '';
    })}`);
  }
  function markThings() {
    let on = null;
    document.querySelectorAll('#things .chip').forEach(b => { const p = b.dataset.entity === state.entity; b.setAttribute('aria-pressed', String(p)); if (p) on = b; });
    if (on) {
      const nav = $('#things'), l = on.offsetLeft - nav.offsetLeft, r = l + on.offsetWidth;
      if (l < nav.scrollLeft || r > nav.scrollLeft + nav.clientWidth) nav.scrollTo({ left: l - 40, behavior: reduceMotion ? 'auto' : 'smooth' });
    }
  }

  function renderLegend(vals) {
    const pos = vals.filter(v => v > 0);
    const lo = d3.min(pos), hi = d3.max(pos);
    const title = thingName(state.entity) + (state.bk ? ` (${bkLabel(state.bk)})` : '') + modeSuffix();
    setHtml($('#legend'), html`<p class="lt">${title}</p>${pos.length ? html`<div class="ramp"></div><div class="ends"><span>${fmtM(lo)}</span><span>${fmtM(hi)}</span></div>` : html`<p class="muted">No figures here yet.</p>`}<p class="keys"><span class="sw est"></span>Estimated<span class="sw none"></span>No figure</p>`);
    const el = $('#legend .ramp');
    if (el) el.style.background = `linear-gradient(90deg, ${[0, 0.25, 0.5, 0.75, 1].map(ramp).join(', ')})`;
  }

  function levelNoun(r) {
    if (r.level === 'admin1') return { 'iso:CA': 'Province or territory', 'iso:CN': 'Province' }[r.parent_id] || 'State';
    return { continent: 'Continent', country: 'Country', macro_group: 'Group', admin2: 'County', locality: 'City' }[r.level] || 'Place';
  }
  function childNoun(ids, pid) {
    const lv = R.get(ids[0])?.level;
    if (lv === 'admin1') return { 'iso:CA': 'province and territory', 'iso:CN': 'province' }[pid] || 'state';
    return { continent: 'continent', country: 'country', admin2: 'county', locality: 'city' }[lv] || 'place';
  }

  function renderPanel() {
    const r = R.get(state.place);
    const trail = lineage(r.id).slice(0, -1);
    setHtml($('#crumbs'), html`${trail.map((x, i) => html`${i ? html`<span aria-hidden="true">›</span>` : ''}<button type="button" data-place="${x.id}">${x.name}</button>`)}`);
    $('#place').textContent = r.name;
    $('#meta').textContent = r.id === 'earth' ? 'The whole planet' :
      `${levelNoun(r)} in ${R.get(r.parent_id)?.name || ''}${r.virtual ? ' · not in CountDB yet' : ''}`;
    renderHero(r); renderRank(); renderHere(r); renderSource(r); renderWanted(r);
  }

  function hint(r, e) {
    const kidsWith = childrenOf(r.id).filter(id => cell(id, e.id, state.bk));
    if (kidsWith.length) {
      const all = childrenOf(r.id);
      return html`<p class="hint">Counted in ${kidsWith.length} of its ${all.length} ${childNoun(all, r.id)}${all.length === 1 ? '' : 's'}, listed below.</p>`;
    }
    for (let p = R.get(r.parent_id); p; p = R.get(p.parent_id)) {
      const c = cell(p.id, e.id, state.bk);
      if (c) return html`<p class="hint">Nearest figure: <button type="button" data-place="${p.id}">${p.name}, ${cf.format(c.best.value)}</button></p>`;
    }
    return html`<p class="hint">Nobody has added this yet.</p>`;
  }

  function renderHero(r) {
    const el = $('#hero');
    if (state.entity === COVERAGE) {
      const k = coverage(r.id);
      setHtml(el, html`<p class="what">Things counted in ${r.name}</p><p class="big">${k.direct}<span> of ${things.length}</span></p><p class="sub">${k.est ? `${k.est} more estimated from another count's share. ` : ''}Pick any thing above or below to map it.</p>`);
      return;
    }
    const e = E.get(state.entity), c = cell(r.id, e.id, state.bk);
    const label = thingName(e.id) + (state.bk ? ` (${bkLabel(state.bk)})` : '');
    const bks = breakdownsFor(e.id, r.id);
    const toggles = html`<div class="seg" role="group" aria-label="Measure">${MODES.map(([m, t]) => html`<button type="button" data-mode="${m}" aria-pressed="${state.mode === m}"${modeOK(m) ? '' : html` disabled`}>${t}</button>`)}</div>${bks.length > 1 ? html`<div class="seg" role="group" aria-label="Breakdown">${bks.map(k => html`<button type="button" data-bk="${k}" aria-pressed="${state.bk === k}">${k ? bkLabel(k) : 'All'}</button>`)}</div>` : ''}`;
    if (!c) { setHtml(el, html`<p class="what">${label} in ${r.name}</p><p class="big none">No count yet</p>${hint(r, e)}${toggles}`); return; }
    const v = c.best.value, h = cell(r.id, 'human'), a = area(r.id), k = kind(c);
    const ratios = [];
    if (e.id !== 'human' && h?.best.value) ratios.push(`${sf.format((v / h.best.value) * 1000)} per 1,000 people`);
    if (a) ratios.push(`${sf.format(v / a)} per km²`);
    const parts = state.bk ? null : breakdownsFor(e.id, r.id).slice(1).map(bk => [bk, cell(r.id, e.id, bk)]).filter(x => x[1]);
    setHtml(el, html`<p class="what">${label} in ${r.name}</p>
      <p class="big">${nf.format(Math.round(v))}<span> ${unitName(e)}</span></p>
      <p class="sub">${v >= 1e4 ? `${lf.format(v)} · ` : ''}<span class="kind"><i class="dot ${k}"></i>${KIND[k]}</span> · ${METHOD[c.best.methodology.type] || c.best.methodology.type} · ${span(c.best.clocks.counted_at_start, c.best.clocks.counted_at_end)} · score ${Math.round(c.best.score.effective_score)}</p>
      ${ratios.length ? html`<p class="ratios">${ratios.join(' · ')}</p>` : ''}
      ${parts && parts.length ? html`<p class="sub">Includes ${parts.map(([bk, pc], i) => html`${i ? ', ' : ''}${bkLabel(bk).toLowerCase()} ${cf.format(pc.best.value)} (${sf.format((100 * pc.best.value) / v)}%)`)}</p>` : ''}
      ${c.has_conflict ? html`<p class="warn">${conflictText(c)}</p>` : ''}
      ${toggles}`);
  }

  function conflictText(c) {
    const key = JSON.stringify(c.breakdown || {});
    const k = B.conflicts.find(x => x.region_id === c.region_id && x.entity_id === c.entity_id && JSON.stringify(x.breakdown || {}) === key);
    return k ? `Sources disagree by ${Math.round(k.relative_divergence * 100)}%: ${k.values.map(v => nf.format(v)).join(' vs ')}.` : 'Sources disagree on this number.';
  }

  function renderRank() {
    const el = $('#rank'), ids = focus.ids;
    if (!ids.length) { setHtml(el, html``); return; }
    const pid = focus.parent, parent = R.get(pid);
    const rows = ids.map(id => ({ id, m: metrics.get(id) })).filter(x => x.m).sort((a, b) => b.m.v - a.m.v);
    const missing = ids.filter(id => !metrics.get(id)).map(id => R.get(id)).sort(byName);
    const max = rows[0]?.m.v || 1;
    const title = `${thingName(state.entity)}${state.bk ? ` (${bkLabel(state.bk).toLowerCase()})` : ''}${modeSuffix()} by ${childNoun(ids, pid)}${pid && pid !== 'earth' ? ` in ${parent.name}` : ''}`;
    const row = x => html`<li><button type="button" class="row${x.id === state.place ? ' sel' : ''}${x.m.est ? ' est' : ''}" data-place="${x.id}"><span class="n">${R.get(x.id).name}</span><span class="bar"><i data-w="${Math.max(1.5, (100 * x.m.v) / max).toFixed(1)}"></i></span><span class="v">${fmtM(x.m.v)}</span></button></li>`;
    const top = rows.slice(0, 12), rest = rows.slice(12);
    const groups = (groupsOf.get(pid) || []).map(g => R.get(g));
    setHtml(el, html`<h2>${title}</h2>
      ${rows.length ? html`<ol class="rank">${top.map(row)}</ol>${rest.length ? html`<details><summary>Show all ${rows.length}</summary><ol class="rank">${rest.map(row)}</ol></details>` : ''}` : html`<p class="muted">None of these places has a figure yet.</p>`}
      ${missing.length ? html`<details class="gaps"><summary>No figure yet for ${missing.length} ${missing.length === 1 ? 'place' : 'places'}</summary><p>${missing.map((m, i) => html`${i ? ', ' : ''}<button type="button" class="link" data-place="${m.id}">${m.name}</button>`)}</p></details>` : ''}
      ${groups.length ? html`<p class="groups">Groups:${groups.map(g => html` <button type="button" class="chip" data-place="${g.id}">${g.name}</button>`)}</p>` : ''}`);
  }

  function renderHere(r) {
    const el = $('#here');
    if (r.virtual) {
      setHtml(el, html`<h2>Nothing counted here yet</h2><p class="muted">${r.name} isn't in CountDB's list of places yet, so no count can be recorded for it. Adding the place is the first step.</p>`);
      return;
    }
    const fams = FAMILIES.map(([cat, label]) => ({ label, items: things.filter(e => e.category === cat).map(e => ({ e, c: cell(r.id, e.id) })).filter(x => x.c) })).filter(f => f.items.length);
    const none = things.filter(e => !cell(r.id, e.id));
    setHtml(el, html`<h2>Everything counted in ${r.name}</h2>
      ${fams.length ? html`<p class="key"><span><i class="dot counted"></i>Reported by a source</span><span><i class="dot calculated"></i>Calculated</span><span><i class="dot estimated"></i>Estimated</span></p>
      ${fams.map(f => html`<h3>${f.label}</h3><ul class="here">${f.items.map(x => html`<li><button type="button" data-entity="${x.e.id}" aria-pressed="${state.entity === x.e.id}"><i class="dot ${kind(x.c)}"></i><span class="n">${thingName(x.e.id)}</span><span class="v">${cf.format(x.c.best.value)}</span></button></li>`)}</ul>`)}` : html`<p class="muted">No counts here yet.</p>`}
      ${none.length && fams.length ? html`<details class="gaps"><summary>Not counted here yet: ${none.length} things</summary><p>${none.map(e => thingName(e.id)).join(', ')}</p></details>` : ''}`);
  }

  function renderSource(r) {
    const el = $('#source');
    const c = state.entity !== COVERAGE && cell(r.id, state.entity, state.bk);
    if (!c) { setHtml(el, html``); return; }
    const b = c.best, sc = b.score, src = b.citation && S.get(b.citation.source_id);
    const link = safeUrl(b.citation?.direct_url || src?.url);
    const u = b.uncertainty || {};
    const ranged = u.low != null && u.high != null && (u.high - u.low) / Math.max(1, b.value) > 0.01;
    const bars = [['Authority', sc.authority_pts, 30], ['Method', sc.methodology_pts, 30], ['Verifiable', sc.verifiability_pts, 15], ['Precision', sc.precision_pts, 10], ['Corroborated', sc.corroboration_pts, 15]];
    const older = (c.history || []).filter(o => o.id !== b.id);
    setHtml(el, html`<h2>Where this number comes from</h2>
      ${src ? html`<p class="src">${link ? html`<a href="${link}" target="_blank" rel="noopener noreferrer">${src.title}</a>` : src.title}<br><span class="muted">${src.publisher} · ${TIER[src.authority_tier] || src.authority_tier}${src.license ? ` · ${src.license}` : ''}</span></p>` : ''}
      ${b.citation?.verbatim_excerpt ? html`<blockquote>“${b.citation.verbatim_excerpt}”</blockquote>` : ''}
      <dl class="facts">
        ${b.citation?.locator ? html`<dt>Found in</dt><dd>${b.citation.locator}</dd>` : ''}
        <dt>How</dt><dd>${b.methodology.how_summary || B.policy.methodology_types[b.methodology.type]?.label || b.methodology.type}</dd>
        ${b.methodology.coverage_notes ? html`<dt>Notes</dt><dd>${b.methodology.coverage_notes}</dd>` : ''}
        ${b.lineage?.formula ? html`<dt>Formula</dt><dd><code>${b.lineage.formula}</code></dd>` : ''}
        ${ranged ? html`<dt>Range</dt><dd>${nf.format(Math.round(u.low))} to ${nf.format(Math.round(u.high))}</dd>` : ''}
        <dt>Counted</dt><dd>${span(b.clocks.counted_at_start, b.clocks.counted_at_end)}</dd>
        <dt>Published</dt><dd>${day(b.clocks.reported_at)}</dd>
        <dt>Logged</dt><dd>${day(b.clocks.discovered_at)}${b._contributor?.actor_id ? ` by ${b._contributor.actor_id}` : ''}</dd>
      </dl>
      <div class="score"><p><b>${Math.round(sc.effective_score)}</b> of 100 quality score${sc.inference_discount < 1 ? html` <span class="muted">after a ${Math.round((1 - sc.inference_discount) * 100)}% cut for being estimated</span>` : ''}</p>
      <ul>${bars.map(([n, v, mx]) => html`<li><span>${n}</span><span class="bar"><i data-w="${Math.min(100, (100 * v) / mx).toFixed(0)}"></i></span><span class="v">${Math.round(v * 10) / 10}/${mx}</span></li>`)}</ul></div>
      ${older.length ? html`<h3>Earlier counts</h3><ul class="hist">${older.map(o => html`<li>${nf.format(o.value)} · ${span(o.clocks?.counted_at_start, o.clocks?.counted_at_end)}${o.citation && S.get(o.citation.source_id) ? ` · ${S.get(o.citation.source_id).publisher}` : ''}</li>`)}</ul>` : ''}`);
  }

  function renderWanted(r) {
    const t = B.frontier.tasks.filter(x => x.region_id === r.id).slice(0, 3);
    setHtml($('#wanted'), t.length ? html`<h2>Wanted next here</h2><ul class="wanted">${t.map(x => html`<li>${x.reason}</li>`)}</ul>` : html``);
  }

  // ---------- Search (entity matching mirrors countdb/embed.py) ----------
  const conceptAxes = B.embeddings.concept_axes;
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
  function embedQuery(text) {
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
    const qVec = embedQuery(q), qTokens = new Set(normalizeTokens(q)), qLow = q.trim().toLowerCase(), out = {};
    for (const rec of B.embeddings.entities) {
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

  const qEl = $('#q'), resEl = $('#results');
  function closeResults() { resEl.hidden = true; }
  function renderResults() {
    const q = qEl.value.trim(), lq = q.toLowerCase();
    if (!q) { closeResults(); return; }
    const rank = r => (r.name.toLowerCase().startsWith(lq) ? 0 : 1) + (r.virtual ? 2 : 0);
    const places = [...R.values()].filter(r => r.name.toLowerCase().includes(lq) || (r.aliases || []).some(a => String(a).toLowerCase().includes(lq)) || (r.iso_code || '').toLowerCase() === lq)
      .sort((a, b) => rank(a) - rank(b) || a.name.length - b.name.length).slice(0, 6);
    const sc = semanticScores(q);
    const found = things.filter(e => sc[e.id] || thingName(e.id).toLowerCase().includes(lq)).sort((a, b) => (sc[b.id] || 0) - (sc[a.id] || 0)).slice(0, 5);
    setHtml(resEl, html`${found.length ? html`<p>Things</p>${found.map(e => html`<button type="button" data-entity="${e.id}">${thingName(e.id)}<small>${nCells.get(e.id)} places</small></button>`)}` : ''}${places.length ? html`<p>Places</p>${places.map(r => html`<button type="button" data-place="${r.id}">${r.name}<small>${r.id === 'earth' ? 'Planet' : levelNoun(r)}</small></button>`)}` : ''}${found.length || places.length ? '' : html`<p>Nothing matches “${q}”.</p>`}`);
    resEl.hidden = false;
  }
  qEl.addEventListener('input', renderResults);
  qEl.addEventListener('focus', () => { if (qEl.value.trim()) renderResults(); });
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

  // ---------- Actions ----------
  function writeHash() {
    const h = `#${slug(state.place)}--${slug(state.entity)}`;
    if (location.hash !== h) location.hash = h;
  }
  function select(id) {
    if (!R.has(id)) return;
    state.place = id; state.hover = null; tip.hidden = true;
    if (!modeOK(state.mode)) state.mode = 'total';
    refresh();
    touched();
    flyTo(targetFor(id));
    writeHash();
    $('#panel').scrollTop = 0;
  }
  function setThing(id) {
    state.entity = id; state.bk = '';
    if (!modeOK(state.mode)) state.mode = 'total';
    refresh();
    writeHash();
  }
  document.addEventListener('click', e => {
    const b = e.target.closest('button');
    if (!b || b.disabled) return;
    const inResults = !!b.closest('#results');
    if (b.dataset.place) select(b.dataset.place);
    else if (b.dataset.entity) setThing(b.dataset.entity);
    else if (b.dataset.mode) { state.mode = b.dataset.mode; refresh(); }
    else if (b.dataset.bk !== undefined) { state.bk = b.dataset.bk; refresh(); }
    if (inResults) { qEl.value = ''; closeResults(); }
  });
  const panel = $('#panel');
  panel.addEventListener('pointerover', e => {
    const id = e.target.closest('.row')?.dataset.place || null;
    if (id !== state.hover) { state.hover = id; requestDraw(); }
  });
  panel.addEventListener('pointerleave', () => { if (state.hover) { state.hover = null; requestDraw(); } });

  function applyHash(first) {
    const [p, t] = decodeURIComponent(location.hash.slice(1)).split('--');
    const place = bySlug.get(p), thing = bySlug.get(t);
    let changed = false;
    if (thing && thing !== state.entity) { state.entity = thing; state.bk = ''; state.mode = 'total'; changed = true; }
    if (place && R.has(place) && place !== state.place) { state.place = place; refresh(); flyTo(targetFor(place)); return; }
    if (changed || first) refresh();
  }
  window.addEventListener('hashchange', () => applyHash(false));

  // ---------- Go ----------
  new ResizeObserver(resize).observe(canvas.parentElement);
  resize();
  renderThings();
  loadEl.remove();
  applyHash(true);
  requestDraw();
}
}
