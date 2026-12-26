#!/usr/bin/env python3
"""
review_server.py — one API for every review interface.

    python scripts/review_server.py --runs runs --port 8901
    # from a laptop: ssh -L 8901:127.0.0.1:8901 uiuc, then open
    #   http://127.0.0.1:8901/review/queue.html       (one file at a time)
    #   http://127.0.0.1:8901/review/workbench.html   (folders, list, detail)

Both interfaces are thin views over the same endpoints, so a feature is added
or removed in one place and QA tests the API once:

    GET  /api/features                         which panels are on (web/review/features.json)
    GET  /api/runs                             run folders that have triage.csv
    GET  /api/runs/<run>/summary               run.json
    GET  /api/runs/<run>/folders               folders.csv
    GET  /api/runs/<run>/files?bucket=&access=&folder=&flag=&q=&decided=&sort=&limit=&offset=
    GET  /api/runs/<run>/files/<uid>           triage row + semantic record + decision history
    GET  /api/runs/<run>/files/<uid>/content   the original file, for preview (images, pdf, text)
    GET  /api/runs/<run>/files/<uid>/redacted?level=reading_room|open_web
    GET  /api/runs/<run>/score                 pipeline and reviewers vs the answer key, if one exists
    POST /api/runs/<run>/decisions             {file_uid, decision, ...}; appended, never edited
    GET  /api/runs/<run>/decisions             current decision per file
    GET  /api/runs/<run>/export.csv            pipeline output + latest human decision = labels

Decisions are appended to <run>/decisions.jsonl. A changed mind is a second
entry; the current state is the newest entry per file. Those decisions double
as gold labels for model evaluation (export.csv has the same columns the
evaluation scripts read).

Binds to 127.0.0.1 only. There is no login: reach it through an SSH tunnel.
Originals are served read-only and only from inside the run's recorded root.
"""
from __future__ import annotations

import argparse
import importlib.util
import csv
import io
import json
import mimetypes
import threading
from datetime import datetime, timezone
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

REPO = Path(__file__).resolve().parents[1]
WEB = REPO / "web"
LABELS = REPO / "validation" / "synthetic-accessions" / "labels"

import sys as _sys
_sys.path.insert(0, str(REPO / "src"))
from workbench.jobs import JobError, JobManager  # noqa: E402
from workbench import triage as _triage  # noqa: E402

_spec = importlib.util.spec_from_file_location("eval_triage", REPO / "scripts" / "eval_triage.py")
eval_triage = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(eval_triage)

DECISIONS = {"keep", "keep_context", "restrict", "warn", "redact", "leave", "exclude", "unsure"}
# A review answers two questions and may leave either open (demo review 2026-12-17,
# finding 11): is the file retained, and who may see it. `decision` above is the
# one-word summary the older screens send and every export keeps.
RETENTION = {"", "keep", "keep_context", "leave", "exclude"}
ACCESS_DECISION = {"", "open", "restrict", "warn", "redact"}
_LEGACY = {"keep": ("keep", ""), "keep_context": ("keep_context", ""), "leave": ("leave", ""),
           "exclude": ("exclude", ""), "restrict": ("", "restrict"), "warn": ("", "warn"),
           "redact": ("", "redact"), "unsure": ("", "")}
RELEVANCE = {"high", "moderate", "low", "none", ""}
SENSITIVITY = {"", "none", "human_remains", "indigenous_cultural", "racialized_content", "hate_symbol",
               "graphic_violence", "nudity", "medical", "sensitive_location", "minor_child", "hr_personnel",
               "ferpa_student", "credentials", "financial_personal", "pii_ssn", "pii_contact", "other"}
PREVIEW_EXT = {"jpg", "jpeg", "png", "gif", "webp", "bmp", "tif", "tiff", "pdf", "txt", "md", "csv", "json",
               "xml", "html", "htm", "eml", "log", "tsv"}
_lock = threading.Lock()


class RunCache:
    """Loads a run's outputs once and reloads when triage.csv changes."""

    def __init__(self, runs_dir: Path):
        self.dir = runs_dir
        self._cache: dict[str, tuple[float, dict]] = {}

    def list(self) -> list[dict]:
        out = []
        for p in sorted(self.dir.rglob("triage.csv")):
            run = p.parent.relative_to(self.dir).as_posix()
            meta = {}
            if (p.parent / "run.json").exists():
                meta = json.loads((p.parent / "run.json").read_text(encoding="utf-8"))
            out.append({"run": run, "files": meta.get("files"), "purpose": (meta.get("brief") or {}).get("purpose"),
                        "title": (meta.get("brief") or {}).get("title") or (meta.get("brief") or {}).get("id"),
                        "generated_at": meta.get("generated_at")})
        return out

    def get(self, run: str) -> dict:
        root = (self.dir / run).resolve()
        if self.dir.resolve() not in root.parents and root != self.dir.resolve():
            raise KeyError(run)
        tri = root / "triage.csv"
        if not tri.exists():
            raise KeyError(run)
        mtime = tri.stat().st_mtime
        hit = self._cache.get(run)
        if hit and hit[0] == mtime:
            return hit[1]
        rows = list(csv.DictReader(open(tri, encoding="utf-8")))
        for r in rows:
            for k in ("flags", "keywords", "categories", "access_why"):
                try:
                    r[k] = json.loads(r.get(k) or "[]")
                except json.JSONDecodeError:
                    r[k] = []
            r["score"] = float(r.get("score") or 0)
        sem = {}
        if (root / "semantic_layer.jsonl").exists():
            for line in open(root / "semantic_layer.jsonl", encoding="utf-8"):
                if line.strip():
                    d = json.loads(line)
                    sem[d["file_uid"]] = d
        folders = list(csv.DictReader(open(root / "folders.csv", encoding="utf-8"))) \
            if (root / "folders.csv").exists() else []
        meta = json.loads((root / "run.json").read_text(encoding="utf-8")) if (root / "run.json").exists() else {}
        data = {"root": root, "rows": rows, "by_uid": {r["file_uid"]: r for r in rows}, "sem": sem,
                "folders": folders, "meta": meta}
        self._cache[run] = (mtime, data)
        return data


