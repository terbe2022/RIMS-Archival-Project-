// app.js — shared by queue.html and workbench.html.
// Every panel is one function in PANELS, switched on and ordered by features.json.
// Every control carries a data-testid so QA can drive both interfaces the same way.

export const state = { features: null, run: null, reviewer: localStorage.getItem("reviewer") || "" };

export async function api(path, opts = {}) {
  const r = await fetch(path, opts);
  const ct = r.headers.get("Content-Type") || "";
  const body = ct.includes("json") ? await r.json() : await r.text();
  if (!r.ok) throw new Error((body && body.error) || `HTTP ${r.status}`);
  return body;
}

export const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const cls = (s) => String(s ?? "").replace(/[^a-z0-9_-]/gi, "");   // class tokens: letters, digits, _ and - only
const tag = (t, c = "") => `<span class="tag ${cls(c)}">${esc(t)}</span>`;
const fileUrl = (run, uid, rest = "") => `/api/runs/${encodeURIComponent(run)}/files/${encodeURIComponent(uid)}${rest}`;
const IMG = ["jpg", "jpeg", "png", "gif", "webp", "bmp"];
// Access as the screens word it. "unresolved" means the model's evidence could not be
// applied by policy: it is a warning for a person, never the same as open.
export const accessLabel = (a) => (a === "unresolved" ? "unresolved, a person must decide"
  : a === "not_assessed" ? "not assessed, content not read" : a);
export const accessTag = (a) => tag("access: " + accessLabel(a), a === "unresolved" || a === "not_assessed" ? "warn" : "");
// "unsure" asks for more review, so it is pending, not a finished decision.
export const reviewLabel = (x) => !x.decision ? "" : (x.review === "pending" || x.pending || (x.review == null && x.pending == null && x.decision === "unsure"))
  ? `pending (${x.decision})` : x.decision;

export async function boot() {
  state.features = await api("/api/features");
  const runs = await api("/api/runs");
  const sel = document.querySelector("[data-testid=run-select]");
  sel.innerHTML = runs.map((r) => `<option value="${esc(r.run)}">${esc(r.run)} · ${esc(r.title || "")} (${r.files ?? "?"})</option>`).join("");
  const wanted = new URLSearchParams(location.search).get("run") || localStorage.getItem("run");
  if (wanted && runs.some((r) => r.run === wanted)) sel.value = wanted;
  state.run = sel.value;
  const who = document.querySelector("[data-testid=reviewer]");
  who.value = state.reviewer;
  who.addEventListener("change", () => { state.reviewer = who.value.trim(); localStorage.setItem("reviewer", state.reviewer); });
  return { runs, sel };
}

export function panelsFor(ui) {
  return state.features.panels.filter((p) => p.on && p.ui.includes(ui));
}

// A review answers two questions. Entries saved by these screens carry one word
// (decision); entries saved by the main app carry retention and access separately.
// Either way both answers are shown, so "keep + restrict" never reads as just "restrict".
const LEGACY = { keep: ["keep", ""], keep_context: ["keep_context", ""], leave: ["leave", ""], exclude: ["exclude", ""],
  restrict: ["", "restrict"], warn: ["", "warn"], redact: ["", "redact"], unsure: ["", ""] };
export function reviewParts(x) {
  if (!x || (!x.decision && x.retention == null && x.access_decision == null)) return null;
  const split = x.retention != null || x.access_decision != null;
  const [ret, acc] = split ? [x.retention || "", x.access_decision || ""] : (LEGACY[x.decision] || ["", ""]);
  const needs = x.needs_review === true || (!split && x.decision === "unsure");
  // The server counts a one-word "restrict"/"warn"/"redact" from these screens as finished.
  return { ret, acc, needs, finished: x.review === "decided" || x.pending === false };
}
export function reviewHtml(x) {
  const p = reviewParts(x);
  if (!p) return "";
  const word = (v) => esc(String(v).replace(/_/g, " "));
  const part = (label, v) => `<span class="rv"><span class="muted">${label}:</span> ${v ? word(v) : '<span class="muted">not answered</span>'}</span>`;
  const state = p.needs ? tag("pending: further review needed", "warn")
    : (!p.ret || !p.acc) ? tag(p.finished ? "one question not answered" : "pending", "warn") : "";
  return `<span class="review" data-testid="review-state">${part("retention", p.ret)} ${part("access", p.acc)} ${state}</span>`;
}

