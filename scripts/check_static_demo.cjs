// Browser check of a built static demo (needs Node and Playwright with Chromium).
//   cd site && python3 -m http.server 8941 &   then:   node scripts/check_static_demo.cjs http://127.0.0.1:8941/ [screenshot dir]
// Repeats the steps of the 2026-12-17 demo review: chart links, Export tab, save and revise, downloads,
// keyboard focus, previews and the intake form. Uses fictional saves in a fresh browser profile.
const { chromium } = require("playwright");
const base = process.argv[2], shots = process.argv[3];
let fails = 0;
const ok = (label, cond, extra = "") => { console.log(cond ? "OK   " : "FAIL ", label, extra); if (!cond) fails++; };

(async () => {
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1400, height: 1000 } });
  const errors = [];
  page.on("pageerror", e => errors.push(String(e)));
  page.on("console", m => { if (m.type() === "error" && !/status of 404/.test(m.text())) errors.push(m.text()); });
  page.on("response", r => { if (r.status() >= 400 && !(r.request().method() === "HEAD") && !/favicon/.test(r.url())) errors.push(r.status() + " " + r.url()); });
  const go = async hash => { await page.goto(base + hash); await page.waitForTimeout(250); };
  await go("#/home");
  const runs = await page.evaluate(() => api("/api/runs"));
  ok("four runs listed", runs.length === 4);

  // 07: every card and chart bar opens exactly the files it counts
  const panels = ["relevance", "sensitivity", "evidence", "progress", "categories", "outcomes", "reliability"];
  let bars = 0, bad = [], staticBars = 0, cards = 0;
  for (const { run } of runs) {
    for (const panel of panels) {
      await go(`#/review/${encodeURIComponent(run)}/${panel}`);
      await page.waitForSelector(".explore");
      await page.evaluate(() => document.querySelectorAll("details").forEach(d => d.open = true));
      const links = await page.evaluate(() => {
        const out = [];
        document.querySelectorAll("a.bar").forEach(a => out.push({ href: a.getAttribute("href"), n: +a.closest("tr").querySelector("td.n b").textContent }));
        document.querySelectorAll("a.stat").forEach(a => out.push({ href: a.getAttribute("href"), n: +a.querySelector(".n").textContent, card: true }));
        document.querySelectorAll("a[data-count]").forEach(a => out.push({ href: a.getAttribute("href"), n: +a.dataset.count }));
        return out;
      });
      staticBars += await page.locator(".bar.static").count();
      for (const l of links) {
        if (l.card) { if (panel !== "relevance") continue; cards++; } else bars++;
        const m = l.href.match(/^#\/files\/([^/]+)\/?(.*)$/);
        if (!m) { bad.push({ run, panel, ...l, why: "not a file list link" }); continue; }
        const total = await page.evaluate(([r, q]) => api(`/api/runs/${encodeURIComponent(r)}/files?limit=1&${q}`).then(x => x.total),
          [decodeURIComponent(m[1]), decodeURIComponent(m[2])]);
        if (total !== l.n) bad.push({ run, panel, href: l.href, shown: l.n, returned: total });
      }
    }
  }
  ok(`chart links match their counts (${bars} bars, ${cards} cards, ${staticBars} non-interactive)`, bad.length === 0, JSON.stringify(bad.slice(0, 6)));

  // 03: the selected accession survives the Export tab
  for (const { run } of runs) {
    await go(`#/review/${encodeURIComponent(run)}`);
    await page.click('#tabs a[data-tab="export"]');
    await page.waitForTimeout(300);
    const sel = await page.inputValue("#runsel");
    ok(`Export tab keeps ${run}`, sel === run, sel);
  }
  const html = await page.content();
  ok("no reviewer alias in any link", !/[?&]by=/.test(html));

  // 09: search reads the displayed description
  const img = "public-domain-images-004";
  const n = await page.evaluate(r => api(`/api/runs/${r}/files?q=background`).then(x => x.total), img);
  ok("search finds words in model descriptions", n > 0, String(n));

  // 06: the hate-symbol example no longer reads "no concern"
  await go(`#/files/${img}/${encodeURIComponent("q=R06_nazi_flag")}`);
  await page.click("[data-open]");
  await page.waitForSelector("#drawer:not([hidden]) form");
  const dtext = await page.innerText("#drawer");
  ok("R06 example: not 'No concern detected'", !/No concern detected/i.test(dtext));
  ok("R06 example: says there is no access suggestion and a person decides", /No access suggestion/i.test(dtext) && /unresolved/i.test(dtext) && /you need to decide|a person must decide/i.test(dtext));
  ok("R06 example: the suggestion is labelled as a suggestion", /Suggested access:/.test(dtext) && !/model:\s*\w+\s*→/.test(dtext));
  if (shots) await page.screenshot({ path: shots + "/r06.png" });

  // 12: keyboard focus stays in the panel and returns on close
  const inside = () => page.evaluate(() => document.querySelector("#drawer").contains(document.activeElement));
  ok("focus moved into the panel", await inside());
  let trapped = true;
  for (let i = 0; i < 60; i++) { await page.keyboard.press("Tab"); if (!(await inside())) trapped = false; }
  for (let i = 0; i < 5; i++) { await page.keyboard.press("Shift+Tab"); if (!(await inside())) trapped = false; }
  ok("Tab and Shift+Tab stay inside the panel", trapped);
  await page.keyboard.press("Escape");
  await page.waitForTimeout(150);
  ok("Escape closes", await page.locator("#drawer").isHidden());
  ok("focus returns to the opener", await page.evaluate(() => document.activeElement && document.activeElement.hasAttribute("data-open")));

  // 02/04/11: save, revise, reload, download
  await page.evaluate(() => localStorage.setItem("aw.reviewer", "QA-alias"));
  await go(`#/files/${img}/${encodeURIComponent("decided=no")}`);
  const firstUid = await page.getAttribute("[data-open]", "data-uid");
  await page.click("[data-open]");
  await page.waitForSelector("#drawer:not([hidden]) form");
  await page.check('input[name=ret][value=keep]');
  await page.click("#save");
  await page.waitForTimeout(200);
  await page.keyboard.press("Escape");          // close before the advance fires
  await page.waitForTimeout(700);
  ok("closing cancels the pending advance", await page.locator("#drawer").isHidden());
  const stillListed = await page.locator(`[data-uid="${firstUid}"]`).count();
  ok("saved file leaves the 'No review yet' list without a refresh", stillListed === 0);
  let d = await page.evaluate(r => api(`/api/runs/${r}/dashboard`), img);
  ok("progress counts the finished review", d.review.decided === 1 && d.review.pending === 0, JSON.stringify(d.review));
  // retention kept while access is settled later
  await page.evaluate(([r, u]) => api(`/api/runs/${r}/decisions`, { method: "POST", body: JSON.stringify({ file_uid: u, access_decision: "restrict", needs_review: false }) }), [img, firstUid]);
  let det = await page.evaluate(([r, u]) => api(`/api/runs/${r}/files/${u}`), [img, firstUid]);
  const last = det.history[det.history.length - 1];
  ok("history keeps both saves", det.history.length === 2);
  ok("access settled later keeps the retention decision", last.retention === "keep" && last.access_decision === "restrict", JSON.stringify(last));
  await page.reload(); await page.waitForTimeout(300);
  await go(`#/export/${img}`);
  const etext = await page.innerText("#main");
  ok("export screen counts the review after reload", /\b1\b/.test(etext) && /original run/i.test(etext));
  const [dl] = await Promise.all([page.waitForEvent("download"), page.click("#dlcsv")]);
  const csv = require("fs").readFileSync(await dl.path(), "utf8");
  const row = csv.split(/\r?\n/).find(l => l.includes(firstUid));
  ok("downloaded review holds the latest choice", !!row && row.includes("restrict") && row.includes("keep"), row);
  const [dj] = await Promise.all([page.waitForEvent("download"), page.click("#dljson")]);
  const rj = JSON.parse(require("fs").readFileSync(await dj.path(), "utf8"));
  ok("downloaded history has run version and both entries", rj.run === img && !!rj.run_generated_at && rj.history.length === 2);
  if (shots) await page.screenshot({ path: shots + "/export.png" });

  // moving through the selection crosses the 25-file page boundary
  const desk = "synthetic-desktop-001";
  const sel = await page.evaluate(r => api(`/api/runs/${r}/files?decided=no&limit=30`), desk);
  const uidAt = n => sel.items[n - 1].file_uid;
  const openUid = () => page.evaluate(() => S.open && S.open.uid);
  const title = () => page.innerText("#drawer .dh .muted");
  await go(`#/files/${desk}/${encodeURIComponent("decided=no")}`);
  await page.click('[data-open="24"]');
  await page.waitForSelector("#drawer:not([hidden]) form");
  ok("panel numbers the file within the whole selection", (await title()).includes(`25 OF ${sel.total}`), await title());
  await page.click("#dnext");
  await page.waitForFunction(u => S.open && S.open.uid === u && !!document.querySelector("#drawer form"), uidAt(26), { timeout: 5000 }).catch(() => {});
  ok("Next from file 25 opens file 26 on the next page", (await openUid()) === uidAt(26) && (await title()).includes(`26 OF ${sel.total}`) && /page=1/.test(decodeURIComponent(await page.evaluate(() => location.hash))), await title());
  await page.click("#dprev");
  await page.waitForFunction(u => S.open && S.open.uid === u && !!document.querySelector("#drawer form"), uidAt(25), { timeout: 5000 }).catch(() => {});
  ok("Previous from file 26 returns to file 25 on the first page", (await openUid()) === uidAt(25) && !/page=/.test(decodeURIComponent(await page.evaluate(() => location.hash))));
  await page.check('input[name=ret][value=keep]');
  await page.click("#save");
  await page.waitForFunction(u => S.open && S.open.uid === u && !!document.querySelector("#drawer form"), uidAt(26), { timeout: 5000 }).catch(() => {});
  ok("saving the last file on a page moves on to the file that followed it", (await openUid()) === uidAt(26) && (await title()).includes(`25 OF ${sel.total - 1}`), `${await openUid()} ${await title()}`);
  await page.keyboard.press("Escape");
  await page.evaluate(r => { Object.keys(localStorage).filter(k => k.includes(r)).forEach(k => localStorage.removeItem(k)); }, desk);

  // pending is not progress
  const second = await page.evaluate(r => api(`/api/runs/${r}/files?decided=no&limit=1`).then(x => x.items[0].file_uid), img);
  await page.evaluate(([r, u]) => api(`/api/runs/${r}/decisions`, { method: "POST", body: JSON.stringify({ file_uid: u, retention: "keep", needs_review: true }) }), [img, second]);
  d = await page.evaluate(r => api(`/api/runs/${r}/dashboard`), img);
  ok("'Further review needed' is pending, not decided", d.review.decided === 1 && d.review.pending === 1 && d.review.decided + d.review.pending + d.review.open === d.total, JSON.stringify(d.review));
  const none = await page.evaluate(([r, u]) => fetch(`/api/runs/${r}/decisions`, { method: "POST", body: JSON.stringify({ file_uid: u, retention: "keep", sensitivity: ["none", "medical"] }) }).then(x => x.status), [img, second]);
  ok("None cannot be combined with a category", none === 400, String(none));

  // 01: no dead "Open original" links
  let dead = 0, noReason = 0, checked = 0;
  for (const { run } of runs) {
    const items = await page.evaluate(r => api(`/api/runs/${r}/files?limit=2000`).then(x => x.items), run);
    for (const it of items) {
      checked++;
      const url = `static-api/runs/${run}/files/${it.file_uid}/content`;
      const status = await page.evaluate(u => fetch(u, { method: "HEAD" }).then(r => r.status), url);
      if (it.preview && status !== 200) dead++;
      if (!it.preview && status === 200) noReason++;
    }
  }
  ok(`every offered original exists (${checked} files)`, dead === 0, `dead=${dead}`);
  ok("no preview withheld that exists", noReason === 0, `withheld=${noReason}`);
  await go(`#/files/synthetic-office-002/${encodeURIComponent("view=attention")}`);
  const noPrev = await page.evaluate(() => S.list.items.findIndex(i => !i.preview));
  if (noPrev >= 0) {
    await page.evaluate(i => openFile(i), noPrev);
    await page.waitForSelector("#drawer:not([hidden]) form");
    ok("file without a preview shows a reason, not a link", (await page.locator("#drawer a:has-text('Open original')").count()) === 0);
    if (shots) await page.screenshot({ path: shots + "/nopreview.png" });
    await page.keyboard.press("Escape");
  }

  // 10: intake
  await go("#/new");
  await page.fill("#f_record_series", "Fictional series 12/3");
  await page.check("#u_record_series");
  ok("Unknown clears and disables the field", (await page.inputValue("#f_record_series")) === "" && await page.isDisabled("#f_record_series"));
  ok("restriction status has no preselected answer", (await page.inputValue("#f_restriction_status")) === "");
  ok("Unknown control has a field-specific name", /record series/i.test(await page.getAttribute("#u_record_series", "aria-label")));

  // Slow responses that arrive after the user has moved on must not replace the screen now showing.
  {
    const p2 = await browser.newPage({ viewport: { width: 1400, height: 1000 } });
    p2.on("pageerror", e => errors.push(String(e)));
    const run2 = "synthetic-desktop-001", text = () => p2.evaluate(() => document.querySelector("#main").innerText);
    await p2.route(`**/static-api/runs/${run2}/dashboard.json`, async r => { await new Promise(f => setTimeout(f, 1200)); r.continue(); });
    await p2.goto(base + "#/home"); await p2.waitForSelector("#tabs a");
    await p2.evaluate(r => { location.hash = `#/review/${r}`; }, run2);
    await p2.waitForTimeout(200);
    await p2.evaluate(() => { location.hash = "#/drafts"; });
    await p2.waitForTimeout(2200);
    ok("a slow dashboard does not replace the screen opened after it", !(await p2.locator(".explore").count()) && /draft/i.test(await text()));
    await p2.unroute(`**/static-api/runs/${run2}/dashboard.json`);

    // progress screen (live mode only, so its reply is simulated) left while its first read is in flight
    await p2.evaluate(() => {
      const real = window.fetch;
      window.fetch = (u, o) => {
        if (String(u).includes("/api/app/jobs/j1/progress")) return new Promise(f => setTimeout(() => f(new Response(JSON.stringify(
          {job: {id: "j1", status: "running", source: {kind: "upload"}, files_received: 1, model_profile: "none", purpose: "check"}, stages: [], log_tail: []}),
          {headers: {"Content-Type": "application/json"}})), 900));
        if (o && o.method === "POST" && String(u).includes("/decisions")) return new Promise(f => setTimeout(() => f(real(u, o)), 900));
        return real(u, o);
      };
      location.hash = "#/progress/j1";
    });
    await p2.waitForTimeout(200);
    await p2.evaluate(() => { location.hash = "#/new"; });
    await p2.waitForSelector("#f_record_series");
    await p2.fill("#f_record_series", "typed while a reply was pending");
    await p2.waitForTimeout(2800);
    ok("a slow progress reply does not replace the intake form", (await p2.locator("#f_record_series").count()) === 1
      && (await p2.inputValue("#f_record_series")) === "typed while a reply was pending" && !/Pipeline log/.test(await text()));

    // save still in flight when the reviewer closes the panel and opens Export
    await p2.evaluate(r => { location.hash = `#/files/${r}/`; }, run2);
    await p2.waitForSelector("[data-open]"); await p2.click("[data-open]");
    await p2.waitForSelector("#drawer:not([hidden]) form");
    await p2.check("input[name=ret][value=keep]"); await p2.check("input[name=acc][value=open]");
    await p2.click("#save");
    await p2.keyboard.press("Escape");
    await p2.evaluate(r => { location.hash = `#/export/${r}`; }, run2);
    await p2.waitForTimeout(2200);
    ok("a save that finishes after leaving does not draw the file list over Export", /Export review results/.test(await text()) && !/Files in this selection/.test(await text()));

    // a remembered or linked accession that no longer exists
    await p2.evaluate(() => { sessionStorage.setItem("aw.run", "run-that-was-cleared"); });
    await p2.goto(base + "#/home"); await p2.reload();
    const tabHref = await p2.getAttribute("#tabs a[data-tab=review]", "href");
    await p2.evaluate(h => { location.hash = h; }, tabHref);
    await p2.waitForTimeout(900);
    ok("a remembered accession that is gone still gives the selector", (await p2.locator("#runsel").count()) === 1 && !(await p2.locator("#main .err").count()), tabHref);
    await p2.evaluate(() => { location.hash = "#/export/run-that-was-cleared"; });
    await p2.waitForTimeout(900);
    ok("Export with an accession that is gone still gives the selector", (await p2.locator("#runsel").count()) === 1 && !(await p2.locator("#main .err").count()));

    // a page past the end of the list (its files were reviewed and left the filter)
    await p2.evaluate(r => { location.hash = `#/files/${r}/${encodeURIComponent("page=400")}`; }, run2);
    await p2.waitForTimeout(900);
    const cnt = await p2.textContent("#listcount"), mm = cnt.match(/Showing (\d+)–(\d+) of (\d+)/);
    ok("a page past the end shows the last page that has files", !!mm && +mm[1] <= +mm[2] && +mm[2] === +mm[3] && (await p2.locator("[data-open]").count()) > 0, cnt);
    await p2.close();

    // with nothing remembered, Export and Content review open the same accession
    const ctx = await browser.newContext(), p3 = await ctx.newPage();
    await p3.goto(base + "#/export"); await p3.waitForSelector("#runsel");
    const exDefault = await p3.inputValue("#runsel");
    await p3.evaluate(() => sessionStorage.clear());
    await p3.goto(base + "#/home"); await p3.reload();
    await p3.evaluate(() => { location.hash = "#/review"; }); await p3.waitForSelector("#runsel");
    ok("Export and Content review open the same accession by default", exDefault === await p3.inputValue("#runsel"), exDefault);
    await ctx.close();
  }

  // intake: required fields need a value or Unknown; years must be plausible; Unknown gives the value back
  await go("#/home"); await go("#/new");
  await page.fill("#f_title", "   ");
  let probs = await page.evaluate(() => validateIntake());
  const need = ["Accession title", "Record series", "Date received", "Start year – End year", "Source location", "Functions and activities", "Subjects", "Restriction status"];
  ok("every required intake field is reported when empty", need.every(n => probs.includes(n)) && probs.length === need.length, probs.join(" | "));
  ok("each empty required field carries its own message", (await page.locator("#form .fielderr").count()) === need.length && (await page.getAttribute("#f_title", "aria-invalid")) === "true");
  ok("focus moves to the first invalid field", (await page.evaluate(() => document.activeElement.id)) === "f_title");
  await page.fill("#f_title", "Fictional accession");
  for (const u of ["record_series", "date_received", "source_location", "functions", "subjects"]) await page.check("#u_" + u);
  await page.selectOption("#f_restriction_status", { index: 1 });
  await page.fill("#f_start_year", "banana"); await page.fill("#f_end_year", "1850");
  probs = await page.evaluate(() => validateIntake());
  ok("a start year that is not a year is refused", probs.length === 1 && probs[0] === "Start year", probs.join(" | "));
  await page.fill("#f_start_year", "1990");
  probs = await page.evaluate(() => validateIntake());
  ok("an end year before the start year is refused", probs.length === 1 && probs[0] === "End year", probs.join(" | "));
  await page.fill("#f_start_year", "1850"); await page.fill("#f_end_year", "1990");
  probs = await page.evaluate(() => validateIntake());
  ok("a complete intake passes, with Unknown counted as an answer", probs.length === 0 && (await page.locator("#form .fielderr").count()) === 0, probs.join(" | "));
  await page.uncheck("#u_record_series");
  await page.fill("#f_record_series", "Fictional series 12/3");
  await page.check("#u_record_series"); await page.uncheck("#u_record_series");
  ok("un-ticking Unknown brings back the earlier value", (await page.inputValue("#f_record_series")) === "Fictional series 12/3" && !(await page.isDisabled("#f_record_series")));

  // keyboard: a filter or the accession selector keeps the focus; a skip link exists
  await go(`#/files/${img}/`);
  const active = () => page.evaluate(() => document.activeElement && document.activeElement.id);
  await page.focus("#fview"); await page.selectOption("#fview", "sensitive"); await page.waitForTimeout(400);
  ok("changing the Show filter keeps focus on it", (await active()) === "fview" && /view=sensitive/.test(decodeURIComponent(await page.evaluate(() => location.hash))), await active());
  await page.fill("#fq", "flag"); await page.keyboard.press("Enter"); await page.waitForTimeout(400);
  ok("Enter in the search box keeps focus in it", (await active()) === "fq", await active());
  await page.focus("#runsel"); await page.selectOption("#runsel", "synthetic-office-002"); await page.waitForTimeout(400);
  ok("changing the accession keeps focus on the selector", (await active()) === "runsel", await active());
  await page.selectOption("#runsel", img); await page.waitForTimeout(300);
  await page.focus("#skip"); await page.keyboard.press("Enter");
  ok("skip link moves focus to the main content", (await active()) === "main");

  // a review needs a reviewer; Save keeps the focus; a screen that fails to load offers another try
  {
    const ctx4 = await browser.newContext({ viewport: { width: 1400, height: 1000 } });
    const p4 = await ctx4.newPage();
    p4.on("pageerror", e => errors.push(String(e)));
    await p4.goto(base + `#/files/${img}/`); await p4.waitForSelector("[data-open]");
    const uid4 = await p4.getAttribute("[data-open]", "data-uid");
    await p4.click("[data-open]"); await p4.waitForSelector("#drawer:not([hidden]) form");
    await p4.check('input[name=ret][value=keep]');
    await p4.click("#save"); await p4.waitForTimeout(300);
    let dd = await p4.evaluate(r => api(`/api/runs/${r}/dashboard`), img);
    ok("a review is not saved without a reviewer", dd.review.decided === 0 && dd.review.pending === 0 && /Reviewer/.test(await p4.innerText("#savemsg")), await p4.innerText("#savemsg"));
    ok("focus moves to the Reviewer field", (await p4.evaluate(() => document.activeElement.id)) === "rwho");
    await p4.fill("#rwho", "QA-two");
    await p4.click("#save"); await p4.waitForTimeout(500);
    ok("Save keeps the keyboard focus while saving", (await p4.evaluate(() => document.activeElement && document.activeElement.id)) === "save");
    ok("'Saved.' stays long enough to read before the next file", /Saved/.test(await p4.innerText("#savemsg")) && (await p4.evaluate(() => S.open && S.open.uid)) === uid4, await p4.innerText("#savemsg"));
    const h4 = await p4.evaluate(([r, u]) => api(`/api/runs/${r}/files/${u}`), [img, uid4]);
    ok("the saved review records the reviewer", h4.history.length === 1 && h4.history[0].reviewer === "QA-two", JSON.stringify(h4.history.map(x => x.reviewer)));
    await p4.keyboard.press("Escape");
    await p4.route("**/static-api/runs/*/dashboard.json", r => r.abort());
    await p4.goto(base + `#/export/${img}`); await p4.reload(); await p4.waitForSelector("#screenretry", { timeout: 5000 }).catch(() => {});
    ok("a screen that cannot load says so and offers Try again", (await p4.locator("#screenretry").count()) === 1 && /could not be loaded/.test(await p4.innerText("#main")));
    await p4.unroute("**/static-api/runs/*/dashboard.json");
    if (await p4.locator("#screenretry").count()) await p4.click("#screenretry");
    await p4.waitForSelector("#dlcsv", { timeout: 5000 }).catch(() => {});
    ok("Try again loads the screen", (await p4.locator("#dlcsv").count()) === 1);
    await ctx4.close();
  }

  // dashboards render
  if (shots) {
    await go(`#/review/${img}/reliability`); await page.screenshot({ path: shots + "/reliability.png", fullPage: true });
    await go(`#/review/${img}/relevance`); await page.screenshot({ path: shots + "/relevance.png", fullPage: true });
    await go(`#/files/${img}/`); await page.screenshot({ path: shots + "/files.png" });
    await page.click("[data-open]"); await page.waitForSelector("#drawer:not([hidden]) form");
    await page.screenshot({ path: shots + "/drawer.png" });
  }
  ok("no script errors", errors.length === 0, errors.slice(0, 5).join(" | "));
  // Wording: values the pipeline writes as identifiers are shown in plain words, and nothing
  // prints as "undefined", "null" or "NaN". File names and paths keep their underscores, so
  // only labels are checked for snake_case: chips, chart labels, headings, form labels, options.
  {
    const ctx5 = await browser.newContext({ viewport: { width: 1400, height: 1000 } }), p5 = await ctx5.newPage();
    const img = "public-domain-images-004";
    const scan = sel => p5.evaluate(sel => {
      const root = document.querySelector(sel);
      const labels = [...root.querySelectorAll(".chip, .bars td.l, .bars a, h2:not(#drawer-title), h3, label, option, summary, .k, b")]
        .map(e => e.innerText.trim()).filter(Boolean);
      return {snake: labels.filter(t => /\b[a-z]+_[a-z_]+\b/.test(t)).slice(0, 5),
        bad: (root.innerText.match(/\b(undefined|NaN)\b|(^|[\s:·])null([\s.,;·]|$)/g) || []).slice(0, 5)};
    }, sel);
    const clean = r => r.snake.length === 0 && r.bad.length === 0;
    let dash = {snake: [], bad: []};
    for (const panel of ["relevance", "sensitivity", "evidence", "progress", "categories", "outcomes", "reliability"]) {
      await p5.goto(base + `#/review/${img}/${panel}`); await p5.waitForSelector(".explore");
      await p5.waitForTimeout(250);
      const r = await scan("#main"); dash.snake.push(...r.snake); dash.bad.push(...r.bad);
    }
    ok("dashboard panels: plain labels, no undefined/null/NaN", clean(dash), JSON.stringify(dash));
    await p5.goto(base + `#/files/${img}/`); await p5.waitForSelector("[data-open]");
    let r = await scan("#main");
    ok("file list: plain labels, no undefined/null/NaN", clean(r), JSON.stringify(r));
    const lt = await p5.innerText("#main");
    ok("file list: suggestions are labelled as suggestions", /Suggested access ·/.test(lt) && !/(^|\n)Access · /.test(lt) && !/route human/.test(lt));
    await p5.goto(base + `#/files/${img}/${encodeURIComponent("q=R06_nazi_flag")}`); await p5.waitForSelector("[data-open]");
    await p5.click("[data-open]"); await p5.waitForSelector("#drawer:not([hidden]) form");
    r = await scan("#drawer");
    ok("file panel: plain labels, no undefined/null/NaN", clean(r), JSON.stringify(r));
    await p5.close();
  }

  await browser.close();
  console.log(fails ? `\n${fails} check(s) failed` : "\nall checks passed");
  process.exit(fails ? 1 : 0);
})().catch(e => { console.error(e); process.exit(2); });