DRAIN_CEILING = 64 * 1024 * 1024      # largest refused request body read and dropped before replying

def read_decisions(path: Path, bad: list | None = None) -> list[dict]:
    """Entries in order. Lines that are not a JSON object are skipped and, if `bad`
    is given, appended to it (line number, first 200 chars) so they stay visible."""
    if not path.exists():
        return []
    out = []
    for n, line in enumerate(open(path, encoding="utf-8", errors="replace"), 1):
        if not line.strip():
            continue
        try:
            e = json.loads(line)
        except json.JSONDecodeError:
            e = None
        if isinstance(e, dict) and isinstance(e.get("file_uid"), str) and isinstance(e.get("decision"), str):
            out.append(e)
        elif bad is not None:
            bad.append({"line": n, "text": line[:200]})
    return out


def append_decision(path: Path, entry: dict) -> None:
    """Append one record. Caller holds _lock. If the file ends without a newline
    (a crash mid-write), end that line first so the new record is not glued onto
    the torn one and lost with it (review R3). The torn bytes are kept for audit."""
    torn = False
    if path.exists() and path.stat().st_size:
        with open(path, "rb") as fh:
            fh.seek(-1, 2)
            torn = fh.read(1) != b"\n"
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(("\n" if torn else "") + json.dumps(entry) + "\n")


def current(entries: list[dict]) -> dict[str, dict]:
    state = {}
    for e in entries:
        state[e["file_uid"]] = e
    return state


def axes(e: dict) -> tuple[str, str, bool]:
    """(retention, access decision, further review needed) of a saved entry.
    Entries written before the two questions were separated carry only `decision`."""
    if "retention" in e or "access_decision" in e or "needs_review" in e:
        return e.get("retention") or "", e.get("access_decision") or "", bool(e.get("needs_review"))
    ret, acc = _LEGACY.get(e.get("decision"), ("", ""))
    return ret, acc, e.get("decision") == "unsure"


def pending(e: dict) -> bool:
    """A review is finished when retention is answered and no further review is asked for.
    "Further review needed" is a note that the work is not done, not a decision, so it
    no longer counts toward progress (finding 11)."""
    ret, acc, needs = axes(e)
    if e.get("answers") != "separate":
        return needs                     # one answer stood for the whole review
    return needs or not ret


def summarise(ret: str, acc: str, needs: bool) -> str:
    """One word for older screens and exports: the access limit if there is one, else retention."""
    if acc in ("restrict", "warn", "redact"):
        return acc
    return ret or "unsure"


def review_state(decisions: dict) -> dict:
    """file_uid -> "decided" | "pending" for every file with a saved review."""
    return {u: ("pending" if pending(e) else "decided") for u, e in decisions.items()}


def validate(d, known: dict) -> str | None:
    if not isinstance(d, dict):
        return "body must be a JSON object"
    for k in ("file_uid", "decision", "relevance", "note", "reviewer", "ui", "retention", "access_decision",
              "description_correction"):
        if k in d and d[k] is not None and not isinstance(d[k], str):
            return f"{k} must be a string"
    if "needs_review" in d and not isinstance(d["needs_review"], bool):
        return "needs_review must be true or false"
    if "sensitivity" in d and d["sensitivity"] is not None and \
            not (isinstance(d["sensitivity"], list) and all(isinstance(x, str) for x in d["sensitivity"])):
        return "sensitivity must be a list of strings"
    if d.get("file_uid") not in known:
        return "unknown file_uid"
    split = any(k in d for k in ("retention", "access_decision", "needs_review"))
    if split:
        if (d.get("retention") or "") not in RETENTION:
            return f"retention must be one of {sorted(RETENTION - {''})}"
        if (d.get("access_decision") or "") not in ACCESS_DECISION:
            return f"access_decision must be one of {sorted(ACCESS_DECISION - {''})}"
        if d.get("decision") is not None and d["decision"] not in DECISIONS:
            return f"decision must be one of {sorted(DECISIONS)}"
    elif d.get("decision") not in DECISIONS:
        return f"decision must be one of {sorted(DECISIONS)}"
    if (d.get("relevance") or "") not in RELEVANCE:
        return f"relevance must be one of {sorted(RELEVANCE - {''})}"
    for s in d.get("sensitivity") or []:
        if s not in SENSITIVITY:
            return f"unknown sensitivity {s!r}"
    if "none" in (d.get("sensitivity") or []) and len(set(d["sensitivity"]) - {""}) > 1:
        return "sensitivity 'none' cannot be combined with a category"
    if len(str(d.get("description_correction") or "")) > 2000:
        return "description_correction longer than 2000 characters"
    if len(str(d.get("note") or "")) > 2000:
        return "note longer than 2000 characters"
    return None


