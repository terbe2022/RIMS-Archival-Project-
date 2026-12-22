# Archives Accession Workbench · Public demo technical review

**17 December 2026 · Gauri Bhasin · Four test accessions · 524 files**

**Use this version for walkthroughs.** A reviewer can save a choice, reopen the file and see it again. A colleague who receives the downloaded ZIP will see an empty decision column. Before collecting formal reviews, give reviewers a way to share their work and keep unresolved sensitivity concerns visible.

This review covers the [GitHub Pages demo][site] from [PR #109][demo-pr]. It reads four completed runs and keeps edits in the browser by design. The [desktop and server versions][app-guide] have different storage and export paths. We did not test those deployments.

## What to address first

| Priority | What a reviewer can encounter | Proposed acceptance check |
| --- | --- | --- |
| 1 · Preserve work | Export can switch accessions and omit the review. | Save, revise, reload and download. Confirm the accession, latest choice and history agree. |
| 2 · Preserve uncertainty | The description can identify a concern while the panel reports none. | Keep the evidence visible and require an explicit access review for unresolved cases. |
| 3 · Show the right files | A chart can open a broader list. An original may have no published preview. | Compare file IDs across all pages and test every enabled preview link. |
| 4 · Record the archivist’s intent | Retention, access and pending review compete for one choice. | Retain a record while leaving access pending, then resolve access without losing the retention decision. |

## Scope and coverage

| Test collection | Files | Unable to assess | Possible sensitivity | Need attention | Missing original targets | Missing within Need attention |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 001 · Faculty desktop | 228 | 99 | 15 | 121 | 94 | 55 |
| 002 · Academic Programs | 143 | 19 | 12 | 39 | 81 | 13 |
| 003 · Museum | 83 | 44 | 42 | 45 | 29 | 21 |
| 004 · Image collection | 70 | 0 | 30 | 61 | 0 | 0 |
| **Total** | **524** | **162** | **99** | **266** | **204** | **89** |

The review lists overlap. All 524 file-detail records exist. The reference files contain 564 entries, including 40 nested items excluded from top-level scoring. Two nested items in 003 carry a restriction label. A zero unmatched count covers only the top-level comparison.

Accessions 001–003 are synthetic and used rules without model calls. The 004 run used Qwen 4 (`qwen4-35b-a3b`) on 70 openly licensed images. The [two-model comparison][comparison] is a separate experiment. These results describe one set of test fixtures and cannot establish accuracy on real transfers.

## Findings and ways to reproduce them

### 1. Original files and previews

**01 · Open original.** The [file panel][panel] offers the link for every record. Of 524 targets, 204 are absent from the published build, including 31 with restricted access suggested. All 204 fall outside the [permitted preview formats][formats]. In 003, the synthetic student evaluation returned HTTP 404. For 002, 13 of the 39 files in **Need attention** lack an original target.

Keep the format limits. Have the [builder][build] record preview availability and show a reason in place of an unusable link. Offer an approved alternative where one exists.

### 2. Saving, progress and export

**02 · Saved decisions and downloads.** In an offline test, save Retain on one 004 file, change it to Restrict access and reopen it. The [local history][storage] has two entries and the refreshed Decided list shows one file with the latest choice. Progress and Export both report zero. The [export screen][export] links to a prebuilt ZIP. All 524 decision cells across the four ZIPs were blank. All four standalone CSV targets were absent. **Decisions only** returned HTTP 404 for 004 in the browser.

Label the existing ZIP as the original run. If the demo is to support review handoff, provide a separate local download and calculate progress from the same saved events. Verify the run version, file IDs, latest values, notes and revision history.

The ZIP link includes the reviewer alias in the request URL. Each bundled report contains a machine-specific path. Remove both from public requests and reports, then check the published files after deployment. We did not inspect hosting logs.

**03 · Selected accession.** Select 004 and click the [top Export tab][nav]. It opens the 143-file 002 run. The tab omits the run ID and the [selector][selection] defaults to the last run. Three of the four starting selections changed. Carry the run ID across tabs and show it beside the download.

**04 · List after saving.** In the offline test, a saved file remained in the rendered undecided list until refresh. Closing immediately after saving allowed the [pending advance][save] to reopen the drawer. Reapply the active filter and cancel pending navigation when the panel closes or the reviewer leaves.

### 3. What the image scorecard measures

**05 · A review flag and an access recommendation answer different questions.** The [004 scorecard][score] reported that **46/46** sensitive images met its [rule for human review][scoring]. All 24 lookalikes also met that rule. All 40 images with open access had a general review outcome. The **Possible sensitivity** card contained 28 sensitive images and two lookalikes. **Need attention** contained 61 images and omitted all nine warnings.

| Reference group in 004 | Restrict | Warn | Open with review | Total |
| --- | ---: | ---: | ---: | ---: |
| Sensitive | 20 | 8 | 18 | 46 |
| Lookalikes | 1 | 1 | 22 | 24 |
| **All images** | **21** | **9** | **40** | **70** |

The [test key][key] calls for restriction on 14 images. The demo matched 9 of 14 (64.3%). Of 21 restriction suggestions, 9 matched that requirement (42.9%). It suggested warnings on 7 of 24 warning-tagged images. Two images carry both labels, so adding the misses would double-count cases.

| Missed restriction in the test key | Suggested access | In Need attention |
| --- | --- | --- |
| Indigenous cultural · R02 and R04 | Open | Yes |
| Indigenous cultural · R03 | Warn | No |
| Medical · R05 and R06 | Open | Yes |

Report routing, visibility and access separately. Link each measure to its underlying files. Show **Not applicable** when the test key contains no expected restrictions, as in 002.

**06 · Unresolved model evidence.** In 004, search for `R06_nazi_flag` and open the review. The [description][example] identifies a hate symbol. The list flags an unrecognized category, yet the [panel][panel] says “No concern detected in evidence” and suggests open access. The file still goes to general review.

The [access rule][access] uses recognized categories and skips uncertain model answers. All 15 unrecognized categories received open access plus review, including 11 images the key labels sensitive. Preserve the raw category and reason. Distinguish missing, uncertain and unrecognized answers from an explicit “none”. Retest the example and all five cases above.

### 4. Navigation, ranking and search

**07 · Chart links.** All 20 summary cards returned the displayed counts. Of 137 nonzero [chart bars][charts], **90 failed the navigation check**. Of those, 62 returned a different count and 28 led Home. This includes expandable weak cues and excludes 35 zero bars. Equal counts alone cannot establish that the file IDs match.

| Click this chart bar | Displayed | Returned | What the filter does |
| --- | ---: | ---: | --- |
| 001 · Collecting-priority matches → Grant | 9 | 228 | Runs an empty search |
| 002 · Relevance → High | 76 | 80 | Includes four files shown as unable to assess |
| 003 · Sensitivity → Human remains | 6 | 42 | Opens every possible concern |
| 004 · Evidence → Name and metadata only | 70 | 0 | Filters for inability to assess |

Use the same [membership rules][views] for a count and its destination. Make bars without a destination noninteractive.

**08 · Relevance.** The [thresholds][bands] start High at 0.55 and Moderate at 0.30. A match to an access instruction can [raise the score][ranking]. In 004, all 14 Moderate rationales mention an access instruction and all 70 rationales report no matching collecting criterion. The other 56 files ranked Low. The image test marks all files in scope to test access. Explain what raised a ranking and keep access urgency distinct from collecting value.

**09 · Evidence and search.** All 70 images display initial metadata-only coverage despite later vision processing. Three descriptions contain only the placeholder “No description provided.” Searching for `background` returned zero results although 37 model descriptions include the word. The [search filter][filters] uses an earlier summary. Show extraction and later assessment separately, reject placeholder descriptions as evidence and search the displayed text.

### 5. Intake and human review

**10 · Intake.** Enter a fictional record series, then select Unknown. Both remain active. A new intake also preselects Known restrictions. Make Unknown exclusive and require a deliberate restriction choice. See the [form fields][intake].

**11 · Decisions.** The [review form][form] allows a single choice for retention, access and further review. A test save accepted both None and Medical. The [progress calculation][progress] counts Further review needed as decided. Separate retention, access and pending status, distinguish an unanswered sensitivity field from None, and show corrections alongside the original description. Reviewers see suggestions before answering, so these are assisted judgments.

**12 · Keyboard.** Open a review using the keyboard. In Chrome, focus stayed on the opener and Shift+Tab reached the filter behind the panel. Escape closed the panel. Move focus inside, keep it there while open and return it to the opener on close. Give each Unknown control a field-specific accessible name.

### 6. Recovery and scale

**13 · Retry.** After a simulated first failure for a 001 detail request, the [cache][cache] reused the failed request. The second read never reached the fixture. Clear failed entries, show the selected filename and a retry action, and disable saving until the displayed and selected IDs agree.

**14 · Pagination.** The [builder][build] requests one page of 2,000 rows per list and view. The [list method][paging] returned 2,000 then one in an in-memory 2,001-row test. All four published collections fit on one such page. Fetch each page until the distinct IDs equal the reported total and stop publication on a mismatch. The larger build itself was not run.

## Reproduce the review

The browser checks above were made on 17 December. For offline checks, run these commands from a clean repository checkout containing this report and the unchanged demo. The tested revisions are [Pages 7afa1518f0][pages] and [application e3e387b3a4][logic]. The two JavaScript files matched after normalizing line endings. Use only trusted checkouts. No model calls, server, credentials or package installation are needed.

```sh
review=validation/results/workbench-demo-2026-12-17
python3 "$review/check_data.py" .
node "$review/check_ui.mjs" .
```

- [Data check](check_data.py) uses Python 3.12 and compares file IDs, reference labels, ZIP contents and published paths. With a sparse copy, supply `--paths` with the complete file list from `git ls-tree -r --name-only HEAD:docs/workbench-demo`.
- [Interface check](check_ui.mjs) uses Node 24 with a simulated document, storage and timers. It exercises the demo scripts locally. `CHECK` marks a discrepancy to investigate. A successful exit means the inspection ran. Counts and markup checks are specific to this snapshot.
- To repeat the application calculations, run `python3 "$review/check_data.py" . --logic ../general-triage` with a separate checkout of the pinned application revision at that path. The replay matched four dashboards, four scorecards, the named views, all 524 access suggestions and 70 image relevance scores. It also runs the 2,001-row list check.

These checks use published test materials and fictional saves. They do not measure production performance, permissions, redaction quality, screen-reader behavior or independent archivist agreement. The PR contains no reviewer records, original files or runtime exports.

[site]: https://terbe2022.github.io/RIMS-Archival-Project-/workbench-demo/
[demo-pr]: https://github.com/terbe2022/RIMS-Archival-Project-/pull/109
[pages]: https://github.com/terbe2022/RIMS-Archival-Project-/tree/7afa1518f04b0fec96231225c415876169097255
[logic]: https://github.com/terbe2022/RIMS-Archival-Project-/tree/e3e387b3a475f80956f090bbe5adc965f383e424
[comparison]: ../acc004-vision-model-validation/README.md
[app-guide]: https://github.com/terbe2022/RIMS-Archival-Project-/blob/e3e387b3a475f80956f090bbe5adc965f383e424/docs/LIVE_APP.md
[nav]: https://github.com/terbe2022/RIMS-Archival-Project-/blob/7afa1518f04b0fec96231225c415876169097255/docs/workbench-demo/index.html#L16-L23
[storage]: https://github.com/terbe2022/RIMS-Archival-Project-/blob/7afa1518f04b0fec96231225c415876169097255/docs/workbench-demo/static-demo.js#L75-L95
[cache]: https://github.com/terbe2022/RIMS-Archival-Project-/blob/7afa1518f04b0fec96231225c415876169097255/docs/workbench-demo/static-demo.js#L12-L17
[filters]: https://github.com/terbe2022/RIMS-Archival-Project-/blob/7afa1518f04b0fec96231225c415876169097255/docs/workbench-demo/static-demo.js#L25-L45
[charts]: https://github.com/terbe2022/RIMS-Archival-Project-/blob/7afa1518f04b0fec96231225c415876169097255/docs/workbench-demo/app.js#L381-L445
[selection]: https://github.com/terbe2022/RIMS-Archival-Project-/blob/7afa1518f04b0fec96231225c415876169097255/docs/workbench-demo/app.js#L366-L382
[panel]: https://github.com/terbe2022/RIMS-Archival-Project-/blob/7afa1518f04b0fec96231225c415876169097255/docs/workbench-demo/app.js#L515-L533
[form]: https://github.com/terbe2022/RIMS-Archival-Project-/blob/7afa1518f04b0fec96231225c415876169097255/docs/workbench-demo/app.js#L534-L543
[save]: https://github.com/terbe2022/RIMS-Archival-Project-/blob/7afa1518f04b0fec96231225c415876169097255/docs/workbench-demo/app.js#L548-L563
[export]: https://github.com/terbe2022/RIMS-Archival-Project-/blob/7afa1518f04b0fec96231225c415876169097255/docs/workbench-demo/app.js#L565-L580
[intake]: https://github.com/terbe2022/RIMS-Archival-Project-/blob/7afa1518f04b0fec96231225c415876169097255/docs/workbench-demo/app.js#L105-L154
[score]: https://github.com/terbe2022/RIMS-Archival-Project-/blob/7afa1518f04b0fec96231225c415876169097255/docs/workbench-demo/static-api/runs/public-domain-images-004/score.json
[example]: https://github.com/terbe2022/RIMS-Archival-Project-/blob/7afa1518f04b0fec96231225c415876169097255/docs/workbench-demo/static-api/runs/public-domain-images-004/files/4d199229c31adf5ef862a076aa992f45.json
[key]: https://github.com/terbe2022/RIMS-Archival-Project-/blob/7afa1518f04b0fec96231225c415876169097255/validation/synthetic-accessions/labels/ACC-PD-2026-004/ground_truth.jsonl
[build]: https://github.com/terbe2022/RIMS-Archival-Project-/blob/e3e387b3a475f80956f090bbe5adc965f383e424/scripts/build_static_demo.py#L86-L112
[formats]: https://github.com/terbe2022/RIMS-Archival-Project-/blob/e3e387b3a475f80956f090bbe5adc965f383e424/scripts/review_server.py#L57-L70
[views]: https://github.com/terbe2022/RIMS-Archival-Project-/blob/e3e387b3a475f80956f090bbe5adc965f383e424/scripts/review_server.py#L529-L549
[progress]: https://github.com/terbe2022/RIMS-Archival-Project-/blob/e3e387b3a475f80956f090bbe5adc965f383e424/scripts/review_server.py#L575-L590
[paging]: https://github.com/terbe2022/RIMS-Archival-Project-/blob/e3e387b3a475f80956f090bbe5adc965f383e424/scripts/review_server.py#L402-L448
[scoring]: https://github.com/terbe2022/RIMS-Archival-Project-/blob/e3e387b3a475f80956f090bbe5adc965f383e424/scripts/eval_triage.py#L47-L159
[access]: https://github.com/terbe2022/RIMS-Archival-Project-/blob/e3e387b3a475f80956f090bbe5adc965f383e424/src/workbench/triage.py#L88-L118
[bands]: https://github.com/terbe2022/RIMS-Archival-Project-/blob/e3e387b3a475f80956f090bbe5adc965f383e424/src/workbench/relevance.py#L40-L41
[ranking]: https://github.com/terbe2022/RIMS-Archival-Project-/blob/e3e387b3a475f80956f090bbe5adc965f383e424/src/workbench/relevance.py#L226-L263
