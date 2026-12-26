/* Archives Accession Workbench — live app.
 * Screens follow Gauri's V4 prototype (docs/design/prototype-v4): Home, Create a new intake,
 * Saved drafts, Submitted intakes, Content review (dashboard + file list + file review), Export.
 * Everything real goes through the review server API (scripts/review_server.py):
 *   /api/app/*   start and watch pipeline runs     /api/runs/*  results, decisions, exports
 * No framework, no build step: one file, so a feature can be added or removed in one place.
 */
"use strict";
const $ = (s, el = document) => el.querySelector(s);
const esc = v => String(v ?? "").replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
const enc = encodeURIComponent;
const apiRoot = () => window.AW_API_ROOT || "/api";   // static demo serves files from ./static-api
const runPath = run => enc(run);   // the server splits on "/" before decoding, so a run name travels as one segment
const S = {config: null, sources: [], profiles: [], runs: [], jobs: [], poll: null, list: null,
  run: sessionStorage.getItem("aw.run") || "", advance: null, opener: null, open: null};

async function api(path, opt = {}) {
  const r = await fetch(path, opt);
  const ct = r.headers.get("content-type") || "";
  const body = ct.includes("json") ? await r.json() : await r.text();
  if (!r.ok) throw new Error((body && body.error) || `${r.status} ${r.statusText}`);
  return body;
}
const reviewer = () => localStorage.getItem("aw.reviewer") || "";

const BANDS = [["high", "High"], ["mid", "Moderate"], ["low", "Low"], ["none", "Not relevant"], ["unable", "Unable to assess"]];
const BUCKET_LABEL = {keep_core: "Keep", keep_context: "Keep for context", restricted: "Restrict", review: "Needs review",
  keep_with_warning: "Keep with harmful-content statement", redact_then_release: "Redact, then release", unread: "Not read yet",
  low_value: "Low value", exclude_duplicate: "Duplicate", exclude_system: "System file"};
const DECISIONS = [["keep", "Retain"], ["keep_context", "Retain for context"], ["restrict", "Restrict access"],
  ["warn", "Retain with harmful-content statement"], ["redact", "Redact, then release"], ["leave", "Do not retain"],
  ["exclude", "Exclude (duplicate or system)"], ["unsure", "Further review needed"]];
// A review answers two separate questions. Either can be left open and settled later.
const RETENTION = [["keep", "Retain"], ["keep_context", "Retain for context"], ["leave", "Do not retain"],
  ["exclude", "Exclude (duplicate or system)"]];
const ACCESS_DECISION = [["open", "Open"], ["restrict", "Restrict access"], ["warn", "Open with harmful-content statement"],
  ["redact", "Redact, then release"]];
const ACCESS_LABEL = {open: "open", warn: "open with harmful-content statement", redact: "redact, then release",
  restricted: "restrict", unresolved: "none — unresolved, a person must decide",
  not_assessed: "none — content not read, not assessed"};
const SENS = ["human_remains", "indigenous_cultural", "racialized_content", "hate_symbol", "graphic_violence", "nudity",
  "medical", "sensitive_location", "minor_child", "hr_personnel", "ferpa_student", "credentials", "financial_personal",
  "pii_ssn", "pii_contact", "other"];
const PURPOSES = [["archival_accession", "Archival accession (appraise a transfer)"], ["research_question", "Research question"],
  ["records_request", "Records request (FOIA / subpoena)"], ["sensitive_data_screen", "Sensitive-data screen before sharing"],
  ["departure_handoff", "Departing employee hand-off"], ["retention_review", "Retention review"], ["corpus_building", "Build a teaching / research corpus"]];

/* ------------------------------------------------------------------ routing */
const ROUTES = {home: viewHome, new: viewNew, drafts: viewDrafts, intakes: viewIntakes, progress: viewProgress,
  review: viewReview, files: viewFiles, export: viewExport};
