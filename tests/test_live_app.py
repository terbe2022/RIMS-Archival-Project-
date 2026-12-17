"""Live app: intake -> job -> pipeline run -> dashboard -> decisions -> export bundle, over HTTP.

Runs the real scripts/run_triage.py (offline profile) on a small synthetic folder, so it
checks the whole path a person takes in the browser, not mocks of it.
"""
from __future__ import annotations

import io
import json
import sys
import threading
import time
import urllib.error
import urllib.request
import zipfile
from urllib.parse import quote
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "src"))

import review_server  # noqa: E402
from workbench.jobs import JobError, JobManager, _safe_rel, intake_to_brief  # noqa: E402


def _sources(tmp: Path, folder: Path) -> Path:
    f = tmp / "sources.json"
    f.write_text(json.dumps({"sources": [
        {"name": "demo", "label": "Demo", "demo": True, "path": str(folder)},
        {"name": "private", "label": "Private", "demo": False, "path": str(folder)}]}), encoding="utf-8")
    return f


def _corpus(root: Path) -> Path:
    c = root / "corpus"
    (c / "Committee").mkdir(parents=True)
    (c / "Committee" / "minutes_2004.txt").write_text(
        "Campus Planning Committee minutes, 12 March 2004. Decisions on the student center site.", encoding="utf-8")
    (c / "Committee" / "minutes_2004_copy.txt").write_text(
        "Campus Planning Committee minutes, 12 March 2004. Decisions on the student center site.", encoding="utf-8")
    (c / "Personnel").mkdir()
    (c / "Personnel" / "evaluation.txt").write_text(
        "Confidential personnel evaluation for J. Smith, SSN 123-45-6789.", encoding="utf-8")
    (c / "desktop.ini").write_text("[.ShellClassInfo]", encoding="utf-8")
    return c


@pytest.fixture()
def app(tmp_path):
    corpus = _corpus(tmp_path)
    jm = JobManager(tmp_path / "runs", _sources(tmp_path, corpus), max_upload_mb=5)
    httpd = review_server.serve(tmp_path / "runs", 0, jobs=jm)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    yield base, jm, tmp_path
    httpd.shutdown()


def call(base, path, body=None, raw=None, method=None):
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    req = urllib.request.Request(base + path, data=data, method=method or ("POST" if data is not None else "GET"))
    if body is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            ct = r.headers.get("Content-Type", "")
            out = r.read()
            return r.status, (json.loads(out) if "json" in ct else out)
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")
    except ConnectionError:            # server refused a too-large body before reading it
        return 413, {}


def wait_done(base, job_id, timeout=180):
    t0 = time.time()
    while time.time() - t0 < timeout:
        _, j = call(base, f"/api/app/jobs/{job_id}")
        if j["status"] in ("done", "failed"):
            return j
        time.sleep(0.5)
    raise AssertionError("job did not finish")


INTAKE = {"title": "Campus Planning Committee records", "accession_id": "TEST-2026-001",
          "priorities": "Committee minutes and decisions.", "out_of_scope": "Duplicate copies.",
          "restriction_details": "Personnel records are restricted."}


def test_source_job_runs_and_exports(app):
    base, jm, _ = app
    code, job = call(base, "/api/app/jobs", {"intake": INTAKE, "source": {"kind": "source", "name": "demo"}})
    assert code == 201, job
    code, _ = call(base, f"/api/app/jobs/{job['id']}/start", raw=b"")
    assert code == 200
    j = wait_done(base, job["id"])
    assert j["status"] == "done", j
    assert {"crawl", "triage", "wrote"} <= set(j["stages"])
    code, prog = call(base, f"/api/app/jobs/{job['id']}/progress")
    assert any("crawl" in line for line in prog["log_tail"])

    code, runs = call(base, "/api/runs")
    assert j["run"] in [r["run"] for r in runs]
    run = quote(j["run"], safe="")
    code, d = call(base, f"/api/runs/{run}/dashboard")
    assert code == 200 and d["total"] == 4
    assert d["brief"]["title"] == INTAKE["title"]
    assert d["cards"]["possible_sensitivity"] >= 1          # the SSN file
    code, files = call(base, f"/api/runs/{run}/files?view=sensitive")
    assert any("evaluation" in f["path"] for f in files["items"])

    uid = files["items"][0]["file_uid"]
    code, _ = call(base, f"/api/runs/{run}/decisions", {"file_uid": uid, "decision": "restrict", "reviewer": "test"})
    assert code == 201
    code, d = call(base, f"/api/runs/{run}/dashboard")
    assert d["review"]["decided"] == 1

    code, blob = call(base, f"/api/runs/{run}/bundle.zip?by=test")
    assert code == 200
    z = zipfile.ZipFile(io.BytesIO(blob))
    assert {"triage.csv", "run.json", "REPORT.md", "decisions_export.csv", "intake.json"} <= set(z.namelist())
    assert "restrict" in z.read("decisions_export.csv").decode()
    code, ex = call(base, f"/api/app/jobs/{job['id']}/exports")
    assert ex and ex[0]["by"] == "test"


