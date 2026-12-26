# General triage: any folder, any question

The archives pipeline (stages 01–05) answers one question: what should the University Archives keep from this transfer? The same machinery answers others: what in these 100,000 files bears on my research question, what does a successor need from a departing PI's drive, what must be withheld before a records request goes out, and what personal data sits on a share before it is opened to the college. This layer makes the question a parameter.

```
brief (intake form | research question | handoff | records request | data screen | retention | corpus)
   │
   ▼
1 crawl ─► 2 reduce ─► 3 route + peek ─► 4 semantic layer ─► 5 score ─► 6 model (optional, budgeted) ─► 7 triage ─► 8 redact ─► 9 write
 stage01    stage02a    lanes+handlers     semantic.py        triage.score   semantic.enrich          triage.assign  redaction
```

Run it:

```bash
python scripts/run_triage.py --brief briefs/examples/research_question_repatriation.json \
    --root validation/synthetic-accessions/corpus/HMWC_Curatorial_Share --out runs/rq
python scripts/run_triage.py --brief intake/ACC-SYN-2026-003.json --root <folder> --out runs/acc003   # an intake form works unchanged
bash scripts/eval_all_synthetic.sh .venv/bin/python                                                    # score all four test accessions
```

`--received YYYY-MM-DD` stamps the run with that date instead of today. File identifiers derive from the run date, so rebuilding a published run with the same identifiers needs the original date (`scripts/rebuild_demo_runs.sh` does this for the web demo).

Originals are only read. Nothing is moved, changed, copied or deleted.

## The brief (`src/workbench/brief.py`)

Every use reduces to four things: **about** (context that conditions descriptions), **keep** (what makes a file relevant, scored clause by clause), **drop** (lowers rank, never deletes) and **protect** (what must be restricted, warned about or redacted). Plus a **question** for research and records-request briefs, a **policy** per sensitivity category (restrict | warn | redact | open), a model profile and a model budget.

An archives intake form is read as a brief with no changes. The `purpose` picks defaults from `briefs/presets/`:

| purpose | what "keep" means | example |
|---|---|---|
| archival_accession | archival value per the intake form | any ACC-*.json |
| research_question | relevant to the question; everything else is low value | `briefs/examples/research_question_repatriation.json` |
| departure_handoff | what a successor and current students need | `briefs/examples/departure_handoff_achterberg.json` |
| records_request | responsive to the request; identifiers redacted | |
| sensitive_data_screen | every file in scope; find personal and sensitive data | `briefs/examples/sensitive_screen_any.json` |
| retention_review | continuing value vs transitory and past retention | |
| corpus_building | a clean, described, redacted corpus for teaching or text mining | |

Clauses that say there is no criterion ("Nothing is excluded by content") are ignored.

## Per-file handling (`src/workbench/handlers.py`)

One peek per file, chosen by format. Each returns the file's own text (capped), structural facts, how well it was understood (`full | partial | metadata_only | none`) and what would understand it better (`ocr | vision | asr | expand | human`).

| formats | handler | what it gets without a model |
|---|---|---|
| doc, docx, pdf, rtf, xls(x), ppt(x), txt | existing `extract.py` | text, page count; flags scans for OCR |
| eml, mbox | `mail.py`, mbox preview | headers, body, subjects |
| msg | extract-msg, else UTF-16 strings | sender, subject, body |
| jpg, png, tif, … | Pillow | size, EXIF date/camera/caption, GPS present, looks-like-a-scan |
| wav, mp3, mov, … | wave/size | duration; needs ASR |
| zip, pst, 7z, … | zipfile / signature | member list, encryption; needs expansion |
| FITS, NetCDF, LAS | header parsers | object, instrument, dates, variable names |
| DXF | text entities | labels, layers |
| mdb, accdb, sqlite | strings / sqlite_master | table and field names |
| WordPerfect and other legacy | strings | preview; still routed to a person for conversion |
| .env, config, code | text | read for credentials only |
| anything else | none | routed to a person, with the reason |

A new format is one function and one line in `choose()`.

## The semantic layer (`semantic.py`, `semantic_layer.jsonl`)

One record per file: extractive title and summary (sentences from the file, never generated), TF-IDF keywords against the rest of the run, content categories (`taxonomy/content_categories.json`), sensitivity cues with the words that matched, PII by type and by form field, years, dates, how well the file was read, and the reasons a model or a person should look. All of it is deterministic. Model output is stored beside it in `model`, never over it.

