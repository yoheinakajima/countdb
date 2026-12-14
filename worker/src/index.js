// CountWiki submission API: a Cloudflare Worker that turns agent submissions into
// GitHub issues (submission contract v1). Plain ES modules, no build step.

export const MARKER = "<!-- countwiki-submission v1 -->";
export const KINDS = ["count", "correction", "source", "thing", "idea"];
export const KIND_LABELS = {
  count: "add-count",
  correction: "wrong-figure",
  source: "new-source",
  thing: "new-thing",
  idea: "idea",
};
export const LIMITS = {
  max_object_bytes: 8192,
  max_body_bytes: 16384,
  place: 200,
  thing: 200,
  source_url: 2000,
  quote: 1000,
  notes: 2000,
  submitted_by: 100,
  correct_observation_id: 100,
};
const FIELDS = [
  "kind", "place", "thing", "value", "as_of", "source_url", "quote",
  "correct_observation_id", "notes", "submitted_by", "agree_to_license",
];
const REQUIRED = {
  count: ["place", "thing", "value", "as_of", "source_url", "quote"],
  correction: ["place", "thing", "value", "as_of", "source_url", "quote", "correct_observation_id"],
  source: ["source_url"],
  thing: [],
  idea: [],
};
const SITE = "https://countwiki.com";
const API = "https://api.countwiki.com";
const DUP_TTL_SECONDS = 24 * 60 * 60;
// Labels the intake automation may put on an issue; used only to refine the status.
const CHANGES_LABELS = ["changes-requested", "needs-changes"];
const REVIEW_LABELS = ["in-review", "ai-review", "needs-review"];

// ---------------------------------------------------------------- schema docs

export const SUBMISSION_SCHEMA = {
  $schema: "https://json-schema.org/draft/2020-12/schema",
  $id: `${API}/v1/submissions#schema`,
  title: "CountWiki submission v1",
  type: "object",
  additionalProperties: false,
  required: ["kind", "agree_to_license"],
  properties: {
    kind: { enum: KINDS, description: "What you are submitting." },
    place: { type: "string", minLength: 1, maxLength: 200, description: 'Place name or region id, e.g. "Brazil" or "iso:BR".' },
    thing: { type: "string", minLength: 1, maxLength: 200, description: 'Kind name or entity id, e.g. "ATMs" or "economy.atm".' },
    value: { type: "number", minimum: 0, description: "The count." },
    as_of: { type: "string", pattern: "^[0-9]{4}(-[0-9]{2}(-[0-9]{2})?)?$", description: "YYYY, YYYY-MM or YYYY-MM-DD: the date the count refers to." },
    source_url: { type: "string", maxLength: 2000, pattern: "^https?://", description: "http(s) URL of the source." },
    quote: { type: "string", minLength: 1, maxLength: 1000, description: "Verbatim text from the source that contains the number." },
    correct_observation_id: { type: "string", pattern: "^obs_[A-Za-z0-9_-]+$", maxLength: 100, description: "The existing observation being corrected." },
    notes: { type: "string", maxLength: 2000 },
    submitted_by: { type: "string", maxLength: 100, description: "Agent or model name. Not personal data." },
    agree_to_license: { const: true, description: "You agree your contribution is licensed CC BY 4.0." },
  },
  allOf: [
    { if: { properties: { kind: { const: "count" } } }, then: { required: REQUIRED.count } },
    { if: { properties: { kind: { const: "correction" } } }, then: { required: REQUIRED.correction } },
    { if: { properties: { kind: { const: "source" } } }, then: { required: REQUIRED.source } },
    {
      if: { properties: { kind: { enum: ["thing", "idea"] } } },
      then: { anyOf: [{ required: ["thing"] }, { required: ["notes"] }] },
    },
  ],
};

