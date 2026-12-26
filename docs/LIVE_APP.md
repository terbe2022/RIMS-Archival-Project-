# Live app: intake to export in the browser

The Archives Accession Workbench app (`web/app/`) runs the real pipeline from the browser. It follows
Gauri's V4 prototype (`docs/design/prototype-v4/`): Home, Create a new intake, Saved drafts, Submitted
intakes, Content review (dashboard, file list, file review), Export review results. Unlike V4 nothing is
simulated: an intake starts `scripts/run_triage.py`, progress streams back, decisions are saved, and the
export is the real output.

## Run it

```bash
python scripts/review_server.py --runs runs/app --live --port 8911
# open http://127.0.0.1:8911/app/
```

On the server, reach it from a laptop with `ssh -L 8911:127.0.0.1:8911 uiuc`.

| Flag | Meaning |
|---|---|
| `--live` | allow the app to start pipeline runs (without it the app is review-only) |
| `--sources FILE` | folders the app may read (default `config/sources.json`) |
| `--allow-remote` | allow remote model profiles such as `lumen` in the model dropdown |
| `--public-demo` | show only `demo: true` sources; the only mode allowed to listen on a non-loopback host |
| `--host`, `--max-upload-mb` | bind address and per-intake upload cap |
| `--allowed-host NAME` | another host name the server answers to, such as the name of the sign-in proxy in front of it (repeatable) |

The server answers only requests addressed to `localhost`, `127.0.0.1`, `[::1]`, the `--host` it was given or a
name passed with `--allowed-host`; anything else gets 403. With `--public-demo` that check applies only when
`--allowed-host` is given. A request that changes anything (a saved review, an upload, a new run) is refused
when its `Origin` is another site, and JSON endpoints require `Content-Type: application/json`. Behind a
sign-in proxy, start the server with the proxy's public name as `--allowed-host`, or every request is refused.

## How it works

1. **Intake.** The V4 form plus a purpose (accession, research question, records request, sensitive-data screen,
   hand-off, retention, corpus). The form becomes a brief (`src/workbench/jobs.py: intake_to_brief`).
2. **Files.** Either an upload (files, a folder, or a .zip, unpacked with path checks) or a **connected
   source**: a named folder from `config/sources.json`, optionally a sub-folder inside it. The browser never
   sends a server path. A mounted share or a Box Drive sync folder on the server is just another source.
3. **Run.** One job at a time, the unmodified pipeline in a subprocess. Stages stream to the Processing page.
4. **Content review.** Cards and charts from `GET /api/runs/<run>/dashboard`; every bar opens the files behind it,
   using the same rule for the count and the list. Possible sensitivity counts strong evidence, personal
   identifiers or non-open access; weak one-word cues are listed separately. Need attention includes every file
   whose suggested access is not open. Relevance shows collecting value; a file moved up the review order by an
   access instruction is marked separately.
5. **File review.** Assessment, evidence, sensitivity and intake restrictions side by side. A review answers
   retention and access separately and may leave either for later; "Further review needed" keeps it pending.
   Each save is appended to `decisions.jsonl` with reviewer and time (never overwritten). Suggested access can
   be `unresolved` when a model's answer could not be applied; a person settles it.
6. **Export.** `GET /api/runs/<run>/bundle.zip`: triage list with the latest human decision per file, report,
   ranked list, folders, personal-identifier locations, redacted copies, decision history, intake and brief.
   Each download is logged as a completed export.

API reference: top of `scripts/review_server.py` and `src/workbench/jobs.py`. Tests: `tests/test_live_app.py`.

## Two deployments, one code base

| | Public demo | Internal instance |
|---|---|---|
| Audience | anyone with the link | archives staff, university sign-in |
| Data | demo sources (synthetic and public-domain test sets) and visitors' own uploads | real transfers via connected sources |
| Start | `--live --public-demo --host 0.0.0.0` behind a web front end | `--live` on loopback, behind a sign-in proxy |
| Models | offline, or a hosted model allowed with `--allow-remote` | Lumen or local GPU profiles |

