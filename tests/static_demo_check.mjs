// Exercises web/app/static-demo.js against a small made-up fixture. No browser, no network.
// Usage: node tests/static_demo_check.mjs <repo root>. Exits non-zero on the first failed check.
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import vm from "node:vm";

const repo = path.resolve(process.argv[2] ?? ".");
const dir = fs.mkdtempSync(path.join(os.tmpdir(), "aw-static-"));
const put = (rel, obj) => {
  const f = path.join(dir, "static-api", rel);
  fs.mkdirSync(path.dirname(f), {recursive: true});
  fs.writeFileSync(f, JSON.stringify(obj));
};
const item = (uid, p, bucket, access, extra = {}) => ({file_uid: uid, path: p, folder: path.posix.dirname(p), title: p,
  bucket, access, band: "low", collecting_band: "low", raised_by_access: false, score: 0.2, flags: [], why: "",
  pulled_in_by: null, extension: p.split(".").pop(), understood: "full", needs: null, unable: false,
  assessed: "not_sent", preview: true, _text: p, _views: [], _group: "low", _sens: [], _cues: [], _categories: [], _issues: [], ...extra});
const items = [
  item("u1", "A/letter.txt", "keep_core", "open", {band: "high", collecting_band: "high", _group: "high", score: 1,
    _views: ["relevant"], _categories: ["grant"], _text: "A/letter.txt Letter about a grant, plain background"}),
  item("u2", "A/photo.jpg", "review", "unresolved", {understood: "metadata_only", assessed: "described", band: "mid",
    raised_by_access: true, _group: "low", _views: ["attention", "sensitive"], _cues: ["medical"], flags: ["access_unresolved"],
    _text: "A/photo.jpg a flag on a dark background", _issues: ["missed_restrict"]}),
  item("u3", "B/remains.jpg", "restricted", "restricted", {understood: "metadata_only", unable: true, _group: "unable",
    _views: ["attention", "sensitive", "unable"], _sens: ["human_remains"], assessed: "no_description"}),
  item("u4", 'B/odd, "name".csv', "low_value", "open", {score: 0, understood: undefined}),
];
put("runs.json", [{run: "demo", files: items.length, title: "Demo"}]);
put("runs/demo/files.json", {items});
put("runs/demo/dashboard.json", {total: items.length, review: {decided: 99}});
put("runs/demo/summary.json", {generated_at: "2026-12-17T00:00:00+00:00", files: items.length});
put("runs/demo/files/u1.json", {triage: {file_uid: "u1"}, semantic: {}, history: [], preview: {available: true, reason: ""},
  model_description: "", model_answer: {state: "not_asked"}});

const base = "https://demo.invalid/workbench-demo/";
const storage = new Map();
let failNext = null, requests = 0;
async function fixture(url) {
  const target = new URL(url, base);
  assert.ok(target.href.startsWith(base + "static-api/"), "request outside the fixture: " + target.href);
  assert.ok(!target.search, "static requests carry no query string: " + target.href);
  requests++;
  const rel = decodeURIComponent(target.pathname.slice("/workbench-demo/".length));
  if (rel === failNext) { failNext = null; return new Response("{}", {status: 503}); }
  const f = path.join(dir, rel);
  if (!fs.existsSync(f)) return new Response("{}", {status: 404});
  return new Response(fs.readFileSync(f, "utf8"), {headers: {"Content-Type": "application/json"}});
}
const ctx = vm.createContext({URL, URLSearchParams, Response, console, Promise, location: new URL(base), fetch: fixture,
  document: {baseURI: base},
  localStorage: {getItem: k => storage.get(k) ?? null, setItem: (k, v) => storage.set(k, String(v))}});
ctx.window = ctx;
vm.runInContext(fs.readFileSync(path.join(repo, "web/app/static-demo.js"), "utf8"), ctx, {filename: "static-demo.js"});

const call = async (p, opt) => { const r = await ctx.fetch("/api" + p, opt); return [r.status, await (r.headers.get("content-type").includes("json") ? r.json() : r.text())]; };
const get = async p => (await call(p))[1];
const post = (body) => call("/runs/demo/decisions", {method: "POST", body: JSON.stringify(body)});
const total = async q => (await get("/runs/demo/files?" + q)).total;
const uids = async q => (await get("/runs/demo/files?" + q)).items.map(r => r.file_uid);

