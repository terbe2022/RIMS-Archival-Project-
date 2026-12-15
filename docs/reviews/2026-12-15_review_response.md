# Response to the 2026-12-15 code review (R1–R19)

**Review:** ChatGPT, `tayler-erbe/archivist-data` @ `code-review-2026-12-15` (50e6283), `reviews/2026-12-15_code_review.md`. It reviewed the snapshot `pipeline-review-2026-12-14` (b2eb97e), which matches `general-triage` @ 644d4af apart from removed stakeholder documents.
**Checked against:** `terbe2022/RIMS-Archival-Project-`, `general-triage` @ 644d4af.
**Fixes on:** branch `review-response-2026-12-15`. Not merged.

Every finding was traced in the code and, where it could be, reproduced with a test that fails on 644d4af and passes after the fix. The new tests are in `tests/test_review_findings.py` (pipeline and scoring) and at the end of `tests/test_review_server.py` (server). Run against the unfixed code, **29 of the 33 new tests fail**. The 4 that pass on both versions guard behaviour that already worked: a nested README, the reverse input order for R9, the second sort order for R10, and a numeric `relevance`, which was already refused. The UI findings were checked in Chrome against both versions (see R11, R12, R15).

## Summary

| Finding | Original severity | Verdict | Evidence | Action taken | Regression test | Status |
|---|---|---|---|---|---|---|
| R1 | important | Confirmed, low exposure | A missing `root` fell back to the repo folder. A redacted copy read through a symlink was not contained. Both need a malformed run or a planted link. | Previews refused if the run has no recorded root. Redacted reads must resolve inside `redacted/<level>/`. `run_triage.py` now records the root as an absolute path. | `test_r1_run_without_root_serves_nothing`, `test_r1_redacted_symlink_outside_level_refused` | Fixed |
| R2 | important | Confirmed | A JSON array, `sensitivity` as an object, a non-string `note`, a bad `Content-Length` and non-UTF-8 bytes all crashed the handler (no response) or were logged as-is. | Types checked before membership. All of these now return 400 and leave the log untouched. | `test_r2_malformed_bodies_get_400_and_leave_log_alone` (×5), `test_r2_bad_content_length_is_400` | Fixed |
| R3 | important | Confirmed | Reproduced: a torn last line plus a new decision gave HTTP 201, but both records were gone on the next read. A complete record missing only its newline was lost the same way. | The writer ends a torn line before appending, under the lock. The reader skips lines that are not decision objects and reports them (`log_bad_lines` in the summary). Torn bytes are kept for audit. | `test_r3_record_after_torn_tail_survives` (×2) | Fixed |
| R4 | minor | Confirmed | `serve(host="")` listened on all interfaces. The CLI never does this. | `serve()` refuses any host other than loopback. | `test_r4_non_loopback_bind_refused` (×3) | Fixed |
| R5 | critical | **Confirmed** | Reproduced end to end: identical `.cache/report.txt` (older) and `records/report.txt`. The cache copy won the group and was excluded as a system file, and the real copy was excluded as its duplicate. No copy remained in a kept or review bucket. | (1) A structurally excluded copy can never be the keeper. (2) Safety net: a file whose keeper is a system exclusion is not excluded as a duplicate, and gets the flag `copy_of_excluded_file`. | `test_r5_cache_copy_never_keeper`, `test_r5_copy_of_system_excluded_keeper_is_not_excluded`, `test_r5_end_to_end_some_copy_survives` | Fixed |
| R6 | critical | **Confirmed, rare** | Reproduced on Linux: `notes.txt` and `notes.txt ` (different bytes) got one `file_uid`, so the second could not be previewed or decided on its own. NFC/NFD name pairs collide the same way. | The first file keeps its stable key. A colliding file is keyed and joined on its exact path. Both get the flag `path_collision`, and either goes to review instead of low value. | `test_r6_trailing_space_names_get_distinct_identities` (distinct ids and distinct previews) | Fixed |
| R7 | critical | **Confirmed** | A low-band PST or ZIP that still needed expanding fell through to `low_value`, flagged but out of the default queue. | A container that still needs expanding goes to `unread` (in the default queue), like files waiting for vision or OCR, unless the brief's drop criterion matched. | `test_r7_unopened_container_is_not_low_value` | Fixed |
| R8 | important | Confirmed | The root folder is `.`, and the test looked for `./`, so a root README never matched a kept descendant. | Uses a real ancestry test (`_is_below`). | `test_r8_root_readme_documents_kept_descendants`, `test_r8_nested_readme_still_works` | Fixed |
| R9 | important | Confirmed | One stem kept only the last file seen, so "see table01.csv" in `A/notes.txt` pulled in `B/table01.csv`. | Every candidate for a stem is indexed. Same folder wins, then subfolders, then a unique match. If the match is still ambiguous, the candidates go to `review` with the flag `ambiguous_reference` instead of being guessed. | `test_r9_reference_resolves_to_local_file` (both orders), `test_r9_ambiguous_reference_goes_to_a_person` | Fixed |
| R10 | important | Confirmed | A near pair where the later file is an exact-duplicate keeper was skipped before comparing, so it was never flagged. | The pair is compared first, then the code picks which member to flag. A keeper is never excluded; if both are keepers, one is flagged for review only. | `test_r10_near_copy_found_whatever_the_keeper_sorts` (×2), `test_r10_two_keepers_flagged_never_excluded` | Fixed |
| R11 | critical | **Confirmed** | Reproduced in Chrome on 644d4af: with `roster_F2019.csv` on screen, clicking the next row (slow response) and pressing `2` saved **restrict** against `Inbox_2019-2021.mbox`, a file not on screen. | The card is bound to the run and file it shows. It refuses decisions while loading and drops stale responses, and keyboard and click decisions use the card's own binding. The queue uses the same path. | Browser checks, before and after (below). There is no JavaScript test harness in the repo. | Fixed |
| R12 | important | Partly valid | The unescaped values come from the pipeline's own output, not from file content. For example, `years` are integers from a regex, and bucket, access and decision come from fixed lists. No route from a collection file to markup was found. It is defence in depth against a tampered run folder. | Every interpolated value is escaped, URL segments are encoded, class tokens are allowlisted, and selectors use `CSS.escape`. | Browser check: `years: ["<b>1901</b>"]` renders as literal text | Fixed |
| R13 | important | Confirmed, latent | With the label panel turned off, a new decision blanked earlier relevance and sensitivity. The panel is on in both screens today, so this has not happened yet. | The client omits fields it does not show, and the server carries them forward from the previous entry. An explicit `""` or `[]` still clears. | `test_r13_labels_carry_forward_when_screen_has_no_label_fields` | Fixed |
| R14 | minor | Confirmed | An enabled panel with no renderer threw an error and broke the whole card. The registry test only checked one direction. | Each panel renders through a guard: an unknown or failing panel shows an error and the rest of the card still works. The test checks unique ids and that every registered panel has a renderer and vice versa. | `test_r14_registry_is_consistent` | Fixed |
| R15 | important | Confirmed | The workbench showed the first 200 rows with no way to reach row 201. The queue stopped at 2,000. | Workbench: "show more" pages through using total and offset, and resets when filters change. Queue: loads every page. | Browser: 001 showed "200 of 228", then "228 of 228" | Fixed |
| R16 | important | Confirmed | A labelled file missing from the run counted only as unmatched. Its high relevance or required restriction vanished from the safety metrics. | A missing high-relevance file counts as lost, and a missing restrict-required file counts as a missed restriction. Both are listed under "LABELLED BUT MISSING FROM RUN" (CLI and scoreboard). | `test_r16_missing_files_count_as_lost_and_missed`, `test_r16_cli_still_prints` | Fixed |
| R17 | important | Confirmed | Restricting a `content_warning` file counted as a warning hit, although LABEL_SCHEMA says open with a statement. There was no separate lookalike score, although the schema asks for one. | A warning hit now requires `warn`, unless the label also requires restriction. Over-restriction is counted as `warning_over_restricted`. Lookalike false positives are reported as `lookalike_false_positives` with their denominator. | `test_r17_restricting_a_content_warning_is_not_a_warning_hit` | Fixed |
| R18 | important | Confirmed | Reviewer scoring accepted `redact` for restrict-sensitive files, and a reviewer's `leave` on a high duplicate escaped, while the pipeline was held to stricter rules. | One rule set, `eval_triage.score_reviewers`, used by the server: restrict-sensitive needs `restrict`; only an exact duplicate may be excluded, and leaving it counts as lost. | `test_r18_reviewer_rules_match_pipeline_rules` | Fixed |
| R19 | minor | Confirmed | `runs/acc003`, the run name in the docs, looked for `labels/acc003`. | The key is looked up by the brief's accession id, then by the run folder name. | `test_r19_answer_key_found_by_accession_id` | Fixed |