Rules that follow from the data agreements:
* Real collections only on the internal instance. Donor files and staff email never go on the public demo.
* The internal instance has no login of its own. Put it behind university sign-in (Shibboleth or Entra ID
  proxy) before anyone other than the operator uses it; until then, SSH tunnel only.
* Opening a port on the L4 server or creating cloud resources needs IT/security approval first.

## Not done yet
* Sign-in and per-person identity (the reviewer name is typed, not verified).
* Vision model for images on the server (test set 004 stays "unable to assess" with text-only profiles).
* Automatic clean-up of public-demo uploads.
* Box API connector (today: a Box Drive sync folder as a connected source).

## Three ways to use it

| Version | Where | Data | What it can do |
|---|---|---|---|
| **Web demo** | GitHub Pages, served from `docs/workbench-demo/` on `main` | synthetic and public-domain test collections only | click through real finished runs: dashboard, file list, image previews, model descriptions, review, export. Nothing runs; decisions stay in the visitor's browser |
| **Desktop app** | the person's own computer (`desktop/`) | any folder on that computer | everything: intake, run, review, export. Optional Lumen models with the person's own key |
| **Server** | the L4 server, internal | connected sources in `config/sources.json` | everything, for the team; reach it with an SSH tunnel |

### Rebuild the web demo

```bash
scripts/rebuild_demo_runs.sh <previous 004 semantic_layer.jsonl> [runs dir] [site dir] [python]
```

The first argument is required: the `semantic_layer.jsonl` of the earlier 004 run, which holds the stored
model answers. It is inside the published download,
`docs/workbench-demo/static-api/runs/public-domain-images-004/bundle.zip`. The runs go to `runs/demo` and the
site to `site` unless the second and third arguments say otherwise.

The script re-runs the four test collections with `--received 2026-12-16` so file identifiers match the
published demo, reuses the stored model answers for 004 (no model is called) and then runs
`scripts/build_static_demo.py`. To build from runs you already have:

```bash
python scripts/build_static_demo.py --out site \
  --run "synthetic-desktop-001=runs/demo/acc001" --run "synthetic-office-002=runs/demo/acc002" \
  --run "synthetic-curatorial-003=runs/demo/acc003" --run "public-domain-images-004=runs/demo/pd004_qwen4_full"
```

The builder refuses any run whose files are not under `validation/synthetic-accessions/`, because the
original files are copied into the site for preview. It pages through each file list until every file is
accounted for and copies an original only when a preview is available. The published `bundle.zip` holds
only a fixed list of run outputs; `job.json`, `intake.json`, `brief.json` and `decisions.jsonl` are left out.
The build fails if any JSON or text member holds an absolute path, a filled-in reviewer field or a member of
an unknown binary type, and a failed build leaves no site behind.

Check the built site in a browser before publishing it (needs Node and Playwright with Chromium):

```bash
(cd site && python3 -m http.server 8941) &
node scripts/check_static_demo.cjs http://127.0.0.1:8941/ [screenshot dir]
```

It repeats the steps of the 17 December 2026 demo review: chart links, the Export tab, save and revise,
downloads, keyboard focus, previews, paging and the intake form. Then publish by replacing
`docs/workbench-demo/` on `main` with the contents of `site/`; GitHub Pages serves that folder.

In the web demo, reviews are kept in the browser. Export offers the reviewer's own CSV and JSON history,
built in the browser; the prebuilt ZIP is the original run with no review decisions. See
`docs/reviews/2026-12-17_demo_review_response.md`.

### Desktop app

See `desktop/README.md`. Start it with `desktop/Start Archives Workbench.bat` (Windows) or
`desktop/start_archives_workbench.sh`. It listens on 127.0.0.1 only and adds **A folder on this computer**
to the intake form (`--local-folders`, refused on any other host and in the public demo).

### Model settings for image collections

`lumen_qwen4` (Qwen 4 vision, 4,096 output tokens) with **Files the model reads: every file that needs a model**.
On ACC-PD-2026-004 (70 images, server, 16 Dec 2026), all 70 were described in 168 s. 46 of 46 sensitive images
went to a person (restricted, review or warning), 2 of 24 look-alikes were flagged and no high-relevance file was
lost. Restrict-versus-warn calls are weaker (restrict recall 64%, precision 43%).