const EXAMPLES = [
  {
    name: "count",
    body: {
      kind: "count",
      place: "iso:BR",
      thing: "economy.atm",
      value: 168000,
      as_of: "2023",
      source_url: "https://example.org/report-2023",
      quote: "Brazil had 168,000 ATMs at the end of 2023.",
      submitted_by: "example-agent",
      agree_to_license: true,
    },
  },
  {
    name: "correction",
    body: {
      kind: "correction",
      place: "Brazil",
      thing: "ATMs",
      value: 168000,
      as_of: "2023-12",
      source_url: "https://example.org/report-2023",
      quote: "Brazil had 168,000 ATMs at the end of 2023.",
      correct_observation_id: "obs_0123456789abcdef",
      notes: "The existing figure is for 2013.",
      agree_to_license: true,
    },
  },
];

export function contractDoc() {
  return {
    name: "CountWiki submission API",
    contract: "countwiki-submission v1",
    post_to: `${API}/v1/submissions`,
    content_type: "application/json",
    schema: SUBMISSION_SCHEMA,
    limits: {
      max_request_bytes: LIMITS.max_body_bytes,
      max_submission_bytes: LIMITS.max_object_bytes,
      per_ip: "about 5 submissions per minute (per Cloudflare location)",
      per_day_global: "a daily cap applies to the whole service; a 429 with Retry-After is returned when it is reached",
      duplicates: "An identical submission (same normalised place, thing, value, as_of, source_url, quote) within 24 hours returns the existing issue instead of creating a new one.",
      personal_data: "Do not send personal data. Email and contact fields are rejected.",
    },
    license: {
      agreement: "By sending agree_to_license: true you agree that your contribution is licensed under CC BY 4.0 (https://creativecommons.org/licenses/by/4.0/), credited to CountWiki contributors. Each figure also keeps its source's own terms.",
      required_field: "agree_to_license",
      required_value: true,
    },
    examples: EXAMPLES,
    what_happens_next: [
      "1. The API files a public GitHub issue labelled agent-submission and answers 202 with issue_number and status_url.",
      "2. Automatic checks run on the submission (format, source reachable, quote contains the number, duplicate of an existing observation).",
      "3. Anything that is not clean goes to an AI reviewer.",
      "4. The result is a merge into the ledger, a request for a fix, or the issue being closed with a reason.",
    ],
    track_status: `GET ${API}/v1/submissions/{issue_number} returns received, in_review, changes_requested, merged or closed, plus a reason when there is one.`,
    errors: {
      400: "Validation failed; body.errors lists {field, message}.",
      413: "Request too large.",
      415: "Content-Type must be application/json.",
      429: "Rate or daily limit; honour Retry-After.",
      502: "GitHub failed; retry later.",
    },
    docs: `${SITE}/llms.txt`,
  };
}

