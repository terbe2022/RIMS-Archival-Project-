"""Security review of the review server (2026-12-26).

Each test reproduces a request the review made and checks the refusal:
uploaded folders served as runs, requests from another site or under another host
name, formulas in the CSV export, malformed query values, and machine paths in replies.
"""
from __future__ import annotations

import csv
import http.client
import io
import json
import sys
import threading
import zipfile
from pathlib import Path
from urllib.parse import quote

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "src"))

import review_server as rs  # noqa: E402
from workbench.jobs import JobError, JobManager  # noqa: E402

COLS = ["file_uid", "path", "folder", "bucket", "access", "band", "score", "flags", "keywords", "categories",
        "access_why", "collecting_band", "raised_by_access"]


def _triage(rows) -> bytes:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=COLS)
    w.writeheader()
    for r in rows:
        w.writerow({"folder": "", "bucket": "review", "access": "open", "band": "mid", "score": "0.5", "flags": "[]",
                    "keywords": "[]", "categories": "[]", "access_why": "[]", "collecting_band": "low",
                    "raised_by_access": "True", **r})
    return buf.getvalue().encode()


def req(base, method, path, body=None, headers=None):
    """One request with exactly the headers given (urllib would add its own)."""
    host, port = base.replace("http://", "").rsplit(":", 1)
    c = http.client.HTTPConnection(host, int(port), timeout=30)
    c.putrequest(method, path, skip_host=True)
    h = {"Host": f"{host}:{port}", **(headers or {})}
    if body is not None:
        h.setdefault("Content-Length", str(len(body)))
    for k, v in h.items():
        if v is not None:
            c.putheader(k, v)
    c.endheaders()
    if body is not None:
        c.send(body)
    r = c.getresponse()
    out = r.read()
    c.close()
    try:
        return r.status, json.loads(out)
    except ValueError:
        return r.status, out


JSON = {"Content-Type": "application/json"}


@pytest.fixture()
def live(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("TOP-SECRET-OUTSIDE-RUNS", encoding="utf-8")
    run = tmp_path / "runs" / "demo"
    run.mkdir(parents=True)
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    (corpus / "=cmd.txt").write_text("x", encoding="utf-8")
    (run / "triage.csv").write_bytes(_triage([{"file_uid": "u1", "path": "=cmd.txt"},
                                              {"file_uid": "u2", "path": "plain.txt", "raised_by_access": "False"}]))
    (run / "run.json").write_text(json.dumps({"root": str(corpus), "files": 2}), encoding="utf-8")
    src = tmp_path / "sources.json"
    src.write_text(json.dumps({"sources": []}), encoding="utf-8")
    jm = JobManager(tmp_path / "runs", src, max_upload_mb=1)
    httpd = rs.serve(tmp_path / "runs", 0, jobs=jm)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}", jm, tmp_path
    httpd.shutdown()


# ------------------------------------------------- 1. an upload is never a run
def test_uploaded_folder_is_not_served_as_a_run(live):
    base, jm, tmp = live
    code, job = req(base, "POST", "/api/app/jobs", json.dumps({"source": {"kind": "upload"}}).encode(), JSON)
    assert code == 201
    up = f"/api/app/jobs/{job['id']}/files?path="
    octet = {"Content-Type": "application/octet-stream"}
    assert req(base, "POST", up + "triage.csv", _triage([{"file_uid": "u1", "path": "secret.txt"}]), octet)[0] == 200
    assert req(base, "POST", up + "run.json", json.dumps({"root": str(tmp / "outside")}).encode(), octet)[0] == 200
    assert (jm.uploads / job["id"] / "triage.csv").exists()          # the upload itself was accepted

    run = quote(f"_uploads/{job['id']}", safe="")
    code, body = req(base, "GET", f"/api/runs/{run}/files/u1/content")
    assert code == 404 and b"TOP-SECRET" not in json.dumps(body).encode()
    for path in ("files", "files/u1", "summary", "dashboard", "export.csv", "bundle.zip", "decisions"):
        assert req(base, "GET", f"/api/runs/{run}/{path}")[0] == 404, path
    assert req(base, "POST", f"/api/runs/{run}/decisions", b'{"file_uid":"u1","decision":"keep"}', JSON)[0] == 404
    assert [r["run"] for r in req(base, "GET", "/api/runs")[1]] == ["demo"]