// ------------------------------------------------------------------ panels --
export const PANELS = {
  preview(f, run) {
    const t = f.triage, ext = (f.semantic?.extension || "").toLowerCase();
    const src = esc(fileUrl(run, t.file_uid, "/content"));
    // Older servers send no preview field; then the format list below decides as before.
    if (f.preview && !f.preview.available)
      return `<p class="muted" data-testid="preview-none">${esc(f.preview.reason || "No preview for this file.")} Extracted text:</p>
            <pre>${esc((f.semantic?.summary || "").slice(0, 1500))}</pre>`;
    if (IMG.includes(ext)) return `<img class="preview" data-testid="preview-image" src="${src}" alt="">`;
    if (ext === "pdf") return `<iframe class="preview" data-testid="preview-pdf" src="${src}" sandbox></iframe>`;
    if (["txt", "md", "csv", "tsv", "json", "eml", "log", "xml"].includes(ext))
      return `<pre data-testid="preview-text" data-src="${src}">loading…</pre>`;
    return `<p class="muted" data-testid="preview-none">No preview for .${esc(ext)}. Extracted text:</p>
            <pre>${esc((f.semantic?.summary || "").slice(0, 1500))}</pre>`;
  },
  pipeline_call(f) {
    const t = f.triage;
    const raised = t.raised_by_access === true || String(t.raised_by_access).toLowerCase() === "true";
    return `<div data-testid="pipeline-call">${tag(t.bucket, "b-" + t.bucket)} ${accessTag(t.access)} ${tag("relevance: " + (t.collecting_band || t.band))} ${tag("score " + Number(t.score).toFixed(2))}
      ${raised ? tag("review order raised by an access instruction", "warn") : ""}
      ${(t.flags || []).map((x) => tag(x)).join("")}<p>${esc(t.why)}</p></div>`;
  },
  description(f) {
    const s = f.semantic || {};
    return `<div data-testid="description"><b>${esc(s.title)}</b> <span class="muted">(${esc(s.title_source)})</span>
      <p>${esc(s.summary)}</p><div>${(s.keywords || []).map((k) => tag(k)).join("")}</div>
      <div>${(s.categories || []).map((c) => tag(c.category)).join("")}</div>
      <p class="muted">read: ${esc(s.understood)}${s.needs ? " · needs " + esc(s.needs) : ""}${s.years ? " · years " + esc(s.years.join("–")) : ""}</p></div>`;
  },
  sensitivity(f) {
    const cues = f.semantic?.sensitivity || [];
    const a = f.model_answer || {};
    const open = f.triage.access === "unresolved" || (f.triage.flags || []).includes("access_unresolved");
    const unresolved = open ? `<p class="status warn" data-testid="sensitivity-unresolved">Unresolved model evidence: access review required.
      ${a.category ? `The model reported “${esc(a.category)}”${a.reason ? `: ${esc(a.reason)}` : ""}.` : "The model left the sensitivity question unanswered."}</p>` : "";
    const unread = f.triage.access === "not_assessed" ? `<p class="status warn" data-testid="sensitivity-not-assessed">Not assessed: the content
      was not read, so no access level is suggested. This is not a finding of no concern.</p>` : "";
    if (!cues.length) return unresolved || unread || `<p class="muted" data-testid="sensitivity-none">No sensitivity cues.</p>`;
    return unresolved + unread + `<table data-testid="sensitivity">${cues.map((c) => `<tr><td>${tag(c.category)}</td><td>${esc(c.strength)}</td>
      <td>${esc((c.cues || []).join(", "))}</td><td class="muted">${esc(c.evidence)}</td></tr>`).join("")}</table>`;
  },
  model_output(f) {
    const m = f.semantic?.model;
    if (!m || !m.output) return `<p class="muted" data-testid="model-none">No model has described this file.</p>`;
    const o = m.output;
    // model_description is "" when the model returned only a placeholder.
    const desc = "model_description" in f ? (f.model_description || "The model gave no usable description.") : o.description;
    return `<div data-testid="model-output"><b>${esc(o.title)}</b> ${tag(m.telemetry?.model || "model")}
      <p>${esc(desc)}</p>${o.sensitive_category && o.sensitive_category !== "none" ? tag("model says: " + o.sensitive_category, "b-restricted") : ""}
      <p class="muted">${esc(o.sensitive_rationale || "")} ${o.uncertain ? "· model unsure" : ""}</p></div>`;
  },
  pii(f, run) {
    const p = f.semantic?.pii || {};
    if (!p.contains_pii && !(p.indirect || []).length) return `<p class="muted" data-testid="pii-none">No identifiers found.</p>`;
    const fields = (p.fields || []).map((x) => `<tr><td>${esc(x.type)}</td><td>${esc(x.field || "—")}</td><td class="muted">${esc(x.start)}–${esc(x.end)}</td></tr>`).join("");
    return `<div data-testid="pii">${(p.direct || []).map((d) => tag(d, "b-restricted")).join("")}${(p.indirect || []).map((d) => tag(d)).join("")}
      ${p.form_with_pii ? tag("form with identifiers", "b-restricted") : ""}<table>${fields}</table>
      <button data-testid="show-redacted" data-run="${esc(run)}" data-uid="${esc(f.triage.file_uid)}">Show redacted copy</button><pre data-testid="redacted" hidden></pre></div>`;
  },
  context(f) {
    const t = f.triage;
    return `<div data-testid="context">${t.pulled_in_by ? `<p>Kept because of <b>${esc(t.pulled_in_by)}</b></p>` : `<p class="muted">Not pulled in by another file.</p>`}
      <p class="muted">Folder: ${esc(t.folder)}</p></div>`;
  },
  facts(f) {
    const s = f.semantic || {};
    // Facts that were not found are left out instead of printed as null.
    const all = { format: s.format, handler: s.handler, size_bytes: s.size_bytes, dates_found: s.dates_found, ...s.facts };
    const known = Object.fromEntries(Object.entries(all).filter(([, v]) => v != null && v !== "" && !(Array.isArray(v) && !v.length)));
    return `<pre data-testid="facts">${esc(JSON.stringify(known, null, 1))}</pre>`;
  },
  history(f) {
    if (!f.history?.length) return `<p class="muted" data-testid="history-none">No decisions yet.</p>`;
    const word = (v) => (v ? esc(String(v).replace(/_/g, " ")) : '<span class="muted">not answered</span>');
    return `<table data-testid="history"><thead><tr><th>saved</th><th>reviewer</th><th>retention</th><th>access</th><th>state</th><th>relevance</th><th>sensitivity</th><th>note</th></tr></thead><tbody>${f.history.map((h) => {
      const p = reviewParts(h) || { ret: "", acc: "", needs: false };
      const st = p.needs ? tag("pending: further review needed", "warn") : (!p.ret || !p.acc) ? tag(p.finished ? "one question not answered" : "pending", "warn") : "finished";
      return `<tr><td>${esc(h.at)}</td><td>${esc(h.reviewer)}</td><td>${word(p.ret)}</td><td>${word(p.acc)}</td><td>${st}</td><td>${esc(h.relevance)}</td><td>${esc((h.sensitivity || []).join(", "))}</td><td>${esc(h.note)}</td></tr>`;
    }).join("")}</tbody></table>`;
  },
  label_fields(f) {
    const last = f.history?.[f.history.length - 1] || {};
    const sens = ["none", "human_remains", "indigenous_cultural", "racialized_content", "hate_symbol", "graphic_violence", "nudity", "medical",
      "sensitive_location", "minor_child", "hr_personnel", "ferpa_student", "credentials", "financial_personal", "pii_ssn", "pii_contact", "other"];
    return `<div data-testid="labels">
      <label>Relevance <select data-testid="label-relevance"><option value=""></option>${["high", "moderate", "low", "none"].map((r) => `<option ${last.relevance === r ? "selected" : ""}>${esc(r)}</option>`).join("")}</select></label>
      <div data-testid="label-sensitivity">${sens.map((s) => `<label class="tag"><input type="checkbox" value="${esc(s)}" ${(last.sensitivity || []).includes(s) ? "checked" : ""}> ${esc(s)}</label>`).join("")}</div></div>`;
  },
};

