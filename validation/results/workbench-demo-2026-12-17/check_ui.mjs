// Run the trusted demo code against local test data. Node's vm is not a security boundary.
// The document stub captures rendered markup. Keyboard behavior needs a real browser.
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";

const demo = path.resolve(process.argv[2] ?? ".", "docs/workbench-demo");
const read = file => fs.readFileSync(path.join(demo, file), "utf8");
const base = "https://demo.invalid/workbench-demo/";
const elements = new Map(), storage = new Map(), pending = new Map();
let nextTimer = 0, failOnce, attempts = 0;

function element(selector) {
  if (!elements.has(selector)) {
    elements.set(selector, {
      innerHTML: "", value: "", hidden: true, textContent: "",
      focus() {}, querySelectorAll: () => [],
    });
  }
  return elements.get(selector);
}

async function fixture(url) {
  const target = new URL(url, base);
  assert.ok(target.href.startsWith(base + "static-api/"), "Unexpected request outside fixtures");
  const file = decodeURIComponent(target.pathname.slice("/workbench-demo/".length));
  if (file === failOnce && ++attempts === 1) return new Response("{}", {status: 503});
  return new Response(read(file), {headers: {"Content-Type": "application/json"}});
}

const ctx = vm.createContext({
  URL, URLSearchParams, Response, console, location: new URL(base), fetch: fixture,
  document: {baseURI: base, querySelector: element, querySelectorAll: () => [], addEventListener() {}},
  localStorage: {getItem: k => storage.get(k) ?? null, setItem: (k, v) => storage.set(k, v)},
  setTimeout(fn) { pending.set(++nextTimer, fn); return nextTimer; },
  clearTimeout: id => pending.delete(id), clearInterval() {}, addEventListener() {},
});
ctx.window = ctx;
for (const file of ["static-demo.js", "app.js"]) {
  await vm.runInContext(read(file), ctx, {filename: file});
}

const main = element("#main");
const runs = JSON.parse(read("static-api/runs.json"));
const panels = ["relevance", "sensitivity", "evidence", "progress", "categories", "outcomes"];
const query = (run, q) => ctx.api("/api/runs/" + run + "/files?" + q);
const hrefQuery = href => decodeURIComponent(href.split("/").at(-1));
const compare = (label, actual, expected) => {
  console.log(actual === expected ? "OK" : "CHECK", label, {actual, expected});
};