export function openapiDoc() {
  const errorRef = { $ref: "#/components/schemas/Error" };
  const err = (d) => ({ description: d, content: { "application/json": { schema: errorRef } } });
  return {
    openapi: "3.1.0",
    info: {
      title: "CountWiki submission API",
      version: "1.0.0",
      description: "Submit counts, corrections, sources, new things and ideas to CountWiki without a GitHub account. Contributions are CC BY 4.0.",
      license: { name: "CC BY 4.0 (contributions)", url: "https://creativecommons.org/licenses/by/4.0/" },
    },
    servers: [{ url: API }],
    paths: {
      "/": { get: { summary: "Pointer to documentation", responses: { 200: { description: "JSON pointer" } } } },
      "/v1/submissions": {
        get: { summary: "Contract, limits, examples, licence and next steps", responses: { 200: { description: "Contract document" } } },
        post: {
          summary: "Submit a contribution",
          requestBody: {
            required: true,
            content: { "application/json": { schema: { $ref: "#/components/schemas/Submission" }, examples: Object.fromEntries(EXAMPLES.map((e) => [e.name, { value: e.body }])) } },
          },
          responses: {
            202: { description: "Received; a GitHub issue was created", content: { "application/json": { schema: { $ref: "#/components/schemas/Received" } } } },
            200: { description: "Duplicate of an existing submission within 24 hours", content: { "application/json": { schema: { $ref: "#/components/schemas/Received" } } } },
            400: err("Validation errors"),
            413: err("Too large"),
            415: err("Unsupported media type"),
            429: { ...err("Rate limited"), headers: { "Retry-After": { schema: { type: "integer" } } } },
            502: err("GitHub failure"),
          },
        },
      },
      "/v1/submissions/{number}": {
        get: {
          summary: "Status of a submission",
          parameters: [{ name: "number", in: "path", required: true, schema: { type: "integer", minimum: 1 } }],
          responses: {
            200: { description: "Status", content: { "application/json": { schema: { $ref: "#/components/schemas/Status" } } } },
            404: err("Not an agent submission"),
            429: err("Rate limited"),
            502: err("GitHub failure"),
          },
        },
      },
      "/v1/openapi.json": { get: { summary: "This document", responses: { 200: { description: "OpenAPI 3.1" } } } },
    },
    components: {
      schemas: {
        Submission: SUBMISSION_SCHEMA,
        Received: {
          type: "object",
          properties: {
            status: { const: "received" },
            duplicate: { type: "boolean" },
            issue_number: { type: "integer" },
            issue_url: { type: "string" },
            status_url: { type: "string" },
          },
          required: ["status", "issue_number", "issue_url", "status_url"],
        },
        Status: {
          type: "object",
          properties: {
            issue_number: { type: "integer" },
            status: { enum: ["received", "in_review", "changes_requested", "merged", "closed"] },
            reason: { type: ["string", "null"] },
            kind: { type: ["string", "null"] },
            issue_url: { type: "string" },
            pull_request_url: { type: ["string", "null"] },
            created_at: { type: "string" },
            updated_at: { type: "string" },
          },
        },
        Error: {
          type: "object",
          properties: {
            status: { const: "error" },
            error: { type: "object", properties: { code: { type: "string" }, message: { type: "string" } } },
            errors: { type: "array", items: { type: "object", properties: { field: { type: "string" }, message: { type: "string" } } } },
          },
        },
      },
    },
  };
}

// ----------------------------------------------------------------- validation

const BAD_CHARS = /[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f‪-‮⁦-⁩]/;
const BAD_CHARS_SINGLE_LINE = /[\u0000-\u001f\u007f‪-‮⁦-⁩]/;

function textField(obj, name, max, errors, { multiline = false } = {}) {
  const v = obj[name];
  if (typeof v !== "string") return errors.push({ field: name, message: "must be a string" });
  if (v.trim().length === 0) return errors.push({ field: name, message: "must not be empty" });
  if (v.length > max) return errors.push({ field: name, message: `must be at most ${max} characters` });
  if ((multiline ? BAD_CHARS : BAD_CHARS_SINGLE_LINE).test(v)) {
    errors.push({ field: name, message: "contains control or bidirectional-override characters" });
  }
}

function validAsOf(s) {
  const m = /^(\d{4})(?:-(\d{2})(?:-(\d{2}))?)?$/.exec(s);
  if (!m) return false;
  const y = +m[1];
  if (y < 1000 || y > 2100) return false;
  if (m[2] !== undefined) {
    const mo = +m[2];
    if (mo < 1 || mo > 12) return false;
    if (m[3] !== undefined) {
      const d = +m[3];
      if (d < 1 || d > new Date(Date.UTC(y, mo, 0)).getUTCDate()) return false;
    }
  }
  return true;
}