function renderPanel(p, f, run) {
  const fn = Object.prototype.hasOwnProperty.call(PANELS, p.id) ? PANELS[p.id] : null;
  if (typeof fn !== "function")
    return `<p class="status err" data-testid="panel-error">Panel "${esc(p.id)}" is switched on in features.json but has no renderer.</p>`;
  try { return fn(f, run); } catch (e) { return `<p class="status err" data-testid="panel-error">${esc(p.id)}: ${esc(e.message)}</p>`; }
}

// The card is bound to the run and file it shows (el.dataset.run/uid). While a file
// is loading the card refuses decisions, and a response for an earlier request is
// dropped, so a decision can never be saved against a file other than the one on
// screen (review R11, 2026-12-15).
export async function renderDetail(el, run, uid, ui) {
  const seq = (el._seq = (el._seq || 0) + 1);
  el.dataset.loading = "1";
  let f;
  try {
    f = await api(fileUrl(run, uid));
  } catch (e) {
    if (el._seq === seq) { el.innerHTML = `<p class="status err" data-testid="detail-error">${esc(e.message)}</p>`; delete el.dataset.uid; delete el.dataset.loading; }
    return null;
  }
  if (el._seq !== seq) return null;
  el.innerHTML = `<h2 data-testid="detail-path" style="font-size:15px">${esc(f.triage.path)}</h2>` +
    panelsFor(ui).map((p) => `<section class="panel" data-testid="panel-${esc(p.id)}"><h3>${esc(p.title)}</h3>${renderPanel(p, f, run)}</section>`).join("") +
    decisionBar(f);
  el.dataset.run = run;
  el.dataset.uid = f.triage.file_uid;
  delete el.dataset.loading;
  const pre = el.querySelector("[data-testid=preview-text]");
  if (pre) fetch(pre.dataset.src).then((r) => r.text()).then((t) => (pre.textContent = t.slice(0, 20000)));
  const btn = el.querySelector("[data-testid=show-redacted]");
  if (btn) btn.onclick = async () => {
    const out = el.querySelector("[data-testid=redacted]");
    try { out.textContent = (await api(fileUrl(run, uid, "/redacted"))).text; } catch (e) { out.textContent = e.message; }
    out.hidden = false;
  };
  return f;
}