## Where I disagree with the review, or put it differently

- **R12 severity.** The review rates it important, but the path it describes needs someone to edit the run folder. Nothing a donor puts in a file reaches the page unescaped: original text is shown with `textContent`, and every field built from file text was already escaped. I fixed it anyway because it costs little, but I'd rate it minor.
- **R6 severity.** It's real but needs two names that differ only by surrounding whitespace or Unicode normalisation form. It never occurs in the four test collections (same file ids before and after the fix). It is rated critical because, when it does happen, a file cannot be reviewed on its own. That part is fair.
- **R1** needs a malformed `run.json` or a planted symlink. The containment check on the original files was already correct, as the review itself notes.
- **R13** is latent: `label_fields` is on in both screens today.
- **R18:** treating `redact` as a miss for a restrict-sensitive file is a policy choice. I matched the pipeline rule, which already treats `access=redact` as a miss. If the archives would accept a redacted release for some categories, both rules should change together.
- **R7:** I sent pending containers to `unread`, not `review`. Expansion is a pipeline step, not a person's judgement, and `unread` is in the default queue. A container that matched the brief's drop criterion still goes to `low_value`, the same rule unread images follow. If a container should never be dismissed before expansion, even by a drop criterion, that is a one-line change. It should be decided with the archives.

## Before and after on the four answer keys