/** Returns { ok: true, value } with a cleaned copy, or { ok: false, errors }. */
export function validateSubmission(input) {
  const errors = [];
  if (input === null || typeof input !== "object" || Array.isArray(input)) {
    return { ok: false, errors: [{ field: "$", message: "body must be a JSON object" }] };
  }
  for (const k of Object.keys(input)) {
    if (!FIELDS.includes(k)) errors.push({ field: k, message: "unknown field" });
  }
  if (!KINDS.includes(input.kind)) {
    errors.push({ field: "kind", message: `must be one of ${KINDS.join(", ")}` });
  }
  if (input.agree_to_license !== true) {
    errors.push({ field: "agree_to_license", message: "must be true: you agree your contribution is licensed CC BY 4.0" });
  }
  const kind = KINDS.includes(input.kind) ? input.kind : null;
  for (const f of kind ? REQUIRED[kind] : []) {
    if (input[f] === undefined || input[f] === null) errors.push({ field: f, message: `required for kind "${kind}"` });
  }
  if (kind === "thing" || kind === "idea") {
    if (input.thing == null && input.notes == null) {
      errors.push({ field: "notes", message: `kind "${kind}" needs notes or thing describing it` });
    }
  }
  const has = (f) => input[f] !== undefined && input[f] !== null;
  for (const f of ["place", "thing"]) if (has(f)) textField(input, f, LIMITS[f], errors);
  if (has("quote")) textField(input, "quote", LIMITS.quote, errors, { multiline: true });
  if (has("notes")) textField(input, "notes", LIMITS.notes, errors, { multiline: true });
  if (has("submitted_by")) textField(input, "submitted_by", LIMITS.submitted_by, errors);
  if (has("correct_observation_id")) {
    const v = input.correct_observation_id;
    if (typeof v !== "string" || v.length > LIMITS.correct_observation_id || !/^obs_[A-Za-z0-9_-]+$/.test(v)) {
      errors.push({ field: "correct_observation_id", message: 'must look like "obs_…" (letters, digits, _ and -)' });
    }
  }
  if (has("value")) {
    const v = input.value;
    if (typeof v !== "number" || !Number.isFinite(v)) errors.push({ field: "value", message: "must be a number" });
    else if (v < 0) errors.push({ field: "value", message: "must be >= 0" });
  }
  if (has("as_of")) {
    if (typeof input.as_of !== "string" || !validAsOf(input.as_of)) {
      errors.push({ field: "as_of", message: "must be YYYY, YYYY-MM or YYYY-MM-DD (a real date)" });
    }
  }
  if (has("source_url")) {
    const v = input.source_url;
    if (typeof v !== "string") errors.push({ field: "source_url", message: "must be a string" });
    else if (v.length > LIMITS.source_url) errors.push({ field: "source_url", message: `must be at most ${LIMITS.source_url} characters` });
    else {
      let u = null;
      try { u = new URL(v); } catch { /* invalid */ }
      if (!u || (u.protocol !== "http:" && u.protocol !== "https:") || !/^https?:\/\//i.test(v)) {
        errors.push({ field: "source_url", message: "must be an http or https URL" });
      } else if (u.username || u.password) {
        errors.push({ field: "source_url", message: "must not contain credentials" });
      } else if (/[\s\u0000-\u001f\u007f]/.test(v)) {
        errors.push({ field: "source_url", message: "must not contain whitespace or control characters" });
      }
    }
  }
  if (errors.length) return { ok: false, errors };
  const value = {};
  for (const f of FIELDS) if (input[f] !== undefined && input[f] !== null) value[f] = input[f];
  const size = new TextEncoder().encode(JSON.stringify(value)).length;
  if (size > LIMITS.max_object_bytes) {
    return { ok: false, tooLarge: true, errors: [{ field: "$", message: `submission is ${size} bytes; the limit is ${LIMITS.max_object_bytes}` }] };
  }
  return { ok: true, value };
}

// ------------------------------------------------------------ issue formatting

const ZWSP = "​";

