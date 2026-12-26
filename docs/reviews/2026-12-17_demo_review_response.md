# Response to the 2026-12-17 Workbench demo review (findings 01–14)

**Review:** Gauri Bhasin, "Archives Accession Workbench · Public demo technical review", PR #110, `validation/results/workbench-demo-2026-12-17/README.md`. It covered the GitHub Pages demo at `main` @ 7afa151 and the application logic at `general-triage` @ e3e387b, across four test accessions (524 files).
**Checked against:** `terbe2022/RIMS-Archival-Project-`, `general-triage` @ e3e387b.
**Fixes on:** branch `tayler/workbench-demo-review-fixes` (application) and a rebuilt `docs/workbench-demo/` for `main`. Not merged.

All 14 findings were confirmed in the code. Each is fixed in the application, not in the published output: the four demo runs were rebuilt from the test collections with the fixed code and the demo was regenerated from those runs. No model was called. Accession 004 reuses the stored Qwen answers from the published run. File identifiers are unchanged, so links in the review still resolve. New tests are in `tests/test_demo_review_fixes.py` (pipeline, scoring, server, builder) and `tests/test_static_demo.py` (the demo's browser-side layer, run under Node). A browser check, `scripts/check_static_demo.cjs`, drives the rebuilt demo in Chromium.

After this response was first written, independent checks of the fixes found further defects, some in the fixes themselves. They are listed under "Found after the first response". Points that need a person's decision are under "Open, for a person to decide".

## Summary

| Finding | What was wrong | What changed | Where | How it is checked |
|---|---|---|---|---|
| 01 Open original | The link was offered for every file. 204 of 524 targets did not exist because their formats are not previewed. | The server reports whether a preview exists and, if not, why. The screen shows the reason in place of the link. The builder copies an original only when a preview is available and stops if one is missing. Format limits are unchanged. The review also asked for an approved alternative where one exists (for example a derived text view of a document); that is not built, and the panel only states the reason. | `review_server.py` `_preview`, detail and list responses; `build_static_demo.py`; `app.js` `openFile` | `test_demo_review_fixes.py` (preview status in detail and list); browser check: every offered original returns 200 |
| 02 Saved decisions and downloads | Progress and Export stayed at zero after a save. The ZIP held no reviewer work. The CSV link returned 404. The ZIP link carried the reviewer alias. Reports held a machine path. | The demo computes progress from the saved reviews. Export offers the reviewer's own work as CSV and as JSON history, generated in the browser. The prebuilt ZIP is labelled as the original run. The app no longer puts the reviewer alias in any URL, in the demo or on the server; the server takes it in a request body (`POST /api/runs/<run>/exports`). The builder publishes only a fixed list of bundle members, rewrites machine paths and fails the build if one is left. The review asked for the published files to be checked after deployment: that is still owed, because the rebuilt demo is not merged. | `static-demo.js` (dashboard, `export.csv`, `review.json`); `app.js` `viewExport`; `build_static_demo.py` | `test_static_demo.py`; `test_demo_review_fixes.py` (bundle sanitising); browser check: save, revise, reload, download |
| 03 Selected accession | The top Export tab dropped the run and fell back to the last one. | The selected run is remembered for the session and carried in the Content review and Export tab links. It is shown beside the download. | `app.js` `pickRun`, tab links | Browser check: Export tab keeps each of the four runs |
| 04 List after saving | A saved file stayed in the undecided list. Closing right after a save let the pending advance reopen the panel. | The list is drawn again with the active filter after each save. The advance timer is cancelled when the panel closes or the page changes. Advancing, Previous and Next now cross page boundaries of the filtered list. | `app.js` `openFile` save handler, `closeDrawer`, `route` | Browser check: saved file leaves the list; close cancels the advance |
| 05 Scorecard | One figure (46/46) was read as routing, visibility and access at once. Rates with nothing to measure read 0. | The scorecard has four groups: Routing, Visibility, Access, Selection. Each row with misses links to those files. A rate with nothing expected reads "Not applicable". Need attention now includes every file whose suggested access is not open. | `eval_triage.py` `score`; `review_server.py` `score_run`, `score_groups`, `_attention`, `issue=` filter | `test_demo_review_fixes.py` (not-applicable rates, groups, issue filter) |
| 06 Unresolved model evidence | A model answer outside the category list, or marked uncertain, left access at "open" and the panel said "No concern detected". | Triage records the model's answer as one of seven states and keeps its own label and reason. Uncertain, unrecognised and unanswered replies give access `unresolved`, the flags `access_unresolved` and `route_human`, and the review bucket. A stricter level found by plain code is kept. The panel never shows "no concern" for these. Of the review's five cases, four now read `unresolved`; the fifth (indigenous R03) stays `warn`, which plain code suggests. Restriction where the key requires it is still 9 of 14: these changes send the files to a person, they do not make the stored model answers right. | `triage.py` `model_answer`, `access_for`, `assign`; `run_triage.py` columns; `app.js` sensitivity panel | `test_demo_review_fixes.py` (answer states, unresolved access); browser check on `R06_nazi_flag` |
| 07 Chart links | 90 of 137 nonzero bars opened a different list or led Home. | Every count and its link use one membership rule. New list filters: `category`, `sens`, `cue`, `understood`, `assessed`, `raised`, `issue`, `retention`, `access_decision`, `decided=pending`. `band` now uses the same grouping as the chart. Bars with no destination or a zero count are not links. | `review_server.py` `_files`, `relevance_group`, `cue_categories`; `static-demo.js` filter; `app.js` `viewReview` | `test_demo_review_fixes.py` (every dashboard count equals its filter total); browser check over all runs and panels. Both compare totals. As the review notes, equal counts do not prove the same files are listed; what supports that is that the count and the list are computed by one function per filter. A comparison of file identifiers per bar is not yet in the checks. |
| 08 Relevance | An access instruction could raise a file's band. The screen called the result relevance to collecting priorities. | Scoring returns collecting value on its own (`collecting_band`, `collecting_score`) and a flag `raised_by_access`. The rationale says when an access instruction raised the review order. The relevance chart, card and chips show collecting value. The review order itself is unchanged. The reviewer's CSV keeps `band` and `score` as the review order and adds `collecting_band` and `raised_by_access` at the end. | `relevance.py` `score_row`; `triage.py` `score`, `assign`; `review_server.py` `_cband` | `test_demo_review_fixes.py` (collecting band against review band) |
| 09 Evidence and search | Images showed metadata-only coverage although a model had described them. "No description provided." counted as a description. Search did not read the model description. | Plain-code coverage and model assessment are shown separately (`assessed`: described, no description, failed, not sent). Placeholder descriptions are rejected, so such a file is unable to assess. Search reads the text on screen, including the model's title and description. | `triage.py` `model_description`; `review_server.py` `_unable`, `model_assessment`, `search_text` | `test_demo_review_fixes.py` (placeholders, search); browser check: search for `background` |
| 10 Intake | A value and Unknown could both be active. Restriction status was preselected. | Choosing Unknown clears and disables the field; un-ticking it brings the earlier value back. Restriction status starts unanswered and must be chosen before submitting. Every starred field now needs a value or Unknown, and years are checked. | `app.js` `bindUnknown`, `fieldHTML`, submit check | Browser check on the intake form |
| 11 Decisions | One choice stood for retention, access and pending review. None and Medical could be saved together. "Further review needed" counted as decided. | A review saves retention and access separately. A question left out keeps its earlier answer. "Further review needed" marks the review pending. Progress reports decided, pending and open, which add up to the total. Sensitivity "none" cannot be combined with a category. A correction to the description is saved beside the machine description. The form states that the reviewer sees the system's suggestions first, so these are assisted judgments. Older single-answer entries and screens still work; a single word sent by an older screen answers one question and keeps the other. | `review_server.py` `axes`, `pending`, `summarise`, `validate`, decision POST, `dashboard`, export columns; `static-demo.js`; `app.js` review form | `test_demo_review_fixes.py` (split decisions, pending, none-exclusive, legacy entries); `test_static_demo.py` |
| 12 Keyboard | Focus stayed on the opener and could reach controls behind the panel. | The panel is a dialog. Focus moves into it, Tab and Shift+Tab stay inside, the page behind is inert, Escape closes and focus returns to the opener. Each Unknown control is named after its field. | `app.js` drawer open and close; `fieldHTML` | Browser check: 60 Tab presses stay in the panel; focus returns |
| 13 Retry | A failed detail request stayed in the cache, so a retry never reached the file. | Failed requests are not cached. The panel shows the selected filename, the error and a "Try again" button. Save is disabled unless the loaded file is the selected one. A whole screen that fails to load also offers "Try again". | `static-demo.js` loader; `app.js` `openFile` | `test_static_demo.py` (retry reaches the fixture) |
| 14 Pagination | The builder asked for one page of 2,000 rows per list. | The builder pages until the distinct identifiers equal the reported total and stops the build on an empty page, a changed total, a duplicate or a count mismatch. | `build_static_demo.py` | `test_demo_review_fixes.py` (2,001-row run) |

## What a reviewer will notice

**Access can be "unresolved".** Suggested access is now one of open, warn, redact, restricted or unresolved. Unresolved means a model answered with a label outside the list, marked its answer uncertain, or left the question unanswered, and plain code found nothing stricter. The file goes to review with the model's own words shown. An explicit "none", given without doubt, is the only answer that reads as no concern; "none" marked uncertain is unresolved. A few spellings of it, such as "none identified", are read as the same answer.

**Collecting value is shown apart from review order.** The relevance chart, the High relevance card and the relevance chip show what the collecting criteria alone say. When an access instruction moved a file up the review order, a separate note says so. The order of the review queue and the buckets are as before.

**Need attention is wider.** It now includes every file whose suggested access is not open, so a suggested harmful-content statement or redaction is listed for a person to confirm.

**The review form asks two questions.** Retention and access are answered separately, and either can be left for later. "Further review needed" keeps the file under Review pending. Pending reviews no longer count as decided. The file list can be filtered by No review yet, Review pending and Review finished.

**Sensitivity answers.** "None" excludes every category. Leaving everything unchecked means the question was not answered, which is stored differently from "None".

**Previews.** When a format is not shown in the browser, the panel says so and gives no link. The set of previewed formats is unchanged.

**Export in the public demo.** A reviewer can download their own review as a CSV and the full decision history as JSON. The JSON carries the run identifier and the run's date; the CSV does not. Both are built in the browser from what that browser has saved. The prebuilt ZIP is labelled as the original run with no review decisions. Download links carry no reviewer alias. The bundle holds only listed run outputs and no machine path.

**Scorecard.** Category reliability is laid out as Routing, Visibility, Access and Selection. A measure with nothing to measure reads "Not applicable". Each row with misses opens those files.

## Rebuilt demo: before and after

These are the same four test runs rebuilt with the corrected code. File identifiers are unchanged. No model was called: 004 reuses the stored Qwen answers.

| Accession | Files | High relevance | Possible sensitivity | Unable to assess | Need attention | Access unresolved | Moved up by an access instruction | Originals that can be opened |
| --- | ---: | --- | --- | --- | --- | ---: | ---: | --- |
| 001 | 228 | 49 → 48 | 15 (same) | 99 (same) | 121 (same) | 0 | 3 | 134 of 228 |
| 002 | 143 | 76 → 75 | 12 (same) | 19 (same) | 39 → 40 | 0 | 6 | 62 of 143 |
| 003 | 83 | 24 (same) | 42 (same) | 44 (same) | 45 → 49 | 0 | 2 | 54 of 83 |
| 004 | 70 | 0 (same) | 30 → 52 | 0 → 3 | 61 → 70 | 22 | 13 | 70 of 70 |

After the later fixes the demo was rebuilt again. Every figure in the table above is unchanged, as are suggested outcomes and file identifiers.

Suggested outcomes (buckets) are the same as before in all four runs. The numbers describe one set of test fixtures and do not establish accuracy on real transfers.

## What was not changed, and why

- **Preview format limits.** The review asked to keep them. Only formats a browser shows safely are served.
- **Scoring thresholds.** High still starts at 0.55 and Moderate at 0.30. The change is in what is reported, not where the lines sit.
- **Routing and bucket order.** Separating collecting value does not move any file between buckets. The review ranking still lets sensitive material surface sooner.
- **No model was re-run.** Accession 004 was rebuilt with `--reuse-model-outputs` from the published semantic layer. Accessions 001–003 use plain code only.
- **Desktop and server deployments** were not exercised. The server was run locally against the rebuilt runs and driven in Chromium (review, export, intake to processing), and the suite has 415 tests, all passing at the time of writing. `tests/test_live_app.py::test_refusals`, which failed before these changes (an over-size upload ended in a broken pipe on the client), is fixed: the server now reads and drops a refused body before replying.
- **Screen-reader behaviour** was not tested. Focus handling was checked with a keyboard in Chromium only. An automated axe-core pass (WCAG 2.1 AA rules) found one violation, a form label, now fixed; its "needs manual review" items were not gone through.
- **Results on real transfers.** These are four test collections. Nothing here establishes accuracy on real material.

Two points are engineering defaults that the archivists should confirm:

1. A suggested harmful-content statement now counts as needing attention. If the archives prefer to keep that list to restrictions and unread files, it is a one-line change in `_attention`.
2. An unresolved model answer gives access `unresolved` and sends the file to review. The alternative is to default such files to restricted until a person decides. On 004 at the first rebuild that would have lifted restriction where the key requires it from 9 of 14 to 13 of 14, and added 18 restrictions the key does not support.

## Rebuild and re-check

```bash
# rebuild the four demo runs with the original run-identity date, then the static site.
# The first argument is required: the semantic_layer.jsonl of the published 004 run
# (inside docs/workbench-demo/static-api/runs/public-domain-images-004/bundle.zip on main).
scripts/rebuild_demo_runs.sh <published 004 semantic_layer.jsonl> [runs dir] [site dir] [python]
# unit and API tests
python3 -m pytest -q tests
# browser check of the built site (needs Node and Playwright with Chromium)
(cd site && python3 -m http.server 8941) &
node scripts/check_static_demo.cjs http://127.0.0.1:8941/
```

`rebuild_demo_runs.sh` passes `--received 2026-12-16`, the run-identity date of the published runs (their files are stamped 2026-12-17T01:20Z), because file identifiers derive from that date. It recreates three 003 fixtures that `.gitignore` keeps out of the repository. The browser check opens the built site in Chromium and repeats the review's steps: chart links, the Export tab, save and revise, downloads, keyboard focus, previews, paging and the intake form.

## The closing question

The description of PR #110 asked whether the Pages demo should stay a walkthrough or let reviewers download their own work. It now does the second: a reviewer can download their review and its history. The work is still kept only in that browser, so it is lost if the browser's storage is cleared and it cannot be seen by a colleague until the file is sent. For formal reviews, use the server or desktop version, where decisions are appended to one log per run and the export bundle carries them.

## Found after the first response

After the fixes above were written, they were checked independently: the review's own scripts were re-run against the rebuilt demo, the server and the interface were read for defects, the server was run and driven in a browser, and the demo's browser-side layer was compared with the server request by request. The re-run of the review's checks found 12 findings fixed, 08 partly (the reviewer's CSV still showed only the review-order band; fixed since) and 14 not checkable at the demo's size. The rest of what was found, and what was done:

