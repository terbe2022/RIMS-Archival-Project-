# Review interfaces

Two interfaces over one API (`scripts/review_server.py`). Both read a run folder
written by `scripts/run_triage.py` and write decisions to `<run>/decisions.jsonl`.

| | Queue (`web/review/queue.html`) | Workbench (`web/review/workbench.html`) |
|---|---|---|
| For | Gauri's flow: one file at a time, decide, next | Hybrid: folder roll-up, filterable list, the same review card as the detail pane |
| Good at | Fast labelling; building gold labels for model comparisons | Triage by folder, bucket, access, flag; checking folder symmetry and PII |
| Keys | 1 keep · 2 restrict · 3 warn · 4 redact · 5 leave · 6 exclude · 7 unsure · 8 keep as context | same |

## Run it

```bash
# on the server, in the pipeline folder
.venv/bin/python scripts/review_server.py --runs runs/eval --port 8901
# on a laptop
ssh -L 8901:127.0.0.1:8901 uiuc
# then open http://127.0.0.1:8901/review/queue.html or /review/workbench.html
```

It binds to 127.0.0.1 and has no login; reach it only through the SSH tunnel.

## Adding or removing a feature

1. Panels are functions in `web/review/app.js` (`PANELS`). Add one function.
2. Switch it on, order it and choose which interface shows it in `web/review/features.json`.
   Turning a panel off is `"on": false`, with no code change.
3. If it needs data, add an endpoint in `review_server.py` and a test in `tests/test_review_server.py`.

Every control has a `data-testid`, so browser tests can drive both interfaces the same way.
`tests/test_review_server.py` checks every endpoint, decision validation, the append-only log,
the export, safe file serving (HTML is never rendered, traversal is refused) and that every
panel in `features.json` has a renderer.

## Decisions are labels

`/api/runs/<run>/export.csv` gives each file's pipeline call next to the latest human decision,
relevance and sensitivity. That file is the answer key for Gemma vs Qwen (or any model) comparisons.
A changed mind is a second log entry, never an overwrite.

## API additions (2026-12-17 demo review)

**List filters** on `GET /api/runs/<run>/files`, in addition to `bucket`, `access`, `folder`, `flag`, `q`, `view`:
`band` (high, mid, low, none, unable; the same grouping as the dashboard), `category`, `sens` (strong cue
category), `cue` (weak cue category), `understood`, `assessed` (described, no_description, failed, not_sent),
`raised=yes`, `issue` (a scorecard issue name), `decided` (yes, no, pending), `retention`, `access_decision`,
`decision`. `q` also searches the model's title and description.

**List items** add `collecting_band`, `raised_by_access`, `assessed`, `preview`, `review` (decided, pending or
null), `retention`, `access_decision`, `needs_review`. `access` may be `unresolved`.

**File detail** adds `preview` (`available`, `reason`), `model_description` (empty for a placeholder) and
`model_answer` (`state`, `category`, `reason`).

**Decisions.** `POST /api/runs/<run>/decisions` accepts the older single `decision`, or the two questions
separately: `retention` (keep, keep_context, leave, exclude), `access_decision` (open, restrict, warn, redact),
`needs_review` (true or false) and `description_correction`. A question left out keeps its earlier answer.
`decision` is still written as a one-word summary. A review is pending when further review is asked for or
retention is unanswered. `sensitivity` may not combine `none` with a category; an empty list means unanswered.
The queue and workbench screens keep sending the single `decision` and work as before.

**Dashboard** `review` reports `decided`, `pending` and `open` (they add up to the total), plus
`by_retention` and `by_access_decision`. `export.csv` gains `retention`, `access_decision`, `review_status`
and `description_correction` as its last columns.

**Score** adds `groups` (Routing, Visibility, Access, Selection). Rates with nothing to measure are `null`
and shown as "Not applicable".

## Matching Gauri's Figma

The queue's layout is a placeholder until her Figma frames are in. Restyling touches `queue.html`
and `app.css` only; data, decisions and panels stay in `app.js` and the API.

## Answer-key scoreboard

When a run has an answer key at `validation/synthetic-accessions/labels/<run>/ground_truth.jsonl`
(or `--labels <dir>`), the workbench's **answer key** link shows the pipeline scored against it
(same rules as `scripts/eval_triage.py`, which now exposes `score()`), with every miss clickable,
plus reviewer decisions checked against the key: missed restricts, dropped high-relevance files,
and restricts on files the key says are not sensitive. API: `GET /api/runs/<run>/score`.
