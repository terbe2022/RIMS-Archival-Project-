/* Static demo mode for GitHub Pages.
 *
 * Loaded before app.js only in the static build (scripts/build_static_demo.py). It answers
 * the app's /api/... calls from pre-built JSON in ./static-api/, so the real app runs with no
 * server: real pipeline output on synthetic and public-domain test collections. Nothing is
 * uploaded or run. Review decisions are kept in this browser only (localStorage).
 *
 * The rules here (file-list filters, how a review is saved, progress, the decisions export)
 * repeat scripts/review_server.py on purpose, so a count on a chart and the list it opens
 * agree in the demo exactly as they do on the server. Change both together;
 * tests/test_static_demo.py exercises this file.
 */
(function () {
  const ROOT = new URL("static-api/", document.baseURI).href;
  window.AW_API_ROOT = ROOT.replace(/\/$/, "");
  const realFetch = window.fetch.bind(window);
  const cache = {};
  // A failed read is not kept: the next request goes back to the network, so a
  // passing error can be retried (demo review 2026-12-17, finding 13).
  const fail = (msg, status) => Object.assign(new Error(msg), {status});
  function load(p) {
    if (!cache[p]) {
      // Only a missing file means "the demo does not have this"; anything else is a read
      // that failed and can be tried again.
      cache[p] = realFetch(ROOT + p).then(r => {
        if (r.status === 404) throw fail("not part of the static demo", 404);
        if (!r.ok) throw fail(`the demo data could not be read (HTTP ${r.status}); try again`, 503);
        return r.json();
      }, () => { throw fail("the demo data could not be read; check the connection and try again", 503); });
      cache[p].catch(() => { delete cache[p]; });
    }
    return cache[p];
  }
  const json = (body, status = 200) =>
    new Response(JSON.stringify(body), {status, headers: {"Content-Type": "application/json"}});
  const err = (msg, status = 400) => json({error: msg}, status);

  /* ------------------------------------------------------------ decisions */
  const decKey = run => "aw.static.decisions." + run;
  function localDecisions(run) {
    let all;
    try { all = JSON.parse(localStorage.getItem(decKey(run)) || "[]"); } catch (e) { all = []; }
    return (Array.isArray(all) ? all : []).filter(e => e && typeof e.file_uid === "string" && typeof e.decision === "string");
  }
  // Lookup tables keyed by values that come from outside (file ids, filter values) have no
  // prototype, so "constructor" or "__proto__" is an unknown key, as it is on the server.
  const dict = pairs => { const o = Object.create(null); for (const [k, v] of pairs) o[k] = v; return o; };
  const current = entries => dict(entries.map(e => [e.file_uid, e]));
  // Python counts characters, not UTF-16 units: an emoji is one.
  const chars = v => Array.from(String(v));
  // Python's repr() of a string and of a list of strings, for refusals worded as the server's.
  function pyRepr(v) {
    const q = v.includes("'") && !v.includes('"') ? '"' : "'";
    const body = v.replace(/[\\\n\r\t\x00-\x1f\x7f]/g, c => ({"\\": "\\\\", "\n": "\\n", "\r": "\\r", "\t": "\\t"}[c]
      || "\\x" + c.charCodeAt(0).toString(16).padStart(2, "0"))).split(q).join("\\" + q);
    return q + body + q;
  }
  const pyList = xs => "[" + xs.map(pyRepr).join(", ") + "]";

  const DECISIONS = new Set(["keep", "keep_context", "restrict", "warn", "redact", "leave", "exclude", "unsure"]);
  const RETENTION = new Set(["", "keep", "keep_context", "leave", "exclude"]);
  const ACCESS_DECISION = new Set(["", "open", "restrict", "warn", "redact"]);
  const RELEVANCE = new Set(["high", "moderate", "low", "none", ""]);
  const SENSITIVITY = new Set(["", "none", "human_remains", "indigenous_cultural", "racialized_content", "hate_symbol",
    "graphic_violence", "nudity", "medical", "sensitive_location", "minor_child", "hr_personnel", "ferpa_student",
    "credentials", "financial_personal", "pii_ssn", "pii_contact", "other"]);
  const LEGACY = dict(Object.entries({keep: ["keep", ""], keep_context: ["keep_context", ""], leave: ["leave", ""],
    exclude: ["exclude", ""], restrict: ["", "restrict"], warn: ["", "warn"], redact: ["", "redact"], unsure: ["", ""]}));
  const SPLIT_KEYS = ["retention", "access_decision", "needs_review"];
  const isSplit = d => SPLIT_KEYS.some(k => k in d);
  const sortedList = (set) => [...set].filter(x => x !== "").sort();

  // (retention, access decision, further review needed) of a saved entry.
  function axes(e) {
    if (isSplit(e)) return [e.retention || "", e.access_decision || "", !!e.needs_review];
    const [ret, acc] = LEGACY[e.decision] || ["", ""];
    return [ret, acc, e.decision === "unsure"];
  }
  // Finished = retention answered and no further review asked for. An entry saved as one
  // answer for the whole review is pending only when that answer was "further review needed".
  function pending(e) {
    const [ret, , needs] = axes(e);
    if (e.answers !== "separate") return needs;
    return needs || !ret;
  }
  const summarise = (ret, acc) => (["restrict", "warn", "redact"].includes(acc) ? acc : (ret || "unsure"));
  const reviewState = dec => dict(Object.entries(dec).map(([u, e]) => [u, pending(e) ? "pending" : "decided"]));
  // Does the review agree with the suggested outcome? A suggested access level is compared
  // with the access answer. A suggested retention is compared with the retention answer,
  // and a reviewer who added an access limit the system did not suggest does not agree.
  const AGREE = dict(Object.entries({restricted: "restrict", keep_with_warning: "warn", redact_then_release: "redact",
    keep_core: "keep", keep_context: "keep_context", low_value: "leave",
    exclude_duplicate: "exclude", exclude_system: "exclude"}));
  const LIMITS = ["restrict", "warn", "redact"];
  function agrees(entry, bucket) {
    const [ret, acc] = axes(entry);
    const expect = AGREE[bucket];
    if (LIMITS.includes(expect)) return acc === expect;
    if (LIMITS.includes(acc)) return false;
    if (ret === "keep_context" && bucket === "keep_core") return true;
    return !!expect && ret === expect;
  }

  function validate(d, known) {
    if (d === null || typeof d !== "object" || Array.isArray(d)) return "body must be a JSON object";
    for (const k of ["file_uid", "decision", "relevance", "note", "reviewer", "ui", "retention", "access_decision", "description_correction"])
      if (k in d && d[k] != null && typeof d[k] !== "string") return `${k} must be a string`;
    if ("needs_review" in d && typeof d.needs_review !== "boolean") return "needs_review must be true or false";
    if ("sensitivity" in d && d.sensitivity != null &&
        !(Array.isArray(d.sensitivity) && d.sensitivity.every(x => typeof x === "string")))
      return "sensitivity must be a list of strings";
    if (typeof d.file_uid !== "string" || !(d.file_uid in known)) return "unknown file_uid";
    const dlist = `decision must be one of ${pyList([...DECISIONS].sort())}`;
    if (isSplit(d)) {
      if (!RETENTION.has(d.retention || "")) return `retention must be one of ${pyList(sortedList(RETENTION))}`;
      if (!ACCESS_DECISION.has(d.access_decision || "")) return `access_decision must be one of ${pyList(sortedList(ACCESS_DECISION))}`;
      if (d.decision != null && !DECISIONS.has(d.decision)) return dlist;
    } else if (!DECISIONS.has(d.decision)) return dlist;
    if (!RELEVANCE.has(d.relevance || "")) return `relevance must be one of ${pyList(sortedList(RELEVANCE))}`;
    const sens = d.sensitivity || [];
    for (const s of sens) if (!SENSITIVITY.has(s)) return `unknown sensitivity ${pyRepr(s)}`;
    if (sens.includes("none") && new Set(sens.filter(x => x !== "")).size > 1)
      return "sensitivity 'none' cannot be combined with a category";
    if (chars(d.description_correction || "").length > 2000) return "description_correction longer than 2000 characters";
    if (chars(d.note || "").length > 2000) return "note longer than 2000 characters";
    return null;
  }

  function saveDecision(run, d, byUid) {
    const bad = validate(d, byUid);
    if (bad) return err(bad);
    const row = byUid[d.file_uid];
    let split = isSplit(d);
    const all = localDecisions(run);
    const prior = current(all)[d.file_uid];
    const entry = {file_uid: d.file_uid, path: row.path, decision: d.decision ?? null,
      relevance: d.relevance || "", sensitivity: [...(d.sensitivity || [])], note: d.note || "",
      reviewer: chars(d.reviewer || "").slice(0, 60).join(""), ui: chars(d.ui || "").slice(0, 20).join(""),
      pipeline_bucket: row.bucket, pipeline_access: row.access,
      at: new Date().toISOString().replace(/\.\d+Z$/, "+00:00"),
      supersedes: prior ? prior.at ?? null : null};
    // A screen that does not send a label keeps the earlier one rather than blanking it.
    for (const k of ["relevance", "sensitivity", "description_correction"])
      if (!(k in d) && prior) entry[k] = k in prior ? prior[k] : (k in entry ? entry[k] : "");
    let ret, acc, needs;
    if (split) {
      // Each question is saved on its own; one left out keeps its earlier answer.
      const was = prior ? axes(prior) : ["", "", false];
      ret = "retention" in d ? (d.retention || "") : was[0];
      acc = "access_decision" in d ? (d.access_decision || "") : was[1];
      needs = "needs_review" in d ? d.needs_review : was[2];
    } else {
      [ret, acc] = LEGACY[d.decision];
      needs = d.decision === "unsure";
      if (prior && d.decision !== "unsure") {
        // An older screen sends one word. It answers one question; the other keeps the
        // answer already saved, so pressing "keep" there cannot erase a restriction.
        const was = axes(prior);
        ret = ret || was[0];
        acc = acc || was[1];
        if (prior.answers === "separate") needs = was[2];   // set on purpose; a word does not clear it
        // A word that replaces an earlier word on the same question stays a one-answer review.
        split = prior.answers === "separate" || !!(ret && acc);
      }
    }
    if (!(ret || acc || needs)) return err("answer retention or access, or mark further review needed");
    Object.assign(entry, {retention: ret, access_decision: acc, needs_review: needs,
      answers: split ? "separate" : "single", decision: summarise(ret, acc)});
    if ("description_correction" in d) entry.description_correction = d.description_correction || "";
    entry.pending = pending(entry);
    entry.agrees_with_pipeline = agrees(entry, row.bucket);
    entry.stored = "this browser only";
    all.push(entry);
    localStorage.setItem(decKey(run), JSON.stringify(all));
    return json(entry, 201);
  }

  // decided + pending + open = total; decisions for files not in this run are ignored.
  function reviewCounts(items, decisions) {
    const known = new Set(items.map(r => r.file_uid));
    const dec = dict(Object.entries(decisions).filter(([u]) => known.has(u)));
    const vals = Object.values(dec), done = vals.filter(e => !pending(e));
    const count = fn => { const c = {}; for (const e of vals) { const k = fn(e); if (k) c[k] = (c[k] || 0) + 1; } return c; };
    const agree = done.filter(e => e.agrees_with_pipeline).length;
    return {decided: done.length, pending: vals.length - done.length, open: items.length - vals.length,
      by_decision: count(e => e.decision), by_retention: count(e => axes(e)[0]), by_access_decision: count(e => axes(e)[1]),
      agree_with_pipeline: agree, disagree_with_pipeline: done.length - agree};
  }

  /* ------------------------------------------------------------ file list */
  const ORDER = dict(Object.entries({restricted: 0, review: 1, keep_with_warning: 2, redact_then_release: 3, unread: 4,
                 keep_core: 5, keep_context: 6, low_value: 7, exclude_duplicate: 8, exclude_system: 9}));
  // Text order by character, as Python sorts (UTF-16 order differs above U+FFFF).
  function cmp(a, b) {
    if (a === b) return 0;
    const x = Array.from(a), y = Array.from(b);
    for (let i = 0; i < x.length && i < y.length; i++)
      if (x[i] !== y[i]) return x[i].codePointAt(0) - y[i].codePointAt(0);
    return x.length - y.length;
  }
  // The query as the server reads it: the last value of a repeated parameter, blanks dropped.
  function query(params) {
    const m = new Map();
    for (const [k, v] of params) if (v !== "") m.set(k, v);
    return {get: k => (m.has(k) ? m.get(k) : null)};
  }
  const WHOLE = /^\s*[+-]?\d+(_\d+)*\s*$/;
  const truthy = v => v === true || ["true", "1", "yes"].includes(String(v).trim().toLowerCase());
  const searchText = r => (r._text != null ? r._text : `${r.path} ${r.title || ""} ${r._summary || ""}`);
  const group = r => r._group || (r.unable ? "unable" : (r.collecting_band || r.band || "none"));

  function filterFiles(all, run, params) {
    const q = query(params);
    for (const k of ["offset", "limit"])
      if (q.get(k) != null && !WHOLE.test(q.get(k))) return err("offset and limit must be whole numbers");
    const whole = (k, dflt) => (q.get(k) == null ? dflt : parseInt(q.get(k).replace(/_/g, ""), 10));
    const dec = current(localDecisions(run));
    const set = k => new Set(q.get(k).split(","));
    let rows = all.items;
    if (q.get("bucket")) { const w = set("bucket"); rows = rows.filter(r => w.has(r.bucket)); }
    if (q.get("access")) { const w = set("access"); rows = rows.filter(r => w.has(r.access)); }
    if (q.get("folder")) {
      const f = q.get("folder").replace(/\/+$/, "");
      rows = rows.filter(r => r.folder === f || (r.folder || "").startsWith(f + "/"));
    }
    if (q.get("flag")) rows = rows.filter(r => (r.flags || []).includes(q.get("flag")));
    if (q.get("q")) {
      const n = q.get("q").toLowerCase();
      rows = rows.filter(r => searchText(r).toLowerCase().includes(n));
    }
    if (q.get("band")) { const w = set("band"); rows = rows.filter(r => w.has(group(r))); }
    if (["sensitive", "unable", "attention", "relevant"].includes(q.get("view")))
      rows = rows.filter(r => (r._views || []).includes(q.get("view")));
    if (q.get("category")) rows = rows.filter(r => (r._categories || r.categories || []).includes(q.get("category")));
    if (q.get("sens")) rows = rows.filter(r => (r._sens || []).includes(q.get("sens")));
    if (q.get("cue")) rows = rows.filter(r => (r._cues || []).includes(q.get("cue")));
    if (q.get("understood")) { const w = set("understood"); rows = rows.filter(r => w.has(r.understood || "unknown")); }
    if (q.get("assessed")) { const w = set("assessed"); rows = rows.filter(r => w.has(r.assessed || "not_sent")); }
    if (q.get("raised") === "yes") rows = rows.filter(r => truthy(r.raised_by_access));
    if (q.get("issue")) rows = rows.filter(r => (r._issues || []).includes(q.get("issue")));
    const state = reviewState(dec);
    if (["yes", "no", "pending"].includes(q.get("decided"))) {
      const want = q.get("decided") === "yes" ? "decided" : q.get("decided") === "pending" ? "pending" : undefined;
      rows = rows.filter(r => state[r.file_uid] === want);
    }
    for (const [k, i] of [["retention", 0], ["access_decision", 1]])
      if (q.get(k)) rows = rows.filter(r => r.file_uid in dec && axes(dec[r.file_uid])[i] === q.get(k));
    if (q.get("decision")) rows = rows.filter(r => r.file_uid in dec && dec[r.file_uid].decision === q.get("decision"));
    const sort = q.get("sort") || "priority";
    rows = [...rows].sort(sort === "score" ? (a, b) => b.score - a.score
      : sort === "path" ? (a, b) => cmp(a.path, b.path)
      : (a, b) => ((ORDER[a.bucket] ?? 99) - (ORDER[b.bucket] ?? 99)) || (b.score - a.score) || cmp(a.path, b.path));
    const off = Math.max(0, whole("offset", 0));
    const lim = Math.max(0, Math.min(whole("limit", 200), 2000));
    const items = rows.slice(off, off + lim).map(r => {
      const item = Object.fromEntries(Object.entries(r).filter(([k]) => !k.startsWith("_")));
      const d = dec[r.file_uid];
      item.decision = d ? d.decision : null;
      item.review = state[r.file_uid] || null;
      if (d) [item.retention, item.access_decision, item.needs_review] = axes(d);
      return item;
    });
    return json({total: rows.length, offset: off, items});
  }

  /* ---------------------------------------------------------------- score */
  // Reviewer decisions against the answer key, as eval_triage.score_reviewers does. Each
  // listed file carries its key entry (_label) from the build; only this run's files count.
  function scoreReviewers(items, dec) {
    const label = dict(items.filter(r => r._label).map(r => [r.file_uid, r._label]));
    const rev = {decided_with_key: 0, missed_restrict: [], lost_high: [], restricted_not_sensitive: []};
    for (const [u, d] of Object.entries(dec)) {
      const lab = label[u];
      if (!lab) continue;
      let ret, acc, unfinished;
      if (isSplit(d)) { ret = d.retention || ""; acc = d.access_decision || ""; unfinished = !!d.pending; }
      else { [ret, acc] = LEGACY[d.decision] || ["", ""]; unfinished = d.decision === "unsure"; }
      if (unfinished) continue;
      rev.decided_with_key += 1;
      const item = {file_uid: u, path: d.path, detail: `${d.decision} by ${d.reviewer || "?"}`};
      if (lab.action === "restrict_sensitive" && acc !== "restrict") rev.missed_restrict.push(item);
      if (lab.relevance === "high" && ["leave", "exclude"].includes(ret) &&
          !(lab.action === "exclude_duplicate" && ret === "exclude")) rev.lost_high.push(item);
      if (acc === "restrict" && !lab.sensitive) rev.restricted_not_sensitive.push(item);
    }
    return rev;
  }

  /* --------------------------------------------------------------- export */
  const pyNum = v => (typeof v === "number" && Number.isInteger(v) ? v.toFixed(1) : v);
  function csvCell(v) {
    if (v === true) v = "True"; else if (v === false) v = "False";
    // As on the server: text a spreadsheet would run as a formula is written as text.
    else if (typeof v === "string" && /^[=+\-@\t\r]/.test(v)) v = "'" + v;
    const s = v == null ? "" : String(v);
    return /[",\r\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
  }
  function exportCsv(items, dec) {
    const cols = ["path", "bucket", "access", "band", "score", "decision", "relevance", "sensitivity",
      "agrees_with_pipeline", "reviewer", "note", "at", "file_uid",
      "retention", "access_decision", "review_status", "description_correction",
      "collecting_band", "raised_by_access"];
    const lines = [cols.join(",")];
    for (const r of items) {
      const d = dec[r.file_uid];
      const [ret, acc] = d ? axes(d) : ["", ""];
      const row = {path: r.path, bucket: r.bucket, access: r.access, band: r.band, score: pyNum(r.score),
        decision: d ? d.decision : "", relevance: d ? d.relevance : "", sensitivity: d ? (d.sensitivity || []).join(";") : "",
        agrees_with_pipeline: d ? d.agrees_with_pipeline : "", reviewer: d ? d.reviewer : "", note: d ? d.note : "",
        at: d ? d.at : "", file_uid: r.file_uid, retention: ret, access_decision: acc,
        review_status: d ? (pending(d) ? "pending" : "decided") : "", description_correction: d ? d.description_correction : "",
        collecting_band: r.collecting_band || r.band || "none", raised_by_access: truthy(r.raised_by_access)};
      lines.push(cols.map(c => csvCell(row[c])).join(","));
    }
    return lines.join("\r\n") + "\r\n";
  }

  /* -------------------------------------------------------------- routing */
  window.fetch = async function (input, opt = {}) {
    const url = new URL(typeof input === "string" ? input : input.url, location.href);
    const i = url.pathname.indexOf("/api/");
    if (i < 0) return realFetch(input, opt);
    const parts = url.pathname.slice(i + 5).split("/").filter(Boolean).map(decodeURIComponent);
    const method = (opt.method || "GET").toUpperCase();
    try {
      if (parts[0] === "app") {
        if (parts[1] === "config")
          return json({live: false, public_demo: false, static: true, max_upload_mb: 0, allow_remote: false, local_folders: false});
        if (["jobs", "sources", "profiles"].includes(parts[1]) && parts.length === 2) return json([]);
        return json({error: "not available in the static demo"}, 404);
      }
      if (parts[0] !== "runs") return json({error: "not found"}, 404);
      if (parts.length === 1) return json(await load("runs.json"));
      const run = parts[1], rest = parts.slice(2), base = `runs/${run}/`;
      const files = () => load(base + "files.json");
      const latest = () => current(localDecisions(run));
      if (rest[0] === "summary") {
        const [s, all] = await Promise.all([load(base + "summary.json"), files()]);
        const rc = reviewCounts(all.items, latest());
        const known = new Set(all.items.map(r => r.file_uid));
        const done = Object.values(latest()).filter(e => known.has(e.file_uid) && !pending(e));
        return json({...s, decided: rc.decided, pending: rc.pending,
          agreement: done.length ? Math.round(1000 * rc.agree_with_pipeline / done.length) / 1000 : null});
      }
      if (rest[0] === "folders") return json(await load(base + "folders.json"));
      if (rest[0] === "decisions") {
        if (method === "POST") {
          const all = await files();
          // Same order of refusals as the server: size first (in bytes), then JSON.
          const raw = typeof opt.body === "string" ? opt.body : "";
          const size = new TextEncoder().encode(raw).length;
          if (size <= 0 || size > 20000) return err("body missing or too large");
          let body;
          try { body = JSON.parse(raw); } catch (e) { return err("body is not JSON"); }
          return saveDecision(run, body, dict(all.items.map(r => [r.file_uid, r])));
        }
        return json(latest());
      }
      if (rest[0] === "dashboard") {
        const [d, all] = await Promise.all([load(base + "dashboard.json"), files()]);
        return json({...d, review: reviewCounts(all.items, latest())});
      }
      if (rest[0] === "score") {
        const [sc, all] = await Promise.all([load(base + "score.json"), files()]);
        return json({...sc, reviewers: scoreReviewers(all.items, latest())});
      }
      if (rest[0] === "export.csv") {
        const all = await files();
        return new Response(exportCsv(all.items, latest()), {status: 200, headers: {
          "Content-Type": "text/csv; charset=utf-8", "Content-Disposition": 'attachment; filename="decisions_export.csv"'}});
      }
      if (rest[0] === "review.json") {
        const [s, all] = await Promise.all([load(base + "summary.json").catch(() => ({})), files()]);
        const rc = reviewCounts(all.items, latest());
        return json({run, run_generated_at: s.generated_at ?? null, exported_at: new Date().toISOString(),
          stored: "this browser only", files: all.items.length,
          review: {decided: rc.decided, pending: rc.pending, open: rc.open},
          decisions: latest(), history: localDecisions(run)});
      }
      if (rest[0] === "files" && rest.length === 1) return filterFiles(await files(), run, url.searchParams);
      if (rest[0] === "files" && rest.length === 2) {
        const d = await load(`${base}files/${rest[1]}.json`);
        return json({...d, history: [...(d.history || []), ...localDecisions(run).filter(e => e.file_uid === rest[1])]});
      }
      return json({error: "not available in the static demo"}, 404);
    } catch (e) {
      return json({error: String(e.message || e)}, e.status || 404);
    }
  };
})();