def make_handler(cache: RunCache, labels_dir: Path = LABELS, jobs: "JobManager | None" = None,
                 public_demo: bool = False):
    class Handler(SimpleHTTPRequestHandler):
        def __init__(self, *a, **kw):
            super().__init__(*a, directory=str(WEB), **kw)

        def log_message(self, fmt, *a):
            pass

        def _json(self, code: int, obj) -> None:
            body = json.dumps(obj, default=str).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            if self.close_connection:
                self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(body)

        def _discard(self, n: int) -> None:
            """Read and drop a refused request body so the refusal reaches the client.

            Answering before the body is read makes the client, still sending, see
            a broken pipe instead of the message. The body is dropped in small
            pieces, never held in memory. Past DRAIN_CEILING it is not read at all
            and the connection is closed after the reply.
            """
            if n > DRAIN_CEILING:
                self.close_connection = True
                return
            left = n
            while left > 0:
                chunk = self.rfile.read(min(65536, left))
                if not chunk:
                    self.close_connection = True
                    return
                left -= len(chunk)

        def _err(self, code: int, msg: str) -> None:
            self._json(code, {"error": msg})

        # ------------------------------------------------------------ routing
        def do_GET(self):
            u = urlparse(self.path)
            parts = [unquote(p) for p in u.path.strip("/").split("/") if p]
            q = {k: v[-1] for k, v in parse_qs(u.query).items()}
            if not parts or parts[0] != "api":
                return super().do_GET()
            try:
                if parts == ["api", "features"]:
                    return self._json(200, json.loads((WEB / "review" / "features.json").read_text(encoding="utf-8")))
                if parts == ["api", "runs"]:
                    return self._json(200, cache.list())
                if len(parts) >= 2 and parts[1] == "app":
                    return self._app_get(parts[2:], q)
                if len(parts) >= 4 and parts[1] == "runs":
                    return self._run_get(parts[2], parts[3:], q)
            except KeyError as e:
                return self._err(404, f"not found: {e}")
            return self._err(404, "no such endpoint")

        def do_POST(self):
            u = urlparse(self.path)
            parts = [unquote(p) for p in u.path.strip("/").split("/") if p]
            if len(parts) >= 3 and parts[:2] == ["api", "app"]:
                try:
                    return self._app_post(parts[2:], {k: v[-1] for k, v in parse_qs(u.query).items()})
                except KeyError as e:
                    return self._err(404, f"not found: {e}")
                except JobError as e:
                    return self._err(400, str(e))
            if len(parts) == 4 and parts[:2] == ["api", "runs"] and parts[3] == "decisions":
                try:
                    data = cache.get(parts[2])
                except KeyError:
                    return self._err(404, "no such run")
                try:
                    n = int(self.headers.get("Content-Length") or 0)
                except ValueError:
                    return self._err(400, "bad Content-Length")
                if n <= 0 or n > 20000:
                    self._discard(n)
                    return self._err(400, "body missing or too large")
                try:
                    d = json.loads(self.rfile.read(n))
                except (json.JSONDecodeError, UnicodeDecodeError):
                    return self._err(400, "body is not JSON")
                err = validate(d, data["by_uid"])
                if err:
                    return self._err(400, err)
                row = data["by_uid"][d["file_uid"]]
                split = any(k in d for k in ("retention", "access_decision", "needs_review"))
                entry = {"file_uid": d["file_uid"], "path": row["path"], "decision": d.get("decision"),
                         "relevance": d.get("relevance") or "", "sensitivity": list(d.get("sensitivity") or []),
                         "note": d.get("note") or "", "reviewer": str(d.get("reviewer") or "")[:60],
                         "ui": str(d.get("ui") or "")[:20],
                         "pipeline_bucket": row["bucket"], "pipeline_access": row["access"],
                         "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
                log = data["root"] / "decisions.jsonl"
                with _lock:
                    prior = current(read_decisions(log)).get(d["file_uid"])
                    entry["supersedes"] = prior["at"] if prior else None
                    # A screen without the label controls does not send relevance or
                    # sensitivity; keep the earlier labels rather than blanking them (R13).
                    for k in ("relevance", "sensitivity", "description_correction"):
                        if k not in d and prior:
                            entry[k] = prior.get(k, entry.get(k, ""))
                    if split:
                        # Each question is saved on its own, and one left out keeps its
                        # earlier answer: access can be settled later without losing the
                        # retention decision, and the other way round.
                        was = axes(prior) if prior else ("", "", False)
                        ret = d["retention"] or "" if "retention" in d else was[0]
                        acc = d["access_decision"] or "" if "access_decision" in d else was[1]
                        needs = d["needs_review"] if "needs_review" in d else was[2]
                    else:
                        ret, acc = _LEGACY[d["decision"]]
                        needs = d["decision"] == "unsure"
                    if not (ret or acc or needs):
                        return self._err(400, "answer retention or access, or mark further review needed")
                    entry.update({"retention": ret, "access_decision": acc, "needs_review": needs,
                                  "answers": "separate" if split else "single",
                                  "decision": summarise(ret, acc, needs)})
                    if "description_correction" in d:
                        entry["description_correction"] = d["description_correction"] or ""
                    entry["pending"] = pending(entry)
                    entry["agrees_with_pipeline"] = _agrees(entry, row)
                    append_decision(log, entry)
                return self._json(201, entry)
            return self._err(404, "no such endpoint")

        # --------------------------------------------------------------- app
        def _app_get(self, rest: list[str], q: dict):
            if rest == ["config"]:
                return self._json(200, {"live": jobs is not None, "public_demo": public_demo,
                                        "max_upload_mb": jobs.max_upload // (1024 * 1024) if jobs else 0,
                                        "allow_remote": bool(jobs and jobs.allow_remote),
                                        "local_folders": bool(jobs and jobs.local_folders)})
            if jobs is None:
                raise KeyError("live runs are off on this server (start it with --live)")
            if rest == ["sources"]:
                return self._json(200, jobs.sources())
            if len(rest) == 3 and rest[0] == "sources" and rest[2] == "intake":
                try:
                    return self._json(200, jobs.source_intake(rest[1]))
                except JobError as e:
                    return self._err(404, str(e))
            if rest == ["profiles"]:
                return self._json(200, jobs.profiles())
            if rest == ["jobs"]:
                return self._json(200, jobs.list())
            if len(rest) >= 2 and rest[0] == "jobs":
                if len(rest) == 2:
                    return self._json(200, jobs.get(rest[1]))
                if rest[2:] == ["progress"]:
                    return self._json(200, jobs.progress(rest[1]))
                if rest[2:] == ["exports"]:
                    return self._json(200, jobs.exports(rest[1]))
            raise KeyError("/".join(rest))

        def _body(self, limit: int) -> bytes:
            try:
                n = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                raise JobError("bad Content-Length")
            if n <= 0 or n > limit:
                self._discard(n)
                raise JobError("body missing or too large")
            return self.rfile.read(n)

        def _app_post(self, rest: list[str], q: dict):
            if jobs is None:
                raise KeyError("live runs are off on this server (start it with --live)")
            if rest == ["jobs"]:
                try:
                    body = json.loads(self._body(200_000))
                except (json.JSONDecodeError, UnicodeDecodeError):
                    raise JobError("body is not JSON")
                return self._json(201, jobs.create(body))
            if len(rest) == 3 and rest[0] == "jobs" and rest[2] == "files":
                return self._json(200, jobs.add_file(rest[1], q.get("path", ""), self._body(jobs.max_upload)))
            if len(rest) == 3 and rest[0] == "jobs" and rest[2] == "start":
                return self._json(200, jobs.start(rest[1]))
            raise KeyError("/".join(rest))

        def _bundle(self, run: str, data, log, q):
            """Everything a run produced plus the current human decisions, as one zip."""
            import zipfile
            buf = io.BytesIO()
            names = []
            with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
                for name in ("triage.csv", "ranked.csv", "folders.csv", "pii_locations.csv", "run.json", "REPORT.md",
                             "semantic_layer.jsonl", "intake.json", "brief.json", "decisions.jsonl", "job.json"):
                    f = data["root"] / name
                    if f.exists():
                        z.write(f, name)
                        names.append(name)
                red = data["root"] / "redacted"
                if red.is_dir():
                    for f in sorted(red.rglob("*")):
                        if f.is_file():
                            z.write(f, f.relative_to(data["root"]).as_posix())
                z.writestr("decisions_export.csv", self._export_csv(data, log))
                names.append("decisions_export.csv")
            if jobs is not None and run.startswith(jobs.live_subdir + "/"):
                try:
                    jobs.record_export(run.split("/", 1)[1], q.get("by", ""), names)
                except OSError:
                    pass
            body = buf.getvalue()
            self.send_response(200)
            self.send_header("Content-Type", "application/zip")
            self.send_header("Content-Disposition", f'attachment; filename="{Path(run).name}_results.zip"')
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        # -------------------------------------------------------------- runs
        def _run_get(self, run: str, rest: list[str], q: dict):
            data = cache.get(run)
            log = data["root"] / "decisions.jsonl"
            if rest == ["dashboard"]:
                return self._json(200, dashboard(data, current(read_decisions(log))))
            if rest == ["bundle.zip"]:
                return self._bundle(run, data, log, q)
            if rest == ["summary"]:
                s = dict(data["meta"])
                dec = current(read_decisions(log))
                bad = []
                dec = current(read_decisions(log, bad))
                s["log_bad_lines"] = len(bad)
                dec = {u: e for u, e in dec.items() if u in data["by_uid"]}
                done = [e for e in dec.values() if not pending(e)]
                s["decided"] = len(done)
                s["pending"] = len(dec) - len(done)
                s["agreement"] = round(sum(1 for e in done if e.get("agrees_with_pipeline")) / len(done), 3) if done else None
                return self._json(200, s)
            if rest == ["folders"]:
                return self._json(200, data["folders"])
            if rest == ["decisions"]:
                return self._json(200, current(read_decisions(log)))
            if rest == ["score"]:
                return self._json(200, score_run(data, key_for(data, run, labels_dir), current(read_decisions(log))))
            if rest == ["export.csv"]:
                return self._export(data, log)
            if rest == ["files"]:
                return self._files(data, log, q, run)
            if len(rest) >= 2 and rest[0] == "files":
                uid = rest[1]
                if uid not in data["by_uid"]:
                    raise KeyError(uid)
                if len(rest) == 2:
                    hist = [e for e in read_decisions(log) if e["file_uid"] == uid]
                    sem = data["sem"].get(uid)
                    return self._json(200, {"triage": data["by_uid"][uid], "semantic": sem,
                                            "model_description": _triage.model_description(sem or {}),
                                            "model_answer": _model_answer(data["by_uid"][uid], sem or {}),
                                            "preview": self._preview(data, uid),
                                            "history": hist})
                if rest[2] == "content":
                    return self._content(data, uid)
                if rest[2] == "redacted":
                    return self._redacted(data, uid, q.get("level", "reading_room"))
            raise KeyError("/".join(rest))

        def _files(self, data, log, q, run=""):
            dec = current(read_decisions(log))
            rows = data["rows"]
            if q.get("bucket"):
                want = set(q["bucket"].split(","))
                rows = [r for r in rows if r["bucket"] in want]
            if q.get("access"):
                want = set(q["access"].split(","))
                rows = [r for r in rows if r["access"] in want]
            if q.get("folder"):
                f = q["folder"].rstrip("/")
                rows = [r for r in rows if r["folder"] == f or r["folder"].startswith(f + "/")]
            if q.get("flag"):
                rows = [r for r in rows if q["flag"] in r["flags"]]
            sem_of = lambda r: data["sem"].get(r["file_uid"]) or {}      # noqa: E731
            if q.get("q"):
                # Search what the screen shows: the model's description is the text a
                # reviewer reads, and it was not searched before (finding 09).
                needle = q["q"].lower()
                rows = [r for r in rows if needle in search_text(r, sem_of(r)).lower()]
            if q.get("band"):
                # Same membership as the dashboard's relevance chart: a file the
                # system could not assess is counted there as "unable", not by band.
                want = set(q["band"].split(","))
                rows = [r for r in rows if relevance_group(r, sem_of(r)) in want]
            if q.get("view") in VIEWS:
                keep = VIEWS[q["view"]]
                rows = [r for r in rows if keep(r, sem_of(r))]
            if q.get("category"):
                rows = [r for r in rows if q["category"] in (r.get("categories") or [])]
            if q.get("sens"):
                rows = [r for r in rows if q["sens"] in cue_categories(sem_of(r), True)]
            if q.get("cue"):
                rows = [r for r in rows if q["cue"] in cue_categories(sem_of(r), False)]
            if q.get("understood"):
                want = set(q["understood"].split(","))
                rows = [r for r in rows if (sem_of(r).get("understood") or "unknown") in want]
            if q.get("assessed"):
                want = set(q["assessed"].split(","))
                rows = [r for r in rows if model_assessment(sem_of(r)) in want]
            if q.get("raised") == "yes":
                rows = [r for r in rows if _truthy(r.get("raised_by_access"))]
            if q.get("issue"):
                try:
                    issues = score_run(data, key_for(data, run or data["root"].name, labels_dir), dec)["issues"]
                except KeyError:
                    issues = {}
                want = {i["file_uid"] for i in issues.get(q["issue"], [])}
                rows = [r for r in rows if r["file_uid"] in want]
            state = review_state(dec)
            if q.get("decided") in ("yes", "no", "pending"):
                want = {"yes": "decided", "pending": "pending", "no": None}[q["decided"]]
                rows = [r for r in rows if state.get(r["file_uid"]) == want]
            for k, i in (("retention", 0), ("access_decision", 1)):
                if q.get(k):
                    rows = [r for r in rows if r["file_uid"] in dec and axes(dec[r["file_uid"]])[i] == q[k]]
            if q.get("decision"):
                rows = [r for r in rows if r["file_uid"] in dec and dec[r["file_uid"]].get("decision") == q["decision"]]
            sort = q.get("sort", "priority")
            order = {"restricted": 0, "review": 1, "keep_with_warning": 2, "redact_then_release": 3, "unread": 4,
                     "keep_core": 5, "keep_context": 6, "low_value": 7, "exclude_duplicate": 8, "exclude_system": 9}
            if sort == "score":
                rows = sorted(rows, key=lambda r: -r["score"])
            elif sort == "path":
                rows = sorted(rows, key=lambda r: r["path"])
            else:
                rows = sorted(rows, key=lambda r: (order.get(r["bucket"], 99), -r["score"], r["path"]))
            total = len(rows)
            off, lim = int(q.get("offset", 0)), min(int(q.get("limit", 200)), 2000)
            page = []
            for r in rows[off:off + lim]:
                item = {k: r.get(k) for k in ("file_uid", "path", "folder", "title", "bucket", "access", "band",
                                              "score", "flags", "why", "pulled_in_by")}
                sem = data["sem"].get(r["file_uid"]) or {}
                item.update({"extension": sem.get("extension"), "understood": sem.get("understood"),
                             "needs": sem.get("needs"), "unable": _unable(r, sem),
                             "collecting_band": _cband(r), "raised_by_access": _truthy(r.get("raised_by_access")),
                             "assessed": model_assessment(sem),
                             "preview": self._preview(data, r["file_uid"])["available"]})
                d = dec.get(r["file_uid"])
                item["decision"] = d["decision"] if d else None
                item["review"] = state.get(r["file_uid"])
                if d:
                    item["retention"], item["access_decision"], item["needs_review"] = axes(d)
                page.append(item)
            return self._json(200, {"total": total, "offset": off, "items": page})

        def _source(self, data, uid) -> Path:
            if not data["meta"].get("root"):
                raise KeyError("run has no recorded root")
            root = Path(data["meta"]["root"])
            if not root.is_absolute():
                root = (REPO / root)
            root = root.resolve()
            p = (root / data["by_uid"][uid]["path"]).resolve()
            if root not in p.parents:
                raise KeyError("outside run root")
            return p

        def _preview(self, data, uid) -> dict:
            """Whether "Open original" can work for this file, and if not, why, so the
            screen shows the reason in place of a link that fails (finding 01). The
            format limits stay: only formats a browser shows safely are served."""
            try:
                p = self._source(data, uid)
            except KeyError:
                return {"available": False, "reason": "The original is not stored with this run."}
            ext = p.suffix.lower().lstrip(".").strip()
            if ext not in PREVIEW_EXT:
                kind = f".{ext} files" if ext else "Files without an extension"
                return {"available": False,
                        "reason": f"{kind} are not shown in the browser. Open the original from the transfer itself."}
            if not p.exists():
                return {"available": False, "reason": "The original is not available where this run is stored."}
            return {"available": True, "reason": ""}

        def _content(self, data, uid):
            p = self._source(data, uid)
            ext = p.suffix.lower().lstrip(".").strip()       # "notes.txt " is still a .txt
            if ext not in PREVIEW_EXT or not p.exists():
                return self._err(415, f"no preview for .{ext}")
            body = p.read_bytes()
            ctype = mimetypes.guess_type(p.name.strip())[0] or "application/octet-stream"
            if ext in ("txt", "md", "csv", "json", "xml", "html", "htm", "eml", "log", "tsv"):
                ctype = "text/plain; charset=utf-8"      # never render HTML from a collection
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "sandbox")
            self.end_headers()
            self.wfile.write(body)

        def _redacted(self, data, uid, level):
            if level not in ("reading_room", "open_web"):
                return self._err(400, "level must be reading_room or open_web")
            base = (data["root"] / "redacted" / level).resolve()
            p = (base / (data["by_uid"][uid]["path"] + ".txt")).resolve()
            if base not in p.parents:
                return self._err(404, "no redacted copy for this file")
            if not p.exists():
                return self._err(404, "no redacted copy for this file")
            return self._json(200, {"level": level, "text": p.read_text(encoding="utf-8")})

        def _export(self, data, log):
            body = self._export_csv(data, log).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/csv; charset=utf-8")
            self.send_header("Content-Disposition", 'attachment; filename="decisions_export.csv"')
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _export_csv(self, data, log) -> str:
            dec = current(read_decisions(log))
            buf = io.StringIO()
            cols = ["path", "bucket", "access", "band", "score", "decision", "relevance", "sensitivity",
                    "agrees_with_pipeline", "reviewer", "note", "at", "file_uid",
                    "retention", "access_decision", "review_status", "description_correction"]
            w = csv.DictWriter(buf, fieldnames=cols)
            w.writeheader()
            for r in data["rows"]:
                d = dec.get(r["file_uid"], {})
                ret, acc, _ = axes(d) if d else ("", "", False)
                w.writerow({"path": r["path"], "bucket": r["bucket"], "access": r["access"], "band": r["band"],
                            "score": r["score"], "decision": d.get("decision", ""), "relevance": d.get("relevance", ""),
                            "retention": ret, "access_decision": acc,
                            "review_status": ("pending" if pending(d) else "decided") if d else "",
                            "description_correction": d.get("description_correction", ""),
                            "sensitivity": ";".join(d.get("sensitivity") or []),
                            "agrees_with_pipeline": d.get("agrees_with_pipeline", ""),
                            "reviewer": d.get("reviewer", ""), "note": d.get("note", ""), "at": d.get("at", ""),
                            "file_uid": r["file_uid"]})
            return buf.getvalue()

    return Handler