**Sensitivity follows the rule the vision prompt uses for images.** Each category in `taxonomy/sensitivity_lexicon.json` has *contains* words (the file holds the material: a burial record, a payroll sheet) and *topic* words (the file is about the subject: a syllabus on NAGPRA law). A strong cue needs a contains word plus a second cue; topic words alone give a weak cue, which goes to review, not restriction. A file that could not be read (an image, a scan) and is named or filed with a contains word (`Restricted/Burial7_crop.jpg`) gets a strong cue, because the creator's naming is the only evidence. Credentials and an explicit CONFIDENTIAL header are single-cue. Code is checked for credentials only, and blank forms (`W-4_2020_blank.pdf`) never get strong cues.

**PII** uses the existing `redaction.detect`. A file is flagged `contains_pii` and `form_with_pii` when it reads as a form, and `pii_locations.csv` gives the field label each identifier sits under ("SSN:", "Student ID:"). Kept files with identifiers get redacted text copies at two levels (reading room, open web) under `redacted/`, mirroring the original folders.

## Relevance and triage (`triage.py`)

Relevance is the existing clause scorer, plus a coverage score that rewards short, exact criteria ("Conservation reports", "Oral histories"), which the capped-overlap scorer cannot. List-shaped criteria are split into their items with the head noun kept ("Exhibit development files: research images, label copy…" becomes "exhibit research images", "exhibit label copy", …). Files are described in words for scoring, including what kind of thing they are (an `.las` file is survey data, a `.wav` is an audio recording).

Relevance is recorded twice. `band` and `score` are the review order, which an access instruction in the brief can raise so that sensitive material surfaces sooner. `collecting_band` and `collecting_score` are what the keep and drop criteria alone say, and `raised_by_access` marks a file whose review order was raised by an access instruction. The review screens show collecting value as relevance. Thresholds are the same for both (High from 0.55, Moderate from 0.30).