def test_upload_zip_job(app):
    base, jm, tmp = app
    code, job = call(base, "/api/app/jobs", {"intake": INTAKE, "source": {"kind": "upload"}})
    assert code == 201
    code, _ = call(base, f"/api/app/jobs/{job['id']}/start", raw=b"")
    assert code == 400                                       # no files yet
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("Box/report_2001.txt", "Annual report of the committee, 2001.")
        z.writestr("Box/sub/photo_notes.txt", "Notes on photographs of the 2001 open day.")
    code, j = call(base, f"/api/app/jobs/{job['id']}/files?path=transfer.zip", raw=buf.getvalue())
    assert code == 200 and j["files_received"] == 2
    code, j = call(base, f"/api/app/jobs/{job['id']}/files?path=loose/letter.txt", raw=b"A letter.")
    assert j["files_received"] == 3
    call(base, f"/api/app/jobs/{job['id']}/start", raw=b"")
    j = wait_done(base, job["id"])
    assert j["status"] == "done", j
    code, d = call(base, f"/api/runs/{quote(j['run'], safe='')}/dashboard")
    assert d["total"] == 3


def test_refusals(app):
    base, jm, tmp = app
    # unknown source, path escape, raw paths
    assert call(base, "/api/app/jobs", {"intake": INTAKE, "source": {"kind": "source", "name": "nope"}})[0] == 400
    assert call(base, "/api/app/jobs", {"intake": INTAKE, "source": {"kind": "source", "name": "demo", "subpath": "../.."}})[0] == 400
    assert call(base, "/api/app/jobs", {"intake": INTAKE, "source": {"kind": "folder", "path": "/etc"}})[0] == 400
    assert call(base, "/api/app/jobs", {"intake": INTAKE, "source": {"kind": "source", "name": "demo"},
                                        "model_profile": "lumen"})[0] == 400     # remote not allowed
    code, job = call(base, "/api/app/jobs", {"intake": INTAKE, "source": {"kind": "upload"}})
    assert call(base, f"/api/app/jobs/{job['id']}/files?path=../evil.txt", raw=b"x")[0] == 400
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("../../evil.txt", "x")
    assert call(base, f"/api/app/jobs/{job['id']}/files?path=a.zip", raw=buf.getvalue())[0] == 400
    assert not (tmp / "evil.txt").exists()
    assert call(base, f"/api/app/jobs/{job['id']}/files?path=big.bin", raw=b"x" * (6 * 1024 * 1024))[0] in (400, 413)


def test_public_demo_hides_private_sources(tmp_path):
    corpus = _corpus(tmp_path)
    jm = JobManager(tmp_path / "runs", _sources(tmp_path, corpus), public_demo=True)
    assert [s["name"] for s in jm.sources()] == ["demo"]
    with pytest.raises(JobError):
        jm.create({"intake": INTAKE, "source": {"kind": "source", "name": "private"}})
    with pytest.raises(ValueError):
        review_server.serve(tmp_path / "runs", 0, host="0.0.0.0")            # internal mode stays on loopback


def test_safe_rel_and_brief():
    for bad in ("", "/etc/passwd", "../x", "a/../../b", "C:/x"):
        with pytest.raises(JobError):
            _safe_rel(bad)
    assert str(_safe_rel("Box/sub/a.txt")) == "Box/sub/a.txt"
    b = intake_to_brief({**INTAKE, "start_year": "1990", "end_year": "2000", "creator": "Office"}, "j1",
                        "archival_accession", "offline")
    assert b["id"] == "TEST-2026-001" and "1990-2000" in b["about"] and b["protect"]


def test_local_folder_mode(tmp_path):
    """Desktop mode runs on a folder path; every other mode refuses folder paths."""
    corpus = _corpus(tmp_path)
    jm = JobManager(tmp_path / "runs", _sources(tmp_path, corpus), local_folders=True)
    httpd = review_server.serve(tmp_path / "runs", 0, jobs=jm)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    try:
        assert call(base, "/api/app/config")[1]["local_folders"] is True
        code, job = call(base, "/api/app/jobs", {"intake": INTAKE, "source": {"kind": "folder", "path": str(corpus)}})
        assert code in (200, 201) and job["source"]["kind"] == "folder"
        assert call(base, f"/api/app/jobs/{job['id']}/start", raw=b"")[0] in (200, 202)
        assert wait_done(base, job["id"])["status"] == "done"
        assert call(base, "/api/app/jobs", {"intake": INTAKE, "source": {"kind": "folder", "path": "relative/x"}})[0] == 400
        assert call(base, "/api/app/jobs", {"intake": INTAKE,
                                            "source": {"kind": "folder", "path": str(tmp_path / "missing")}})[0] == 400
    finally:
        httpd.shutdown()
    # Not in desktop mode, and never in a public demo, even if asked for.
    for jm2 in (JobManager(tmp_path / "r2", _sources(tmp_path, corpus)),
                JobManager(tmp_path / "r3", _sources(tmp_path, corpus), public_demo=True, local_folders=True)):
        with pytest.raises(JobError):
            jm2.create({"intake": INTAKE, "source": {"kind": "folder", "path": str(corpus)}})


def test_model_scope_all_lifts_the_budget(tmp_path):
    corpus = _corpus(tmp_path)
    jm = JobManager(tmp_path / "runs", _sources(tmp_path, corpus))
    a = jm.create({"intake": INTAKE, "source": {"kind": "source", "name": "demo"}, "model_scope": "all"})
    b = jm.create({"intake": INTAKE, "source": {"kind": "source", "name": "demo"}})
    assert "--model-budget" in jm.command(a) and "--model-budget" not in jm.command(b)


def test_model_described_files_are_not_unable():
    row = {"bucket": "review"}
    assert review_server._unable(row, {"understood": "metadata_only"})
    assert not review_server._unable(row, {"understood": "metadata_only",
                                           "model": {"output": {"description": "A photograph of a crypt."}}})