// 13 · a failed read is not cached
failNext = "static-api/runs/demo/files/u1.json";
assert.equal((await call("/runs/demo/files/u1"))[0], 404);
const before = requests;
const [code, detail] = await call("/runs/demo/files/u1");
assert.equal(code, 200); assert.equal(detail.triage.file_uid, "u1"); assert.equal(requests, before + 1);
assert.equal(detail.preview.available, true); assert.equal(detail.model_answer.state, "not_asked");

// config and private keys
assert.equal((await get("/app/config")).static, true);
const listed = await get("/runs/demo/files?limit=10");
assert.equal(listed.total, 4);
assert.ok(listed.items.every(r => Object.keys(r).every(k => !k.startsWith("_"))));
assert.deepEqual(listed.items.map(r => r.file_uid), ["u3", "u2", "u1", "u4"]);          // priority order
assert.deepEqual(await uids("sort=path"), ["u1", "u2", "u4", "u3"]);
assert.deepEqual(await uids("sort=score&limit=1"), ["u1"]);
assert.deepEqual(await uids("limit=2&offset=3"), ["u4"]);

// filters match the membership the builder recorded
for (const [q, n] of [["band=high", 1], ["band=low", 2], ["band=unable", 1], ["band=high,unable", 2], ["view=attention", 2],
  ["view=relevant", 1], ["view=nope", 4], ["category=grant", 1], ["sens=human_remains", 1], ["cue=medical", 1],
  ["understood=metadata_only", 2], ["understood=unknown", 1], ["assessed=described", 1], ["assessed=not_sent", 2],
  ["raised=yes", 1], ["issue=missed_restrict", 1], ["access=unresolved,restricted", 2], ["bucket=review", 1],
  ["folder=A", 2], ["folder=B/", 2], ["flag=access_unresolved", 1], ["q=BACKGROUND", 2], ["q=grant", 1], ["decided=no", 4],
  ["decided=yes", 0], ["decided=pending", 0]]) assert.equal(await total(q), n, q);

// saving: retention first, access later, nothing lost
let [c, e] = await post({file_uid: "u1", retention: "keep", needs_review: true, reviewer: "QA", ui: "app",
  relevance: "high", sensitivity: ["medical"], description_correction: "a letter"});
assert.equal(c, 201);
assert.deepEqual([e.decision, e.retention, e.access_decision, e.needs_review, e.pending, e.answers, e.supersedes],
  ["keep", "keep", "", true, true, "separate", null]);
assert.equal(e.agrees_with_pipeline, true); assert.equal(e.stored, "this browser only"); assert.equal(e.path, "A/letter.txt");
assert.equal(await total("decided=pending"), 1);
// A question left out keeps its earlier answer, "further review needed" included.
[c, e] = await post({file_uid: "u1", access_decision: "restrict", reviewer: "QA"});
assert.equal(c, 201);
assert.deepEqual([e.decision, e.retention, e.access_decision, e.needs_review, e.pending], ["restrict", "keep", "restrict", true, true]);
[c, e] = await post({file_uid: "u1", needs_review: false, reviewer: "QA"});
assert.equal(c, 201);
assert.deepEqual([e.decision, e.retention, e.access_decision, e.needs_review, e.pending], ["restrict", "keep", "restrict", false, false]);
assert.deepEqual([e.relevance, e.sensitivity, e.description_correction], ["high", ["medical"], "a letter"]);
assert.ok(e.supersedes); assert.equal(e.agrees_with_pipeline, true);   // retention agrees with "keep"; the access limit is extra
assert.equal((await get("/runs/demo/files/u1")).history.length, 3);
assert.equal((await get("/runs/demo/decisions")).u1.decision, "restrict");
const row = (await get("/runs/demo/files?decided=yes")).items[0];
assert.deepEqual([row.file_uid, row.decision, row.review, row.retention, row.access_decision, row.needs_review],
  ["u1", "restrict", "decided", "keep", "restrict", false]);
assert.equal(await total("retention=keep"), 1); assert.equal(await total("access_decision=restrict"), 1);
assert.equal(await total("decision=restrict"), 1); assert.equal(await total("decision=keep"), 0);