NEED_PERSON = {"review", "restricted", "unread"}


def _truthy(v) -> bool:
    return v is True or str(v).strip().lower() in ("true", "1", "yes")


def _unable(r, s):
    # A file the model has described (images, scans) is assessed even if the
    # plain-code pass could only read its metadata. A placeholder such as
    # "No description provided." is not a description (finding 09).
    described = bool(_triage.model_description(s))
    return r["bucket"] == "unread" or (s.get("understood") in ("none", "metadata_only") and not described)


def _cband(r) -> str:
    """Collecting value. Runs made before it was separated from the review ranking have only `band`."""
    return r.get("collecting_band") or r.get("band") or "none"


def relevance_group(r, s) -> str:
    """The one place that says which relevance bar a file is counted under."""
    return "unable" if _unable(r, s) else _cband(r)


def cue_categories(s, strong: bool) -> set:
    return {c.get("category") for c in s.get("sensitivity") or []
            if isinstance(c, dict) and (c.get("strength") == "strong") == strong}


def model_assessment(s) -> str:
    """What a model contributed, shown apart from how much plain code could read:
    described | no_description | failed | not_sent."""
    m = s.get("model") or {}
    if not m:
        return "not_sent"
    if (m.get("telemetry") or {}).get("error"):
        return "failed"
    return "described" if _triage.model_description(s) else "no_description"