function decisionBar(f) {
  const keys = Object.fromEntries(Object.entries(state.features.shortcuts).map(([k, v]) => [v, k]));
  const last = f.history?.[f.history.length - 1];
  const now = last ? `<p data-testid="current-review">Current review: ${reviewHtml(last)}</p>` : `<p class="muted" data-testid="current-review">Not reviewed yet.</p>`;
  return `<section class="panel" data-testid="decision-bar"><h3>Decision</h3>${now}<div class="decide">${state.features.decisions.map((d) =>
    `<button data-testid="decide-${esc(d)}" data-decision="${esc(d)}">${keys[d] ? `<u>${esc(keys[d])}</u> ` : ""}${esc(d.replace("_", " "))}</button>`).join("")}</div>
    <input data-testid="decision-note" placeholder="note (optional)" style="width:100%">
    <div class="status" data-testid="decision-status"></div></section>`;
}

export async function submitDecision(el, run, uid, decision, ui) {
  const rel = el.querySelector("[data-testid=label-relevance]");
  const sens = [...el.querySelectorAll("[data-testid=label-sensitivity] input:checked")].map((i) => i.value);
  const body = { file_uid: uid, decision, note: el.querySelector("[data-testid=decision-note]")?.value || "", reviewer: state.reviewer, ui };
  // Without the label controls on this screen, leave relevance and sensitivity out so the
  // server keeps the earlier labels instead of blanking them (review R13).
  if (rel) body.relevance = rel.value;
  if (el.querySelector("[data-testid=label-sensitivity]")) body.sensitivity = sens;
  const status = el.querySelector("[data-testid=decision-status]");
  try {
    const saved = await api(`/api/runs/${encodeURIComponent(run)}/decisions`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    status.innerHTML = `saved: ${reviewHtml(saved)} ` + (saved.pending ? "(not counted as decided)"
      : saved.agrees_with_pipeline ? "(agrees with pipeline)" : "(differs from pipeline)");
    status.className = "status";
    return saved;
  } catch (e) {
    status.textContent = e.message; status.className = "status err";
    throw e;
  }
}

export function wireDecisions(el, getCtx, after) {
  let busy = false;
  async function decide(decision) {
    // Bind to the card on screen, not to whatever the list has selected since.
    const run = el.dataset.run, uid = el.dataset.uid, { ui } = getCtx();
    if (!uid || el.dataset.loading || busy) return;
    busy = true;
    try { const s = await submitDecision(el, run, uid, decision, ui); after && after(s); } catch (_) { /* shown in status */ }
    finally { busy = false; }
  }
  el.addEventListener("click", (ev) => {
    const b = ev.target.closest("[data-decision]");
    if (b) decide(b.dataset.decision);
  });
  document.addEventListener("keydown", (ev) => {
    if (["INPUT", "SELECT", "TEXTAREA"].includes(document.activeElement?.tagName)) return;
    const d = state.features.shortcuts[ev.key];
    if (d) decide(d);
  });
}