// access answered, retention still open: pending. Older one-answer saves keep their meaning.
[c, e] = await post({file_uid: "u2", access_decision: "warn"});
assert.deepEqual([c, e.decision, e.pending], [201, "warn", true]);
[c, e] = await post({file_uid: "u3", decision: "restrict"});
assert.deepEqual([c, e.decision, e.access_decision, e.answers, e.pending, e.agrees_with_pipeline], [201, "restrict", "restrict", "single", false, true]);
[c, e] = await post({file_uid: "u4", decision: "unsure"});
assert.deepEqual([c, e.decision, e.pending, e.needs_review], [201, "unsure", true, true]);

// refusals
for (const [body, msg] of [
  [{file_uid: "u1", decision: "keep", sensitivity: ["none", "medical"]}, "cannot be combined"],
  [{file_uid: "zz", decision: "keep"}, "unknown file_uid"],
  [{file_uid: "u1", decision: "maybe"}, "decision must be one of"],
  [{file_uid: "u1"}, "decision must be one of"],
  [{file_uid: "u1", retention: "burn"}, "retention must be one of"],
  [{file_uid: "u1", access_decision: "secret"}, "access_decision must be one of"],
  [{file_uid: "u1", needs_review: "yes"}, "needs_review must be true or false"],
  [{file_uid: "u1", decision: "keep", relevance: "huge"}, "relevance must be one of"],
  [{file_uid: "u1", decision: "keep", sensitivity: ["made_up"]}, "unknown sensitivity"],
  [{file_uid: "u1", decision: "keep", note: "x".repeat(2001)}, "note longer"],
  [{file_uid: "u1", decision: "keep", description_correction: "x".repeat(2001)}, "description_correction longer"],
  [{file_uid: "u4", retention: "", access_decision: "", needs_review: false}, "answer retention or access"]]) {
  const [status, out] = await post(body);
  assert.equal(status, 400, JSON.stringify(body)); assert.ok(out.error.includes(msg), out.error);
}
assert.equal((await post({file_uid: "u1", retention: "keep", sensitivity: ["none"]}))[0], 201);
assert.equal(JSON.parse(storage.get("aw.static.decisions.demo")).length, 7);                  // refusals save nothing

// progress: decided + pending + open = total, and unknown files are ignored
storage.set("aw.static.decisions.demo", JSON.stringify([...JSON.parse(storage.get("aw.static.decisions.demo")),
  {file_uid: "gone", decision: "keep"}, {broken: true}]));
const d = await get("/runs/demo/dashboard");
assert.equal(d.total, 4);
assert.deepEqual(d.review, {decided: 2, pending: 2, open: 0, by_decision: {restrict: 2, warn: 1, unsure: 1},
  by_retention: {keep: 1}, by_access_decision: {restrict: 2, warn: 1}, agree_with_pipeline: 2, disagree_with_pipeline: 0});
const s = await get("/runs/demo/summary");
assert.deepEqual([s.decided, s.pending, s.agreement, s.files], [2, 2, 1, 4]);

// downloads made in the browser
const [cs, csv] = await call("/runs/demo/export.csv");
assert.equal(cs, 200);
const lines = csv.split("\r\n");
assert.equal(lines[0], "path,bucket,access,band,score,decision,relevance,sensitivity,agrees_with_pipeline,reviewer,note,at,file_uid,retention,access_decision,review_status,description_correction");
assert.equal(lines.length, 6); assert.equal(lines[5], "");
assert.ok(lines[1].startsWith("A/letter.txt,keep_core,open,high,1.0,restrict,high,none,True,,,"), lines[1]);
assert.ok(lines[1].endsWith(",u1,keep,restrict,decided,a letter"), lines[1]);
assert.ok(lines[2].endsWith(",u2,,warn,pending,"), lines[2]);
assert.ok(lines[4].startsWith('"B/odd, ""name"".csv",low_value,open,low,0.0,unsure,'), lines[4]);
const rj = await get("/runs/demo/review.json");
assert.deepEqual([rj.run, rj.run_generated_at, rj.stored, rj.files], ["demo", "2026-12-17T00:00:00+00:00", "this browser only", 4]);
assert.deepEqual(rj.review, {decided: 2, pending: 2, open: 0});
assert.deepEqual(Object.keys(rj.decisions).sort(), ["gone", "u1", "u2", "u3", "u4"]);
assert.equal(rj.history.length, 8); assert.ok(rj.exported_at);

fs.rmSync(dir, {recursive: true, force: true});
console.log("static demo checks passed");