def test_working_and_hidden_folders_are_not_runs(tmp_path):
    for name in ("demo", "_scratch/x", ".cache/y", "live/_tmp"):
        d = tmp_path / name
        d.mkdir(parents=True)
        (d / "triage.csv").write_bytes(_triage([{"file_uid": "u1", "path": "a.txt"}]))
    cache = rs.RunCache(tmp_path)
    assert [r["run"] for r in cache.list()] == ["demo"]
    assert cache.get("demo")["rows"]
    for name in ("_scratch/x", ".cache/y", "live/_tmp", "demo/../_scratch/x"):
        with pytest.raises(KeyError):
            cache.get(name)


# ------------------------------------- 2. requests from another site or host name
DECISION = b'{"file_uid":"u2","decision":"keep"}'


def test_request_from_another_site_is_refused(live):
    base, _, tmp = live
    log = tmp / "runs" / "demo" / "decisions.jsonl"
    url = "/api/runs/demo/decisions"
    assert req(base, "POST", url, DECISION, {**JSON, "Origin": "http://evil.example"})[0] == 403
    assert req(base, "POST", url, DECISION, {**JSON, "Origin": "null"})[0] == 403
    assert req(base, "POST", url, DECISION, {"Content-Type": "text/plain"})[0] == 415      # what a plain form can send
    assert req(base, "POST", url, DECISION, {"Content-Type": "application/x-www-form-urlencoded"})[0] == 415
    assert req(base, "POST", url, DECISION, {})[0] == 415
    assert req(base, "POST", "/api/app/jobs", b'{"source":{"kind":"upload"}}', {"Content-Type": "text/plain"})[0] == 415
    assert req(base, "POST", "/api/app/jobs", b'{"source":{"kind":"upload"}}',
               {**JSON, "Origin": "http://evil.example"})[0] == 403
    assert not log.exists()
    assert not list((tmp / "runs" / "live").glob("*/job.json"))

    assert req(base, "POST", url, DECISION, {**JSON, "Origin": base})[0] == 201             # the app's own page
    assert req(base, "POST", url, DECISION, {"Content-Type": "application/json; charset=utf-8"})[0] == 201
    assert len(log.read_text(encoding="utf-8").splitlines()) == 2


def test_other_host_names_are_refused_on_every_method(live):
    base, _, tmp = live
    port = base.rsplit(":", 1)[1]
    bad = {"Host": f"attacker.example:{port}"}
    assert req(base, "GET", "/api/runs", headers=bad)[0] == 403
    assert req(base, "GET", "/api/runs/demo/files", headers=bad)[0] == 403
    assert req(base, "GET", "/app/index.html", headers=bad)[0] == 403
    assert req(base, "HEAD", "/app/index.html", headers=bad)[0] == 403
    assert req(base, "POST", "/api/runs/demo/decisions", DECISION, {**JSON, **bad})[0] == 403
    assert not (tmp / "runs" / "demo" / "decisions.jsonl").exists()
    for good in (f"127.0.0.1:{port}", f"localhost:{port}", f"[::1]:{port}", "LOCALHOST"):
        assert req(base, "GET", "/api/runs", headers={"Host": good})[0] == 200, good