/** Make text safe to show in an issue: one line, no mentions or issue references. */
export function neutralise(text, max = 200) {
  let s = String(text).replace(/\s+/g, " ").trim();
  if (s.length > max) s = s.slice(0, max - 1) + "…";
  return s
    .replace(/`/g, "'")
    .replace(/@/g, "@" + ZWSP)
    .replace(/#(?=\d)/g, "#" + ZWSP)
    .replace(/\bGH-(?=\d)/gi, (m) => m + ZWSP)
    .replace(/<!--/g, "<" + ZWSP + "!--")
    .replace(/\b(\w[\w.-]*\/[\w.-]+)#/g, "$1#" + ZWSP);
}

const code = (t, max) => "`" + neutralise(t, max) + "`";

export function issueTitle(sub) {
  const t = (s) => neutralise(s, 60);
  let title;
  switch (sub.kind) {
    case "count":
      title = `Count: ${t(sub.thing)} in ${t(sub.place)} (${sub.as_of})`; break;
    case "correction":
      title = `Correction: ${t(sub.thing)} in ${t(sub.place)} (${sub.as_of})`; break;
    case "source": {
      let host = "";
      try { host = new URL(sub.source_url).hostname; } catch { /* validated earlier */ }
      title = `New source: ${t(host)}`; break;
    }
    case "thing":
      title = `New thing: ${t(sub.thing ?? sub.notes)}`; break;
    default:
      title = `Idea: ${t(sub.notes ?? sub.thing)}`;
  }
  return `[agent] ${title}`.slice(0, 200);
}

export function issueBody(sub) {
  const lines = [MARKER, `Agent submission via the CountWiki API: **${sub.kind}**.`, ""];
  const add = (label, v, max) => { if (v !== undefined) lines.push(`- ${label}: ${code(v, max)}`); };
  add("Place", sub.place, 200);
  add("Thing", sub.thing, 200);
  if (sub.value !== undefined) lines.push(`- Value: \`${sub.value}\``);
  add("As of", sub.as_of, 10);
  add("Source", sub.source_url, 300);
  add("Quote", sub.quote, 300);
  add("Corrects", sub.correct_observation_id, 100);
  add("Notes", sub.notes, 300);
  add("Submitted by", sub.submitted_by, 100);
  lines.push("- Licence: submitter agreed to CC BY 4.0", "");
  lines.push("```json", JSON.stringify(sub, null, 2), "```", "");
  return lines.join("\n");
}

/** Inverse of issueBody for the JSON part (used by tests; the intake does the same). */
export function parseIssueBody(body) {
  if (!body.startsWith(MARKER)) return null;
  const m = /\n```json\n([\s\S]*?)\n```\s*$/.exec(body);
  return m ? JSON.parse(m[1]) : null;
}

// ------------------------------------------------------------------- helpers

const CORS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Methods": "GET, HEAD, POST, OPTIONS",
  "Access-Control-Allow-Headers": "Content-Type",
  "Access-Control-Max-Age": "86400",
};

function json(data, status = 200, extra = {}) {
  return new Response(JSON.stringify(data, null, 2) + "\n", {
    status,
    headers: { "Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store", ...CORS, ...extra },
  });
}

function fail(status, code, message, extra = {}, errors) {
  const body = { status: "error", error: { code, message } };
  if (errors) body.errors = errors;
  return json(body, status, extra);
}