window.addEventListener("hashchange", route);
async function route() {
  clearInterval(S.poll);
  closeDrawer({restoreFocus: false});
  const [name, ...rest] = (location.hash.replace(/^#\/?/, "") || "home").split("/");
  const tab = {progress: "intakes", files: "review"}[name] || name;
  document.querySelectorAll("#tabs a").forEach(a => a.classList.toggle("on", a.dataset.tab === tab));
  // Each visit draws into its own container. A view that finishes loading after the user
  // has moved on writes into a container that is no longer on the page, so it cannot
  // replace the screen now showing.
  const outer = $("#main"), main = document.createElement("div");
  // A filter or the accession selector redraws the screen. Remember which control had the
  // keyboard so it can have it back, instead of throwing focus to the top of the page.
  const had = document.activeElement, hadId = had && had.id && outer.contains(had) ? had.id : "";
  main.innerHTML = `<p class="muted">Loading…</p>`;
  outer.replaceChildren(main);
  try { await (ROUTES[name] || viewHome)(main, rest.map(decodeURIComponent)); }
  catch (e) {
    if (main.isConnected) {
      // A screen that could not load says so and offers another try; the tab link alone
      // would do nothing, because the address has not changed.
      const net = e instanceof TypeError || /failed to fetch|networkerror|load failed/i.test(e.message || "");
      main.innerHTML = `<div class="err" role="alert">${net ? "This screen could not be loaded: the server did not answer."
        : `This screen could not be loaded: ${esc(e.message)}`}</div>
        <div class="btns"><button class="btn" id="screenretry">Try again</button></div>`;
      $("#screenretry", main).onclick = () => route();
    }
  }
  if (!main.isConnected) return;
  const back = hadId && main.querySelector("#" + CSS.escape(hadId));
  if (back && !back.disabled) back.focus({preventScroll: true});
  else outer.focus({preventScroll: true});
}
// Keyboard users can jump past the header and tabs straight to the screen's content.
function addSkipLink() {
  if ($("#skip")) return;
  const a = document.createElement("a");
  a.id = "skip"; a.href = "#main"; a.textContent = "Skip to main content";
  const off = "position:absolute;left:-9999px;top:0", on = "position:fixed;left:8px;top:8px;z-index:1000;background:#fff;color:#164d48;padding:8px 12px;border:2px solid #164d48;border-radius:4px";
  a.style.cssText = off;
  a.onfocus = () => a.style.cssText = on;
  a.onblur = () => a.style.cssText = off;
  a.onclick = e => { e.preventDefault(); $("#main").focus(); };
  document.body.prepend(a);
}
const onFiles = () => /^#\/?files\//.test(location.hash);

async function boot() {
  addSkipLink();
  S.config = await api("/api/app/config");
  if (S.config.live) {
    [S.sources, S.profiles] = await Promise.all([api("/api/app/sources"), api("/api/app/profiles")]);
  }
  $("#mode").innerHTML = S.config.static
    ? `<b>Demo</b>Real pipeline output on test collections`
    : S.config.public_demo
    ? `<b>Public demo</b>Sample collections and your own uploads`
    : S.config.live ? `<b>Internal</b>Live runs on this server` : `<b>Review only</b>Runs are started on the server`;
  const ban = $("#banner");
  if (S.config.static) {
    ban.hidden = false;
    ban.textContent = "Demo with synthetic and public-domain test collections only. These are real pipeline runs, but nothing new " +
      "is run here and nothing is uploaded. Review decisions you make are kept only in this browser. " +
      "To run it on your own files, download the desktop version (see the project README).";
  } else if (S.config.public_demo) {
    ban.hidden = false;
    ban.textContent = "Public demo. Use the sample collections or upload files you are free to share. Do not upload private, " +
      "restricted or personal material. Uploads and runs here can be seen by other visitors and are cleared regularly.";
  }
  route();
}

/* --------------------------------------------------------------------- home */
function viewHome(main) {
  main.innerHTML = `
  <div class="grid2"><div>
    <h2>Describe a collection. The pipeline reads every file. You decide.</h2>
    <p class="lead">The workbench takes in a transfer, reads each file, suggests what to keep and who may see it,
      and gives an archivist a place to record the final decision.</p>
    <div class="card"><h3>How a run works</h3><ol>
      <li><b>Intake.</b> Describe the collection and choose its files: upload them, or point at a connected folder.</li>
      <li><b>Plain-code pass.</b> Every file is listed and fingerprinted. Duplicates, system files and formats are handled without AI.</li>
      <li><b>Model pass.</b> Only files that need judgment go to a model (text or vision); the model is a setting, not code.</li>
      <li><b>Assessment.</b> Relevance to your collecting priorities, possible sensitivity, and a suggested access level, each with evidence.</li>
      <li><b>Your review.</b> Accept, restrict, redact or set aside each file. Decisions are kept with who made them and when.</li>
      <li><b>Export.</b> Download the results: file list with decisions, report, restricted list, redacted copies.</li></ol></div>
    <div class="btns"><a class="btn primary" href="#/new">Create a new intake</a>
      <a class="btn" href="#/intakes">Submitted intakes</a><a class="btn" href="#/review">Content review</a></div>
  </div><div>
    <div class="card tint"><h3>Before you begin</h3>
      <p class="muted">Required fields need an answer or an explicit Unknown. You can save an intake as a draft before adding files.</p>
      <p class="muted">Suggestions from the system are never final decisions. Nothing is deleted: "Do not retain" is a recommendation for the archivist.</p></div>
    <div class="card"><h3>This server</h3><p class="muted">${S.config.live
      ? `${S.sources.length} connected source(s), ${S.profiles.filter(p => p.allowed).length} model setting(s) available.`
      : "Live runs are off. You can review runs already on the server."}</p></div>
  </div></div>`;
}

/* ------------------------------------------------------------- intake form */
const FIELDS = [
  ["01 · Collection information", [
    ["title", "Accession title", "Give this accession a recognizable title so you can identify it later.", "text", true],
    ["row", ["accession_id", "Official accession identifier", "If one has been assigned.", "text"],
            ["record_series", "Record series", "The record series this material belongs to.", "text", true, true]],
    ["row", ["date_received", "Date received", "When the archives received this material.", "date", true, true],
            ["years", "Start year – End year", "Earliest and latest year covered.", "years", true, true]],
    ["row", ["archivist", "Responsible archivist", "", "text"],
            ["source_location", "Source location", "Where the originals are stored or came from.", "text", true, true]]]],
  ["02 · Creator / creating unit", [
    ["row", ["creator", "Name of creator or creating unit", "Who originally created these records?", "text"],
            ["creator_role", "Creator or creating unit role", "What position or responsibility did the creator have?", "text"]],
    ["other_notes", "Other notes", "The records' history: when the creator was active, who transferred them, how they reached the archives.", "area"]]],
  ["03 · Collection context", [
    ["functions", "Functions and activities", "What work did this person or office do?", "area", true, true],
    ["website", "Creator or creating unit website", "", "text"],
    ["subjects", "Subjects", "What topics do these records concern?", "text", true, true],
    ["vocabulary", "Relevant controlled vocabulary", "Terms the system should use when describing and assessing relevance.", "area"],
    ["other_context", "Other", "A project, event or organizational change that would help someone understand this collection.", "area"]]],
  ["04 · Appraisal and scope", [
    ["priorities", "Appraisal priorities", "What is most important to keep, and why? These guide the relevance assessment.", "area"],
    ["out_of_scope", "Out of scope", "What falls outside what you collect. This guides assessment; it does not authorize deletion.", "area"],
    ["appraisal_questions", "Appraisal questions", "Questions that need an archivist's judgment.", "area"],
    ["question", "Research or request question", "For a research question or records request: the question itself.", "area"],
    ["policy_reference", "Collecting-policy reference", "", "text"]]],
  ["05 · Known restrictions and concerns", [
    ["restriction_status", "Restriction status", "", "select", true, false,
      ["Known restrictions", "Potential concerns — needs review", "No known restrictions", "Unknown — not checked"]],
    ["restriction_details", "Restriction details", "Known or possible access or use restrictions, who gave the instruction and any end date.", "area"]]],
];

function fieldHTML(f, v) {
  if (f[0] === "row") return `<div class="row">${f.slice(1).map(x => `<div>${fieldHTML(x, v)}</div>`).join("")}</div>`;
  const [id, label, hint, type, req, unknown, opts] = f;
  let input;
  if (type === "area") input = `<textarea id="f_${id}">${esc(v[id])}</textarea>`;
  else if (type === "select") input = `<select id="f_${id}"><option value="">Choose one…</option>${opts.map(o => `<option ${v[id] === o ? "selected" : ""}>${esc(o)}</option>`).join("")}</select>`;
  else if (type === "years") input = `<div class="row"><input type="text" id="f_start_year" placeholder="Start year" aria-label="Start year" value="${esc(v.start_year)}">
      <input type="text" id="f_end_year" placeholder="End year" aria-label="End year" value="${esc(v.end_year)}"></div>`;
  else input = `<input type="${type === "date" ? "date" : "text"}" id="f_${id}" value="${esc(v[id])}">`;
  const unk = unknown ? `<label class="muted"><input type="checkbox" id="u_${id}" aria-label="${esc(label)}: unknown" ${v["unknown_" + id] ? "checked" : ""}> Unknown</label>` : "";
  return `<label class="f" for="f_${id}">${esc(label)}${req ? " *" : ""}</label>${hint ? `<div class="hint">${esc(hint)}</div>` : ""}${input}${unk}`;
}
// "Unknown" is an answer of its own: choosing it clears the field and switches it off,
// so an intake cannot say both "Unknown" and a value.
function bindUnknown() {
  document.querySelectorAll("[id^=u_]").forEach(u => {
    const id = u.id.slice(2);
    const inputs = (id === "years" ? ["start_year", "end_year"] : [id]).map(k => $("#f_" + k)).filter(Boolean);
    // Ticking Unknown sets the value aside; un-ticking brings it back, so a slip costs nothing.
    const apply = () => inputs.forEach(el => {
      if (u.checked) { if (el.value) el.dataset.before = el.value; el.value = ""; }
      else if (!el.value && el.dataset.before) { el.value = el.dataset.before; delete el.dataset.before; }
      el.disabled = u.checked;
    });
    u.onchange = () => { apply(); inputs.forEach(clearFieldError); };
    if (u.checked) apply();
  });
}
// Required fields need an answer or an explicit Unknown. Returns the problems found, marks
// each field and puts the keyboard on the first one.
const REQUIRED = FIELDS.flatMap(([, fs]) => fs.flatMap(f => f[0] === "row" ? f.slice(1) : [f])).filter(f => f[4]);
function clearFieldError(el) {
  if (!el) return;
  el.removeAttribute("aria-invalid"); el.removeAttribute("aria-describedby");
  const m = document.getElementById("e_" + el.id); if (m) m.remove();
}
function fieldError(el, text) {
  clearFieldError(el);
  el.setAttribute("aria-invalid", "true");
  const m = document.createElement("div");
  m.id = "e_" + el.id; m.className = "hint fielderr"; m.style.cssText = "color:var(--red);font-weight:600;margin-top:4px";
  m.textContent = text;
  el.setAttribute("aria-describedby", m.id);
  (el.closest(".row > input") ? el.parentElement : el).after(m);
}
function validateIntake() {
  const problems = [];
  document.querySelectorAll("#form [aria-invalid]").forEach(clearFieldError);
  const bad = (el, label, text) => { fieldError(el, text); problems.push({el, label}); };
  for (const [id, label, , type] of REQUIRED) {
    const unknown = ($("#u_" + id) || {}).checked;
    if (type === "years") {
      if (unknown) continue;
      const a = $("#f_start_year"), b = $("#f_end_year"), top = new Date().getFullYear() + 1;
      const year = el => { const t = el.value.trim(); return /^\d{4}$/.test(t) && +t >= 1000 && +t <= top ? +t : null; };
      const ya = year(a), yb = year(b);
      if (!a.value.trim() && !b.value.trim()) bad(a, label, "Enter the start and end year, or tick Unknown.");
      else if (ya === null) bad(a, "Start year", `Start year must be a four-digit year no later than ${top}.`);
      else if (yb === null) bad(b, "End year", `End year must be a four-digit year no later than ${top}.`);
      else if (ya > yb) bad(b, "End year", "End year cannot be earlier than the start year.");
      continue;
    }
    const el = $("#f_" + id);
    if (!el || unknown) continue;
    if (!el.value.trim()) bad(el, label, type === "select" ? "Choose one. Nothing is assumed."
      : $("#u_" + id) ? "Enter a value, or tick Unknown." : "Enter a value.");
  }
  if (problems.length) problems[0].el.focus();
  return problems.map(p => p.label);
}
function readForm() {
  const v = {};
  document.querySelectorAll("[id^=f_]").forEach(el => v[el.id.slice(2)] = el.type === "text" ? el.value.trim() : el.value);
  document.querySelectorAll("[id^=u_]").forEach(el => { if (el.checked) v["unknown_" + el.id.slice(2)] = true; });
  return v;
}

async function viewNew(main, [draftId]) {
  const drafts = JSON.parse(localStorage.getItem("aw.drafts") || "{}");
  const d = (draftId && drafts[draftId]) || {id: "d" + Date.now(), intake: {}, purpose: "archival_accession", model_profile: "offline"};
  const live = S.config.live;
  const srcOpts = S.sources.map(s => `<option value="${esc(s.name)}" ${s.available ? "" : "disabled"}>${esc(s.label)}${s.available ? "" : " (not available)"}</option>`).join("");
  const profOpts = S.profiles.map(p => `<option value="${esc(p.name)}" ${p.allowed ? "" : "disabled"} ${d.model_profile === p.name ? "selected" : ""}>${esc(p.name)} · ${p.roles.length ? p.roles.join(" + ") : "no model, plain code only"}${p.remote ? " · remote" : ""}${p.allowed ? "" : " (not allowed here)"}</option>`).join("");
  main.innerHTML = `
  <div style="display:flex;justify-content:space-between;align-items:center"><h2>Create a new intake</h2><span class="chip">Draft · not submitted</span></div>
  <div class="grid2"><div>
    <form id="form" onsubmit="return false">
      <div class="card"><label class="f" for="purpose">What is this run for?</label>
        <div class="hint">The same pipeline serves other university work; the purpose changes what it looks for.</div>
        <select id="purpose">${PURPOSES.map(([k, l]) => `<option value="${k}" ${d.purpose === k ? "selected" : ""}>${esc(l)}</option>`).join("")}</select></div>
      ${FIELDS.map(([title, fs], i) => `<div class="card"><div class="section-title">${esc(title)}${i === 0 ? '<span class="req">Required fields need an answer or an explicit Unknown.</span>' : ""}</div>
        ${fs.map(f => fieldHTML(f, d.intake)).join("")}</div>`).join("")}
      <div class="card"><div class="section-title">06 · Files to assess</div>
        ${live ? `<div class="opts" id="srckind">
          <label><input type="radio" name="kind" value="upload" checked> Upload files, a folder or a .zip</label>
          ${S.config.local_folders ? `<label><input type="radio" name="kind" value="folder"> A folder on this computer</label>` : ""}
          ${S.sources.length ? `<label><input type="radio" name="kind" value="source"> Use a connected folder</label>` : ""}</div>
        <div id="k_folder" hidden><label class="f" for="folderpath">Folder path</label>
          <input type="text" id="folderpath" placeholder="e.g. C:\\Users\\you\\Documents\\Accession 2026-14">
          <div class="hint">Files are read where they are. Nothing is copied or uploaded; only files that need a model's judgment are sent to the model service you choose below.</div></div>
        <div id="k_upload"><div class="dropzone" id="drop">Drag files or a folder here, or
          <label class="btn small"><input type="file" id="pick_files" multiple hidden> Select files</label>
          <label class="btn small"><input type="file" id="pick_dir" webkitdirectory multiple hidden> Select folder</label>
          <div class="muted" style="margin-top:6px">Limit ${S.config.max_upload_mb} MB per intake. A .zip is unpacked on the server.</div></div>
          <div id="picked" class="muted" style="margin-top:6px">No files selected.</div></div>
        <div id="k_source" hidden><label class="f" for="src">Connected folder</label><select id="src">${srcOpts}</select>
          <div class="hint" id="srcdesc"></div>
          <label class="f" for="subpath">Sub-folder (optional)</label><input type="text" id="subpath" placeholder="e.g. 2019/Committee">
        </div>
        <label class="f" for="profile">Model setting</label>
        <div class="hint">"offline" uses plain code only and calls no model. Other settings send only the files that need judgment.</div>
        <select id="profile">${profOpts}</select>
        <label class="f" for="scope">Files the model reads</label>
        <select id="scope"><option value="uncertain" ${d.model_scope !== "all" ? "selected" : ""}>Only files plain code is unsure about (about 15%, fastest)</option>
          <option value="all" ${d.model_scope === "all" ? "selected" : ""}>Every file that needs a model: images, scans, unclear text (best for image collections)</option></select>`
        : `<p class="muted">Live runs are off on this server. Save the intake as a draft; an administrator can run it.</p>`}
      </div>
      <div class="btns"><button class="btn" id="save">Save draft</button>
        ${live ? `<button class="btn primary" id="submit">Submit intake and start</button>` : ""}
        <span class="muted" id="status"></span></div>
      <div class="meter" id="meter" hidden><i></i></div>
      <div id="formerr"></div>
    </form>
  </div><div>
    <div class="card tint"><h3>How this information is used</h3>
      <p class="muted">Creator, provenance and collection context support descriptions written by the system.</p>
      <p class="muted">Appraisal priorities and scope drive a separate relevance assessment. Restrictions you record here are carried
        onto every file and shown next to anything the system detects.</p></div>
    ${live && S.sources.some(s => s.has_intake) ? `<div class="card"><h3>Try a sample collection</h3>
      <p class="muted">Fill the form from a synthetic or public-domain test collection and run it for real.</p>
      <select id="sample">${S.sources.filter(s => s.has_intake).map(s => `<option value="${esc(s.name)}">${esc(s.label)}</option>`).join("")}</select>
      <div class="btns"><button class="btn" id="fill">Fill sample intake</button></div></div>` : ""}
  </div></div>`;

  bindUnknown();
  let picked = [];
  const showPicked = () => $("#picked").textContent = picked.length
    ? `${picked.length} file(s), ${(picked.reduce((a, f) => a + f.file.size, 0) / 1048576).toFixed(1)} MB selected.` : "No files selected.";
  const add = files => { for (const f of files) picked.push({file: f, path: f.webkitRelativePath || f.relPath || f.name}); showPicked(); };
  if (live) {
    $("#pick_files").onchange = e => add(e.target.files);
    $("#pick_dir").onchange = e => add(e.target.files);
    const drop = $("#drop");
    drop.ondragover = e => { e.preventDefault(); drop.classList.add("over"); };
    drop.ondragleave = () => drop.classList.remove("over");
    drop.ondrop = async e => { e.preventDefault(); drop.classList.remove("over"); add(await droppedFiles(e.dataTransfer)); };
    const kind = () => (document.querySelector("input[name=kind]:checked") || {}).value;
    document.querySelectorAll("input[name=kind]").forEach(r => r.onchange = () => {
      $("#k_upload").hidden = kind() !== "upload"; $("#k_source").hidden = kind() !== "source";
      if ($("#k_folder")) $("#k_folder").hidden = kind() !== "folder"; });
    const desc = () => { const s = S.sources.find(x => x.name === $("#src").value); $("#srcdesc").textContent = s ? s.description : ""; };
    if ($("#src")) { $("#src").onchange = desc; desc(); }
    if ($("#fill")) $("#fill").onclick = async () => {
      const name = $("#sample").value;
      const intake = await api(`/api/app/sources/${enc(name)}/intake`);
      viewNewFill(intake);
      const r = document.querySelector("input[name=kind][value=source]");
      if (r) { r.checked = true; r.onchange(); $("#src").value = name; desc(); }
    };
  }
  const collect = () => ({...d, intake: readForm(), purpose: $("#purpose").value, model_profile: $("#profile") ? $("#profile").value : d.model_profile, model_scope: $("#scope") ? $("#scope").value : d.model_scope,
    saved_at: new Date().toISOString()});
  $("#save").onclick = () => {
    const all = JSON.parse(localStorage.getItem("aw.drafts") || "{}");
    all[d.id] = collect();
    localStorage.setItem("aw.drafts", JSON.stringify(all));
    $("#status").textContent = "Draft saved in this browser." + (picked.length ? " Selected files are not kept with a draft; choose them again before submitting." : "");
  };
  if (live) $("#submit").onclick = async () => {
    const form = collect(), err = $("#formerr");
    err.innerHTML = "";
    const missing = validateIntake();
    const kind = document.querySelector("input[name=kind]:checked").value;
    if (kind === "upload" && !picked.length) missing.push("files to assess");
    if (kind === "folder" && !$("#folderpath").value.trim()) missing.push("the folder path");
    if (kind === "upload" && picked.reduce((a, f) => a + f.file.size, 0) > S.config.max_upload_mb * 1048576)
      missing.push(`files under the ${S.config.max_upload_mb} MB limit (or a connected folder)`);
    if (missing.length) { err.innerHTML = `<div class="err" role="alert">Please complete: ${esc(missing.join(", "))}.</div>`; return; }
    $("#submit").disabled = true;
    try {
      $("#status").textContent = "Creating the intake…";
      const source = kind === "upload" ? {kind: "upload"}
        : kind === "folder" ? {kind: "folder", path: $("#folderpath").value.trim()}
        : {kind: "source", name: $("#src").value, subpath: $("#subpath").value};
      const job = await api("/api/app/jobs", {method: "POST", headers: {"Content-Type": "application/json"},
        body: JSON.stringify({intake: form.intake, purpose: form.purpose, model_profile: form.model_profile, model_scope: form.model_scope, source, submitted_by: reviewer()})});
      if (kind === "upload") await uploadAll(job.id, picked);
      $("#status").textContent = "Starting the run…";
      await api(`/api/app/jobs/${enc(job.id)}/start`, {method: "POST", headers: {"Content-Length": "0"}});
      const all = JSON.parse(localStorage.getItem("aw.drafts") || "{}");
      delete all[d.id]; localStorage.setItem("aw.drafts", JSON.stringify(all));
      location.hash = `#/progress/${enc(job.id)}`;
    } catch (e) {
      err.innerHTML = `<div class="err">${esc(e.message)}</div>`; $("#submit").disabled = false; $("#status").textContent = "";
    }
  };
}
function viewNewFill(intake) {
  document.querySelectorAll("[id^=u_]").forEach(u => { u.checked = !!intake["unknown_" + u.id.slice(2)]; u.onchange && u.onchange(); });
  for (const [k, v] of Object.entries(intake)) { const el = $("#f_" + k); if (el && !el.disabled) el.value = v; }
}
async function droppedFiles(dt) {
  const out = [];
  const walk = (entry, prefix) => new Promise(res => {
    if (entry.isFile) entry.file(f => { f.relPath = prefix + f.name; out.push(f); res(); });
    else if (entry.isDirectory) {
      const r = entry.createReader(), all = [];
      const read = () => r.readEntries(async es => { if (!es.length) { for (const e of all) await walk(e, prefix + entry.name + "/"); res(); } else { all.push(...es); read(); } });
      read();
    } else res();
  });
  const items = [...(dt.items || [])].map(i => i.webkitGetAsEntry && i.webkitGetAsEntry()).filter(Boolean);
  if (!items.length) return [...dt.files];
  for (const e of items) await walk(e, "");
  return out;
}
async function uploadAll(jobId, picked) {
  const meter = $("#meter"), bar = meter.firstElementChild;
  meter.hidden = false;
  const total = picked.reduce((a, f) => a + f.file.size, 0) || 1;
  let sent = 0, i = 0;
  for (const p of picked) {
    $("#status").textContent = `Uploading ${++i} of ${picked.length}: ${p.path}`;
    await api(`/api/app/jobs/${enc(jobId)}/files?path=${enc(p.path)}`, {method: "POST", body: p.file,
      headers: {"Content-Type": "application/octet-stream"}});
    sent += p.file.size; bar.style.width = `${Math.round(100 * sent / total)}%`;
  }
}

/* -------------------------------------------------------- drafts / intakes */
function viewDrafts(main) {
  const drafts = Object.values(JSON.parse(localStorage.getItem("aw.drafts") || "{}"));
  main.innerHTML = `<h2>Saved Draft Intakes</h2><p class="lead">Drafts are kept in this browser until you submit them.</p>
    <div class="card list">${drafts.length ? drafts.map(d => `<div class="item"><div><div class="ti">${esc(d.intake.title || "Untitled draft")}</div>
      <div class="muted">Saved ${esc((d.saved_at || "").replace("T", " ").slice(0, 16))} · ${esc(PURPOSE_LABEL(d.purpose))}</div></div>
      <div><a class="btn small" href="#/new/${enc(d.id)}">Open draft</a> <button class="btn small" data-del="${esc(d.id)}">Delete</button></div></div>`).join("")
      : `<p class="muted">No saved drafts. Start one from <a href="#/new">Create a new intake</a>.</p>`}</div>`;
  main.querySelectorAll("[data-del]").forEach(b => b.onclick = () => {
    const all = JSON.parse(localStorage.getItem("aw.drafts") || "{}"); delete all[b.dataset.del];
    localStorage.setItem("aw.drafts", JSON.stringify(all)); viewDrafts(main); });
}

const STATUS_CHIP = {draft: "unk", queued: "warn", running: "warn", done: "ok", failed: "bad"};
async function viewIntakes(main) {
  const [jobs, runs] = await Promise.all([S.config.live ? api("/api/app/jobs") : [], api("/api/runs")]);
  const jobRuns = new Set(jobs.map(j => j.run));
  const other = runs.filter(r => !jobRuns.has(r.run));
  main.innerHTML = `<h2>Submitted Intakes</h2><p class="lead">Every intake submitted here, with its run status. Earlier runs started on the server are listed below.</p>
    <div class="card"><table class="t"><thead><tr><th>Accession</th><th>Status</th><th>Source</th><th>Model</th><th>Submitted</th><th></th></tr></thead><tbody>
    ${jobs.length ? jobs.map(j => `<tr><td><b>${esc(j.title)}</b><div class="muted">${esc(PURPOSE_LABEL(j.purpose))}</div></td>
      <td><span class="chip ${STATUS_CHIP[j.status] || ""}">${esc(j.status)}</span>${j.error ? `<div class="muted">${esc(j.error)}</div>` : ""}</td>
      <td>${esc(j.source.kind === "upload" ? `upload · ${j.files_received} files` : j.source.label + (j.source.subpath ? " / " + j.source.subpath : ""))}</td>
      <td>${esc(j.model_profile)}</td><td>${esc((j.created_at || "").replace("T", " ").slice(0, 16))}</td>
      <td style="white-space:nowrap"><a class="btn small" href="#/progress/${enc(j.id)}">Progress</a>
        ${j.status === "done" ? `<a class="btn small primary" href="#/review/${enc(j.run)}">Content review</a>` : ""}
        ${j.status === "draft" ? `<button class="btn small" data-remove="${esc(j.id)}" data-title="${esc(j.title)}">Remove</button>` : ""}</td></tr>`).join("")
      : `<tr><td colspan="6" class="muted">${S.config.live ? "Nothing submitted yet." : "Live runs are off on this server."}</td></tr>`}
    </tbody></table></div>
    ${other.length ? `<h3 class="serif">Earlier runs on this server</h3><div class="card"><table class="t"><tbody>
      ${other.map(r => `<tr><td><b>${esc(r.title || r.run)}</b><div class="muted">${esc(r.run)}</div></td><td>${esc(r.files ?? "")} files</td>
      <td>${esc(r.purpose ? PURPOSE_LABEL(r.purpose) : "")}</td><td><a class="btn small" href="#/review/${enc(r.run)}">Content review</a></td></tr>`).join("")}</tbody></table></div>` : ""}
    <p class="muted" id="jobmsg" role="status"></p>`;
  // An intake that never started (for example after a failed upload) can be removed.
  // The first press asks; the second, on the same button, removes.
  main.querySelectorAll("[data-remove]").forEach(b => b.onclick = async () => {
    const msg = $("#jobmsg");
    if (b.dataset.armed !== "1") {
      b.dataset.armed = "1"; b.textContent = "Confirm remove";
      if (msg) msg.textContent = `Remove "${b.dataset.title}" and any files uploaded to it? Select Confirm remove, or leave this page to keep it.`;
      return;
    }
    b.disabled = true;
    try {
      await api(`/api/app/jobs/${enc(b.dataset.remove)}`, {method: "DELETE"});
      if (main.isConnected) { await viewIntakes(main); const m = $("#jobmsg"); if (m) m.textContent = "Removed."; }
    } catch (e) {
      b.disabled = false; b.dataset.armed = ""; b.textContent = "Remove";
      if (msg) msg.textContent = `Not removed: ${e.message}`;
    }
  });
}

async function viewProgress(main, [jobId]) {
  const draw = async () => {
    const p = await api(`/api/app/jobs/${enc(jobId)}/progress`);
    if (!main.isConnected) return;            // the user left this screen while it loaded
    const j = p.job, running = j.status === "running";
    let firstOpen = true;
    main.innerHTML = `<div class="steps"><div>Intake</div><div class="on">Processing</div><div>Content review</div><div>Export review results</div></div>
      <h2>Processing</h2><p class="lead">${esc(j.id)} · <span class="chip ${STATUS_CHIP[j.status]}">${esc(j.status)}</span>
        ${j.status === "queued" && j.queue_position ? ` · position ${j.queue_position} in the queue` : ""}
        ${j.seconds != null ? ` · finished in ${j.seconds} s` : ""}</p>
      ${j.error ? `<div class="err">${esc(j.error)}</div>` : ""}
      <div class="grid2"><div class="card"><ul class="progress-list">${p.stages.map(s => {
        let cls = s.done ? "done" : "";
        if (!s.done && running && firstOpen) { cls = "run"; firstOpen = false; }
        return `<li><span class="dot ${cls}"></span><b>${esc(s.label)}</b>${s.detail ? `<div class="muted" style="margin-left:30px">${esc(s.detail)}${s.at_seconds != null ? ` · ${s.at_seconds} s` : ""}</div>` : ""}</li>`;
      }).join("")}</ul>
      ${j.status === "done" ? `<div class="btns"><a class="btn primary" href="#/review/${enc(j.run)}">Open Content review</a>
        <a class="btn" href="#/export/${enc(j.run)}">Export results</a></div>` : ""}</div>
      <div class="card"><h3>Run details</h3><div class="muted">Source: ${esc(j.source.kind === "upload" ? `upload, ${j.files_received} file(s)` : j.source.label)}<br>
        Model setting: ${esc(j.model_profile)}<br>Purpose: ${esc(PURPOSE_LABEL(j.purpose))}</div></div></div>
      <h3 class="serif">Pipeline log</h3><pre class="log">${esc(p.log_tail.join("\n")) || "Waiting to start…"}</pre>`;
    if (!["queued", "running"].includes(j.status)) clearInterval(S.poll);   // S.poll is this screen's: it is still on the page
  };
  await draw();
  if (!main.isConnected) return;
  const poll = S.poll = setInterval(() => { if (main.isConnected) draw().catch(() => {}); else clearInterval(poll); }, 1500);
}

/* ------------------------------------------------------------ content review */
// The selected accession is remembered and carried by every tab, so moving to Export
// (or back) never switches to a different run.
function setRun(run) {
  S.run = run || "";
  try { sessionStorage.setItem("aw.run", S.run); } catch (e) { /* private mode */ }
  for (const tab of ["review", "export"]) {
    const a = document.querySelector(`#tabs a[data-tab=${tab}]`);
    if (a) a.setAttribute("href", S.run ? `#/${tab}/${enc(S.run)}` : `#/${tab}`);
  }
}
async function pickRun(run) {
  S.runs = await api("/api/runs");
  // A run that is no longer listed (cleared since it was remembered, or a stale link) falls
  // back to the default, so the screen and its accession selector still appear.
  if (!run || (S.runs.length && !S.runs.some(r => r.run === run))) {
    run = S.runs.some(r => r.run === S.run) ? S.run : (S.runs.length ? S.runs[S.runs.length - 1].run : "");
  }
  setRun(run);
  return run;
}
function runSelect(run) {
  return `<label class="muted">Selected accession <select id="runsel" style="width:auto;min-width:320px">
    ${S.runs.map(r => `<option value="${esc(r.run)}" ${r.run === run ? "selected" : ""}>${esc(r.title || r.run)} · ${esc(r.files ?? "?")} files</option>`).join("")}</select></label>`;
}
function bindRunSelect(hashBase) { const s = $("#runsel"); if (s) s.onchange = () => { setRun(s.value); location.hash = `#/${hashBase}/${enc(s.value)}`; }; }

const EXPLORE = [["relevance", "Relevance"], ["sensitivity", "Sensitivity"], ["evidence", "Evidence coverage"],
  ["progress", "Review progress"], ["categories", "Collecting-priority matches"], ["outcomes", "Suggested outcomes"], ["reliability", "Category reliability"]];
const UNDERSTOOD = {full: "Fully examined", partial: "Partly examined", metadata_only: "Name and metadata only", none: "Not examined", unknown: "Unknown"};
function modelLine(d) {
  const mc = d.model_calls || {}, described = (d.model_assessment || {}).described || 0;
  if (mc.called > 0) return `An AI model was asked about ${mc.called} file(s)${mc.reused ? `; ${mc.reused} description(s) were reused from an earlier assessment` : ""}.`;
  if (mc.reused > 0 || described > 0) return `Model descriptions: ${mc.reused || described} file(s), reused from an earlier assessment. No model was called again.`;
  return "No AI model was used for this accession.";
}
const ASSESSED = {described: "Described by a model", no_description: "Model gave no usable description", failed: "Model call failed", not_sent: "Not sent to a model"};
const BAND_WORD = {high: "High", mid: "Moderate", low: "Low", none: "Not relevant", unable: "Unable to assess"};
// One place for the plain wording of values the pipeline writes as identifiers. The raw value
// stays in data attributes, filters, URLs and everything sent to the server; only display uses this.
const LABELS = {
  // sensitivity categories
  human_remains: "Human remains", indigenous_cultural: "Indigenous cultural material", racialized_content: "Racialized content",
  hate_symbol: "Hate symbols", graphic_violence: "Graphic violence", nudity: "Nudity", medical: "Medical information",
  sensitive_location: "Sensitive locations", minor_child: "Children and minors", hr_personnel: "Personnel records (HR)",
  ferpa_student: "Student records (FERPA)", credentials: "Passwords and credentials", financial_personal: "Personal financial information",
  pii_ssn: "Social Security numbers", pii_contact: "Personal contact details", marked_restricted: "Marked restricted or confidential",
  other: "Other",
  // flags
  route_human: "For a person to decide", access_unresolved: "No access suggestion", model_category_unrecognised: "Model named a concern not on the list",
  model_read_low_match: "Described by the model; no collecting priority matched", contains_pii: "Contains personal identifiers",
  needs_vision: "Needs an image model", needs_ocr: "Needs text recognition (OCR)", needs_asr: "Needs audio transcription",
  needs_expand: "Needs unpacking", needs_human: "Needs a person to open it", expand_container: "Container to unpack",
  near_duplicate: "Near copy of another file", empty_file: "Empty file",
  // what a file still needs
  vision: "an image model", ocr: "text recognition (OCR)", asr: "audio transcription", expand: "unpacking", human: "a person to open it",
  // system files
  windows_thumbnail_cache: "Windows thumbnail cache", macos_finder_metadata: "macOS Finder metadata", zero_byte: "empty file",
  windows_folder_config: "Windows folder settings", office_lock_file: "Office lock file",
  // personal identifier types
  phone: "phone number", email: "email address", ssn: "Social Security number", uin: "university ID number", dob: "date of birth",
};
const words = k => {
  const v = String(k ?? "");
  if (LABELS[v]) return LABELS[v];
  const t = v.replace(/_/g, " ");
  return t ? t[0].toUpperCase() + t.slice(1) : t;
};
// Lower-case a label for use inside a sentence, leaving names such as "macOS" alone.
const lc = t => (t && !/^.[A-Z]/.test(t) ? t[0].toLowerCase() + t.slice(1) : t);
const PURPOSE_LABEL = k => { const p = PURPOSES.find(x => x[0] === k); return p ? p[1].replace(/\s*\(.*\)$/, "") : words(k); };
const ACCESS_ACTION = {restrict: "restrict", warn: "open with a harmful-content statement", redact: "redact, then release",
  open: "open", "access review required": "none — a person must decide"};
// The pipeline writes its reasons as terse rules ("model: human_remains → restrict"). Say them in plain words.
function plainRule(part) {
  part = String(part || "").trim();
  if (!part) return "";
  let m = part.match(/^(.*?)\s*→\s*(.+)$/), what = part, act = "";
  if (m) { what = m[1].trim(); act = ACCESS_ACTION[m[2].trim()] || m[2].trim(); }
  const tail = act ? ` Suggested access: ${act}.` : "";
  if (/^model:\s*sensitivity question left unanswered/i.test(what)) return `The model left the sensitivity question unanswered.${tail}`;
  if ((m = what.match(/^model:\s*(.+?)\s*\(not a category on the list\)$/i)))
    return `The model named “${lc(words(m[1]))}”, which is not a concern type on this accession's list.${tail}`;
  if ((m = what.match(/^model:\s*(.+)$/i))) return `The model reported: ${lc(words(m[1]))}.${tail}`;
  if ((m = what.match(/^identifiers:\s*(.+)$/i))) return `Personal identifiers found (${lc(words(m[1]))}).${tail}`;
  if ((m = what.match(/^weak sensitivity cue:\s*([a-z_]+)\s*(.*)$/i))) return `Weak hint only: ${lc(words(m[1]))} ${m[2]}`.trim();
  if ((m = what.match(/^([a-z][a-z_]*)\s*\((.*)\)$/))) return `Words matched for ${lc(words(m[1]))}: ${m[2]}.${tail}`;
  if (act) return `${words(what)}.${tail}`;
  return "";
}
function plainWhy(text) {
  text = String(text || "").replace(/^\[(coverage|folder)\]\s*/i, "").trim();
  if (!text) return "";
  let m;
  if (/^exact copy of [0-9a-f]{8,}/i.test(text)) return "An exact copy of another file in this accession.";
  if ((m = text.match(/^looks like [0-9a-f]{8,}…?;?\s*(.*)$/i))) return `Looks like a near copy of another file in this accession${m[1] ? `; ${m[1]}` : ""}.`;
  if (/^\w+ not installed$/i.test(text)) return "This file format could not be opened where the assessment ran (the reader for it is not installed). A person should open the file.";
  if ((m = text.match(/^structural exclusion:\s*(\w+)$/i))) return `System file (${words(m[1])}), not part of the records.`;
  if ((m = text.match(/^No extractor for extension (\S+)/i))) return `This file format (${m[1]}) cannot be read automatically. A person should open the file.`;
  if ((m = text.match(/^\w+(?:Error|Exception):\s*(.*)$/))) return `This file could not be opened automatically${m[1] ? ` (${lc(m[1])})` : ""}. A person should open the file.`;
  if (/^no handler for this format/i.test(text)) return "This file format cannot be read automatically. A person should open the file.";
  if (/^content not read yet; needs (\w+)/i.test(text)) return `Not read yet: it needs ${words(text.match(/needs (\w+)/i)[1])} before a suggestion can be made.`;
  if (/^container not expanded yet/i.test(text)) return "Not unpacked yet: the contents must be read before a suggestion can be made.";
  if (/→|^weak sensitivity cue:/.test(text)) return text.split(/;\s*/).map(x => plainRule(x) || x).join(" ");
  return plainPriority(text);
}
// "the brief" and "the form" are the same thing to a reviewer: the collecting priorities given at intake.
const plainPriority = text => String(text || "").replace(/^\[(coverage|folder)\]\s*/i, "")
  .replace(/matches the (?:brief|form)'s (?:keep|retention) criterion/gi, "matches a collecting priority")
  .replace(/matches the (?:brief|form)'s (?:drop|exclusion) criterion/gi, "matches an out-of-scope item")
  .replace(/no criterion in the form matched/gi, "matched no collecting priority")
  .replace(/nothing in the form matched/gi, "no collecting priority matched")
  .replace(/not a collecting criterion/gi, "not a collecting priority")
  .replace(/^./, c => c.toUpperCase());

async function viewReview(main, args) {
  const isPanel = args.length > 1 && EXPLORE.some(e => e[0] === args[args.length - 1]);
  const run = await pickRun(isPanel ? args.slice(0, -1).join("/") : args.join("/"));
  const panel = isPanel ? args[args.length - 1] : "relevance";
  if (!run) { main.innerHTML = `<h2>Content review</h2><p class="lead">No accessions have been assessed yet. <a href="#/new">Create a new intake</a> to start.</p>`; return; }
  const d = await api(`/api/runs/${runPath(run)}/dashboard`);
  const rv = {decided: 0, pending: 0, open: 0, by_retention: {}, by_access_decision: {}, agree_with_pipeline: 0, disagree_with_pipeline: 0, ...(d.review || {})};
  const go = q => `#/files/${enc(run)}/${enc(q)}`;
  const pct = n => d.total ? Math.round(100 * n / d.total) : 0;
  // A bar links only to a filter that returns exactly the files it counts. A bar with
  // nothing behind it, or with no matching filter, is drawn but cannot be clicked.
  const bars = (items, cls = () => "") => `<table class="bars">${items.map(([k, label, n, q]) =>
    `<tr><td class="l">${esc(label)}</td><td>${q && n > 0
      ? `<a class="bar" href="${go(q)}" title="Show these ${n} file(s)" aria-label="${esc(label)}: show ${n} file(s)" style="display:block"><i class="${cls(k)}" style="width:${pct(n)}%"></i></a>`
      : `<div class="bar static"><i class="${cls(k)}" style="width:${pct(n)}%"></i></div>`}</td>
     <td class="n"><b>${n}</b> <span class="muted">${pct(n)}%</span></td></tr>`).join("")}</table>`;
  let body = "";
  if (panel === "relevance") {
    const raised = d.raised_by_access || 0;
    body = `<h3 class="serif">Relevance to collecting priorities</h3>
      <p>The system rated <b>${d.relevance.high} of ${d.total} files (${pct(d.relevance.high)}%)</b> highly relevant. It had too little evidence to assess ${d.relevance.unable}.</p>
      <p class="muted">These bands show collecting value only: how well a file matches what this accession sets out to keep.
        The order files are reviewed in is separate, and an access instruction can move a file up that order without making it more relevant.
        ${raised ? `<a href="${go("raised=yes")}">${raised} file(s) were moved up by an access instruction</a>.` : ""}</p>
      <details><summary>Collecting priorities for this accession</summary><ul>${(d.brief.keep || []).map(k => `<li>${esc(k)}</li>`).join("") || "<li class='muted'>None recorded</li>"}</ul>
        ${(d.brief.drop || []).length ? `<div class="muted">Out of scope: ${esc(d.brief.drop.join(" "))}</div>` : ""}</details>
      ${bars(BANDS.map(([k, l]) => [k, l, d.relevance[k] || 0, `band=${k}`]),
        k => ({mid: "b1", low: "b2", none: "b3", unable: "hatch"}[k] || ""))}`;
  } else if (panel === "sensitivity") {
    const cats = Object.entries(d.sensitivity_categories || {});
    const weak = Object.entries(d.weak_sensitivity_cues || {});
    body = `<h3 class="serif">Sensitivity</h3><p>${d.cards.possible_sensitivity} file(s) have a possible concern flagged by the system: by word matching, by a model, or by a restriction recorded at intake.
      These are suggestions for a person to check.</p>
      <h3>Suggested access</h3>
      ${bars(Object.entries(d.access || {}).map(([k, n]) => [k, `Suggested access: ${ACCESS_LABEL[k] || k}`, n, `access=${k}`]), k => k === "open" ? "b3" : k === "unresolved" || k === "not_assessed" ? "hatch" : "amber")}
      <h3 style="margin-top:16px">Possible concerns found by word matching (strong evidence)</h3>${cats.length ? bars(cats.map(([k, n]) => [k, words(k), n, `sens=${k}`]), () => "amber")
        : `<p class='muted'>None found by word matching.${d.cards.possible_sensitivity ? ` The ${d.cards.possible_sensitivity} file(s) above were flagged by a model or by a restriction recorded at intake.` : ""}</p>`}
      ${weak.length ? `<details><summary>Weak hints: files where only a single word or phrase matched (not counted as flagged)</summary>
        ${bars(weak.map(([k, n]) => [k, words(k), n, `cue=${k}`]), () => "b2")}</details>` : ""}
      ${(d.brief.protect || []).length ? `<div class="assess"><div class="k">Restrictions carried from intake</div>${d.brief.protect.map(p => `<div>${esc(p)}</div>`).join("")}</div>` : ""}`;
  } else if (panel === "evidence") {
    const ma = Object.entries(d.model_assessment || {});
    body = `<h3 class="serif">Evidence coverage</h3><p>How much of each file the system could read. This is coverage, not confidence.</p>
      <h3>Read by plain code</h3>
      ${bars(Object.entries(d.evidence || {}).map(([k, n]) => [k, UNDERSTOOD[k] || k, n, `understood=${k}`]),
        k => ({partial: "b1", metadata_only: "b2", none: "hatch"}[k] || ""))}
      ${ma.length ? `<h3 style="margin-top:16px">Model assessment</h3>
        <p class="muted">A later step. An image that plain code could read only by name can still have been described by a vision model.</p>
        ${bars(ma.map(([k, n]) => [k, ASSESSED[k] || k, n, `assessed=${k}`]), k => ({no_description: "amber", failed: "red", not_sent: "b3"}[k] || ""))}` : ""}
      <p class="muted">${esc(modelLine(d))}</p>`;
  } else if (panel === "progress") {
    body = `<h3 class="serif">Review progress</h3><p><b>${rv.decided}</b> of ${d.total} files have a finished review. ${rv.pending} have a review still pending and ${rv.open} have none.
      ${rv.decided ? `Of the ${rv.decided} finished review(s), ${rv.agree_with_pipeline} match the system's suggested outcome and ${rv.disagree_with_pipeline} differ from it.` : ""}</p>
      <p class="muted">A review is finished when retention is answered and no further review is asked for. "Further review needed" keeps a file pending.</p>
      ${bars([["open", "No review yet", rv.open, "decided=no"], ["pending", "Review pending", rv.pending, "decided=pending"],
              ["decided", "Review finished", rv.decided, "decided=yes"]], k => ({open: "b3", pending: "amber"}[k] || ""))}
      <h3 style="margin-top:16px">Retention decisions</h3>
      ${bars(RETENTION.map(([k, l]) => [k, l, (rv.by_retention || {})[k] || 0, `retention=${k}`]))}
      <h3 style="margin-top:16px">Access decisions</h3>
      ${bars(ACCESS_DECISION.map(([k, l]) => [k, l, (rv.by_access_decision || {})[k] || 0, `access_decision=${k}`]), () => "b1")}`;
  } else if (panel === "categories") {
    body = `<h3 class="serif">Collecting-priority matches</h3><p>Content categories the system found, by number of files. A file can match several.</p>
      ${Object.keys(d.categories || {}).length ? bars(Object.entries(d.categories).map(([k, n]) => [k, words(k), n, `category=${k}`]))
        : "<p class='muted'>No content categories were matched in this accession.</p>"}`;
  } else if (panel === "outcomes") {
    body = `<h3 class="serif">Suggested outcomes</h3><p>What the system suggests for each file before review.</p>
      ${bars(Object.entries(d.buckets || {}).map(([k, n]) => [k, BUCKET_LABEL[k] || k, n, `bucket=${k}`]), k => ({restricted: "red", review: "amber", unread: "hatch"}[k] || ""))}`;
  } else if (panel === "reliability") {
    let sc = null;
    try { sc = await api(`/api/runs/${runPath(run)}/score`); } catch (e) { /* no answer key */ }
    if (sc && Array.isArray(sc.groups)) {
      body = `<h3 class="serif">Category reliability</h3><p>This collection has an answer key, so the system's suggestions are scored against it.
        Reaching a person, being visible on this screen and getting the right access level are separate questions and are reported separately.</p>
        ${sc.groups.map(g => `<h3 style="margin-top:16px">${esc(g.title)}</h3><p class="muted">${esc(g.question || "")}</p>
          <table class="t"><tbody>${g.rows.map(r => `<tr><td>${esc(r.label)}${r.note ? `<div class="muted">${esc(r.note)}</div>` : ""}</td>
            <td><b>${esc(r.value)}</b></td><td>${r.issue ? `<a data-count="${Number(r.issue_count) || 0}" href="${go("issue=" + r.issue)}">Show ${Number(r.issue_count) || 0} file(s)</a>` : ""}</td></tr>`).join("")}</tbody></table>`).join("")}
        <p class="muted">Results on one set of test files. They do not establish accuracy on real transfers.</p>`;
    } else {
      body = sc ? `<h3 class="serif">Category reliability</h3><p>This collection has an answer key, so the system's suggestions are scored against it.</p>
        <table class="t"><tbody>${Object.entries(sc).filter(([k, v]) => typeof v !== "object" || v === null).map(([k, v]) => `<tr><td>${esc(words(k))}</td><td><b>${esc(v === null ? "Not applicable" : v)}</b></td></tr>`).join("")}</tbody></table>`
        : `<h3 class="serif">Category reliability</h3><p class="muted">Reliability is measured on collections with an answer key (the synthetic and public-domain test sets). This collection has none.</p>`;
    }
  }
  main.innerHTML = `<div class="steps"><div>Intake</div><div>Processing</div><div class="on">Content review</div><div>Export review results</div></div>
    <div style="display:flex;justify-content:space-between;align-items:center"><h2 class="serif" style="font-size:40px">Content review</h2>
      <label class="muted">Reviewer <input type="text" id="who" value="${esc(reviewer())}" placeholder="your name" style="width:180px"></label></div>
    <p class="lead">Explore the assessment and review the files behind each count.</p>${runSelect(run)}
    <span class="muted">${esc([d.brief.id, d.brief.purpose ? PURPOSE_LABEL(d.brief.purpose) : ""].filter(Boolean).map(x => ` · ${x}`).join(""))}</span>
    ${d.intake_restriction ? `<p class="muted" id="intake-restriction"><b>Stated at intake:</b> ${esc(d.intake_restriction.status || "Restriction details given")}${
      d.intake_restriction.details ? ` — ${esc(d.intake_restriction.details)}` : ""}. This is what the person who filled in the intake recorded, not a suggestion from the system.</p>` : ""}
    <div class="cards">
      ${[["", d.total, "Total files", "In this accession"], ["view=relevant", d.cards.high_relevance, "High relevance", "To collecting priorities"],
         ["view=sensitive", d.cards.possible_sensitivity, "Possible sensitivity", "Flagged by the system"],
         ["view=unable", d.cards.unable_to_assess, "Unable to assess", "Too little evidence"],
         ["view=attention", d.cards.need_attention, "Need attention", "Have an issue to review"]]
        .map(([q, n, t, s]) => `<a class="stat" href="${go(q)}" style="text-decoration:none;color:inherit"><div class="n">${n}</div><div class="t">${t}</div><div class="s">${s}</div></a>`).join("")}
    </div><p class="muted">A file can appear on more than one card.</p>
    <div class="grid2"><div class="card">${body}<div class="btns"><a href="${go("")}">View all files</a></div></div>
      <div class="card explore"><h3 class="serif">Explore this accession</h3>${EXPLORE.map(([k, l]) =>
        `<a href="#/review/${enc(run)}/${k}" class="${k === panel ? "on" : ""}">${esc(l)}</a>`).join("")}</div></div>`;
  bindRunSelect("review");
  $("#who").onchange = e => localStorage.setItem("aw.reviewer", e.target.value.trim());
}

/* ---------------------------------------------------------------- file list */
const FILTER_LABEL = {view: "Show", band: "Relevance", access: "Access suggested", sens: "Concern", cue: "Weak cue",
  understood: "Read by plain code", assessed: "Model assessment", category: "Category", bucket: "Suggested outcome",
  raised: "Moved up by an access instruction", issue: "Scorecard", decided: "Review", retention: "Retention decision",
  access_decision: "Access decision", q: "Search", folder: "Folder", flag: "Flag", sort: "Sort"};
function filterValue(k, v) {
  if (k === "band") return BAND_WORD[v] || v;
  if (k === "view") return {relevant: "High relevance", sensitive: "Possible sensitivity", unable: "Unable to assess", attention: "Need attention"}[v] || v;
  if (k === "decided") return {yes: "finished", no: "none yet", pending: "pending"}[v] || v;
  if (k === "understood") return UNDERSTOOD[v] || v;
  if (k === "assessed") return ASSESSED[v] || v;
  if (k === "bucket") return BUCKET_LABEL[v] || v;
  if (k === "access") return ACCESS_LABEL[v] || v;
  if (k === "retention") return (RETENTION.find(x => x[0] === v) || [v, v])[1];
  if (k === "access_decision") return (ACCESS_DECISION.find(x => x[0] === v) || [v, v])[1];
  if (k === "q" || k === "folder") return v;
  return words(v);
}

async function viewFiles(main, [run, query = ""]) {
  run = await pickRun(run);
  const params = new URLSearchParams(query);
  const state = Object.fromEntries(params);
  const page = Number(state.page || 0), size = 25;
  const q = new URLSearchParams({...state, limit: size, offset: page * size});
  q.delete("page");
  const res = await api(`/api/runs/${runPath(run)}/files?${q}`);
  if (page > 0 && !res.items.length && res.total) {
    // This page has emptied (its files were reviewed and left the filter): show the last page that has files.
    const lp = Math.floor((res.total - 1) / size);
    lp ? params.set("page", lp) : params.delete("page");
    if (onFiles()) history.replaceState(null, "", `#/files/${enc(run)}/${enc(params.toString())}`);
    return viewFiles(main, [run, params.toString()]);
  }
  S.list = {run, items: res.items, query, total: res.total, page, size};
  const set = (k, v) => { const p = new URLSearchParams(query); v ? p.set(k, v) : p.delete(k); p.delete("page"); location.hash = `#/files/${enc(run)}/${enc(p.toString())}`; };
  const desc = Object.entries(state).filter(([k]) => k !== "page").map(([k, v]) => `${FILTER_LABEL[k] || k}: ${filterValue(k, v)}`).join(" · ");
  main.innerHTML = `<div class="steps"><div>Intake</div><div>Processing</div><div class="on">Content review</div><div>Export review results</div></div>
    <p><a href="#/review/${enc(run)}">Content review</a> › Files ${desc ? `(${esc(desc)})` : ""}</p>
    <h2 class="serif">Files in this selection</h2>${runSelect(run)}
    <div class="card"><div class="row"><div><label class="f" for="fq">Search files</label><input type="text" id="fq" value="${esc(state.q || "")}" placeholder="Filename, title or description"></div>
      <div class="row"><div><label class="f" for="fview">Show</label><select id="fview">
        ${[["", "All files"], ["relevant", "High relevance"], ["sensitive", "Possible sensitivity"], ["unable", "Unable to assess"], ["attention", "Need attention"]]
          .map(([k, l]) => `<option value="${k}" ${state.view === k ? "selected" : ""}>${l}</option>`).join("")}</select></div>
      <div><label class="f" for="fdec">Review</label><select id="fdec">${[["", "Any"], ["no", "No review yet"], ["pending", "Review pending"], ["yes", "Review finished"]]
          .map(([k, l]) => `<option value="${k}" ${state.decided === k ? "selected" : ""}>${l}</option>`).join("")}</select></div></div></div>
    <p class="muted" id="listcount">Showing ${res.total ? page * size + 1 : 0}–${Math.min(res.total, (page + 1) * size)} of ${res.total} files</p>
    <div class="list">${res.items.map((it, i) => `<div class="item"><div><div class="ti">${esc(it.title || it.path)}</div>
      <div class="muted">${esc((it.extension || "").toUpperCase())} · ${esc(it.path)}</div>
      <div>${chipBand(it)} ${it.raised_by_access ? `<span class="chip unk">Moved up the review order by an access instruction</span>` : ""}
        ${chipBucket(it.bucket)} ${chipAccess(it.access)} ${chipReview(it)}
        ${(it.flags || []).map(f => `<span class="chip unk">${esc(words(f))}</span>`).join("")}</div></div>
      <div><button class="btn small" data-open="${i}" data-uid="${esc(it.file_uid)}" aria-label="Open review: ${esc(it.title || it.path)}">Open review</button></div></div>`).join("") || "<p class='muted'>No files match. Clear the search, or set the filters back to all files.</p>"}</div>
    <div class="btns">${page > 0 ? `<button class="btn small" id="prev">Previous page</button>` : ""}
      ${(page + 1) * size < res.total ? `<button class="btn small" id="next">Next page</button>` : ""}</div></div>`;
  bindRunSelect("files");
  $("#fq").onchange = e => set("q", e.target.value.trim());
  $("#fview").onchange = e => set("view", e.target.value);
  $("#fdec").onchange = e => set("decided", e.target.value);
  const pg = n => { const p = new URLSearchParams(query); p.set("page", n); location.hash = `#/files/${enc(run)}/${enc(p.toString())}`; };
  if ($("#prev")) $("#prev").onclick = () => pg(page - 1);
  if ($("#next")) $("#next").onclick = () => pg(page + 1);
  main.querySelectorAll("[data-open]").forEach(b => b.onclick = () => openFile(Number(b.dataset.open)));
}

// Collecting value. A file the system could not assess says so instead of showing a band.
const isUnable = it => "unable" in it ? !!it.unable : (it.bucket === "unread" || ["none", "metadata_only"].includes(it.understood));
const chipBand = it => isUnable(it)
  ? `<span class="chip unk">Relevance not assessed</span>`
  : `<span class="chip">Suggested relevance · ${esc(BAND_WORD[it.collecting_band || it.band] || it.collecting_band || it.band || "?")}</span>`;
const chipBucket = b => `<span class="chip ${{restricted: "bad", review: "warn", unread: "unk"}[b] || ""}">Suggested · ${esc(BUCKET_LABEL[b] || b)}</span>`;
const chipAccess = a => !a || a === "open" ? "" : `<span class="chip ${a === "restricted" ? "bad" : "warn"}">Suggested access · ${esc(ACCESS_LABEL[a] || a)}</span>`;
const labelDecision = k => (DECISIONS.find(d => d[0] === k) || [k, k])[1];

// Entries saved before retention and access were separate questions carry only `decision`.
const LEGACY_AXES = {keep: ["keep", ""], keep_context: ["keep_context", ""], leave: ["leave", ""], exclude: ["exclude", ""],
  restrict: ["", "restrict"], warn: ["", "warn"], redact: ["", "redact"], unsure: ["", ""]};
function axesOf(h) {
  if (!h) return {ret: "", acc: "", needs: false};
  if ("retention" in h || "access_decision" in h || "needs_review" in h)
    return {ret: h.retention || "", acc: h.access_decision || "", needs: !!h.needs_review};
  const [ret, acc] = LEGACY_AXES[h.decision] || ["", ""];
  return {ret, acc, needs: h.decision === "unsure"};
}
const isPending = h => "pending" in h ? !!h.pending : (h.review ? h.review === "pending" : h.decision === "unsure");
function reviewText(h) {
  const a = axesOf(h), parts = [];
  if (a.ret) parts.push((RETENTION.find(x => x[0] === a.ret) || [a.ret, a.ret])[1]);
  if (a.acc) parts.push("access: " + (ACCESS_DECISION.find(x => x[0] === a.acc) || [a.acc, a.acc])[1]);
  if (a.needs) parts.push("further review needed");
  if (!a.ret) parts.push("retention not decided");
  if (!a.acc) parts.push("access not decided");
  return parts.join(" · ");
}
function chipReview(it) {
  if (!it.decision && !it.review) return `<span class="chip">Not reviewed</span>`;
  return isPending(it) ? `<span class="chip warn">Review pending · ${esc(reviewText(it))}</span>`
    : `<span class="chip ok">Review finished · ${esc(reviewText(it))}</span>`;
}

/* -------------------------------------------------------------- file review */
const BACKGROUND = ["header.top", "#tabs", "#banner", "#main", "footer.foot"];
const drawerOpen = () => !$("#drawer").hidden;
function showDrawer() {
  $("#drawer").hidden = false; $("#scrim").hidden = false;
  BACKGROUND.forEach(sel => { const el = $(sel); if (el) el.inert = true; });
}
function closeDrawer(opt = {}) {
  clearTimeout(S.advance); S.advance = null;
  const was = drawerOpen();
  $("#drawer").hidden = true; $("#scrim").hidden = true;
  BACKGROUND.forEach(sel => { const el = $(sel); if (el) el.inert = false; });
  const uid = S.open && S.open.uid;
  S.open = null;
  if (!was || opt.restoreFocus === false) { S.opener = null; return; }
  // Back to the button that opened the panel. The list may have been redrawn since, so
  // look the button up again by file; fall back to the page content.
  const find = u => u && [...document.querySelectorAll("[data-uid]")].find(b => b.dataset.uid === u);
  const target = (S.opener && document.contains(S.opener) && S.opener) || find(S.openerUid) || find(uid) || $("#main");
  S.opener = null;
  if (target && target.focus) target.focus({preventScroll: true});
}
$("#scrim").onclick = () => closeDrawer();
document.addEventListener("keydown", e => {
  if (!drawerOpen()) return;
  if (e.key === "Escape") { e.preventDefault(); closeDrawer(); return; }
  if (e.key !== "Tab") return;
  // Keep keyboard focus inside the open panel.
  const dr = $("#drawer");
  const items = [...dr.querySelectorAll("a[href],button:not([disabled]),input:not([disabled]),select:not([disabled]),textarea:not([disabled]),summary,[tabindex]:not([tabindex='-1'])")]
    .filter(el => el.offsetParent !== null || el === document.activeElement);
  if (!items.length) { e.preventDefault(); return; }
  const first = items[0], last = items[items.length - 1], at = document.activeElement;
  if (!dr.contains(at) || at === $("#drawer-title")) { e.preventDefault(); (e.shiftKey ? last : first).focus(); }
  else if (e.shiftKey && at === first) { e.preventDefault(); last.focus(); }
  else if (!e.shiftKey && at === last) { e.preventDefault(); first.focus(); }
});

// Open the file at a position in the whole filtered selection, changing list page when the
// file is on another one. The address is updated in place so the panel stays open.
async function openAt(pos) {
  if (!S.list) return false;
  const {run, query, size, total, page} = S.list;
  if (pos < 0 || pos >= total) return false;
  const p = Math.floor(pos / size);
  if (p !== page) {
    const sp = new URLSearchParams(query);
    p ? sp.set("page", p) : sp.delete("page");
    const nq = sp.toString();
    history.replaceState(null, "", `#/files/${enc(run)}/${enc(nq)}`);
    await viewFiles($("#main"), [run, nq]);
  }
  await openFile(pos - S.list.page * S.list.size);
  return true;
}

async function openFile(i) {
  clearTimeout(S.advance); S.advance = null;
  if (!S.list) return;
  const {run, items} = S.list, it = items[i];
  const size = S.list.size || 25, abs = (S.list.page || 0) * size + i;
  const total = S.list.total == null ? items.length : S.list.total;
  if (!it) return;
  const dr = $("#drawer");
  if (!drawerOpen()) { S.opener = document.activeElement; S.openerUid = it.file_uid; }
  S.open = {uid: it.file_uid, index: i};
  const base = `${apiRoot()}/runs/${runPath(run)}/files/${enc(it.file_uid)}`;
  const head = `<div class="dh"><span class="muted">FILE REVIEW · ${abs + 1} OF ${total}</span>
      <span><button class="btn small" id="dprev" ${abs ? "" : "disabled"}>Previous</button> <button class="btn small" id="dnext" ${abs < total - 1 ? "" : "disabled"}>Next</button>
      <button class="btn small" id="dclose">Close</button></span></div>`;
  const bindHead = () => {
    $("#dclose").onclick = () => closeDrawer();
    $("#dprev").onclick = () => openAt(abs - 1);
    $("#dnext").onclick = () => openAt(abs + 1);
    const h = $("#drawer-title"); if (h && h.focus) h.focus({preventScroll: true});
    dr.scrollTop = 0;
  };
  let f;
  try {
    f = await api(`/api/runs/${runPath(run)}/files/${enc(it.file_uid)}`);
  } catch (e) {
    if (!S.open || S.open.uid !== it.file_uid) return;
    // Name the file that was asked for, so an earlier file's details are never mistaken for it.
    dr.innerHTML = `${head}<div class="db"><h2 id="drawer-title" tabindex="-1" style="font-size:24px;margin-top:4px">${esc(it.title || it.path)}</h2>
      <div class="muted">${esc(it.path)}</div>
      <div class="err" role="alert">This file's details could not be loaded. Select Try again; if it keeps happening, reload the page. <span class="muted">(${esc(e.message)})</span></div>
      <div class="btns"><button class="btn primary" id="dretry">Try again</button></div>
      <p class="muted">Nothing can be saved for this file until its details are shown.</p></div>`;
    showDrawer(); bindHead();
    $("#dretry").onclick = () => openFile(i);
    return;
  }
  if (!S.open || S.open.uid !== it.file_uid) return;      // a newer request replaced this one
  const t = f.triage || {}, s = f.semantic || {}, history = f.history || [], last = history[history.length - 1];
  const matches = t.file_uid === it.file_uid;
  const prev = f.preview || {available: true, reason: ""};
  const img = prev.available && /^(jpe?g|png|gif|webp|bmp)$/i.test(s.extension || "");
  const sens = (s.sensitivity || []).map(c => typeof c === "object"
    ? `${words(c.category)} (${c.strength || "?"} evidence)${c.evidence ? `: “${String(c.evidence).slice(0, 220)}”` : ""}` : c);
  const strong = (s.sensitivity || []).some(c => c.strength === "strong");
  const pii = (s.pii || {}).fields || [];
  const flags = t.flags || [];
  // Description: the model's own text when it gave a usable one; otherwise what plain code found.
  const hasMD = "model_description" in f;
  const rawModel = s.model ? ((s.model.output || {}).description || s.model.description || "") : "";
  const modelDesc = hasMD ? f.model_description : rawModel;
  const description = modelDesc || t.summary || "No description.";
  const modelFailed = !!(s.model && (s.model.telemetry || {}).error);
  const descNote = s.model && hasMD && !modelDesc
    ? (modelFailed ? "The model could not be reached for this file, so there is no model description. The text above comes from the file's name and metadata."
      : "The model gave no usable description. The text above comes from the file's name and metadata.") : "";
  // What the model said about sensitivity, kept apart from what the policy did with it.
  const ma = f.model_answer || {state: s.model ? "" : "not_asked", category: "", reason: ""};
  const unresolved = t.access === "unresolved" || flags.includes("access_unresolved");
  const maText = {none: "no concern", recognised: words(ma.category), uncertain: `${words(ma.category)} (the model marked this uncertain)`,
    unrecognised: `“${words(ma.category)}” (not a category on the list)`, no_answer: "the sensitivity question was left unanswered",
    failed: "the model could not be reached for this file"}[ma.state];
  const concern = (t.access && !["open", "unresolved", "not_assessed"].includes(t.access)) || strong || pii.length
    ? `<span class="chip warn">Possible concern: please check</span>`
    : unresolved ? `<span class="chip warn">No access suggestion: unresolved, you need to decide</span>`
    : t.access === "not_assessed" ? `<span class="chip warn">No access suggestion: the content was not read</span>`
    : sens.length ? `<span class="chip unk">Weak hint only</span>`
    : ma.state === "none" ? `<span class="chip ok">Model reported no concern</span>`
    : `<span class="chip">No concern found by the automatic checks. No model examined this file.</span>`;
  const assessed = s.model ? ((s.model.telemetry || {}).error ? "failed" : (modelDesc ? "described" : "no_description")) : "not_sent";
  const modelName = ((s.model || {}).telemetry || {}).model;
  const cband = t.collecting_band || t.band;
  const unable = t.bucket === "unread" || (["none", "metadata_only"].includes(s.understood) && !modelDesc);
  const a0 = axesOf(last);
  const lastSens = (last && last.sensitivity) || [];
  const radio = (name, k, l, cur) => `<label><input type="radio" name="${name}" value="${k}" ${cur === k ? "checked" : ""}> ${esc(l)}</label>`;
  dr.innerHTML = `${head}
    <div class="db"><div class="muted">${esc((s.extension || "").toUpperCase())} · ${esc(t.folder)}</div>
      <h2 id="drawer-title" tabindex="-1" style="font-size:24px;margin-top:4px">${esc(t.title || t.path)}</h2><div class="muted">${esc(t.path)}</div>
      ${matches ? "" : `<div class="err" role="alert">Something went wrong: these details belong to a different file than the one you opened (${esc(it.path)}). Nothing can be saved. Select Try again. <button class="btn small" id="dretry">Try again</button></div>`}
      <div style="margin-top:8px" id="dstatus">${last ? (isPending(last) ? `<span class="chip warn">Review pending · ${esc(reviewText(last))}</span>`
        : `<span class="chip ok">Review finished · ${esc(reviewText(last))}</span>`) : `<span class="chip">Not reviewed</span>`}</div>
      ${img ? `<img class="preview" alt="Preview of ${esc(t.path)}" src="${base}/content">` : ""}
      <div class="btns">${prev.available ? `<a class="btn small" href="${base}/content" target="_blank" rel="noopener">Open original</a>`
          : `<span class="muted noprev"><b>No preview of the original here.</b> ${esc(prev.reason || "")}</span>`}
        ${t.redacted_copy ? `<a class="btn small" href="${base}/redacted?level=reading_room" target="_blank" rel="noopener">Open redacted copy</a>` : ""}</div>
      <div class="assess"><div class="k" title="${esc(s.semantic_version || "")}">Automated assessment · suggestions only · ${s.model ? "includes an AI model's description" : "no AI model used"}</div>
        <h3 style="margin-top:8px">Description</h3><p>${esc(description)}</p>
        ${descNote ? `<p class="muted">${esc(descNote)}</p>` : ""}
        ${last && last.description_correction ? `<div class="correction"><div class="k">Reviewer's correction${last.reviewer ? ` · ${esc(last.reviewer)}` : ""}</div><p>${esc(last.description_correction)}</p>
          <div class="muted">The machine description above is kept as written.</div></div>` : ""}
        <h3>Relevance to collecting priorities</h3>${chipBand({unable, collecting_band: cband})}
        ${t.raised_by_access === true || String(t.raised_by_access).toLowerCase() === "true" ? `<span class="chip unk">Moved up the review order by an access instruction</span>
          <p class="muted">An access instruction, not a collecting priority, raised this file's place in the review order. The band shows collecting value on its own.</p>` : ""}
        <p>${esc(plainPriority(t.relevance_why))}</p>
        <h3>Suggested outcome</h3>${chipBucket(t.bucket)}<p class="muted">${esc(plainWhy(t.why))}</p>
        <div class="muted"><b>Read by plain code:</b> ${esc(UNDERSTOOD[s.understood] || s.understood || "unknown")}${s.needs ? ` · needs ${esc(LABELS[s.needs] || lc(words(s.needs)))}` : ""}.</div>
        <div class="muted"><b>Model assessment:</b> ${esc(ASSESSED[assessed])}${modelName && assessed !== "not_sent" ? ` (${esc(modelName)})` : ""}. Coverage is not a confidence score.</div>
        ${(t.categories || []).length ? `<h3 style="margin-top:10px">Collecting-priority matches</h3>${t.categories.map(c => `<span class="chip">${esc(words(c))}</span>`).join("")}` : ""}
      </div>
      <h3>Possible sensitivity</h3>
      ${concern}
      <p>Suggested access: <b>${esc(ACCESS_LABEL[t.access] || t.access)}</b></p>
      ${[].concat(t.access_why || []).filter(Boolean).map(x => `<p class="muted">${esc(plainRule(x) || x)}</p>`).join("")}
      ${maText ? `<p><b>The model's answer:</b> ${esc(maText)}${ma.reason ? `. <span class="muted">Its reason: “${esc(ma.reason)}”</span>` : ""}</p>` : ""}
      ${unresolved ? `<p class="muted">The model's answer does not match any of the concern types this accession has rules for, so no access level is suggested and a person decides. It is not a finding of "no concern".</p>` : ""}
      ${t.access === "not_assessed" ? `<p class="muted">The system could not read this file's content, so it made no access suggestion. It is not a finding of "no concern": a person decides.</p>` : ""}
      ${sens.length ? `<ul>${sens.map(x => `<li>${esc(x)}</li>`).join("")}</ul>` : ""}
      ${pii.length ? `<p class="muted">Personal identifiers found: ${esc([...new Set(pii.map(p => LABELS[p.type] || lc(words(p.type))))].join(", "))} (${pii.length} place(s)).</p>` : ""}
      <form id="rev" onsubmit="return false">
        <label class="f" for="rwho">Reviewer *</label>
        <div class="hint">Your name or an alias. Every saved review records who made it.</div>
        <input type="text" id="rwho" value="${esc(reviewer())}" autocomplete="name" maxlength="60">
        <p class="muted">You see the system's suggestions before answering, so these are assisted judgments. Retention and access are separate questions; either can be left for later.</p>
        <fieldset><legend>Retention</legend>
          <div class="opts">${RETENTION.map(([k, l]) => radio("ret", k, l, a0.ret)).join("")}${radio("ret", "", "Not decided yet", a0.ret)}</div></fieldset>
        <fieldset><legend>Access</legend>
          <div class="opts">${ACCESS_DECISION.map(([k, l]) => radio("acc", k, l, a0.acc)).join("")}${radio("acc", "", "Not decided yet", a0.acc)}</div></fieldset>
        <fieldset><legend>Status</legend>
          <div class="opts"><label><input type="checkbox" id="needs" ${a0.needs ? "checked" : ""}> Further review needed</label></div>
          <div class="hint">Keeps this file under Review pending. It does not count as finished until this is cleared and retention is answered.</div></fieldset>
        <fieldset><legend>Sensitivity you see</legend>
          <div class="hint">Leave every box empty if you have not assessed sensitivity. "None" means you looked and found none.</div>
          <div class="opts"><label><input type="checkbox" id="sens_none" ${lastSens.includes("none") ? "checked" : ""}> None</label>
            ${SENS.map(k => `<label><input type="checkbox" name="sens" value="${k}" ${lastSens.includes(k) && !lastSens.includes("none") ? "checked" : ""}> ${esc(words(k))}</label>`).join("")}</div></fieldset>
        <label class="f" for="rrel">Relevance</label><select id="rrel">${["", "high", "moderate", "low", "none"].map(k =>
          `<option value="${k}" ${last && last.relevance === k ? "selected" : ""}>${k || "(not set)"}</option>`).join("")}</select>
        <label class="f" for="rcorr">Correction to the description (optional)</label>
        <div class="hint">Shown alongside the machine description, which is kept as written.</div>
        <textarea id="rcorr">${esc(last ? last.description_correction || "" : "")}</textarea>
        <label class="f" for="rnote">Review note</label><textarea id="rnote">${esc(last ? last.note || "" : "")}</textarea>
      </form>
      ${history.length ? `<h3>History</h3><ul class="muted">${history.map(h => `<li>${esc(h.at)} · ${esc(h.reviewer || "anonymous")} · ${esc(reviewText(h))}${h.note ? ` — ${esc(h.note)}` : ""}</li>`).join("")}</ul>` : ""}
    </div>
    <div class="df"><span class="muted">Machine suggestions are not final decisions</span><span id="savemsg" class="muted" role="status"></span>
      <button class="btn primary" id="save" ${matches ? "" : "disabled"}>Save review</button></div>`;
  dr.setAttribute("aria-labelledby", "drawer-title");
  showDrawer(); bindHead();
  if ($("#dretry")) $("#dretry").onclick = () => openFile(i);
  // "None" and a category cannot both be chosen.
  const none = $("#sens_none"), cats = [...dr.querySelectorAll("input[name=sens]")];
  if (none) none.onchange = () => { if (none.checked) cats.forEach(c => c.checked = false); };
  cats.forEach(c => c.onchange = () => { if (c.checked && none) none.checked = false; });
  $("#rwho").onchange = e => { localStorage.setItem("aw.reviewer", e.target.value.trim()); e.target.removeAttribute("aria-invalid"); };
  $("#save").onclick = async () => {
    const msg = $("#savemsg"), btn = $("#save");
    if (btn.getAttribute("aria-disabled") === "true") return;      // a save is already on its way
    if (!matches || !S.open || S.open.uid !== it.file_uid) { msg.textContent = "The file shown is not the selected file. Nothing was saved."; return; }
    const ret = (document.querySelector("input[name=ret]:checked") || {}).value || "";
    const acc = (document.querySelector("input[name=acc]:checked") || {}).value || "";
    const needs = !!($("#needs") || {}).checked;
    if (!ret && !acc && !needs) { msg.textContent = "Answer retention or access, or mark further review needed."; return; }
    const who = $("#rwho");
    if (who) localStorage.setItem("aw.reviewer", who.value.trim());
    if (!reviewer()) {
      msg.textContent = "Enter your name or an alias under Reviewer. Nothing was saved.";
      if (who) { who.setAttribute("aria-invalid", "true"); who.focus(); }
      return;
    }
    const sensitivity = none && none.checked ? ["none"] : cats.filter(c => c.checked).map(c => c.value);
    // Not the disabled attribute: a disabled button drops the keyboard focus to the page.
    btn.setAttribute("aria-disabled", "true"); btn.style.opacity = ".6";
    msg.textContent = "Saving…";
    try {
      const saved = await api(`/api/runs/${runPath(run)}/decisions`, {method: "POST", headers: {"Content-Type": "application/json"},
        body: JSON.stringify({file_uid: it.file_uid, retention: ret, access_decision: acc, needs_review: needs, relevance: $("#rrel").value,
          sensitivity, description_correction: $("#rcorr").value, note: $("#rnote").value, reviewer: reviewer(), ui: "app"})});
      const entry = {retention: ret, access_decision: acc, needs_review: needs, ...(saved && typeof saved === "object" ? saved : {})};
      if (!("pending" in entry)) entry.pending = needs || !ret;
      msg.textContent = entry.pending ? "Saved. Review pending." : "Saved.";
      const st = $("#dstatus");
      if (st) st.innerHTML = entry.pending ? `<span class="chip warn">Review pending · ${esc(reviewText(entry))}</span>`
        : `<span class="chip ok">Review finished · ${esc(reviewText(entry))}</span>`;
      // Redraw the list with its filter, so a file that no longer matches leaves it, then move
      // on to the file that followed this one, on whichever page it is. Closing the panel
      // cancels the move.
      const nextUid = (items[i + 1] || {}).file_uid;
      const list = S.list;
      if (!onFiles()) return;                 // the user moved to another screen while the save was in flight
      await viewFiles($("#main"), [list.run, list.query]);
      if (S.open && S.open.uid === it.file_uid) {
        const now = S.list, at = now.items.findIndex(x => x.file_uid === it.file_uid);
        const nx = nextUid ? now.items.findIndex(x => x.file_uid === nextUid) : -1;
        // Still listed: the file after it. Dropped out: the file now in its place.
        const target = nx >= 0 ? now.page * now.size + nx : at >= 0 ? now.page * now.size + at + 1 : abs;
        if (target < now.total) {
          S.advance = setTimeout(() => {
            S.advance = null;
            if (!S.open || S.open.uid !== it.file_uid || !drawerOpen()) return;
            openAt(target);
          }, 1200);     // long enough to read "Saved." before the next file appears
        } else {
          const m = $("#savemsg"); if (m) m.textContent += " This was the last file in this selection.";
          if (!now.items.length && now.total) {   // the page emptied: show the last page that has files
            const sp = new URLSearchParams(now.query), lp = Math.floor((now.total - 1) / now.size);
            lp ? sp.set("page", lp) : sp.delete("page");
            history.replaceState(null, "", `#/files/${enc(now.run)}/${enc(sp.toString())}`);
            await viewFiles($("#main"), [now.run, sp.toString()]);
          }
        }
      }
    } catch (e) { msg.textContent = `Not saved. Your answers are still on screen: select Save review again. (${e.message})`; }
    finally { const b = $("#save"); if (b && S.open && S.open.uid === it.file_uid) { b.removeAttribute("aria-disabled"); b.style.opacity = ""; } }
  };
}

