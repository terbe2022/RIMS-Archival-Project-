"""
jobs.py — run the triage pipeline from the web app.

A job is one intake plus one source of files. It ends as an ordinary run folder
(triage.csv, run.json, semantic_layer.jsonl ...) that the review screens already
read, so nothing downstream knows or cares whether a run came from the command
line or the browser.

    runs/<live>/<job_id>/            the run folder (review screens list it)
        job.json                     status, source, profile, timings, return code
        intake.json                  what the person typed, as submitted
        brief.json                   the brief the pipeline actually ran with
        progress.log                 the pipeline's own stdout/stderr, streamed
        exports.jsonl                one line per export bundle downloaded
    runs/_uploads/<job_id>/          uploaded files, when the source is an upload

Sources
-------
Files come from exactly one of:
  * upload  — files or a .zip sent from the browser (size-capped)
  * source  — a folder named in config/sources.json; the person can pick a
              sub-folder but never a path outside it. A Box Drive sync folder or
              a mounted share is just a folder here.
Nothing else is reachable: the browser never sends a raw server path.

One job runs at a time; others wait in order. The pipeline is the unmodified
scripts/run_triage.py in a subprocess, so a crash in a run cannot take the web
server down with it.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

REPO = Path(__file__).resolve().parents[2]
RUN_TRIAGE = REPO / "scripts" / "run_triage.py"
PROFILES = REPO / "config" / "model_profiles.json"

# Lines run_triage.py prints as it finishes each stage -> (key, label shown in the app)
STAGES = [
    ("crawl", "Ingest: list and fingerprint every file"),
    ("reduce", "Duplicates and near-duplicates"),
    ("peek", "Read each file with plain code"),
    ("model", "Model pass on files that need judgment"),
    ("triage", "Relevance, sensitivity and access"),
    ("redact", "Redacted copies"),
    ("wrote", "Write results"),
]
_STAGE_RE = re.compile(r"^\s+\d\s+(crawl|reduce|peek|model|triage|redact|wrote)\b\s*(.*)$")

INTAKE_TEXT = ("title", "accession_id", "record_series", "date_received", "start_year", "end_year",
               "archivist", "source_location", "creator", "creator_role", "other_notes", "functions",
               "website", "subjects", "vocabulary", "other_context", "priorities", "out_of_scope",
               "appraisal_questions", "policy_reference", "restriction_status", "restriction_details",
               "question")
PURPOSES = ("archival_accession", "research_question", "departure_handoff", "records_request",
            "sensitive_data_screen", "retention_review", "corpus_building")


class JobError(ValueError):
    """A request the job manager refuses; the message is safe to show the person."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _safe_rel(rel: str) -> PurePosixPath:
    """A relative path from the browser, refused if it could leave its folder."""
    rel = (rel or "").replace("\\", "/")
    p = PurePosixPath(rel)
    if not rel or rel.startswith("/") or any(part in ("", ".", "..") for part in rel.split("/")) \
            or ":" in p.parts[0] or any(ord(c) < 32 or ord(c) == 127 for c in rel):
        raise JobError(f"unsafe path {rel!r}")
    return p


def intake_to_brief(intake: dict, job_id: str, purpose: str, profile: str) -> dict:
    """The V4 intake form, as a brief run_triage.py reads (brief.load merges it over the preset)."""
    g = {k: str(intake.get(k) or "").strip() for k in INTAKE_TEXT}
    years = "-".join(y for y in (g["start_year"], g["end_year"]) if y)
    about = " ".join(x for x in (
        g["source_location"] and f"Source: {g['source_location']}.",
        g["creator"] and f"Creator: {g['creator']}.",
        g["creator_role"] and f"Role: {g['creator_role']}.",
        g["functions"] and f"Functions: {g['functions']}",
        g["subjects"] and f"Subjects: {g['subjects']}.",
        years and f"Years: {years}.",
        g["vocabulary"] and f"Vocabulary: {g['vocabulary']}",
        g["other_notes"], g["other_context"]) if x)
    protect = " ".join(x for x in (g["restriction_details"],) if x)
    # The status answer travels with the run even when no details were typed: "Known
    # restrictions" with an empty details box used to vanish, and the run then read as
    # if nobody had said anything about access. It is recorded, not turned into a rule.
    notes = "submitted through the web app"
    if g["restriction_status"]:
        notes += f". Restriction status given at intake: {g['restriction_status']}" + \
                 ("" if g["restriction_details"] else " (no details given)")
    return {
        "id": g["accession_id"] or job_id,
        "purpose": purpose,
        "title": g["title"] or g["accession_id"] or job_id,
        "question": g["question"] or g["appraisal_questions"],
        "about": about,
        "owner": g["creator"],
        "keep": g["priorities"],
        "drop": g["out_of_scope"],
        "protect": protect,
        "model_profile": profile,
        "restriction_status": g["restriction_status"],
        "notes": notes,
    }