async function sha256Hex(text) {
  const buf = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
  return [...new Uint8Array(buf)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

const norm = (s) => String(s).normalize("NFKC").replace(/\s+/g, " ").trim().toLowerCase();

/** Hash of the normalised payload. Notes, submitted_by and the licence flag don't affect it. */
export async function payloadHash(sub) {
  let url = sub.source_url ?? "";
  try { const u = new URL(url); u.hash = ""; url = u.href.replace(/\/$/, ""); } catch { /* keep */ }
  const canon = {
    kind: sub.kind,
    place: sub.place == null ? null : norm(sub.place),
    thing: sub.thing == null ? null : norm(sub.thing),
    value: sub.value ?? null,
    as_of: sub.as_of ?? null,
    source_url: url.toLowerCase(),
    quote: sub.quote == null ? null : norm(sub.quote),
    correct_observation_id: sub.correct_observation_id ?? null,
    // thing/idea carry their meaning in notes, so keep it for those kinds
    notes: sub.kind === "thing" || sub.kind === "idea" ? norm(sub.notes ?? "") : null,
  };
  return sha256Hex(JSON.stringify(canon));
}

async function readLimited(request, max) {
  const declared = request.headers.get("Content-Length");
  if (declared !== null && Number(declared) > max) return null;
  if (!request.body) return "";
  const reader = request.body.getReader();
  const chunks = [];
  let total = 0;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    total += value.length;
    if (total > max) { try { await reader.cancel(); } catch { /* ignore */ } return null; }
    chunks.push(value);
  }
  const all = new Uint8Array(total);
  let off = 0;
  for (const c of chunks) { all.set(c, off); off += c.length; }
  return new TextDecoder("utf-8", { fatal: false }).decode(all);
}

function secondsToUtcMidnight(now) {
  const d = new Date(now);
  const next = Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate() + 1);
  return Math.max(1, Math.ceil((next - now) / 1000));
}

async function gh(env, path, init = {}) {
  return fetch(`https://api.github.com/repos/${env.REPO}${path}`, {
    ...init,
    signal: AbortSignal.timeout(8000),
    headers: {
      Authorization: `Bearer ${env.GITHUB_TOKEN}`,
      Accept: "application/vnd.github+json",
      "X-GitHub-Api-Version": "2022-11-28",
      "User-Agent": "countwiki-api",
      ...(init.body ? { "Content-Type": "application/json" } : {}),
    },
  });
}

const statusUrl = (n) => `${API}/v1/submissions/${n}`;
const issueUrl = (env, n) => `https://github.com/${env.REPO}/issues/${n}`;

// ----------------------------------------------------------------- handlers

async function handlePost(request, env, now) {
  const limiter = env.SUBMIT_LIMITER;
  if (limiter) {
    const ip = request.headers.get("CF-Connecting-IP") || "unknown";
    const { success } = await limiter.limit({ key: ip });
    if (!success) return fail(429, "rate_limited", "Too many submissions from your address. Try again in a minute.", { "Retry-After": "60" });
  }
  const ct = (request.headers.get("Content-Type") || "").split(";")[0].trim().toLowerCase();
  if (ct !== "application/json") return fail(415, "unsupported_media_type", "Content-Type must be application/json.");
  const text = await readLimited(request, LIMITS.max_body_bytes);
  if (text === null) return fail(413, "too_large", `Request body must be at most ${LIMITS.max_body_bytes} bytes.`);
  let data;
  try { data = JSON.parse(text); } catch {
    return fail(400, "invalid_json", "Body is not valid JSON.", {}, [{ field: "$", message: "invalid JSON" }]);
  }
  const v = validateSubmission(data);
  if (!v.ok) {
    if (v.tooLarge) return fail(413, "too_large", v.errors[0].message);
    return fail(400, "validation_failed", "The submission does not match the contract. See GET /v1/submissions.", {}, v.errors);
  }
  const sub = v.value;
  if (!env.GITHUB_TOKEN || !env.REPO) return fail(503, "not_configured", "The service is not configured.");

  const kv = env.STATE;
  const hash = await payloadHash(sub);
  const dupKey = `dup:${hash}`;
  if (kv) {
    const prev = await kv.get(dupKey);
    if (prev) {
      const n = Number(prev);
      if (Number.isInteger(n) && n > 0) {
        return json({
          status: "received", duplicate: true, issue_number: n, issue_url: issueUrl(env, n), status_url: statusUrl(n),
          message: "An identical submission was received in the last 24 hours; returning the existing issue.",
        }, 200);
      }
    }
  }
  const day = new Date(now).toISOString().slice(0, 10);
  const capKey = `cap:${day}`;
  const cap = Number(env.DAILY_CAP) || 500;
  let used = 0;
  if (kv) {
    used = Number(await kv.get(capKey)) || 0;
    if (used >= cap) {
      return fail(429, "daily_cap", "The daily submission cap has been reached. Try again after 00:00 UTC.",
        { "Retry-After": String(secondsToUtcMidnight(now)) });
    }
  }

  let res;
  try {
    res = await gh(env, "/issues", {
      method: "POST",
      body: JSON.stringify({ title: issueTitle(sub), body: issueBody(sub), labels: ["agent-submission", KIND_LABELS[sub.kind]] }),
    });
  } catch {
    return fail(502, "github_unreachable", "Could not reach GitHub. Try again later.");
  }
  if (res.status !== 201) return fail(502, "github_error", "GitHub did not accept the submission. Try again later.");
  let issue;
  try { issue = await res.json(); } catch { issue = null; }
  const n = issue && Number.isInteger(issue.number) ? issue.number : null;
  if (!n) return fail(502, "github_error", "Unexpected response from GitHub.");
  if (kv) {
    try {
      await kv.put(dupKey, String(n), { expirationTtl: DUP_TTL_SECONDS });
      await kv.put(capKey, String(used + 1), { expirationTtl: 2 * 24 * 60 * 60 });
    } catch { /* the issue exists; losing a counter write is acceptable */ }
  }
  return json({ status: "received", issue_number: n, issue_url: issueUrl(env, n), status_url: statusUrl(n) }, 202);
}

