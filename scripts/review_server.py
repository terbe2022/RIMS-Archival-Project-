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

_spec = importlib.util.spec_from_file_location("eval_triage", REPO / "scripts" / "eval_triage.py")
eval_triage = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(eval_triage)

DECISIONS = {"keep", "keep_context", "restrict", "warn", "redact", "leave", "exclude", "unsure"}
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


def validate(d, known: dict) -> str | None:
    if not isinstance(d, dict):
        return "body must be a JSON object"
    for k in ("file_uid", "decision", "relevance", "note", "reviewer", "ui"):
        if k in d and d[k] is not None and not isinstance(d[k], str):
            return f"{k} must be a string"
    if "sensitivity" in d and d["sensitivity"] is not None and \
            not (isinstance(d["sensitivity"], list) and all(isinstance(x, str) for x in d["sensitivity"])):
        return "sensitivity must be a list of strings"
    if d.get("file_uid") not in known:
        return "unknown file_uid"
    if d.get("decision") not in DECISIONS:
        return f"decision must be one of {sorted(DECISIONS)}"
    if (d.get("relevance") or "") not in RELEVANCE:
        return f"relevance must be one of {sorted(RELEVANCE - {''})}"
    for s in d.get("sensitivity") or []:
        if s not in SENSITIVITY:
            return f"unknown sensitivity {s!r}"
    if len(str(d.get("note") or "")) > 2000:
        return "note longer than 2000 characters"
    return None


def make_handler(cache: RunCache, labels_dir: Path = LABELS):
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
            self.end_headers()
            self.wfile.write(body)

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
                if len(parts) >= 4 and parts[1] == "runs":
                    return self._run_get(parts[2], parts[3:], q)
            except KeyError as e:
                return self._err(404, f"not found: {e}")
            return self._err(404, "no such endpoint")

        def do_POST(self):
            parts = [unquote(p) for p in urlparse(self.path).path.strip("/").split("/") if p]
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
                    return self._err(400, "body missing or too large")
                try:
                    d = json.loads(self.rfile.read(n))
                except (json.JSONDecodeError, UnicodeDecodeError):
                    return self._err(400, "body is not JSON")
                err = validate(d, data["by_uid"])
                if err:
                    return self._err(400, err)
                row = data["by_uid"][d["file_uid"]]
                entry = {"file_uid": d["file_uid"], "path": row["path"], "decision": d["decision"],
                         "relevance": d.get("relevance") or "", "sensitivity": list(d.get("sensitivity") or []),
                         "note": d.get("note") or "", "reviewer": str(d.get("reviewer") or "")[:60],
                         "ui": str(d.get("ui") or "")[:20],
                         "pipeline_bucket": row["bucket"], "pipeline_access": row["access"],
                         "agrees_with_pipeline": _agrees(d["decision"], row),
                         "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
                log = data["root"] / "decisions.jsonl"
                with _lock:
                    prior = current(read_decisions(log)).get(d["file_uid"])
                    entry["supersedes"] = prior["at"] if prior else None
                    # A screen without the label controls does not send relevance or
                    # sensitivity; keep the earlier labels rather than blanking them (R13).
                    for k in ("relevance", "sensitivity"):
                        if k not in d and prior:
                            entry[k] = prior.get(k, entry[k])
                    append_decision(log, entry)
                return self._json(201, entry)
            return self._err(404, "no such endpoint")

        # -------------------------------------------------------------- runs
        def _run_get(self, run: str, rest: list[str], q: dict):
            data = cache.get(run)
            log = data["root"] / "decisions.jsonl"
            if rest == ["summary"]:
                s = dict(data["meta"])
                dec = current(read_decisions(log))
                bad = []
                dec = current(read_decisions(log, bad))
                s["log_bad_lines"] = len(bad)
                s["decided"] = len(dec)
                s["agreement"] = round(sum(1 for e in dec.values() if e.get("agrees_with_pipeline")) / len(dec), 3) if dec else None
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
                return self._files(data, log, q)
            if len(rest) >= 2 and rest[0] == "files":
                uid = rest[1]
                if uid not in data["by_uid"]:
                    raise KeyError(uid)
                if len(rest) == 2:
                    hist = [e for e in read_decisions(log) if e["file_uid"] == uid]
                    return self._json(200, {"triage": data["by_uid"][uid], "semantic": data["sem"].get(uid),
                                            "history": hist})
                if rest[2] == "content":
                    return self._content(data, uid)
                if rest[2] == "redacted":
                    return self._redacted(data, uid, q.get("level", "reading_room"))
            raise KeyError("/".join(rest))

        def _files(self, data, log, q):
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
            if q.get("q"):
                needle = q["q"].lower()
                rows = [r for r in rows if needle in (r["path"] + " " + r.get("title", "") + " "
                                                      + r.get("summary", "")).lower()]
            if q.get("decided") in ("yes", "no"):
                rows = [r for r in rows if (r["file_uid"] in dec) == (q["decided"] == "yes")]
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
                             "needs": sem.get("needs")})
                d = dec.get(r["file_uid"])
                item["decision"] = d["decision"] if d else None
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
            dec = current(read_decisions(log))
            buf = io.StringIO()
            cols = ["path", "bucket", "access", "band", "score", "decision", "relevance", "sensitivity",
                    "agrees_with_pipeline", "reviewer", "note", "at", "file_uid"]
            w = csv.DictWriter(buf, fieldnames=cols)
            w.writeheader()
            for r in data["rows"]:
                d = dec.get(r["file_uid"], {})
                w.writerow({"path": r["path"], "bucket": r["bucket"], "access": r["access"], "band": r["band"],
                            "score": r["score"], "decision": d.get("decision", ""), "relevance": d.get("relevance", ""),
                            "sensitivity": ";".join(d.get("sensitivity") or []),
                            "agrees_with_pipeline": d.get("agrees_with_pipeline", ""),
                            "reviewer": d.get("reviewer", ""), "note": d.get("note", ""), "at": d.get("at", ""),
                            "file_uid": r["file_uid"]})
            body = buf.getvalue().encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/csv; charset=utf-8")
            self.send_header("Content-Disposition", 'attachment; filename="decisions_export.csv"')
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    return Handler