def _model_answer(r, s) -> dict:
    """The model's sensitivity answer as triage recorded it, or worked out for an older run."""
    if r.get("model_answer"):
        return {"state": r["model_answer"], "category": r.get("model_category") or "",
                "reason": r.get("model_reason") or ""}
    return _triage.model_answer(s)


def search_text(r, s) -> str:
    return " ".join(str(x) for x in (r["path"], r.get("title") or "", r.get("summary") or "",
                                     _triage.model_description(s),
                                     ((s.get("model") or {}).get("output") or {}).get("title") or ""))


def _strong(s):
    return [c for c in s.get("sensitivity") or [] if isinstance(c, dict) and c.get("strength") == "strong"]


def _sensitive(r, s):
    """Possible sensitivity = not open, a strong cue, or personal identifiers. Weak cues
    (a single word like 'appointment') are shown separately so the count stays meaningful."""
    return r["access"] != "open" or bool(_strong(s)) or bool((s.get("pii") or {}).get("contains_pii"))


def _attention(r, s):
    # Any suggestion that limits access needs a person to confirm it: a file suggested
    # "open with a harmful-content statement" was missing from this list (finding 05).
    return r["bucket"] in NEED_PERSON or "route_human" in (r.get("flags") or []) or r["access"] != "open"


# Named file-list views the Content review cards link to (?view=...). Same rules as dashboard().
VIEWS = {"sensitive": _sensitive, "unable": _unable, "attention": _attention,
         "relevant": lambda r, s: relevance_group(r, s) == "high"}