def test_allowed_host_option_and_public_demo(tmp_path):
    (tmp_path / "demo").mkdir()
    (tmp_path / "demo" / "triage.csv").write_bytes(_triage([{"file_uid": "u1", "path": "a.txt"}]))

    def serve(**kw):
        httpd = rs.serve(tmp_path, 0, **kw)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        return httpd, f"http://127.0.0.1:{httpd.server_address[1]}"

    httpd, base = serve(allowed_hosts=["review.example.edu"])
    assert req(base, "GET", "/api/runs", headers={"Host": "review.example.edu"})[0] == 200
    assert req(base, "GET", "/api/runs", headers={"Host": "other.example.edu"})[0] == 403
    assert req(base, "POST", "/api/runs/demo/decisions", b'{"file_uid":"u1","decision":"keep"}',
               {**JSON, "Host": "review.example.edu", "Origin": "https://review.example.edu"})[0] == 201
    httpd.shutdown()

    httpd, base = serve(public_demo=True)                 # behind a front end under a name it cannot know
    assert req(base, "GET", "/api/runs", headers={"Host": "demo.example.org"})[0] == 200
    assert req(base, "POST", "/api/runs/demo/decisions", b'{"file_uid":"u1","decision":"keep"}',
               {**JSON, "Host": "demo.example.org", "Origin": "http://evil.example"})[0] == 403
    httpd.shutdown()

    httpd, base = serve(public_demo=True, allowed_hosts=["demo.example.org"])
    assert req(base, "GET", "/api/runs", headers={"Host": "demo.example.org"})[0] == 200
    assert req(base, "GET", "/api/runs", headers={"Host": "attacker.example"})[0] == 403
    httpd.shutdown()


# ------------------------------------------------------- 3. formulas in the export
def test_export_writes_formulas_as_text(live):
    base, _, _ = live
    body = {"file_uid": "u1", "decision": "keep", "reviewer": "=cmd|' /C calc'!A0",
            "note": '=HYPERLINK("http://evil.example","x")', "description_correction": "@SUM(1)"}
    assert req(base, "POST", "/api/runs/demo/decisions", json.dumps(body).encode(), JSON)[0] == 201
    body = {"file_uid": "u2", "decision": "leave", "reviewer": "+1", "note": "-2+3"}
    assert req(base, "POST", "/api/runs/demo/decisions", json.dumps(body).encode(), JSON)[0] == 201
    code, out = req(base, "GET", "/api/runs/demo/export.csv")
    rows = list(csv.DictReader(io.StringIO(out.decode("utf-8"))))
    for r in rows:
        for k, v in r.items():
            assert v[:1] not in ("=", "+", "-", "@", "\t", "\r"), (k, v)
    assert rows[0]["path"] == "'=cmd.txt" and rows[0]["reviewer"] == "'=cmd|' /C calc'!A0"
    assert rows[0]["note"].startswith("'=HYPERLINK") and rows[0]["description_correction"] == "'@SUM(1)"
    assert rows[1]["reviewer"] == "'+1" and rows[1]["note"] == "'-2+3" and rows[1]["path"] == "plain.txt"
    assert rows[0]["score"] == "0.5" and rows[0]["agrees_with_pipeline"] in ("True", "False")   # values are untouched


# ----------------------------------- 5. the export says what the collecting value is
def test_export_ends_with_collecting_band_and_raised_by_access(live):
    base, _, _ = live
    out = req(base, "GET", "/api/runs/demo/export.csv")[1].decode("utf-8")
    assert out.splitlines()[0].endswith(",description_correction,collecting_band,raised_by_access")
    rows = list(csv.DictReader(io.StringIO(out)))
    assert [(r["band"], r["collecting_band"], r["raised_by_access"]) for r in rows] == \
        [("mid", "low", "True"), ("mid", "low", "False")]


# --------------------------------------------------- 4. malformed values, memory, paths
def test_malformed_query_values_are_400_not_a_dropped_connection(live):
    base, _, _ = live
    for q in ("offset=abc", "limit=abc", "offset=1e3"):
        code, body = req(base, "GET", f"/api/runs/demo/files?{q}")
        assert code == 400 and "whole numbers" in body["error"], q
    assert req(base, "GET", "/api/runs/demo/files?offset=-5&limit=-1")[0] == 200
    job = req(base, "POST", "/api/app/jobs", b'{"source":{"kind":"upload"}}', JSON)[1]
    for bad in ("a%00b.txt", "a%0Ab.txt", "%7F.txt"):
        code, body = req(base, "POST", f"/api/app/jobs/{job['id']}/files?path={bad}", b"x",
                         {"Content-Type": "application/octet-stream"})
        assert code == 400 and "unsafe path" in body["error"], bad
    assert req(base, "GET", "/api/runs/demo%00/files")[0] == 404
    assert req(base, "GET", "/api/runs")[0] == 200                       # still serving