def _agrees(decision: str, row: dict) -> bool:
    expect = {"restricted": "restrict", "keep_with_warning": "warn", "redact_then_release": "redact",
              "keep_core": "keep", "keep_context": "keep_context", "low_value": "leave",
              "exclude_duplicate": "exclude", "exclude_system": "exclude"}.get(row["bucket"])
    if decision == "keep_context" and row["bucket"] == "keep_core":
        return True
    return expect == decision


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
    rev = eval_triage.score_reviewers(labels, decisions)
    m["reviewers"] = rev
    return m


def key_for(data: dict, run: str, labels_dir: Path) -> Path:
    """Answer key for a run: by the brief's accession id (runs/acc003 -> ACC-SYN-2026-003),
    then by the run folder name (review R19)."""
    ids = [(data["meta"].get("brief") or {}).get("id"), Path(run).name]
    for i in ids:
        if i and Path(i).name == i and (labels_dir / i / "ground_truth.jsonl").exists():
            return labels_dir / i / "ground_truth.jsonl"
    return labels_dir / Path(run).name / "ground_truth.jsonl"


LOOPBACK = {"127.0.0.1", "::1", "localhost"}


def serve(runs: Path, port: int, host: str = "127.0.0.1", labels: Path = LABELS) -> ThreadingHTTPServer:
    # Review data can include restricted files; the server is reached through an SSH
    # tunnel only. An empty host would listen on every interface (review R4).
    if host not in LOOPBACK:
        raise ValueError(f"review server binds to loopback only, not {host!r}")
    return ThreadingHTTPServer((host, port), make_handler(RunCache(runs), labels))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", default="runs")
    ap.add_argument("--port", type=int, default=8901)
    ap.add_argument("--labels", default=str(LABELS), help="folder of <run>/ground_truth.jsonl answer keys")
    args = ap.parse_args()
    httpd = serve(Path(args.runs), args.port, labels=Path(args.labels))
    print(f"review server on http://127.0.0.1:{args.port}/review/workbench.html  (runs: {args.runs})")
    httpd.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