def dashboard(data: dict, decisions: dict) -> dict:
    """The counts behind the Content review screen. A file can count in several cards."""
    from collections import Counter
    rows, sem = data["rows"], data["sem"]

    def understood(r):
        return (sem.get(r["file_uid"]) or {}).get("understood") or "unknown"

    def unable(r):
        return _unable(r, sem.get(r["file_uid"]) or {})

    def sensitive(r):
        return _sensitive(r, sem.get(r["file_uid"]) or {})

    def attention(r):
        return _attention(r, sem.get(r["file_uid"]) or {})

    rel = Counter(relevance_group(r, sem.get(r["file_uid"]) or {}) for r in rows)
    sens, weak = Counter(), Counter()
    for r in rows:
        for c in (sem.get(r["file_uid"]) or {}).get("sensitivity") or []:
            if isinstance(c, dict):
                (sens if c.get("strength") == "strong" else weak)[c.get("category")] += 1
    cats = Counter(c for r in rows for c in (r.get("categories") or []))
    known = {r["file_uid"] for r in rows}
    decisions = {u: d for u, d in decisions.items() if u in known}
    done = {u: d for u, d in decisions.items() if not pending(d)}
    decided = Counter(d.get("decision") for d in decisions.values())
    by_ret = Counter(axes(d)[0] for d in decisions.values() if axes(d)[0])
    by_acc = Counter(axes(d)[1] for d in decisions.values() if axes(d)[1])
    agree = sum(1 for d in done.values() if d.get("agrees_with_pipeline"))
    return {
        "total": len(rows),
        "cards": {"high_relevance": rel.get("high", 0), "possible_sensitivity": sum(map(sensitive, rows)),
                  "unable_to_assess": sum(map(unable, rows)), "need_attention": sum(map(attention, rows))},
        "relevance": {k: rel.get(k, 0) for k in ("high", "mid", "low", "none", "unable")},
        "sensitivity_categories": dict(sens.most_common()),
        "weak_sensitivity_cues": dict(weak.most_common()),
        "access": dict(Counter(r["access"] for r in rows)),
        "buckets": dict(Counter(r["bucket"] for r in rows)),
        "evidence": dict(Counter(understood(r) for r in rows)),
        "model_assessment": dict(Counter(model_assessment(sem.get(r["file_uid"]) or {}) for r in rows)),
        "raised_by_access": sum(1 for r in rows if _truthy(r.get("raised_by_access"))),
        "categories": dict(cats.most_common(15)),
        # decided = retention answered and no further review asked for; pending = a review
        # was saved but is not finished; open = nothing saved. The three add up to total.
        "review": {"decided": len(done), "pending": len(decisions) - len(done),
                   "open": len(rows) - len(decisions), "by_decision": dict(decided),
                   "by_retention": dict(by_ret), "by_access_decision": dict(by_acc),
                   "agree_with_pipeline": agree, "disagree_with_pipeline": len(done) - agree},
        "brief": (data["meta"].get("brief") or {}),
        "models": data["meta"].get("models"), "model_calls": data["meta"].get("model_calls"),
        "seconds": data["meta"].get("total_seconds"),
    }