Same corpus and briefs, offline, `scripts/eval_all_synthetic.sh`. Runs are on the server: `runs/eval_baseline_20261215/` (before) and `runs/eval/` (after).

| Metric | 001 before → after | 002 | 003 | 004 |
|---|---|---|---|---|
| files scored | 228 → 228 | 143 → 143 | 83 → 83 | 70 → 70 |
| lost high relevance | 3 → 3 | 1 → 1 | 1 → 1 | 0 → 0 |
| restrict recall / precision | 1.0 / 0.067 → same | 0 / 0 → same | 0.892 / 0.868 → same | 0 / 0 → same |
| sensitive flagged for a person | 35/55 → same | 10/14 → same | **41/52 → 42/52** | 46/46 → same |
| wrongly excluded | 2 → 2 | 1 → 1 | 0 → 0 | 0 → 0 |
| duplicate / near-duplicate recall | 6/7, 2/3 → same | 3/4, 2/3 → same | 1/1, 0/1 → same | n/a |
| waiting for a model or expansion | 9 → 9 | 6 → 6 | **4 → 5** | 70 → 70 |
| warning recall (new rule) | n/a | n/a | 0.4 → 0.4, 0 over-restricted | 0.0 → 0.0 |
| lookalike false positives (new) | n/a | n/a | 2/17 | 0/24 |

File ids are identical before and after in all four runs. **Exactly one file changed bucket:** 003 `Email/Marsh_mail_archive_2015-2019.pst` moved from `keep_context` to `unread` (R7). Before, it was kept only because of the files around it, without ever being opened. Its key says it holds high-relevance NAGPRA correspondence, including two messages that must be restricted. Keeping it open and unexamined was the riskier outcome, so I count the move as a fix, not a regression. It also no longer shows a `pulled_in_by` source.

No metric got worse. The R5, R6, R8, R9 and R10 conditions do not occur in these collections, so the fixes show up in the new tests, not in the scores.

## Other problems found

| ID | Problem | Impact | Action |
|---|---|---|---|
| A1 | A zero-byte data file (`pantrap_specimens_2023.csv`, 001) is excluded as `zero_byte`. The key says `route_human_corrupt`: an empty dataset is evidence that data went missing. | No content lost (it is empty), but the archivist is not told. | **Not changed. Needs a policy decision.** Proposal: zero-byte files with a data or document extension and a descriptive name go to review; junk names stay excluded. |
| A2 | For two exact-duplicate groups, the keeper differs from the key. 001 keeps an extensionless `METHODS` over `pilot_methods_2008.doc`; 002 keeps the Curriculum Committee copy of the AI policy over the Policies copy. The scorer counts the key's copy as lost and wrongly excluded. | **No content lost:** the copy kept is in `review` and `keep_core`. It is a provenance preference, not a loss. | Not changed. The keeper ranking could prefer a file with a real extension over one without. I left this alone because it is a ranking change, not a defect fix. |
| A3 | The preview refused `notes.txt ` because its extension read as `txt `. Found by the R6 test. | Preview only. | Fixed (`_content` strips the extension). |
| A4 | The server copy of the 001 corpus was missing a labelled `.pyc` fixture. The sync script excludes `__pycache__`. Before the fix it showed as 1 unmatched label. | Test-data only: 001 `system_recall` read 7/12 instead of 8/13. | The fixture was restored on the server and 001 rescored with both versions (identical). The baseline table above uses the restored corpus. |
| A5 | `run.json` stored the root as a relative path, so previews depended on where the server was started. | Fragile previews. | Root is now stored as an absolute path (part of R1). Older runs still resolve against the repo. |
| A6 | `tests/test_shared_runtime.py` (2 tests) calls `git rev-parse HEAD` and fails in the server's dev folder, which is not a git checkout. The reviewer hit the same thing. | Test environment, not code. | Not changed. These 2 tests are deselected on the server run below. |
| A7 | Losses that were already there and that the review did not raise: in 001, a long-named Desktop draft and `bombus pilot 2007.ppt`; in 003, `ledger_1911_p12.fits`. All three are `low_value` because "no criterion in the form matched". | High-relevance files marked low value: the biggest remaining risk. | Not changed here. This is relevance scoring, not something the review found, and it needs its own work, such as format-aware cues for science data and better handling of draft names. |

## Verification

- Server, `python -m pytest -q tests --deselect tests/test_shared_runtime.py`: **100 passed**. That's 67 existing tests plus 33 new ones.
- The same new tests on 644d4af: **29 failed, 4 passed**, as described above.
- Browser checks on a throwaway copy of the 001 run, which was deleted afterwards:
  - **R11, old code:** the decision was saved against a file not on screen.
  - **R11, new code:** a key pressed while loading was ignored, the decision went to the file shown, and a slow response for an earlier click did not replace the newer card.
  - **R12:** markup in `years` showed as text.
  - **R15:** "200 of 228", then "228 of 228".
  - No console errors.
- Evaluations: before and after tables above, with a per-file bucket diff of all four runs.

## Not covered

- Concurrent writes from more than one server process. The lock is per process, and one server per run is the intended setup.
- PDF preview in other browsers.
- Live models: everything here ran offline.
