import { test, beforeEach } from "node:test";
import assert from "node:assert/strict";
import {
  handle, validateSubmission, issueBody, issueTitle, parseIssueBody, neutralise, mapStatus, MARKER,
} from "../src/index.js";

const COUNT = {
  kind: "count", place: "iso:BR", thing: "economy.atm", value: 168000, as_of: "2023",
  source_url: "https://example.org/r", quote: "Brazil had 168,000 ATMs.", agree_to_license: true,
};
const CORRECTION = { ...COUNT, kind: "correction", correct_observation_id: "obs_abc123" };

class FakeKV {
  constructor() { this.m = new Map(); this.ttls = new Map(); }
  async get(k) { return this.m.has(k) ? this.m.get(k) : null; }
  async put(k, v, o) { this.m.set(k, v); this.ttls.set(k, o?.expirationTtl); }
}
const limiter = (allow = true) => ({ calls: [], async limit(a) { this.calls.push(a.key); return { success: allow }; } });

let ghCalls, ghHandler, env;
const realFetch = globalThis.fetch;
beforeEach(() => {
  ghCalls = [];
  ghHandler = async () => new Response(JSON.stringify({ number: 42 }), { status: 201 });
  globalThis.fetch = async (url, init = {}) => {
    ghCalls.push({ url: String(url), init });
    return ghHandler(String(url), init);
  };
  env = { REPO: "o/r", GITHUB_TOKEN: "t0k", DAILY_CAP: "3", STATE: new FakeKV(), SUBMIT_LIMITER: limiter(), READ_LIMITER: limiter() };
});
process.on("exit", () => { globalThis.fetch = realFetch; });

const post = (body, headers = {}, raw) => handle(new Request("https://api.countwiki.com/v1/submissions", {
  method: "POST", headers: { "Content-Type": "application/json", "CF-Connecting-IP": "1.2.3.4", ...headers },
  body: raw ?? JSON.stringify(body),
}), env, Date.UTC(2026, 11, 13, 12));
const get = (path) => handle(new Request("https://api.countwiki.com" + path, { headers: { "CF-Connecting-IP": "1.2.3.4" } }), env);

// ---- validation
const fields = (r) => r.errors.map((e) => e.field).sort();

test("valid submissions of every kind", () => {
  for (const s of [COUNT, CORRECTION,
    { kind: "source", source_url: "http://example.org", agree_to_license: true },
    { kind: "thing", thing: "Vending machines", agree_to_license: true },
    { kind: "idea", notes: "Track EV chargers", agree_to_license: true }]) {
    assert.equal(validateSubmission(s).ok, true, JSON.stringify(s));
  }
});
test("required fields per kind", () => {
  assert.deepEqual(fields(validateSubmission({ kind: "count", agree_to_license: true })),
    ["as_of", "place", "quote", "source_url", "thing", "value"]);
  assert.deepEqual(fields(validateSubmission({ ...COUNT, kind: "correction" })), ["correct_observation_id"]);
  assert.deepEqual(fields(validateSubmission({ kind: "source", agree_to_license: true })), ["source_url"]);
  assert.deepEqual(fields(validateSubmission({ kind: "idea", agree_to_license: true })), ["notes"]);
  assert.deepEqual(fields(validateSubmission({ kind: "bogus", agree_to_license: true })), ["kind"]);
});
test("licence must be exactly true", () => {
  for (const v of [false, "true", 1, undefined]) {
    assert.deepEqual(fields(validateSubmission({ ...COUNT, agree_to_license: v })), ["agree_to_license"]);
  }
});
test("unknown fields (incl. contact) are rejected", () => {
  assert.deepEqual(fields(validateSubmission({ ...COUNT, email: "a@b.c", contact: "x" })), ["contact", "email"]);
});
test("field type, size and format checks", () => {
  const bad = (patch) => fields(validateSubmission({ ...COUNT, ...patch }));
  assert.deepEqual(bad({ value: "5" }), ["value"]);
  assert.deepEqual(bad({ value: -1 }), ["value"]);
  assert.deepEqual(bad({ value: null }), ["value"]);
  assert.deepEqual(bad({ as_of: "2023-13" }), ["as_of"]);
  assert.deepEqual(bad({ as_of: "2023-02-30" }), ["as_of"]);
  assert.deepEqual(bad({ as_of: "23" }), ["as_of"]);
  assert.equal(validateSubmission({ ...COUNT, as_of: "2024-02-29" }).ok, true);
  assert.deepEqual(bad({ place: "x".repeat(201) }), ["place"]);
  assert.deepEqual(bad({ thing: "   " }), ["thing"]);
  assert.deepEqual(bad({ quote: "q".repeat(1001) }), ["quote"]);
  assert.deepEqual(bad({ notes: "n".repeat(2001) }), ["notes"]);
  assert.deepEqual(bad({ submitted_by: "s".repeat(101) }), ["submitted_by"]);
  assert.deepEqual(bad({ place: "a\u0000b" }), ["place"]);
  assert.deepEqual(bad({ source_url: "ftp://example.org/x" }), ["source_url"]);
  assert.deepEqual(bad({ source_url: "javascript:alert(1)" }), ["source_url"]);
  assert.deepEqual(bad({ source_url: "https://u:p@example.org/" }), ["source_url"]);
  assert.deepEqual(bad({ source_url: "https://example.org/" + "a".repeat(2000) }), ["source_url"]);
  assert.deepEqual(validateSubmission({ ...CORRECTION, correct_observation_id: "abc" }).errors.map((e) => e.field), ["correct_observation_id"]);
  assert.equal(validateSubmission([]).ok, false);
  assert.equal(validateSubmission(null).ok, false);
});
test("object over 8 KB is too large", () => {
  const r = validateSubmission({ ...COUNT, quote: "あ".repeat(1000), notes: "あ".repeat(2000), place: "あ".repeat(200), thing: "あ".repeat(200), source_url: "https://e.org/" + "a".repeat(1900) });
  assert.equal(r.ok, false);
  assert.equal(r.tooLarge, true);
});