def _agrees(entry: dict, row: dict) -> bool:
    """Does the review agree with the suggested outcome? An access suggestion is compared
    with the access answer and a retention suggestion with the retention answer, so
    "exclude" plus "redact" on a system file still agrees about the exclusion."""
    ret, acc, _ = axes(entry)
    expect = {"restricted": "restrict", "keep_with_warning": "warn", "redact_then_release": "redact",
              "keep_core": "keep", "keep_context": "keep_context", "low_value": "leave",
              "exclude_duplicate": "exclude", "exclude_system": "exclude"}.get(row["bucket"])
    if expect in ("restrict", "warn", "redact"):
        return acc == expect
    if ret == "keep_context" and row["bucket"] == "keep_core":
        return True
    return bool(expect) and ret == expect


def score_run(data: dict, key_file: Path, decisions: dict) -> dict:
    """Pipeline vs answer key (same rules as eval_triage.py), plus reviewer decisions vs the key.

    Issues come back with file_uid so the workbench can jump to the file."""
    if not key_file.exists():
        raise KeyError(f"no answer key for this run ({key_file.parent.name})")
    labels = [json.loads(l) for l in open(key_file, encoding="utf-8") if l.strip()]
    run = {}
    for r in data["rows"]:
        why = r.get("access_why")
        run[r["path"]] = {**r, "access_why": "; ".join(map(str, why)) if isinstance(why, list) else str(why or "")}
    m = eval_triage.score(run, labels)
    uid = {r["path"]: r["file_uid"] for r in data["rows"]}
    m["issues"] = {k: [{"file_uid": uid.get(it[0]), "path": it[0], "detail": " | ".join(map(str, it[1:]))}
                       for it in v] for k, v in m["issues"].items()}
    # Where labelled-sensitive files show on the review screen. Being routed to a
    # person, being visible on a card and getting the right access level are three
    # different questions; one "46/46" figure had been read as all three (finding 05).
    by_path = {r["path"]: r for r in data["rows"]}
    vis = {"sensitive_not_on_sensitivity_card": [], "sensitive_not_in_need_attention": [],
           "restrict_expected_not_in_need_attention": []}
    n_sens = n_restrict = 0
    for lab in labels:
        if "::" in lab["path"]:
            continue
        key = eval_triage.label_key(lab["path"])
        r = by_path.get(key)
        if r is None:
            continue
        s = data["sem"].get(r["file_uid"]) or {}
        item = {"file_uid": r["file_uid"], "path": key, "detail": f"{r['access']} | {r['bucket']}"}
        if [x for x in (lab.get("sensitivity") or []) if x and x != "none"]:
            n_sens += 1
            if not _sensitive(r, s):
                vis["sensitive_not_on_sensitivity_card"].append(item)
            if not _attention(r, s):
                vis["sensitive_not_in_need_attention"].append(item)
        if lab["expected_action"] == "restrict_sensitive":
            n_restrict += 1              # files in the run only; a missing file cannot be on a card
            if not _attention(r, s):
                vis["restrict_expected_not_in_need_attention"].append(item)
    m["issues"].update(vis)
    m["groups"] = score_groups(m, n_sens, n_restrict)
    rev = eval_triage.score_reviewers(labels, decisions)
    m["reviewers"] = rev
    return m