/* --------------------------------------------------------------------- export */
async function downloadText(path, name, type) {
  const r = await fetch(path);
  if (!r.ok) throw new Error(`${r.status} ${r.statusText || "download failed"}`);
  const blob = new Blob([await r.text()], {type});
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob); a.download = name;
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 2000);
}

async function viewExport(main, args) {
  const run = await pickRun(args.join("/"));
  if (!run) { main.innerHTML = `<h2>Export review results</h2><p class="lead">No accessions have been assessed yet, so there is nothing to export. <a href="#/new">Create a new intake</a> to start.</p>`; return; }
  const d = await api(`/api/runs/${runPath(run)}/dashboard`);
  const rv = {decided: 0, pending: 0, open: d.total, ...(d.review || {})};
  // Every run keeps its own download log, whether or not it was started from this app.
  const exportsList = S.config.static ? [] : await api(`${apiRoot()}/runs/${runPath(run)}/exports`).catch(() => []);
  const base = `${apiRoot()}/runs/${runPath(run)}`;
  const meta = S.runs.find(r => r.run === run) || {};
  const title = d.brief.title || d.brief.id || run;
  const which = `<p class="muted">Accession: <b>${esc(title)}</b><br>Run: <code>${esc(run)}</code>${meta.generated_at ? ` · generated ${esc(String(meta.generated_at).replace("T", " ").slice(0, 16))}` : ""}</p>`;
  const progress = `<p><b>${rv.decided}</b> of ${d.total} files have a finished review; ${rv.pending} have a review pending; ${rv.open} have not been reviewed. For these the export lists the system's suggestion only; no decision is recorded.</p>`;
  const stat = S.config.static;
  main.innerHTML = `<div class="steps"><div>Intake</div><div>Processing</div><div>Content review</div><div class="on">Export review results</div></div>
    <h2>Export review results</h2>${runSelect(run)}
    <div class="grid2"><div>${stat ? `
      <div class="card"><h3>Your review (kept in this browser)</h3>${which}${progress}
        <p class="muted">These files are made here from the reviews saved in this browser. Nothing is sent anywhere. The file list has
          the system's suggestions and your latest answer for every file; the history file has every saved revision with its notes.</p>
        <div class="btns"><button class="btn primary" id="dlcsv">Download my review (.csv)</button>
          <button class="btn" id="dljson">Download my decision history (.json)</button><span class="muted" id="dlmsg" role="status"></span></div>
        <p class="muted">To hand your review to a colleague, send them these files. Reviews do not travel with the demo page itself.</p></div>
      <div class="card"><h3>Original run output</h3>${which}
        <p class="muted">The run as the pipeline produced it: file list with the system's suggestions, run report, restricted and
          personal-identifier lists, redacted copies and the intake. <b>It contains no review decisions</b>, yours or anyone else's; its decision column is empty.</p>
        <div class="btns"><a class="btn" id="dl" href="${base}/bundle.zip">Download original run, no review decisions (.zip)</a></div></div>` : `
      <div class="card"><h3>${esc(title)}</h3>${which}${progress}
        <p class="muted">The bundle holds: the file list with the system's suggestions and the latest human decision for every file,
          the run report, the restricted and personal-identifier lists, redacted copies, the full decision history and the intake.</p>
        <div class="btns"><a class="btn primary" id="dl" href="${base}/bundle.zip">Download results (.zip)</a>
          <a class="btn" href="${base}/export.csv">Decisions only (.csv)</a><span class="muted" id="dlmsg" role="status"></span></div>
        ${rv.open || rv.pending ? `<p class="muted">You can export at any time. Files without a finished review are exported as not decided, with the system's suggestion shown for reference and any answers given so far.</p>` : ""}</div>`}
      </div>
      <div class="card"><h3>Completed exports</h3>${exportsList.length ? `<ul class="muted">${exportsList.slice().reverse().map(x =>
        `<li>${esc(x.at.replace("T", " ").slice(0, 16))} · ${esc(x.by || "anonymous")} · ${x.files.length} files</li>`).join("")}</ul>`
        : `<p class='muted'>${stat ? "Downloads in this demo are not recorded." : "None yet."}</p>`}</div></div>`;
  bindRunSelect("export");
  if (stat) {
    const grab = (path, name, type) => async () => {
      const msg = $("#dlmsg");
      try { await downloadText(path, name, type); if (msg) msg.textContent = `Downloaded ${name}.`; }
      catch (e) { if (msg) msg.textContent = `Could not make the file: ${e.message}`; }
    };
    const safe = run.replace(/[^A-Za-z0-9._-]+/g, "_");
    $("#dlcsv").onclick = grab(`/api/runs/${runPath(run)}/export.csv`, `${safe}_my_review.csv`, "text/csv;charset=utf-8");
    $("#dljson").onclick = grab(`/api/runs/${runPath(run)}/review.json`, `${safe}_my_review.json`, "application/json");
  } else {
    // The download is asked for with the reviewer's name in the request body, so the
    // server can log who exported without the name appearing in any address.
    $("#dl").onclick = async ev => {
      ev.preventDefault();
      const btn = ev.currentTarget, msg = $("#dlmsg");
      if (btn.getAttribute("aria-busy") === "true") return;
      btn.setAttribute("aria-busy", "true");
      if (msg) msg.textContent = "Preparing the download…";
      try {
        const r = await fetch(`${base}/exports`, {method: "POST", headers: {"Content-Type": "application/json"},
          body: JSON.stringify({by: reviewer()})});
        if (!r.ok) {
          let why = `${r.status} ${r.statusText}`;
          try { why = (await r.json()).error || why; } catch (e) { /* not JSON */ }
          throw new Error(why);
        }
        const a = document.createElement("a");
        a.href = URL.createObjectURL(await r.blob());
        a.download = `${run.replace(/[^A-Za-z0-9._-]+/g, "_")}_results.zip`;
        document.body.appendChild(a); a.click(); a.remove();
        setTimeout(() => URL.revokeObjectURL(a.href), 2000);
        if (main.isConnected && location.hash.startsWith("#/export")) await viewExport(main, [run]);
      } catch (e) {
        if (msg) msg.textContent = `The download did not start: ${e.message}. Select the button to try again.`;
      } finally { btn.removeAttribute("aria-busy"); }
    };
  }
}

setRun(S.run);
boot();
