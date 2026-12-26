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
  ok("R06 example: access review required shown", /access review required|unresolved/i.test(dtext));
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

  // dashboards render
  if (shots) {
    await go(`#/review/${img}/reliability`); await page.screenshot({ path: shots + "/reliability.png", fullPage: true });
    await go(`#/review/${img}/relevance`); await page.screenshot({ path: shots + "/relevance.png", fullPage: true });
    await go(`#/files/${img}/`); await page.screenshot({ path: shots + "/files.png" });
    await page.click("[data-open]"); await page.waitForSelector("#drawer:not([hidden]) form");
    await page.screenshot({ path: shots + "/drawer.png" });
  }
  ok("no script errors", errors.length === 0, errors.slice(0, 5).join(" | "));
  await browser.close();
  console.log(fails ? `\n${fails} check(s) failed` : "\nall checks passed");
  process.exit(fails ? 1 : 0);
})().catch(e => { console.error(e); process.exit(2); });