class JobManager:
    def __init__(self, runs_dir: Path, sources_file: Path | None = None, *, public_demo: bool = False,
                 allow_remote: bool = False, max_upload_mb: int = 500, python: str | None = None,
                 live_subdir: str = "live", local_folders: bool = False):
        self.runs = Path(runs_dir)
        self.live = self.runs / live_subdir
        self.uploads = self.runs / "_uploads"
        self.live.mkdir(parents=True, exist_ok=True)
        self.uploads.mkdir(parents=True, exist_ok=True)
        self.sources_file = Path(sources_file) if sources_file else REPO / "config" / "sources.json"
        self.public_demo = public_demo
        self.allow_remote = allow_remote
        self.max_upload = max_upload_mb * 1024 * 1024
        self.python = python or sys.executable
        self.live_subdir = live_subdir
        # Desktop mode: the person running the app may point it at any folder on
        # their own computer. Never on a shared or public server.
        self.local_folders = bool(local_folders) and not public_demo
        self._lock = threading.Lock()
        self._upload_locks: dict[str, threading.Lock] = {}
        self._queue: list[str] = []
        self._wake = threading.Event()
        self._recover()
        threading.Thread(target=self._worker, daemon=True, name="triage-jobs").start()

    # ------------------------------------------------------------ catalogue
    def sources(self) -> list[dict]:
        if not self.sources_file.exists():
            return []
        doc = json.loads(self.sources_file.read_text(encoding="utf-8"))
        out = []
        for s in doc.get("sources", []):
            if self.public_demo and not s.get("demo"):
                continue
            root = self._source_root(s)
            out.append({"name": s["name"], "label": s.get("label", s["name"]), "demo": bool(s.get("demo")),
                        "description": s.get("description", ""), "available": root.is_dir(),
                        "has_intake": bool(s.get("intake"))})
        return out

    def _source(self, name: str) -> dict:
        doc = json.loads(self.sources_file.read_text(encoding="utf-8")) if self.sources_file.exists() else {}
        for s in doc.get("sources", []):
            if s["name"] == name and (s.get("demo") or not self.public_demo):
                return s
        raise JobError(f"unknown source {name!r}")

    @staticmethod
    def _source_root(s: dict) -> Path:
        p = Path(s["path"]).expanduser()
        return (p if p.is_absolute() else REPO / p).resolve()

    def source_intake(self, name: str) -> dict:
        """The sample intake that ships with a demo source, mapped to the V4 form fields."""
        s = self._source(name)
        if not s.get("intake"):
            return {}
        f = json.loads((REPO / s["intake"]).read_text(encoding="utf-8"))
        return {"title": f.get("name", ""), "accession_id": f.get("accession", ""),
                "source_location": f.get("source", ""), "creator": f.get("owner", ""),
                "creator_role": f.get("role", ""), "functions": f.get("research", ""),
                "other_context": " ".join(x for x in (f.get("scope", ""), f.get("bio", "")) if x),
                "priorities": f.get("valuable", ""), "out_of_scope": f.get("exclude", ""),
                "restriction_status": "Known restrictions" if f.get("access") else "Unknown — not checked",
                "restriction_details": f.get("access", "")}

    def profiles(self) -> list[dict]:
        doc = json.loads(PROFILES.read_text(encoding="utf-8"))
        out = []
        for name, p in doc.items():
            if name.startswith("_") or not isinstance(p, dict):
                continue
            remote = bool(p.get("remote"))
            out.append({"name": name, "remote": remote, "roles": sorted((p.get("roles") or {}).keys()),
                        "allowed": (not remote) or self.allow_remote,
                        "note": p.get("_note", "")})
        return out

    # ------------------------------------------------------------------ jobs
    def create(self, body: dict) -> dict:
        intake = body.get("intake") or {}
        if not isinstance(intake, dict):
            raise JobError("intake must be an object")
        purpose = body.get("purpose") or "archival_accession"
        if purpose not in PURPOSES:
            raise JobError(f"unknown purpose {purpose!r}")
        profile = body.get("model_profile") or "offline"
        prof = {p["name"]: p for p in self.profiles()}.get(profile)
        if not prof:
            raise JobError(f"unknown model profile {profile!r}")
        if not prof["allowed"]:
            raise JobError(f"model profile {profile!r} calls a remote service, which this server does not allow")
        src = body.get("source") or {}
        kind = src.get("kind")
        job_id = datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
        job = {"id": job_id, "run": f"{self.live_subdir}/{job_id}", "status": "draft", "created_at": _now(),
               "purpose": purpose, "model_profile": profile, "source": {"kind": kind},
               "model_scope": "all" if body.get("model_scope") == "all" else "uncertain",
               "files_received": 0, "bytes_received": 0, "stages": {}, "returncode": None,
               "submitted_by": str(body.get("submitted_by") or "")[:60]}
        if kind == "source":
            s = self._source(str(src.get("name") or ""))
            root = self._source_root(s)
            sub = str(src.get("subpath") or "").strip()
            if sub:
                root = (root / _safe_rel(sub)).resolve()
                if self._source_root(s) not in root.parents and root != self._source_root(s):
                    raise JobError("sub-folder is outside the source")
            if not root.is_dir():
                raise JobError("that folder is not available on this server")
            job["source"] = {"kind": "source", "name": s["name"], "subpath": sub, "label": s.get("label", s["name"]),
                             "exclude_glob": list(s.get("exclude_glob") or []), "no_path_cues": bool(s.get("no_path_cues"))}
            job["root"] = str(root)
        elif kind == "folder":
            if not self.local_folders:
                raise JobError("folder paths are only accepted by the desktop app")
            root = Path(str(src.get("path") or "").strip().strip('"')).expanduser()
            if not root.is_absolute() or not root.is_dir():
                raise JobError("that folder does not exist on this computer")
            root = root.resolve()
            job["source"] = {"kind": "folder", "path": str(root), "label": root.name or str(root)}
            job["root"] = str(root)
        elif kind == "upload":
            job["root"] = str(self.uploads / job_id)
            Path(job["root"]).mkdir(parents=True)
        else:
            raise JobError("source.kind must be 'upload', 'source' or 'folder'")
        out = self.live / job_id
        out.mkdir(parents=True)
        (out / "intake.json").write_text(json.dumps(intake, indent=2), encoding="utf-8")
        brief = intake_to_brief(intake, job_id, purpose, profile)
        (out / "brief.json").write_text(json.dumps(brief, indent=2), encoding="utf-8")
        self._save(job)
        return job

    def add_file(self, job_id: str, rel: str, data: bytes) -> dict:
        import io
        return self.add_stream(job_id, rel, io.BytesIO(data), len(data))

    def add_stream(self, job_id: str, rel: str, src, length: int) -> dict:
        """Add one uploaded file (or the members of one zip) to a draft job.

        `src` is read in pieces and written straight to disk, so an upload is never
        held whole in memory. Uploads to one job run one at a time: the size check
        and the count that follows it cannot be overtaken by a second upload.
        """
        self.get(job_id)                                   # unknown job: KeyError before any lock is made
        with self._lock:
            gate = self._upload_locks.setdefault(job_id, threading.Lock())
        with gate:
            job = self.get(job_id)
            if job["source"]["kind"] != "upload" or job["status"] != "draft":
                raise JobError("files can only be added to a draft upload job")
            if job["bytes_received"] + length > self.max_upload:
                raise JobError(f"upload limit is {self.max_upload // (1024 * 1024)} MB per job")
            root = Path(job["root"])
            p = _safe_rel(rel)
            self.uploads.mkdir(parents=True, exist_ok=True)
            tmp = self.uploads / f".incoming-{job_id}-{uuid.uuid4().hex[:8]}"
            try:
                got = 0
                with open(tmp, "wb") as fh:
                    while got < length:
                        chunk = src.read(min(65536, length - got))
                        if not chunk:
                            break
                        fh.write(chunk)
                        got += len(chunk)
                if got != length:
                    raise JobError("the upload ended early")
                if p.suffix.lower() == ".zip":
                    try:
                        n, size = self._unzip(tmp, root, self.max_upload - job["bytes_received"])
                    except zipfile.BadZipFile:
                        raise JobError("that zip file cannot be read")
                else:
                    dest = root.joinpath(*p.parts)
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    os.replace(tmp, dest)
                    n, size = 1, length
            finally:
                tmp.unlink(missing_ok=True)
            with self._lock:
                job = self.get(job_id)
                job["files_received"] += n
                job["bytes_received"] += size
                self._save(job)
            return job

    @staticmethod
    def _unzip(data, root: Path, budget: int) -> tuple[int, int]:
        """`data` is the zip's bytes or the path of the zip on disk.

        All or nothing: every member name is checked before anything is written, and
        the members are unpacked beside the job's folder and moved in only when all of
        them came out whole. A refused or damaged zip leaves no file behind."""
        import io
        n = size = 0
        stage = root.parent / f".unzip-{uuid.uuid4().hex[:8]}"
        try:
            with zipfile.ZipFile(io.BytesIO(data) if isinstance(data, (bytes, bytearray)) else data) as z:
                members = [m for m in z.infolist() if not m.is_dir()]
                if sum(m.file_size for m in members) > budget:
                    raise JobError("the zip expands past the upload limit")
                plan = [(m, p) for m, p in ((m, _safe_rel(m.filename)) for m in members) if p.parts[0] != "__MACOSX"]
                if not plan:
                    raise JobError("that zip file holds no files")
                for m, p in plan:
                    dest = stage.joinpath(*p.parts)
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    with z.open(m) as src, open(dest, "wb") as fh:
                        shutil.copyfileobj(src, fh)
            for m, p in plan:
                dest = root.joinpath(*p.parts)
                dest.parent.mkdir(parents=True, exist_ok=True)
                os.replace(stage.joinpath(*p.parts), dest)
                n += 1
                size += m.file_size
        finally:
            shutil.rmtree(stage, ignore_errors=True)
        return n, size

    DRAFT_KEPT_HOURS = 24

    def discard(self, job_id: str) -> None:
        """Remove an intake that was never started, with anything uploaded to it.
        A job that was queued or ran is a record of work and stays."""
        self.get(job_id)
        with self._lock:
            gate = self._upload_locks.setdefault(job_id, threading.Lock())
        with gate:
            with self._lock:
                job = self.get(job_id)
                if job["status"] != "draft":
                    raise JobError("only an intake that was never started can be deleted")
                shutil.rmtree(self.live / job_id, ignore_errors=True)
                if job["source"]["kind"] == "upload":
                    shutil.rmtree(self.uploads / job_id, ignore_errors=True)
                self._upload_locks.pop(job_id, None)

    def _stale(self, job: dict) -> bool:
        """An upload intake with no file in it a day after it was made: an upload that
        failed or was refused and never retried. It holds nothing to lose."""
        if job.get("status") != "draft" or (job.get("source") or {}).get("kind") != "upload" \
                or job.get("files_received"):
            return False
        try:
            made = datetime.fromisoformat(job["created_at"])
        except (KeyError, ValueError):
            return False
        return (datetime.now(timezone.utc) - made).total_seconds() > self.DRAFT_KEPT_HOURS * 3600

    def start(self, job_id: str) -> dict:
        with self._lock:
            job = self.get(job_id)
            if job["status"] != "draft":
                raise JobError(f"job is {job['status']}, not a draft")
            if job["source"]["kind"] == "upload" and job["files_received"] == 0:
                raise JobError("add files before starting")
            job["status"] = "queued"
            job["queued_at"] = _now()
            self._save(job)
            self._queue.append(job_id)
        self._wake.set()
        return job

    def get(self, job_id: str) -> dict:
        if not re.fullmatch(r"[0-9A-Za-z-]{6,40}", job_id or ""):
            raise KeyError(job_id)
        f = self.live / job_id / "job.json"
        if not f.exists():
            raise KeyError(job_id)
        job = json.loads(f.read_text(encoding="utf-8"))
        if job["status"] == "queued":
            job["queue_position"] = self._queue.index(job_id) + 1 if job_id in self._queue else None
        return job

    def list(self) -> list[dict]:
        out = []
        for f in sorted(self.live.glob("*/job.json"), reverse=True):
            try:
                j = json.loads(f.read_text(encoding="utf-8"))
                intake = json.loads((f.parent / "intake.json").read_text(encoding="utf-8"))
                j["title"] = intake.get("title") or intake.get("accession_id") or j["id"]
            except (OSError, ValueError):
                continue
            if self._stale(j):
                try:
                    self.discard(j["id"])
                except (KeyError, JobError, OSError):
                    pass
                continue
            out.append(j)
        return out

    def progress(self, job_id: str, tail: int = 40) -> dict:
        job = self.get(job_id)
        log = self.live / job_id / "progress.log"
        lines = log.read_text(encoding="utf-8", errors="replace").splitlines() if log.exists() else []
        return {"job": job, "stages": [{"key": k, "label": lbl, **job["stages"].get(k, {})} for k, lbl in STAGES],
                "log_tail": lines[-tail:]}

    def record_export(self, job_id: str, who: str, files: list[str]) -> None:
        with open(self.live / job_id / "exports.jsonl", "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"at": _now(), "by": who[:60], "files": files}) + "\n")

    def exports(self, job_id: str) -> list[dict]:
        f = self.live / job_id / "exports.jsonl"
        return [json.loads(l) for l in open(f, encoding="utf-8") if l.strip()] if f.exists() else []

    # ---------------------------------------------------------------- worker
    def _save(self, job: dict) -> None:
        job = {k: v for k, v in job.items() if k != "queue_position"}
        f = self.live / job["id"] / "job.json"
        tmp = f.with_suffix(".tmp")
        tmp.write_text(json.dumps(job, indent=2), encoding="utf-8")
        tmp.replace(f)

    def _recover(self) -> None:
        """After a restart: re-queue queued jobs; a job that was running cannot be resumed."""
        for f in sorted(self.live.glob("*/job.json")):
            j = json.loads(f.read_text(encoding="utf-8"))
            if j["status"] == "running":
                j["status"], j["error"] = "failed", "server restarted while the job was running; start a new job"
                self._save(j)
            elif j["status"] == "queued":
                self._queue.append(j["id"])

    def _worker(self) -> None:
        while True:
            self._wake.wait(timeout=5)
            self._wake.clear()
            while True:
                with self._lock:
                    job_id = self._queue.pop(0) if self._queue else None
                if not job_id:
                    break
                try:
                    self._run(job_id)
                except Exception as e:  # never let one job stop the worker
                    with self._lock:
                        j = self.get(job_id)
                        j["status"], j["error"] = "failed", f"{type(e).__name__}: {e}"
                        self._save(j)

    def command(self, job: dict) -> list[str]:
        out = self.live / job["id"]
        cmd = [self.python, "-u", str(RUN_TRIAGE), "--brief", str(out / "brief.json"), "--root", job["root"],
               "--out", str(out), "--model-profile", job["model_profile"]]
        if job.get("model_scope") == "all":
            # Every file that needs a model (images, scans, unclear text) goes to it,
            # not only the default uncertain share. Right for image collections.
            cmd += ["--model-budget", "1.0"]
        prof = {p["name"]: p for p in self.profiles()}[job["model_profile"]]
        if prof["remote"] and self.allow_remote:
            cmd.append("--allow-remote")
        for g in job["source"].get("exclude_glob") or []:
            cmd += ["--exclude-glob", g]
        if job["source"].get("no_path_cues"):
            cmd.append("--no-path-cues")
        return cmd

    def _run(self, job_id: str) -> None:
        with self._lock:
            job = self.get(job_id)
            job["status"], job["started_at"] = "running", _now()
            self._save(job)
        out = self.live / job_id
        t0 = time.time()
        with open(out / "progress.log", "w", encoding="utf-8") as log:
            proc = subprocess.Popen(self.command(job), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    text=True, encoding="utf-8", errors="replace", cwd=str(REPO),
                                    env={**__import__("os").environ, "PYTHONIOENCODING": "utf-8"})
            for line in proc.stdout:
                log.write(line)
                log.flush()
                m = _STAGE_RE.match(line.rstrip("\n"))
                if m:
                    with self._lock:
                        job = self.get(job_id)
                        job["stages"][m.group(1)] = {"done": True, "detail": m.group(2).strip(),
                                                     "at_seconds": round(time.time() - t0, 1)}
                        self._save(job)
            rc = proc.wait()
        with self._lock:
            job = self.get(job_id)
            job["returncode"] = rc
            job["finished_at"] = _now()
            job["seconds"] = round(time.time() - t0, 1)
            job["status"] = "done" if rc == 0 and (out / "triage.csv").exists() else "failed"
            if job["status"] == "failed":
                job["error"] = {3: "model profile refused (remote not allowed)"}.get(rc, f"pipeline exited with code {rc}; see the log")
            self._save(job)
