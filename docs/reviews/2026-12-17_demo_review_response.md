# Response to the 2026-12-17 Workbench demo review (findings 01–14)

**Review:** Gauri Bhasin, "Archives Accession Workbench · Public demo technical review", PR #110, `validation/results/workbench-demo-2026-12-17/README.md`. It covered the GitHub Pages demo at `main` @ 7afa151 and the application logic at `general-triage` @ e3e387b, across four test accessions (524 files).
**Checked against:** `terbe2022/RIMS-Archival-Project-`, `general-triage` @ e3e387b.
**Fixes on:** branch `tayler/workbench-demo-review-fixes` (application) and a rebuilt `docs/workbench-demo/` for `main`. Not merged.

All 14 findings were confirmed in the code. Each is fixed in the application, not in the published output: the four demo runs were rebuilt from the test collections with the fixed code and the demo was regenerated from those runs. No model was called. Accession 004 reuses the stored Qwen answers from the published run. File identifiers are unchanged, so links in the review still resolve. New tests are in `tests/test_demo_review_fixes.py` (pipeline, scoring, server, builder) and `tests/test_static_demo.py` (the demo's browser-side layer, run under Node). A browser check drives the rebuilt demo in Chromium.

## Summary

| Finding | What was wrong | What changed | Where | How it is checked |
|---|---|---|---|---|
| 01 Open original | The link was offered for every file. 204 of 524 targets did not exist because their formats are not previewed. | The server reports whether a preview exists and, if not, why. The screen shows the reason in place of the link. The builder copies an original only when a preview is available and stops if one is missing. Format limits are unchanged. | `review_server.py` `_preview`, detail and list responses; `build_static_demo.py`; `app.js` `openFile` | `test_demo_review_fixes.py` (preview status in detail and list); browser check: every offered original returns 200 |
| 02 Saved decisions and downloads | Progress and Export stayed at zero after a save. The ZIP held no reviewer work. The CSV link returned 404. The ZIP link carried the reviewer alias. Reports held a machine path. | The demo computes progress from the saved reviews. Export offers the reviewer's own work as CSV and as JSON history, generated in the browser. The prebuilt ZIP is labelled as the original run. No alias in any URL. The builder rewrites the bundle so no machine path remains and fails the build if one is found. | `static-demo.js` (dashboard, `export.csv`, `review.json`); `app.js` `viewExport`; `build_static_demo.py` | `test_static_demo.py`; `test_demo_review_fixes.py` (bundle sanitising); browser check: save, revise, reload, download |
| 03 Selected accession | The top Export tab dropped the run and fell back to the last one. | The selected run is remembered for the session and carried in the Content review and Export tab links. It is shown beside the download. | `app.js` `pickRun`, tab links | Browser check: Export tab keeps each of the four runs |
| 04 List after saving | A saved file stayed in the undecided list. Closing right after a save let the pending advance reopen the panel. | The list is drawn again with the active filter after each save. The advance timer is cancelled when the panel closes or the page changes. | `app.js` `openFile` save handler, `closeDrawer`, `route` | Browser check: saved file leaves the list; close cancels the advance |
| 05 Scorecard | One figure (46/46) was read as routing, visibility and access at once. Rates with nothing to measure read 0. | The scorecard has four groups: Routing, Visibility, Access, Selection. Each row links to the files behind it. A rate with nothing expected reads "Not applicable". Need attention now includes every file whose suggested access is not open. | `eval_triage.py` `score`; `review_server.py` `score_run`, `score_groups`, `_attention`, `issue=` filter | `test_demo_review_fixes.py` (not-applicable rates, groups, issue filter) |
| 06 Unresolved model evidence | A model answer outside the category list, or marked uncertain, left access at "open" and the panel said "No concern detected". | Triage records the model's answer as one of seven states and keeps its own label and reason. Uncertain, unrecognised and unanswered replies give access `unresolved`, the flags `access_unresolved` and `route_human`, and the review bucket. A stricter level found by plain code is kept. The panel never shows "no concern" for these. | `triage.py` `model_answer`, `access_for`, `assign`; `run_triage.py` columns; `app.js` sensitivity panel | `test_demo_review_fixes.py` (answer states, unresolved access); browser check on `R06_nazi_flag` |
| 07 Chart links | 90 of 137 nonzero bars opened a different list or led Home. | Every count and its link use one membership rule. New list filters: `category`, `sens`, `cue`, `understood`, `assessed`, `raised`, `issue`, `retention`, `access_decision`, `decided=pending`. `band` now uses the same grouping as the chart. Bars with no destination or a zero count are not links. | `review_server.py` `_files`, `relevance_group`, `cue_categories`; `static-demo.js` filter; `app.js` `viewReview` | `test_demo_review_fixes.py` (every dashboard count equals its filter total); browser check over all runs and panels |
| 08 Relevance | An access instruction could raise a file's band. The screen called the result relevance to collecting priorities. | Scoring returns collecting value on its own (`collecting_band`, `collecting_score`) and a flag `raised_by_access`. The rationale says when an access instruction raised the review order. The relevance chart, card and chips show collecting value. The review order itself is unchanged. | `relevance.py` `score_row`; `triage.py` `score`, `assign`; `review_server.py` `_cband` | `test_demo_review_fixes.py` (collecting band against review band) |
| 09 Evidence and search | Images showed metadata-only coverage although a model had described them. "No description provided." counted as a description. Search did not read the model description. | Plain-code coverage and model assessment are shown separately (`assessed`: described, no description, failed, not sent). Placeholder descriptions are rejected, so such a file is unable to assess. Search reads the text on screen, including the model's title and description. | `triage.py` `model_description`; `review_server.py` `_unable`, `model_assessment`, `search_text` | `test_demo_review_fixes.py` (placeholders, search); browser check: search for `background` |
| 10 Intake | A value and Unknown could both be active. Restriction status was preselected. | Choosing Unknown clears and disables the field. Restriction status starts unanswered and must be chosen before submitting. | `app.js` `bindUnknown`, `fieldHTML`, submit check | Browser check on the intake form |
| 11 Decisions | One choice stood for retention, access and pending review. None and Medical could be saved together. "Further review needed" counted as decided. | A review saves retention and access separately. A question left out keeps its earlier answer. "Further review needed" marks the review pending. Progress reports decided, pending and open, which add up to the total. Sensitivity "none" cannot be combined with a category. A correction to the description is saved beside the machine description. Older single-answer entries and screens still work. | `review_server.py` `axes`, `pending`, `summarise`, `validate`, decision POST, `dashboard`, export columns; `static-demo.js`; `app.js` review form | `test_demo_review_fixes.py` (split decisions, pending, none-exclusive, legacy entries); `test_static_demo.py` |
| 12 Keyboard | Focus stayed on the opener and could reach controls behind the panel. | The panel is a dialog. Focus moves into it, Tab and Shift+Tab stay inside, the page behind is inert, Escape closes and focus returns to the opener. Each Unknown control is named after its field. | `app.js` drawer open and close; `fieldHTML` | Browser check: 60 Tab presses stay in the panel; focus returns |
| 13 Retry | A failed detail request stayed in the cache, so a retry never reached the file. | Failed requests are not cached. The panel shows the selected filename, the error and a Retry button. Save is disabled unless the loaded file is the selected one. | `static-demo.js` loader; `app.js` `openFile` | `test_static_demo.py` (retry reaches the fixture) |
| 14 Pagination | The builder asked for one page of 2,000 rows per list. | The builder pages until the distinct identifiers equal the reported total and stops on a short page, a duplicate or a mismatch. | `build_static_demo.py` | `test_demo_review_fixes.py` (2,001-row run) |

## What a reviewer will notice

**Access can be "unresolved".** Suggested access is now one of open, warn, redact, restricted or unresolved. Unresolved means a model answered with a label outside the list, marked its answer uncertain, or left the question unanswered, and plain code found nothing stricter. The file goes to review with the model's own words shown. An explicit "none" is the only answer that reads as no concern. A few spellings of it, such as "none identified", are read as the same answer.

**Collecting value is shown apart from review order.** The relevance chart, the High relevance card and the relevance chip show what the collecting criteria alone say. When an access instruction moved a file up the review order, a separate note says so. The order of the review queue and the buckets are as before.

**Need attention is wider.** It now includes every file whose suggested access is not open, so a suggested harmful-content statement or redaction is listed for a person to confirm.

**The review form asks two questions.** Retention and access are answered separately, and either can be left for later. "Further review needed" keeps the file under Review pending. Pending reviews no longer count as decided. The file list can be filtered by No review yet, Review pending and Review finished.

**Sensitivity answers.** "None" excludes every category. Leaving everything unchecked means the question was not answered, which is stored differently from "None".

**Previews.** When a format is not shown in the browser, the panel says so and gives no link. The set of previewed formats is unchanged.

**Export in the public demo.** A reviewer can download their own review as a CSV and the full decision history as JSON, with the run identifier and run date. Both are built in the browser from what that browser has saved. The prebuilt ZIP is labelled as the original run with no review decisions. Download links carry no reviewer alias. The bundle holds no machine path.

**Scorecard.** Category reliability is laid out as Routing, Visibility, Access and Selection. A measure with nothing to measure reads "Not applicable". Each row with misses opens those files.

## Rebuilt demo: before and after

These are the same four test runs rebuilt with the corrected code. File identifiers are unchanged. No model was called: 004 reuses the stored Qwen answers.

| Accession | Files | High relevance | Possible sensitivity | Unable to assess | Need attention | Access unresolved | Moved up by an access instruction | Originals that can be opened |
| --- | ---: | --- | --- | --- | --- | ---: | ---: | --- |
| 001 | 228 | 49 → 48 | 15 (same) | 99 (same) | 121 (same) | 0 | 3 | 134 of 228 |
| 002 | 143 | 76 → 75 | 12 (same) | 19 (same) | 39 → 40 | 0 | 6 | 62 of 143 |
| 003 | 83 | 24 (same) | 42 (same) | 44 (same) | 45 → 49 | 0 | 2 | 54 of 83 |
| 004 | 70 | 0 (same) | 30 → 52 | 0 → 3 | 61 → 70 | 22 | 13 | 70 of 70 |

Suggested outcomes (buckets) are the same as before in all four runs. The numbers describe one set of test fixtures and do not establish accuracy on real transfers.

## What was not changed, and why

- **Preview format limits.** The review asked to keep them. Only formats a browser shows safely are served.
- **Scoring thresholds.** High still starts at 0.55 and Moderate at 0.30. The change is in what is reported, not where the lines sit.
- **Routing and bucket order.** Separating collecting value does not move any file between buckets. The review ranking still lets sensitive material surface sooner.
- **No model was re-run.** Accession 004 was rebuilt with `--reuse-model-outputs` from the published semantic layer. Accessions 001–003 use plain code only.
- **Desktop and server deployments** were not re-tested here. The same server code serves them and 187 of its 188 tests pass, but no deployed instance was exercised. The one failure, `tests/test_live_app.py::test_refusals` (an over-size upload ends in a broken pipe on the client), fails the same way before these changes and was left alone.
- **Screen-reader behaviour** was not tested. Focus handling was checked with a keyboard in Chromium only.
- **Results on real transfers.** These are four test collections. Nothing here establishes accuracy on real material.

Two points are engineering defaults that the archivists should confirm:

1. A suggested harmful-content statement now counts as needing attention. If the archives prefer to keep that list to restrictions and unread files, it is a one-line change in `_attention`.
2. An unresolved model answer gives access `unresolved` and sends the file to review. The alternative is to default such files to restricted until a person decides. That is stricter and would raise the count of restriction suggestions the key does not agree with.

## Rebuild and re-check

```bash
# rebuild the four demo runs with the original run date, then the static site
scripts/rebuild_demo_runs.sh
# unit and API tests
python3 -m pytest -q tests
```

`rebuild_demo_runs.sh` stamps the runs with `--received 2026-12-16`, the date of the published runs, because file identifiers derive from the run date. It recreates three 003 fixtures that `.gitignore` keeps out of the repository. The browser check (`scripts/check_static_demo.cjs`) opens the built site in Chromium and repeats the review's steps: chart links, the Export tab, save and revise, downloads, keyboard focus, previews and the intake form.

## The closing question

The review asked whether the Pages demo should stay a walkthrough or let reviewers download their own work. It now does the second: a reviewer can download their review and its history. The work is still kept only in that browser, so it is lost if the browser's storage is cleared and it cannot be seen by a colleague until the file is sent. For formal reviews, use the server or desktop version, where decisions are appended to one log per run and the export bundle carries them.
