(async function () {
  const res = await fetch("data/bundle.json");
  const bundle = await res.json();

  const regionsById = Object.fromEntries(bundle.regions.map(r => [r.id, r]));
  const entitiesById = Object.fromEntries(bundle.entities.map(e => [e.id, e]));
  const sourcesById = Object.fromEntries(bundle.sources.map(s => [s.id, s]));
  const embByEntity = Object.fromEntries(bundle.embeddings.entities.map(e => [e.entity_id, e]));
  const conceptAxes = bundle.embeddings.concept_axes;

  // Everything in the bundle comes from contributed changesets, so it is text, never markup.
  // html`...` escapes every interpolated value unless that value is itself html`...` output,
  // and setHtml() only accepts html`...` output, so an unescaped string can't slip through.
  const ESCAPES = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
  class SafeHtml {
    constructor(s) { this.s = s; }
  }
  function esc(v) {
    return String(v ?? "").replace(/[&<>"']/g, ch => ESCAPES[ch]);
  }
  function interp(v) {
    if (v instanceof SafeHtml) return v.s;
    if (Array.isArray(v)) return v.map(interp).join("");
    return esc(v);
  }
  function html(strings, ...vals) {
    let out = strings[0];
    vals.forEach((v, i) => { out += interp(v) + strings[i + 1]; });
    return new SafeHtml(out);
  }
  function setHtml(el, fragment) {
    if (!(fragment instanceof SafeHtml)) throw new TypeError("setHtml expects html`...` output");
    el.innerHTML = fragment.s;
  }
  // Only http(s) links are rendered; javascript:, data: or malformed URLs get no link.
  function safeUrl(u) {
    try {
      const url = new URL(String(u));
      return url.protocol === "http:" || url.protocol === "https:" ? url.href : null;
    } catch {
      return null;
    }
  }

  const summary = bundle.reconciled.summary;
  setHtml(document.getElementById("stats-bar"), html`
    <div class="stat-pill">Reconciled Cells: <strong>${summary.total_reconciled_cells}</strong></div>
    <div class="stat-pill">Direct: <strong>${summary.direct_cells}</strong></div>
    <div class="stat-pill">Inferred: <strong>${summary.inferred_cells}</strong></div>
    <div class="stat-pill">Conflicts: <strong>${summary.conflicts_detected}</strong></div>
  `);

  if (bundle.conflicts.length > 0) {
    const cb = document.getElementById("conflicts-banner");
    cb.classList.remove("hidden");
    setHtml(cb, html`<strong>Active Reconciliation Conflicts (${bundle.conflicts.length}):</strong> ${
      bundle.conflicts.map(c => c.summary).join(" | ")}`);
  }

  // Populate dropdowns
  const fRegion = document.getElementById("f-region");
  bundle.regions.forEach(r => {
    const opt = document.createElement("option");
    opt.value = r.id;
    opt.textContent = `${r.name} (${r.id})`;
    fRegion.appendChild(opt);
  });

  const fEntity = document.getElementById("f-entity");
  bundle.entities.forEach(e => {
    const opt = document.createElement("option");
    opt.value = e.id;
    opt.textContent = `${e.name} (${e.id})`;
    fEntity.appendChild(opt);
  });

  const fMethod = document.getElementById("f-method");
  Object.entries(bundle.policy.methodology_types).forEach(([k, v]) => {
    const opt = document.createElement("option");
    opt.value = k;
    opt.textContent = `${v.label} (${k})`;
    fMethod.appendChild(opt);
  });

  // Render top frontier tasks
  setHtml(document.getElementById("frontier-list"), html`${bundle.frontier.tasks.slice(0, 6).map(t => html`
    <div class="frontier-item">
      <div><strong>P${t.phase} · ${t.task_type}</strong> (${t.priority_score})</div>
      <div class="muted">${t.reason}</div>
    </div>
  `)}`);

  // Client-side 128-dim query embedding matching countdb/embed.py
  function fnv1a(str) {
    let h = 0x811c9dc5;
    for (let i = 0; i < str.length; i++) {
      h ^= str.charCodeAt(i);
      h = Math.imul(h, 0x01000193) >>> 0;
    }
    return h >>> 0;
  }

  function normalizeTokens(text) {
    const raw = text.toLowerCase().replace(/[_.]/g, " ").match(/[a-z0-9]+/g) || [];
    const out = [];
    for (const tok of raw) {
      out.push(tok);
      if (tok.length > 4 && tok.endsWith("ies")) out.push(tok.slice(0, -3) + "y");
      else if (tok.length > 4 && tok.endsWith("es")) out.push(tok.slice(0, -2));
      else if (tok.length > 3 && tok.endsWith("s") && !tok.endsWith("ss")) out.push(tok.slice(0, -1));
    }
    return out;
  }

  function embedQuery(text) {
    const vec = new Array(128).fill(0);
    const tokens = normalizeTokens(text);
    const tokenSet = new Set(tokens);
    conceptAxes.forEach(ax => {
      let hits = 0;
      for (const kw of ax.keywords) {
        if (tokenSet.has(kw)) hits += 1;
        else {
          for (const t of tokenSet) {
            // MIN_PREFIX_LEN = 4 on both sides, as in countdb/embed.py
            if (kw.length >= 4 && t.length >= 4 && (t.startsWith(kw) || kw.startsWith(t))) { hits += 0.5; break; }
          }
        }
      }
      if (hits > 0) vec[ax.index] = Math.min(2.5, 1 + Math.log1p(hits)) * 1.6;
    });
    const feats = [];
    tokens.forEach(tok => {
      feats.push([`w:${tok}`, 1.2]);
      if (tok.length >= 3) {
        const p = `^${tok}$`;
        for (let i = 0; i < p.length - 2; i++) feats.push([`c:${p.slice(i, i + 3)}`, 0.35]);
      }
    });
    for (let i = 0; i < tokens.length - 1; i++) feats.push([`b:${tokens[i]}_${tokens[i + 1]}`, 0.8]);
    feats.forEach(([f, w]) => {
      const h = fnv1a(f);
      const slot = 32 + (h % 96);
      const sign = ((h >>> 16) & 1) === 0 ? 1 : -1;
      vec[slot] += sign * w;
    });
    const norm = Math.sqrt(vec.reduce((acc, v) => acc + v * v, 0));
    return norm > 1e-12 ? vec.map(v => Math.round((v / norm) * 1e6) / 1e6) : vec;
  }

  // Hybrid match score per entity, mirroring search_entities() in countdb/embed.py
  // and the 0.22 cut-off used by `countdb query --search`.
  function semanticScores(q, minScore = 0.22) {
    const qVec = embedQuery(q);
    const qTokens = new Set(normalizeTokens(q));
    const qLow = q.trim().toLowerCase();
    const out = {};
    for (const rec of bundle.embeddings.entities) {
      const sim = qVec.reduce((acc, v, i) => acc + v * rec.vector[i], 0);
      const docTokens = new Set(normalizeTokens(
        `${rec.entity_id} ${rec.name} ${rec.aliases.join(" ")} ${rec.breakdowns.join(" ")}`
      ));
      let shared = 0;
      for (const t of qTokens) if (docTokens.has(t)) shared += 1;
      const overlap = shared / Math.max(1, qTokens.size);
      const exactBonus =
        qLow === rec.entity_id.toLowerCase() || rec.aliases.some(a => a.toLowerCase() === qLow) ? 0.2 : 0;
      const hybrid = Math.min(1, Math.max(0, 0.72 * sim + 0.28 * overlap + exactBonus));
      const rounded = Math.round(hybrid * 1e4) / 1e4;
      if (rounded >= minScore) out[rec.entity_id] = rounded;
    }
    return out;
  }

  function descendantsOf(rootId) {
    const out = new Set([rootId]);
    let added = true;
    while (added) {
      added = false;
      for (const r of bundle.regions) {
        if (r.parent_id && out.has(r.parent_id) && !out.has(r.id)) {
          out.add(r.id);
          added = true;
        }
      }
    }
    return out;
  }

  function inspectCell(cell) {
    const b = cell.best;
    const sc = b.score;
    const src = b.citation ? sourcesById[b.citation.source_id] : null;
    const bStr = Object.keys(cell.breakdown).length
      ? JSON.stringify(cell.breakdown)
      : "Total (all units)";
    const link = src ? safeUrl(src.url) : null;

    setHtml(document.getElementById("inspector"), html`
      <h2>Provenance &amp; Lineage</h2>
      <div class="kv"><strong>Region:</strong> ${cell.region_name} (${cell.region_id})</div>
      <div class="kv"><strong>Entity:</strong> ${cell.entity_name} (${cell.entity_id})</div>
      <div class="kv"><strong>Slice:</strong> ${bStr}</div>
      <div class="kv"><strong>Value:</strong> ${b.value.toLocaleString()} ${cell.unit}
        <span class="muted">[${b.uncertainty.low.toLocaleString()} – ${b.uncertainty.high.toLocaleString()}]</span>
      </div>
      <h3>Three Clocks</h3>
      <div class="kv"><strong>Counted:</strong> ${b.clocks.counted_at_start} → ${b.clocks.counted_at_end}</div>
      <div class="kv"><strong>Reported:</strong> ${b.clocks.reported_at}</div>
      <div class="kv"><strong>Discovered:</strong> ${b.clocks.discovered_at}</div>
      <h3>How (${b.methodology.type})</h3>
      <p class="muted">${b.methodology.how_summary}</p>
      ${b.lineage ? html`
        <h3>Inference Lineage</h3>
        <div class="kv"><strong>Operation:</strong> ${b.lineage.operation}</div>
        <blockquote>${b.lineage.formula}</blockquote>
      ` : ""}
      ${src ? html`
        <h3>Primary / Cited Source</h3>
        <div class="kv"><strong>Publisher:</strong> ${src.publisher}</div>
        <div class="kv"><strong>Tier:</strong> ${src.authority_tier} (${src.is_primary ? "Primary" : "Secondary"})</div>
        <div class="kv"><strong>Locator:</strong> ${b.citation.locator}</div>
        <blockquote>"${b.citation.verbatim_excerpt}"</blockquote>
        ${link ? html`<div class="kv"><a href="${link}" target="_blank" rel="noopener" style="color:var(--accent)">Open Source URL ↗</a></div>` : ""}
      ` : ""}
      <h3>5-Factor Score (${sc.effective_score} / 100)</h3>
      <div class="kv">Authority: ${sc.authority_pts}/30 · Rigor: ${sc.methodology_pts}/30 · Verifiability: ${sc.verifiability_pts}/15</div>
      <div class="kv">Precision: ${sc.precision_pts}/10 · Corroboration: ${sc.corroboration_pts}/15 (${sc.corroboration_status})</div>
      <div class="kv">Intrinsic: ${sc.intrinsic_score} · Freshness: ×${sc.freshness_factor} (${sc.age_days}d old)</div>
    `);
  }

  function render() {
    const q = document.getElementById("f-search").value.trim();
    const regionVal = fRegion.value;
    const incDesc = document.getElementById("f-descendants").checked;
    const entityVal = fEntity.value;
    const methodVal = fMethod.value;
    const minScore = Number(document.getElementById("f-score").value);
    const incInferred = document.getElementById("f-inferred").checked;
    const totalsOnly = document.getElementById("f-totals").checked;
    const conflictsOnly = document.getElementById("f-conflicts").checked;

    document.getElementById("f-score-val").textContent = String(minScore);

    const allowedRegions = regionVal
      ? (incDesc ? descendantsOf(regionVal) : new Set([regionVal]))
      : null;

    const semMap = q ? semanticScores(q) : null;

    const rows = bundle.reconciled.cells.filter(c => {
      const b = c.best;
      if (allowedRegions && !allowedRegions.has(c.region_id)) return false;
      if (entityVal && c.entity_id !== entityVal) return false;
      if (semMap && !(c.entity_id in semMap)) return false;
      if (methodVal && b.methodology.type !== methodVal) return false;
      if (b.score.effective_score < minScore) return false;
      if (!incInferred && b.is_inferred) return false;
      if (totalsOnly && Object.keys(c.breakdown).length > 0) return false;
      if (conflictsOnly && !c.has_conflict) return false;
      return true;
    });

    // Same order as `countdb query --search`: match score, then effective score.
    rows.sort((a, b) => {
      if (semMap) {
        const diff = (semMap[b.entity_id] || 0) - (semMap[a.entity_id] || 0);
        if (diff !== 0) return diff;
      }
      return b.best.score.effective_score - a.best.score.effective_score;
    });

    document.getElementById("results-meta").textContent =
      `Showing ${rows.length} of ${bundle.reconciled.cells.length} reconciled cells (as of ${bundle.reconciled.as_of})`;

    const tbody = document.getElementById("counts-body");
    tbody.replaceChildren();
    rows.forEach(c => {
      const b = c.best;
      const bEntries = Object.entries(c.breakdown);
      const bLabel = bEntries.length ? bEntries.map(([k, v]) => `${k}=${v}`).join(", ") : "total";
      const tr = document.createElement("tr");
      setHtml(tr, html`
        <td><strong>${c.region_name}</strong><div class="muted">${c.region_id}</div></td>
        <td><strong>${c.entity_name}</strong><div class="muted">${c.entity_id} · ${bLabel}</div></td>
        <td class="num"><strong>${b.value.toLocaleString()}</strong><div class="muted">${c.unit}</div></td>
        <td>
          <span class="badge ${b.is_inferred ? "inferred" : "direct"}">${b.methodology.type}</span>
          ${c.has_conflict ? html`<span class="badge conflict">conflict</span>` : ""}
        </td>
        <td>
          <div>C: ${b.clocks.counted_at_end}</div>
          <div class="muted">R: ${b.clocks.reported_at} · D: ${b.clocks.discovered_at}</div>
        </td>
        <td class="num"><strong>${b.score.effective_score.toFixed(1)}</strong></td>
      `);
      tr.addEventListener("click", () => inspectCell(c));
      tbody.appendChild(tr);
    });

    if (rows.length > 0) inspectCell(rows[0]);
  }

  ["f-search", "f-region", "f-descendants", "f-entity", "f-method", "f-score", "f-inferred", "f-totals", "f-conflicts"]
    .forEach(id => document.getElementById(id).addEventListener("input", render));

  render();
})();