- **An uploader could read files outside the runs folder.** The upload staging folder was treated as a run and the `run.json` inside it was trusted, so an uploaded `run.json` could point the preview at another folder on the host. This predates the review fixes. Folders starting with `_` or `.` are no longer listed or served as runs. `tests/test_server_security.py`.
- **Requests from other sites.** The server accepted state-changing requests from any origin and answered to any host name. It now answers only to its own names (`--allowed-host` adds one), refuses a foreign `Origin`, and requires `application/json` on JSON endpoints.
- **Formula cells in export.csv.** A reviewer name or note starting with `=`, `+`, `-` or `@` was written as is. Such cells now get a leading apostrophe, in the server and in the demo.
- **Gaps in the builder's leak check.** The check added for finding 02 looked at run-level files only, and the published bundle still carried `job.json` and `intake.json` (submitter, source path). The bundle is now a fixed list of members; every JSON and text member is checked for absolute paths; an unknown binary member or a filled-in reviewer field stops the build; a failed build leaves no site. `tests/test_static_builder_leaks.py`.
- **Interface races.** A slow response could draw over the screen the user had moved to (dashboard over Saved Drafts, the file list under Export, the progress poll over the intake form). A remembered accession that no longer exists left the tabs showing only an error, and emptying the last page of a list showed "26–25 of 25". Fixed, with a browser check for each case the static demo can reproduce.
- **Intake validation.** Only the title, restriction status and files were checked at submit. Every starred field now needs a value or Unknown. On the server, a zero-byte file no longer aborts a folder upload, a corrupt ZIP returns a plain refusal, a failed upload leaves no permanent draft row, and the restriction status is carried into the brief.
- **A one-word decision erased the other answer.** Pressing "keep" on an older screen after a split review cleared the saved access answer. A single word now answers one question and keeps the other.
- **The agreement rule.** In making agreement read retention and access separately, a first correction counted "keep" plus "restrict" on a file suggested as open as agreeing. It now agrees only when the retention answer matches and no access limit was added, or, for a suggested access level, when the access answer equals it.
- **Placeholder detection.** The first rule missed "Nothing to describe" and punctuation-only text, and would have rejected a description in a non-Latin script or a bare year. Both are corrected.
- **An uncertain "none".** A model answer of "none" marked uncertain read as no concern. It is now `unresolved`.
- **Demo and server parity.** 3,115 paired requests were compared. Dashboards, summaries, file details, every chart-link list and search matched. The differences were in tie order of sorted lists and the CSV, error wording, and edge inputs (lengths counted in UTF-16 units, identifiers such as `__proto__`). The demo layer and builder were changed to match the server.
- **Large runs.** The server re-read the decisions log and recomputed every dashboard count on each request. Both are now cached and invalidated when the files change. Measured before the change on a synthetic 100,000-file run: dashboard about 1.4 s, first request about 8 s. Not re-measured after.
- **Small screens and keyboard.** The accession selector forced sideways scrolling at phone and tablet widths, charts were cut off under 600 px, Save lost focus to the page, and changing a filter with the keyboard threw focus to the top. Fixed. A reviewer name is now required before the first save.
- **Wording.** About 45 strings changed so that machine output reads as a suggestion, internal names (flag and category identifiers) have plain labels, and text that contradicted the data is corrected.
- **Older review screens** (`web/review`) now show retention and access separately, draw only the latest response when filters change quickly, and build the flag filter from the run's data.

## Open, for a person to decide

- **Policy defaults.** Whether an unresolved model answer should stay `unresolved` or default to restricted, and whether Need attention should include suggested harmful-content statements (both described above).
- **Off-list labels that name a listed category.** An analysis of the 004 misses proposed giving a label such as "minstrel poster" the harmful-content statement of the category it names, which would lift statements on 004 from 7 to 12 of 24. It is not applied: it would turn the review's own case `Nazi imagery → unresolved` into a statement, and one file the key wants restricted would then read as a statement.
- **Email bodies and unread formats.** The same analysis on 001–003 found that the email reader looked for the wrong fields, so `.eml` files were triaged on almost no text, and that several text formats were not read. The fixes change suggested outcomes, so they are held on a separate branch for review and are not in this one.
- **Vocabulary.** The suggestion labels (Keep, Restrict, Low value) and the decision labels (Retain, Restrict access, Do not retain) use different words. Which set to use is the archivists' choice.
- **Automated checks.** The repository runs no tests on pull requests. A workflow that runs the test suite is drafted but not added.