// ---- issue format
test("issue body: marker, summary, JSON block that parses back exactly", () => {
  const sub = validateSubmission({ ...COUNT, notes: "line1\nline2 ```fence``` @bob", quote: "multi\nline \"quoted\"" }).value;
  const body = issueBody(sub);
  assert.ok(body.startsWith(MARKER + "\n"));
  assert.match(body, /\n```json\n\{/);
  assert.deepEqual(parseIssueBody(body), sub);
  for (const k of ["count", "correction"]) assert.ok(issueTitle({ ...CORRECTION, kind: k }).length < 200);
});
test("mentions and cross references are neutralised outside the JSON block", () => {
  const sub = validateSubmission({
    ...COUNT, place: "@octocat land", thing: "owner/repo#12 things #34", notes: "cc @team/admins fixes #5 GH-7 <!-- x -->",
    submitted_by: "@evil", quote: "see @someone",
  }).value;
  const body = issueBody(sub);
  const summary = body.slice(0, body.indexOf("```json"));
  for (const text of [summary, issueTitle(sub)]) {
    assert.doesNotMatch(text, /@(?=[\w])/);
    assert.doesNotMatch(text, /#(?=\d)/);
    assert.doesNotMatch(text, /GH-\d/i);
    assert.ok(!text.slice(MARKER.length).includes("<!--"));
  }
  assert.deepEqual(parseIssueBody(body), sub);
  assert.equal(neutralise("a\n\nb   c`d"), "a b c'd");
});

// ---- POST
test("POST creates an issue with labels and answers 202", async () => {
  const r = await post(COUNT);
  assert.equal(r.status, 202);
  assert.deepEqual(await r.json(), {
    status: "received", issue_number: 42, issue_url: "https://github.com/o/r/issues/42",
    status_url: "https://api.countwiki.com/v1/submissions/42",
  });
  assert.equal(r.headers.get("Access-Control-Allow-Origin"), "*");
  const c = ghCalls[0];
  assert.equal(c.url, "https://api.github.com/repos/o/r/issues");
  assert.equal(c.init.headers.Authorization, "Bearer t0k");
  const sent = JSON.parse(c.init.body);
  assert.deepEqual(sent.labels, ["agent-submission", "add-count"]);
  assert.deepEqual(parseIssueBody(sent.body), COUNT);
  assert.equal(env.STATE.ttls.get([...env.STATE.m.keys()].find((k) => k.startsWith("dup:"))), 86400);
});
test("kind labels", async () => {
  env.DAILY_CAP = "100";
  const want = { correction: "wrong-figure", source: "new-source", thing: "new-thing", idea: "idea" };
  const subs = { correction: CORRECTION, source: { kind: "source", source_url: "https://e.org", agree_to_license: true },
    thing: { kind: "thing", thing: "x", agree_to_license: true }, idea: { kind: "idea", notes: "y", agree_to_license: true } };
  for (const k of Object.keys(want)) {
    ghCalls.length = 0;
    await post(subs[k]);
    assert.deepEqual(JSON.parse(ghCalls[0].init.body).labels, ["agent-submission", want[k]]);
  }
});
test("validation failure is 400 with field errors and no GitHub call", async () => {
  const r = await post({ ...COUNT, value: "x", extra: 1 });
  assert.equal(r.status, 400);
  const b = await r.json();
  assert.deepEqual(b.errors.map((e) => e.field).sort(), ["extra", "value"]);
  assert.equal(ghCalls.length, 0);
});
test("invalid JSON 400, wrong type 415, oversize 413", async () => {
  assert.equal((await post(null, {}, "{nope")).status, 400);
  assert.equal((await post(COUNT, { "Content-Type": "text/plain" })).status, 415);
  assert.equal((await post(null, {}, JSON.stringify({ ...COUNT, notes: "x".repeat(20000) }))).status, 413);
  assert.equal((await post(null, { "Content-Length": "999999" }, "{}")).status, 413);
  assert.equal(ghCalls.length, 0);
});
test("per-IP rate limit gives 429 with Retry-After", async () => {
  env.SUBMIT_LIMITER = limiter(false);
  const r = await post(COUNT);
  assert.equal(r.status, 429);
  assert.equal(r.headers.get("Retry-After"), "60");
  assert.equal(env.SUBMIT_LIMITER.calls[0], "1.2.3.4");
  assert.equal(ghCalls.length, 0);
});
test("duplicates within 24h return the existing issue", async () => {
  await post(COUNT);
  const r = await post({ ...COUNT, place: "  ISO:br ", notes: "different notes", quote: "BRAZIL had 168,000  ATMs." });
  assert.equal(r.status, 200);
  const b = await r.json();
  assert.equal(b.duplicate, true);
  assert.equal(b.issue_number, 42);
  assert.equal(ghCalls.length, 1);
  const other = await post({ ...COUNT, value: 168001 });
  assert.equal(other.status, 202);
  assert.equal(ghCalls.length, 2);
});
test("daily cap returns 429 until UTC midnight", async () => {
  for (let i = 0; i < 3; i++) assert.equal((await post({ ...COUNT, value: i })).status, 202);
  const r = await post({ ...COUNT, value: 99 });
  assert.equal(r.status, 429);
  assert.equal(r.headers.get("Retry-After"), String(12 * 3600));
  assert.equal(ghCalls.length, 3);
});
test("GitHub failure is 502 and does not consume cap or dedupe", async () => {
  ghHandler = async () => new Response("boom", { status: 500 });
  assert.equal((await post(COUNT)).status, 502);
  ghHandler = async () => { throw new Error("net"); };
  assert.equal((await post(COUNT)).status, 502);
  assert.equal(env.STATE.m.size, 0);
});

// ---- status
const issueResp = (o) => ({ number: 7, state: "open", labels: [{ name: "agent-submission" }, { name: "add-count" }],
  created_at: "2026-12-13T00:00:00Z", updated_at: "2026-12-13T01:00:00Z", ...o });
function mockGh({ issue, comments = [], timeline = [] }) {
  ghHandler = async (url) => {
    if (url.includes("/comments")) return new Response(JSON.stringify(comments), { status: 200 });
    if (url.includes("/timeline")) return new Response(JSON.stringify(timeline), { status: 200 });
    return new Response(JSON.stringify(issue), { status: issue ? 200 : 404 });
  };
}
const xref = (state, merged_at, n = 9) => ({ event: "cross-referenced", source: { issue: {
  html_url: `https://github.com/o/r/pull/${n}`, state, pull_request: { merged_at } } } });
const bot = (body) => ({ user: { login: "github-actions[bot]", type: "Bot" }, body });
const human = (body) => ({ user: { login: "bob", type: "User" }, body });

test("status: received", async () => {
  mockGh({ issue: issueResp() });
  const b = await (await get("/v1/submissions/7")).json();
  assert.equal(b.status, "received");
  assert.equal(b.kind, "count");
  assert.equal(b.reason, null);
  assert.equal(b.pull_request_url, null);
});
test("status: in review with an open PR; reason from latest bot comment only", async () => {
  mockGh({ issue: issueResp(), timeline: [xref("open", null)],
    comments: [bot("<!-- m -->\n**Old** note"), bot("## Checking the source\nmore"), human("hello @x secret")] });
  const b = await (await get("/v1/submissions/7")).json();
  assert.equal(b.status, "in_review");
  assert.equal(b.reason, "Checking the source");
  assert.equal(b.pull_request_url, "https://github.com/o/r/pull/9");
  assert.deepEqual(Object.keys(b).sort(), ["created_at", "issue_number", "issue_url", "kind", "pull_request_url", "reason", "status", "updated_at"]);
});
test("status: merged via PR or completed issue; closed otherwise; changes requested", async () => {
  mockGh({ issue: issueResp({ state: "closed" }), timeline: [xref("closed", "2026-12-13T02:00:00Z")] });
  assert.equal((await (await get("/v1/submissions/7")).json()).status, "merged");
  mockGh({ issue: issueResp({ state: "closed", state_reason: "not_planned" }), comments: [bot("Closing: the source does not contain the number.")] });
  const c = await (await get("/v1/submissions/7")).json();
  assert.equal(c.status, "closed");
  assert.equal(c.reason, "Closing: the source does not contain the number.");
  mockGh({ issue: issueResp({ labels: [{ name: "agent-submission" }, { name: "changes-requested" }] }) });
  assert.equal((await (await get("/v1/submissions/7")).json()).status, "changes_requested");
  assert.equal(mapStatus({ state: "closed", state_reason: "completed", labels: [] }, []), "merged");
});
test("status: other issues, PRs, bad numbers, unrelated PR cross-refs are not exposed", async () => {
  mockGh({ issue: issueResp({ labels: [{ name: "bug" }] }) });
  assert.equal((await get("/v1/submissions/7")).status, 404);
  mockGh({ issue: issueResp({ pull_request: {} }) });
  assert.equal((await get("/v1/submissions/7")).status, 404);
  assert.equal((await get("/v1/submissions/abc")).status, 404);
  assert.equal((await get("/v1/submissions/0")).status, 404);
  mockGh({ issue: null });
  assert.equal((await get("/v1/submissions/7")).status, 404);
  mockGh({ issue: issueResp(), timeline: [{ event: "cross-referenced", source: { issue: { html_url: "https://github.com/evil/x/pull/1", state: "open", pull_request: {} } } }] });
  assert.equal((await (await get("/v1/submissions/7")).json()).status, "received");
  ghHandler = async () => new Response("x", { status: 500 });
  assert.equal((await get("/v1/submissions/7")).status, 502);
});

// ---- misc endpoints
test("docs endpoints, CORS, HEAD, OPTIONS, 404, 405", async () => {
  const root = await (await get("/")).json();
  assert.match(root.docs, /countwiki\.com\/llms\.txt/);
  const c = await (await get("/v1/submissions")).json();
  assert.equal(c.schema.additionalProperties, false);
  assert.equal(c.examples.length, 2);
  assert.match(c.license.agreement, /CC BY 4\.0/);
  for (const e of c.examples) assert.equal(validateSubmission(e.body).ok, true, e.name);
  const o = await (await get("/v1/openapi.json")).json();
  assert.equal(o.openapi, "3.1.0");
  assert.ok(o.paths["/v1/submissions/{number}"]);
  const h = await handle(new Request("https://api.countwiki.com/v1/submissions", { method: "HEAD" }), env);
  assert.equal(h.status, 200);
  assert.equal(await h.text(), "");
  const opt = await handle(new Request("https://api.countwiki.com/v1/submissions", { method: "OPTIONS" }), env);
  assert.equal(opt.status, 204);
  assert.match(opt.headers.get("Access-Control-Allow-Methods"), /POST/);
  assert.equal((await get("/nope")).status, 404);
  const d = await handle(new Request("https://api.countwiki.com/v1/openapi.json", { method: "DELETE" }), env);
  assert.equal(d.status, 405);
});