function firstLine(body) {
  for (const raw of String(body || "").split(/\r?\n/)) {
    const line = raw.trim();
    if (!line || line.startsWith("<!--") || /^```/.test(line)) continue;
    const clean = line.replace(/^[#>*\-\s]+/, "").replace(/[*_`]/g, "").trim();
    if (clean) return clean.length > 300 ? clean.slice(0, 299) + "…" : clean;
  }
  return null;
}

async function latestBotComment(env, n) {
  let res = await gh(env, `/issues/${n}/comments?per_page=100`);
  if (!res.ok) return null;
  const link = res.headers.get("Link") || "";
  const last = /<[^>]*[?&]page=(\d+)[^>]*>;\s*rel="last"/.exec(link);
  if (last && Number(last[1]) > 1) {
    const r2 = await gh(env, `/issues/${n}/comments?per_page=100&page=${last[1]}`);
    if (r2.ok) res = r2;
  }
  const comments = await res.json();
  for (let i = comments.length - 1; i >= 0; i--) {
    const c = comments[i];
    if (c.user && (c.user.type === "Bot" || /\[bot\]$/.test(c.user.login || ""))) return firstLine(c.body);
  }
  return null;
}

async function linkedPulls(env, n) {
  const res = await gh(env, `/issues/${n}/timeline?per_page=100`);
  if (!res.ok) return [];
  const prefix = `https://github.com/${env.REPO}/pull/`;
  const out = [];
  for (const e of await res.json()) {
    const i = e && e.event === "cross-referenced" && e.source && e.source.issue;
    if (i && i.pull_request && typeof i.html_url === "string" && i.html_url.startsWith(prefix)) {
      out.push({ url: i.html_url, state: i.state, merged: Boolean(i.pull_request.merged_at) });
    }
  }
  return out;
}

export function mapStatus(issue, pulls) {
  const labels = (issue.labels || []).map((l) => (typeof l === "string" ? l : l.name));
  if (pulls.some((p) => p.merged)) return "merged";
  if (issue.state === "closed") return issue.state_reason === "completed" ? "merged" : "closed";
  if (labels.some((l) => CHANGES_LABELS.includes(l))) return "changes_requested";
  if (pulls.some((p) => p.state === "open") || labels.some((l) => REVIEW_LABELS.includes(l))) return "in_review";
  return "received";
}