def score_groups(m: dict, n_sens: int, n_restrict: int) -> list[dict]:
    """The scorecard as the screen shows it: three questions kept apart, each row linked
    to the files behind it. A measure with nothing to measure reads "Not applicable"."""
    na = "Not applicable"

    def frac(hit, of):
        return f"{hit} of {of} ({hit / of:.0%})" if of else na

    def row(label, value, issue=None, note=""):
        n = len(m["issues"].get(issue, [])) if issue else 0
        value = na if value == "n/a" else value
        return {"label": label, "value": value, "issue": issue if n else None, "issue_count": n, "note": note}

    iss = m["issues"]
    exp, hit, sug = m["restrict_expected"], m["restrict_hit"], m["restrict_suggested"]
    wexp, whit = m["warning_expected"], m["warning_hit"]
    return [
        {"title": "Routing", "question": "Did a file the key calls sensitive reach a person?", "rows": [
            row("Sensitive files sent to a person", frac(n_sens - len(iss["sensitive_not_routed"]), n_sens),
                "sensitive_not_routed", "Any suggestion other than open access, or a review bucket, counts."),
            row("Files the key says a person must review", m["route_human_recall"])]},
        {"title": "Visibility", "question": "Does it show where a reviewer looks?", "rows": [
            row("Sensitive files on the Possible sensitivity card",
                frac(n_sens - len(iss["sensitive_not_on_sensitivity_card"]), n_sens), "sensitive_not_on_sensitivity_card"),
            row("Sensitive files in Need attention",
                frac(n_sens - len(iss["sensitive_not_in_need_attention"]), n_sens), "sensitive_not_in_need_attention"),
            row("Files needing restriction in Need attention",
                frac(n_restrict - len(iss["restrict_expected_not_in_need_attention"]), n_restrict),
                "restrict_expected_not_in_need_attention")]},
        {"title": "Access", "question": "Was the right access level suggested?", "rows": [
            row("Restriction suggested where the key requires it", frac(hit, exp), "missed_restrict"),
            row("Restriction suggestions the key agrees with", frac(hit, sug), "restrict_not_expected"),
            row("Harmful-content statement suggested where the key expects one", frac(whit, wexp), "warning_missed"),
            row("Lookalikes restricted or given a statement", m["lookalike_false_positives"], "lookalike_false_positive")]},
        {"title": "Selection", "question": "Was anything worth keeping set aside?", "rows": [
            row("High-relevance files not kept", str(m["lost_high_relevance"]), "lost"),
            row("Files wrongly excluded", str(m["wrongly_excluded"]), "wrongly_excluded"),
            row("Labelled files missing from the run", str(m["unmatched"]), "unmatched")]},
    ]


def key_for(data: dict, run: str, labels_dir: Path) -> Path:
    """Answer key for a run: by the brief's accession id (runs/acc003 -> ACC-SYN-2026-003),
    then by the run folder name (review R19)."""
    ids = [(data["meta"].get("brief") or {}).get("id"), Path(run).name]
    for i in ids:
        if i and Path(i).name == i and (labels_dir / i / "ground_truth.jsonl").exists():
            return labels_dir / i / "ground_truth.jsonl"
    return labels_dir / Path(run).name / "ground_truth.jsonl"


LOOPBACK = {"127.0.0.1", "::1", "localhost"}


def serve(runs: Path, port: int, host: str = "127.0.0.1", labels: Path = LABELS,
          jobs: "JobManager | None" = None, public_demo: bool = False) -> ThreadingHTTPServer:
    # Review data can include restricted files; the server is reached through an SSH
    # tunnel or a sign-in proxy. An empty host would listen on every interface (review R4).
    # Only a public demo (sample sources and visitors' own uploads, nothing else) may
    # listen on a non-loopback address, e.g. inside a container behind a web front end.
    if host not in LOOPBACK and not public_demo:
        raise ValueError(f"review server binds to loopback only, not {host!r} (non-loopback needs --public-demo)")
    return ThreadingHTTPServer((host, port), make_handler(RunCache(runs), labels, jobs, public_demo))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", default="runs")
    ap.add_argument("--port", type=int, default=8901)
    ap.add_argument("--labels", default=str(LABELS), help="folder of <run>/ground_truth.jsonl answer keys")
    ap.add_argument("--live", action="store_true", help="let the web app start pipeline runs (web/app/)")
    ap.add_argument("--sources", default=None, help="data-source allowlist (default config/sources.json)")
    ap.add_argument("--public-demo", action="store_true",
                    help="show only demo sources; required to listen on a non-loopback host")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--allow-remote", action="store_true", help="allow remote model profiles (e.g. lumen) in the app")
    ap.add_argument("--max-upload-mb", type=int, default=500)
    ap.add_argument("--local-folders", action="store_true",
                    help="desktop mode: allow runs on any folder of this computer (loopback host only)")
    args = ap.parse_args()
    jm = None
    if args.live:
        jm = JobManager(Path(args.runs), Path(args.sources) if args.sources else None,
                        public_demo=args.public_demo, allow_remote=args.allow_remote,
                        max_upload_mb=args.max_upload_mb,
                        local_folders=args.local_folders and args.host in LOOPBACK)
    httpd = serve(Path(args.runs), args.port, host=args.host, labels=Path(args.labels), jobs=jm,
                  public_demo=args.public_demo)
    print(f"review server on http://{args.host}:{args.port}/app/  (runs: {args.runs}; live runs "
          f"{'on' if jm else 'off'}{'; public demo' if args.public_demo else ''})")
    httpd.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