Each file then gets an **access** level (`open`, `warn`, `redact`, `restricted`, `unresolved` or `not_assessed`: the most restrictive of its strong cues, PII and any confident model category, under the brief's policy) and one **bucket**.

Access is `not_assessed` when the file's content was never read (an image or scan with no model, an unsupported or unreadable format) and nothing else set a level. No level is claimed: the file does not read as open, it is not counted on the Possible sensitivity card (nothing was found), and it counts toward Need attention. Buckets are unchanged by this.

Access is `unresolved` when a model answered the sensitivity question with a label outside the category list, marked its answer uncertain or left the question unanswered, and plain code found nothing stricter. The file goes to `review` with the flags `access_unresolved` and `route_human`, and a person settles access. Only an explicit "none" from the model reads as no concern. `triage.csv` keeps the model's answer as given in `model_answer` (`not_asked`, `failed`, `no_answer`, `none`, `recognised`, `uncertain`, `unrecognised`), `model_category` and `model_reason`. A placeholder such as "No description provided." does not count as a model description.

The buckets:

| bucket | meaning |
|---|---|
| restricted | keep, closed until a person reviews it |
| keep_with_warning | keep, open with the harmful-content statement |
| redact_then_release | keep, release a redacted copy |
| keep_core | relevant on its own merits |
| keep_context | kept because of what it belongs with (below) |
| review | the pipeline cannot decide: near-duplicate, weak cue, borderline score, unreadable format, unresolved model answer |
| unread | content not read yet (image, scan, audio), and nothing else points either way: waits for vision/OCR/ASR |
| low_value | nothing in the brief points at it: candidate to leave |
| exclude_duplicate / exclude_system | exact copies and OS clutter |

A file the pipeline could not read is never proposed as low value just because nothing was found.

**Folder symmetry.** Records belong together. A low-value file moves to keep_context when it is a **companion** (same stem, another format), the **documents** for kept data (README, codebook, data dictionary in the same or parent folder), **referenced** by name in a kept file's text, in a **folder** that is substantially kept, or **similar** (keyword overlap) to a kept file beside it. Each records which kept file pulled it in. A brief's explicit drop criterion beats folder and similarity proximity.

`triage.csv` has one row per file: `path`, `bucket`, `why`, `title`, `summary`, `keywords`, `categories`, `band`, `score`, `collecting_band`, `collecting_score`, `raised_by_access`, `access`, `access_why`, `model_answer`, `model_category`, `model_reason`, `flags`, `pulled_in_by`, `relevance_why`, `redacted_copy`, `folder`, `file_uid`. Runs made before 17 December 2026 lack the three collecting columns and the three model columns; the review server reads both.

`folders.csv` rolls everything up by folder (share kept, restricted, review, keywords, years). At 100,000 files a person reviews folders first and files second.

## Models (`models.py`, `config/model_profiles.json`)

The pipeline asks for a role (text, vision, judge), never a model. Profiles: `offline` (default; calls nothing), `server_vllm`, `ollama_local`, `lumen`. Swapping gemma on Lumen for Qwen on the server is a one-line change to the JSON. Remote profiles are refused unless the run passes `--allow-remote`, and keys are read from `key_file` at call time and never logged or written.

The model budget (default 15% of files) is spent only on records that ask for it: images needing description, partly read documents, weak sensitivity cues and borderline relevance. Duplicates and system files are never sent. Text models get the extracted text; vision models get the image, using the existing two-call describe-then-structure path in `serving.Backend`.

**Not yet exercised:** the model path has been unit-checked but not run end to end, because Lumen and the server GPU are busy with other work. The first run should be `--model-profile server_vllm` on accessions 003 and 004, then the same evaluation.

## Results on the labelled test accessions (offline, no model)

`bash scripts/eval_all_synthetic.sh` · 2026-12-14 · deterministic only

| | 001 desktop | 002 office share | 003 museum share | 004 real images |
|---|---|---|---|---|
| files scored | 227 | 143 | 83 | 70 |
| high-relevance files lost (put in low value or excluded) | 3 | 1 | 1 | 0 |
| sensitive files flagged for a person (restricted, warned, redacted or review) | 64% | 71% | 79% | 100% (all wait for vision) |
| restrict recall / precision vs `restrict_sensitive` | n/a (1 label) | n/a | 89% / 87% | 0 offline |
| system files / exact duplicates excluded | 58% / 86% | 80% / 75% | 100% / 100% | n/a |
| containers flagged for expansion | 5/5 | 1/1 | 1/1 | n/a |
| unreadable formats routed to a person | 6/8 | n/a | 1/1 | n/a |

These figures predate the 2026-12-17 demo review fixes and were not re-run for them. Since then a rate with nothing to measure is reported as not applicable (`null` in the metrics JSON), and `eval_triage.py` also reports the counts behind each rate. The review server shows the same scoring in four groups (Routing, Visibility, Access, Selection); see [REVIEW_UI.md](REVIEW_UI.md).

Read with care. The sensitivity cues were tuned while looking at 003; 001 and 002 were run afterwards without tuning on them, so their numbers are closer to what to expect on new material. 004 is a vision test: offline, every image correctly waits in `unread`, and nothing is lost or wrongly restricted. Its folder names give away the answers, so it is scored with `--no-path-cues`. What is left to catch is mostly photographs with camera-generated names (`IMG_0093.jpg`, `DSC_4471.jpg`), which need the vision model.

## Duplicate fixes from review (stage02a)

Gauri found two problems: specimen photos shot on the same layout matched each other as near-duplicates, and both copies of a photograph were excluded. Near-duplicates now go to **review** and are never excluded (`exclude_near=True` restores the old behaviour). A dhash match must also have the same aspect ratio (within 3%) and a close mean colour, and the canonical copy of an exact pair is never marked. The canonical copy prefers the organised, descriptively named file over one in a holding folder (`Desktop_dump`, `Downloads`) or with a device name (`scan0007`, `IMG_1234`), then the oldest copy, then the shallowest. One consequence: a crop no longer matches its original (the aspect ratio differs). Crop detection needs a different method (feature matching) and is listed as open.

## Uses beyond the archives

- **Research question over a large corpus:** `ranked.csv` gives the top N files with the matched criterion. Folder symmetry is on, so a relevant dataset arrives with its README and codebook.
- **Departing faculty or staff:** a handoff brief separates what a successor needs, what the archives may want and what is personal.
- **Records request / FOIA:** a responsiveness ranking plus `pii_locations.csv` and redacted copies.
- **Data-sharing check before opening a share or depositing a dataset:** a screen brief puts every file in scope, and the output is the list of identifiers and sensitive content by location.
- **Retention and storage clean-up:** duplicates, transitory material and past-retention records as proposals, never deletions; personnel, student and legal-hold material is never proposed.
- **Teaching and text mining corpora:** described, redacted, de-duplicated.

## Open

- First model run (server vLLM) and its evaluation, before any Lumen use; Lumen only for material cleared for it.
- Expand PST, mbox and zip members into their own rows (they are flagged, not opened).
- OCR in the main path (`ocr.py` exists; wire it into the scan and PDF handlers).
- ASR for audio and video.
- Crop and rotated near-duplicate detection.
- Ingestion: Box pull (`box_fetch.py`) and Globus for large drives, pending the custody guidance from Brent West and Joanne Kaczmarek.
- Review UI on Gauri's approved Figma design, reading `triage.csv` and `semantic_layer.jsonl`. Interim screens exist: see [REVIEW_UI.md](REVIEW_UI.md) and [LIVE_APP.md](LIVE_APP.md).
