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

## How it works

1. **Intake.** The V4 form plus a purpose (accession, research question, records request, sensitive-data screen,
   hand-off, retention, corpus). The form becomes a brief (`src/workbench/jobs.py: intake_to_brief`).
2. **Files.** Either an upload (files, a folder, or a .zip, unpacked with path checks) or a **connected
   source**: a named folder from `config/sources.json`, optionally a sub-folder inside it. The browser never
   sends a server path. A mounted share or a Box Drive sync folder on the server is just another source.
3. **Run.** One job at a time, the unmodified pipeline in a subprocess. Stages stream to the Processing page.
4. **Content review.** Cards and charts from `GET /api/runs/<run>/dashboard`; every bar opens the files behind it.
   Possible sensitivity counts strong evidence, personal identifiers or non-open access; weak one-word cues are
   listed separately.
5. **File review.** Assessment, evidence, sensitivity and intake restrictions side by side; the decision is
   appended to `decisions.jsonl` with reviewer and time (never overwritten).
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