def test_upload_is_streamed_to_disk_and_quota_holds(live, monkeypatch):
    base, jm, tmp = live
    job = jm.create({"source": {"kind": "upload"}})

    class Pieces:                                # a body that can only be read in pieces
        def __init__(self, n):
            self.left, self.largest = n, 0

        def read(self, k=-1):
            assert k is not None and 0 < k <= 65536, "the upload must be read in bounded pieces"
            k = min(k, self.left)
            self.left -= k
            self.largest = max(self.largest, k)
            return b"a" * k

    src = Pieces(300_000)
    out = jm.add_stream(job["id"], "big/file.bin", src, 300_000)
    assert out["bytes_received"] == 300_000 and out["files_received"] == 1 and src.largest <= 65536
    assert (jm.uploads / job["id"] / "big" / "file.bin").stat().st_size == 300_000
    assert not list(jm.uploads.glob(".incoming-*"))

    with pytest.raises(JobError, match="ended early"):
        jm.add_stream(job["id"], "short.bin", io.BytesIO(b"abc"), 10)
    assert not (jm.uploads / job["id"] / "short.bin").exists() and not list(jm.uploads.glob(".incoming-*"))

    # Two uploads that each fit but together pass the 1 MB limit: exactly one is accepted.
    results = []

    def send():
        try:
            jm.add_stream(job["id"], f"p{threading.get_ident()}.bin", io.BytesIO(b"b" * 500_000), 500_000)
            results.append("ok")
        except JobError as e:
            results.append(str(e))

    threads = [threading.Thread(target=send) for _ in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert results.count("ok") == 1 and sum("upload limit" in r for r in results) == 3
    assert jm.get(job["id"])["bytes_received"] == 800_000

    z = io.BytesIO()
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("inner/a.txt", "hello")
    job2 = jm.create({"source": {"kind": "upload"}})
    assert jm.add_stream(job2["id"], "pack.zip", io.BytesIO(z.getvalue()), len(z.getvalue()))["files_received"] == 1
    assert (jm.uploads / job2["id"] / "inner" / "a.txt").read_text() == "hello"
    with pytest.raises(JobError, match="cannot be read"):
        jm.add_stream(job2["id"], "broken.zip", io.BytesIO(b"not a zip"), 9)

    # A refusal part-way (job no longer a draft) still answers, and the connection stays usable.
    code, body = req(base, "POST", f"/api/app/jobs/{job2['id']}/start", b"")
    assert code == 200
    code, body = req(base, "POST", f"/api/app/jobs/{job2['id']}/files?path=late.txt", b"x" * 200_000,
                     {"Content-Type": "application/octet-stream"})
    assert code == 400 and "draft" in body["error"]


def test_replies_carry_folder_names_not_machine_paths(live):
    base, jm, tmp = live
    code, job = req(base, "POST", "/api/app/jobs", b'{"source":{"kind":"upload"}}', JSON)
    assert code == 201 and job["root"] == job["id"]
    assert Path(jm.get(job["id"])["root"]).is_absolute()                 # the worker still has the real path
    up = req(base, "POST", f"/api/app/jobs/{job['id']}/files?path=a.txt", b"x",
             {"Content-Type": "application/octet-stream"})[1]
    replies = [job, up, req(base, "GET", f"/api/app/jobs/{job['id']}")[1], req(base, "GET", "/api/app/jobs")[1],
               req(base, "GET", f"/api/app/jobs/{job['id']}/progress")[1], req(base, "GET", "/api/runs/demo/summary")[1]]
    for r in replies:
        assert str(tmp) not in json.dumps(r), r
    assert replies[-1]["root"] == "corpus"
