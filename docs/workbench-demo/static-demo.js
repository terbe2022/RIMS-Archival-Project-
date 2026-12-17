/* Static demo mode for GitHub Pages.
 *
 * Loaded before app.js only in the static build (scripts/build_static_demo.py). It answers
 * the app's /api/... calls from pre-built JSON in ./static-api/, so the real app runs with no
 * server: real pipeline output on synthetic and public-domain test collections. Nothing is
 * uploaded or run. Review decisions are kept in this browser only (localStorage).
 */
(function () {
  const ROOT = new URL("static-api/", document.baseURI).href;
  window.AW_API_ROOT = ROOT.replace(/\/$/, "");
  const realFetch = window.fetch.bind(window);
  const cache = {};
  const load = p => (cache[p] = cache[p] || realFetch(ROOT + p).then(r => {
    if (!r.ok) throw new Error("not part of the static demo");
    return r.json();
  }));
  const json = (body, status = 200) =>
    new Response(JSON.stringify(body), {status, headers: {"Content-Type": "application/json"}});
  const decKey = run => "aw.static.decisions." + run;
  const localDecisions = run => JSON.parse(localStorage.getItem(decKey(run)) || "[]");
  const current = run => Object.fromEntries(localDecisions(run).map(e => [e.file_uid, e]));
  const ORDER = {restricted: 0, review: 1, keep_with_warning: 2, redact_then_release: 3, unread: 4,
                 keep_core: 5, keep_context: 6, low_value: 7, exclude_duplicate: 8, exclude_system: 9};

  function filterFiles(all, run, q) {
    const dec = current(run);
    const set = k => new Set(q.get(k).split(","));
    let rows = all.items;
    if (q.get("bucket")) { const w = set("bucket"); rows = rows.filter(r => w.has(r.bucket)); }
    if (q.get("access")) { const w = set("access"); rows = rows.filter(r => w.has(r.access)); }
    if (q.get("folder")) {
      const f = q.get("folder").replace(/\/$/, "");
      rows = rows.filter(r => r.folder === f || (r.folder || "").startsWith(f + "/"));
    }
    if (q.get("flag")) rows = rows.filter(r => (r.flags || []).includes(q.get("flag")));
    if (q.get("q")) {
      const n = q.get("q").toLowerCase();
      rows = rows.filter(r => `${r.path} ${r.title || ""} ${r._summary || ""}`.toLowerCase().includes(n));
    }
    if (q.get("band")) { const w = set("band"); rows = rows.filter(r => w.has(r.band || "none")); }
    if (q.get("view")) rows = rows.filter(r => (r._views || []).includes(q.get("view")));
    if (q.get("decided") === "yes" || q.get("decided") === "no")
      rows = rows.filter(r => (r.file_uid in dec) === (q.get("decided") === "yes"));
    const sort = q.get("sort") || "priority";
    rows = [...rows].sort(sort === "score" ? (a, b) => b.score - a.score
      : sort === "path" ? (a, b) => a.path.localeCompare(b.path)
      : (a, b) => ((ORDER[a.bucket] ?? 99) - (ORDER[b.bucket] ?? 99)) || (b.score - a.score) || a.path.localeCompare(b.path));
    const off = +(q.get("offset") || 0), lim = Math.min(+(q.get("limit") || 200), 2000);
    const items = rows.slice(off, off + lim).map(r => {
      const {_summary, _views, ...item} = r;
      item.decision = dec[r.file_uid] ? dec[r.file_uid].decision : null;
      return item;
    });
    return {total: rows.length, offset: off, items};
  }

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
      if (rest[0] === "summary") return json(await load(base + "summary.json"));
      if (rest[0] === "folders") return json(await load(base + "folders.json"));
      if (rest[0] === "decisions") {
        if (method === "POST") {
          const body = JSON.parse(opt.body || "{}");
          if (!body.file_uid || !body.decision) return json({error: "file_uid and decision are required"}, 400);
          const all = localDecisions(run);
          all.push({...body, at: new Date().toISOString(), stored: "this browser only"});
          localStorage.setItem(decKey(run), JSON.stringify(all));
          return json({ok: true});
        }
        return json(current(run));
      }
      if (rest[0] === "dashboard") return json(await load(base + "dashboard.json"));
      if (rest[0] === "score") return json(await load(base + "score.json"));
      if (rest[0] === "files" && rest.length === 1) return json(filterFiles(await load(base + "files.json"), run, url.searchParams));
      if (rest[0] === "files" && rest.length === 2) {
        const d = await load(`${base}files/${rest[1]}.json`);
        return json({...d, history: [...(d.history || []), ...localDecisions(run).filter(e => e.file_uid === rest[1])]});
      }
      return json({error: "not available in the static demo"}, 404);
    } catch (e) {
      return json({error: String(e.message || e)}, 404);
    }
  };
})();