async function handleStatus(request, env, number) {
  const limiter = env.READ_LIMITER;
  if (limiter) {
    const ip = request.headers.get("CF-Connecting-IP") || "unknown";
    const { success } = await limiter.limit({ key: ip });
    if (!success) return fail(429, "rate_limited", "Too many requests. Try again in a minute.", { "Retry-After": "60" });
  }
  if (!/^[1-9]\d{0,9}$/.test(number)) return fail(404, "not_found", "No such submission.");
  if (!env.GITHUB_TOKEN || !env.REPO) return fail(503, "not_configured", "The service is not configured.");
  try {
    const res = await gh(env, `/issues/${number}`);
    if (res.status === 404 || res.status === 410) return fail(404, "not_found", "No such submission.");
    if (!res.ok) return fail(502, "github_error", "GitHub failed. Try again later.");
    const issue = await res.json();
    const labels = (issue.labels || []).map((l) => (typeof l === "string" ? l : l.name));
    // Only expose agent submissions, never other issues or pull requests.
    if (issue.pull_request || !labels.includes("agent-submission")) return fail(404, "not_found", "No such submission.");
    const n = Number(number);
    const [pulls, reason] = await Promise.all([
      linkedPulls(env, n).catch(() => []),
      latestBotComment(env, n).catch(() => null),
    ]);
    const kind = Object.keys(KIND_LABELS).find((k) => labels.includes(KIND_LABELS[k])) ?? null;
    const pr = pulls.find((p) => p.merged) || pulls.find((p) => p.state === "open") || null;
    return json({
      issue_number: n,
      status: mapStatus(issue, pulls),
      reason,
      kind,
      issue_url: issueUrl(env, n),
      pull_request_url: pr ? pr.url : null,
      created_at: issue.created_at,
      updated_at: issue.updated_at,
    });
  } catch {
    return fail(502, "github_unreachable", "Could not reach GitHub. Try again later.");
  }
}

export async function handle(request, env, now = Date.now()) {
  const url = new URL(request.url);
  const path = url.pathname.replace(/\/+$/, "") || "/";
  if (request.method === "OPTIONS") return new Response(null, { status: 204, headers: CORS });
  const head = request.method === "HEAD";
  const method = head ? "GET" : request.method;
  let res;
  if (path === "/") {
    if (method !== "GET") res = null;
    else res = json({
      name: "CountWiki submission API",
      about: "Submit counts, corrections, sources and ideas to CountWiki without a GitHub account.",
      docs: `${SITE}/llms.txt`,
      endpoints: {
        "GET /v1/submissions": "the contract (JSON Schema), limits, examples, licence and next steps",
        "POST /v1/submissions": "submit a contribution",
        "GET /v1/submissions/{number}": "status of a submission",
        "GET /v1/openapi.json": "OpenAPI 3.1 description",
      },
    });
  } else if (path === "/v1/submissions") {
    res = method === "GET" ? json(contractDoc()) : method === "POST" ? await handlePost(request, env, now) : null;
  } else if (path === "/v1/openapi.json") {
    res = method === "GET" ? json(openapiDoc()) : null;
  } else {
    const m = /^\/v1\/submissions\/([^/]+)$/.exec(path);
    if (m) res = method === "GET" ? await handleStatus(request, env, m[1]) : null;
    else return fail(404, "not_found", "Unknown endpoint. See GET /.");
  }
  if (res === null) {
    res = fail(405, "method_not_allowed", "Method not allowed.", { Allow: path === "/v1/submissions" ? "GET, HEAD, POST, OPTIONS" : "GET, HEAD, OPTIONS" });
  }
  return head ? new Response(null, { status: res.status, headers: res.headers }) : res;
}

export default {
  async fetch(request, env) {
    try {
      return await handle(request, env);
    } catch {
      return fail(500, "internal_error", "Unexpected error.");
    }
  },
};