// Include expandable weak cues. Check the number of parsed links so changed
// markup cannot silently drop a panel from this dated snapshot.
const card = /<a class="stat" href="([^"]+)"[^>]*>.*?<div class="n">(\d+)<\/div>/gs;
const bar = /<a class="bar" href="([^"]+)"[^>]*>.*?<\/a><\/td>\s*<td class="n"><b>(\d+)<\/b>/gs;
const results = Object.fromEntries(panels.map(p => [p, {nonzero: 0, wrongCount: 0, home: 0}]));
const exportLink = read("index.html").match(/href="([^"]+)" data-tab="export"/)[1];
let cards = 0, matchingCards = 0, bars = 0;
for (const {run, files} of runs) {
  const ids = [];
  for (let offset = 0; offset < files; offset += 25) {
    const page = await query(run, "limit=25&offset=" + offset);
    ids.push(...page.items.map(row => row.file_uid));
  }
  const listed = JSON.parse(read("static-api/runs/" + run + "/files.json")).items;
  assert.equal(ids.length, files);
  assert.equal(new Set(ids).size, files);
  assert.deepEqual(new Set(ids), new Set(listed.map(row => row.file_uid)));

  for (const panel of panels) {
    await ctx.viewReview(main, [run, panel]);
    if (panel === "relevance") {
      for (const [, href, count] of main.innerHTML.matchAll(card)) {
        cards++;
        if ((await query(run, hrefQuery(href))).total === Number(count)) matchingCards++;
      }
    }
    const counts = results[panel];
    for (const [, href, count] of main.innerHTML.matchAll(bar)) {
      bars++;
      if (Number(count) === 0) continue;
      counts.nonzero++;
      if (href === "#") counts.home++;
      else if ((await query(run, hrefQuery(href))).total !== Number(count)) counts.wrongCount++;
    }
  }
  ctx.location.hash = "#/review/" + run;
  await ctx.route();
  ctx.location.hash = exportLink;
  await ctx.route();
  const selected = main.innerHTML.match(/\/runs\/([^/"]+)\/bundle\.zip/)[1];
  compare("Export tab retains " + run, selected, run);
}
assert.equal(cards, 20, "Review the card selector or fixture set");
assert.equal(bars, 172, "Review the bar selector or fixture set");
compare("Cards matching by count", matchingCards, cards);
console.table(results);
for (const key of ["nonzero", "wrongCount", "home"]) {
  console.log(key, Object.values(results).reduce((n, row) => n + row[key], 0));
}

const images = "public-domain-images-004";
const api = "/api/runs/" + images;
const first = (await query(images, "limit=1")).items[0].file_uid;
const detail = () => ctx.api(api + "/files/" + first);
const dashboard = () => ctx.api(api + "/dashboard");
compare("Search includes model descriptions", (await query(images, "q=background")).total, 37);

// Use one file and two saves. No visitor state or real browser storage is read.
await ctx.viewReview(main, [images]);
element("#who").onchange({target: {value: "QA-alias"}});
await ctx.viewFiles(main, [images, "decided=no"]);
const before = main.innerHTML;
await ctx.openFile(0);
element("input[name=dec]:checked").value = "keep";
element("#rrel").value = "high";
element("#rsens").selectedOptions = [{value: "none"}];
await element("#save").onclick();
assert.equal((await detail()).history.at(-1).decision, "keep");
compare("Current list refreshes on save", main.innerHTML !== before, true);
ctx.closeDrawer();
const queued = [...pending.values()];
pending.clear();
for (const fn of queued) await fn();
compare("Close cancels advance", element("#drawer").hidden, true);
ctx.closeDrawer();
await ctx.api(api + "/decisions", {
  method: "POST", body: JSON.stringify({file_uid: first, decision: "restrict", reviewer: "QA-alias"}),
});
const decided = await query(images, "decided=yes");
compare("History keeps both saves", (await detail()).history.length, 2);
compare("Decided counts one file", decided.total, 1);
compare("Decided shows latest choice", decided.items[0]?.decision, "restrict");
compare("Progress counts the file", (await dashboard()).review.decided, 1);
await ctx.viewExport(main, [images]);
compare("Export counts the file", Number(main.innerHTML.match(/<p><b>(\d+)<\/b> of/)[1]), 1);
compare("Download URL omits reviewer", main.innerHTML.includes("by=QA-alias"), false);

// Probe an inconsistent sensitivity selection separately from the two-save count.
await ctx.viewFiles(main, [images, "decided=yes"]);
await ctx.openFile(0);
const reopened = element("#drawer").innerHTML.includes("Review saved · Restrict access");
compare("Reopened file shows the revision", reopened, true);
element("input[name=dec]:checked").value = "restrict";
element("#rsens").selectedOptions = [{value: "none"}, {value: "medical"}];
await element("#save").onclick();
const tags = (await detail()).history.at(-1).sensitivity ?? [];
compare("None excludes other categories", tags.includes("none") && tags.includes("medical"), false);

// A transient read error should allow a second request to reach the fixture.
const desktop = "synthetic-desktop-001";
const uid = (await query(desktop, "limit=1")).items[0].file_uid;
const resource = "/runs/" + desktop + "/files/" + uid;
failOnce = "static-api" + resource + ".json";
const retrieve = () => ctx.api("/api" + resource);
await assert.rejects(retrieve);
const recovered = await retrieve().then(data => data.triage.file_uid === uid, () => false);
compare("Retry succeeds", recovered, true);
compare("Retry reaches fixture", attempts, 2);
