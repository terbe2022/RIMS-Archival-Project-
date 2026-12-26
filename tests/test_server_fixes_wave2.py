"""Server fixes that followed the independent reviews of the demo-review branch.

Each test fails without its fix: the agreement rule, one-word saves after a two-answer
review, scorecard counts and their lists, intake uploads, the export log, and the caches
(which must change nothing but the time a request takes). Small runs built on the fly;
no model, no network."""
from __future__ import annotations

import io
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import review_server as rs  # noqa: E402
from workbench.jobs import JobError, JobManager, intake_to_brief  # noqa: E402
from test_demo_review_fixes import FILES, LABELS, _lab, j, make_run, post  # noqa: E402


@pytest.fixture()
def server(tmp_path):
    run, _ = make_run(tmp_path)
    httpd = rs.serve(tmp_path / "runs", 0, labels=tmp_path / "labels")
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}", run
    httpd.shutdown()


def call(base, path, body=None, raw=None, method=None, headers=None):
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    req = urllib.request.Request(base + path, data=data, method=method or ("POST" if data is not None else "GET"))
    if body is not None:
        req.add_header("Content-Type", "application/json")
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            out = r.read()
            return r.status, (json.loads(out) if "json" in r.headers.get("Content-Type", "") else out)
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


# ------------------------------------------------------------------ 1. agreement
@pytest.mark.parametrize("bucket,ret,acc,agrees", [
    # a suggestion that limits access is agreed with by that limit, whatever retention says
    ("restricted", "keep", "restrict", True), ("restricted", "", "restrict", True), ("restricted", "exclude", "restrict", True),
    ("restricted", "keep", "", False), ("restricted", "keep", "warn", False), ("restricted", "keep", "open", False),
    ("keep_with_warning", "keep", "warn", True), ("keep_with_warning", "keep", "restrict", False),
    ("redact_then_release", "exclude", "redact", True), ("redact_then_release", "keep", "", False),
    # a retention suggestion carries no limit: adding one is a disagreement
    ("keep_core", "keep", "", True), ("keep_core", "keep", "open", True), ("keep_core", "keep_context", "", True),
    ("keep_core", "keep", "restrict", False), ("keep_core", "keep", "warn", False), ("keep_core", "keep", "redact", False),
    ("keep_core", "leave", "", False), ("keep_core", "", "open", False),
    ("low_value", "leave", "", True), ("low_value", "leave", "restrict", False), ("low_value", "keep", "", False),
    ("exclude_system", "exclude", "", True), ("exclude_system", "exclude", "redact", False),
    ("exclude_duplicate", "exclude", "open", True),
    ("keep_context", "keep_context", "", True), ("keep_context", "keep", "", False),
    # nothing was suggested for a file sent to a person, so nothing can be agreed with
    ("review", "keep", "", False), ("unread", "keep", "restrict", False),
])
def test_agreement_compares_each_answer_with_what_was_suggested(bucket, ret, acc, agrees):
    entry = {"retention": ret, "access_decision": acc, "needs_review": False, "answers": "separate"}
    assert rs._agrees(entry, {"bucket": bucket}) is agrees


def test_agreement_for_one_word_decisions_is_unchanged():
    for word, bucket, agrees in [("keep", "keep_core", True), ("keep_context", "keep_core", True),
                                 ("restrict", "restricted", True), ("restrict", "keep_core", False),
                                 ("keep", "restricted", False), ("exclude", "exclude_system", True),
                                 ("leave", "low_value", True), ("warn", "keep_with_warning", True),
                                 ("unsure", "keep_core", False)]:
        assert rs._agrees({"decision": word}, {"bucket": bucket}) is agrees, (word, bucket)


def test_a_limit_added_to_an_open_keep_is_recorded_as_disagreeing(server):
    base, _ = server
    code, e = post(base, {"file_uid": "u1", "retention": "keep", "access_decision": "restrict"})     # u1: keep_core, open
    assert code == 201 and e["agrees_with_pipeline"] is False
    code, e = post(base, {"file_uid": "u8", "retention": "leave", "access_decision": "restrict"})    # u8: low_value, open
    assert code == 201 and e["agrees_with_pipeline"] is False
    code, e = post(base, {"file_uid": "u4", "retention": "exclude", "access_decision": "restrict"})  # u4: restricted
    assert code == 201 and e["agrees_with_pipeline"] is True
    r = j(base, "/api/runs/demo/dashboard")["review"]
    assert (r["agree_with_pipeline"], r["disagree_with_pipeline"]) == (1, 2)


# ------------------------------------------- 2. one word after a two-answer review
def test_a_one_word_save_keeps_the_answer_it_does_not_express(server):
    base, _ = server
    post(base, {"file_uid": "u1", "retention": "exclude", "access_decision": "restrict"})
    code, e = post(base, {"file_uid": "u1", "decision": "keep"})            # an older screen: "keep"
    assert code == 201
    assert (e["retention"], e["access_decision"], e["answers"], e["pending"]) == ("keep", "restrict", "separate", False)
    assert e["decision"] == "restrict"                                       # the limit still shows in the one-word summary
    code, e = post(base, {"file_uid": "u1", "decision": "warn"})            # and the other way round
    assert (e["retention"], e["access_decision"], e["pending"]) == ("keep", "warn", False)
    item = [i for i in j(base, "/api/runs/demo/files?limit=50")["items"] if i["file_uid"] == "u1"][0]
    assert (item["retention"], item["access_decision"], item["review"]) == ("keep", "warn", "decided")
    assert len(j(base, "/api/runs/demo/files/u1")["history"]) == 3           # nothing is rewritten, only added


def test_a_one_word_save_does_not_clear_further_review_set_in_a_two_answer_review(server):
    base, _ = server
    post(base, {"file_uid": "u2", "retention": "keep", "needs_review": True})
    code, e = post(base, {"file_uid": "u2", "decision": "restrict"})
    assert (e["retention"], e["access_decision"], e["needs_review"], e["pending"]) == ("keep", "restrict", True, True)
    assert j(base, "/api/runs/demo/dashboard")["review"]["pending"] == 1
    # the two-answer screen clears it, as before
    code, e = post(base, {"file_uid": "u2", "needs_review": False})
    assert (e["retention"], e["access_decision"], e["needs_review"], e["pending"]) == ("keep", "restrict", False, False)


def test_one_word_saves_on_their_own_behave_as_they_always_did(server):
    base, _ = server
    code, e = post(base, {"file_uid": "u3", "decision": "restrict"})         # no earlier review
    assert (e["retention"], e["access_decision"], e["answers"], e["pending"]) == ("", "restrict", "single", False)
    code, e = post(base, {"file_uid": "u3", "decision": "warn"})            # same question again: replaced, still finished
    assert (e["retention"], e["access_decision"], e["answers"], e["pending"]) == ("", "warn", "single", False)
    code, e = post(base, {"file_uid": "u3", "decision": "unsure"})          # "unsure" is a statement about the whole review
    assert (e["retention"], e["access_decision"], e["needs_review"], e["pending"]) == ("", "", True, True)
    code, e = post(base, {"file_uid": "u3", "decision": "keep"})            # a definite word after "unsure" clears it
    assert (e["retention"], e["access_decision"], e["needs_review"], e["pending"]) == ("keep", "", False, False)
    code, e = post(base, {"file_uid": "u3", "decision": "restrict"})        # keep, then restrict: both now answered
    assert (e["retention"], e["access_decision"], e["answers"], e["pending"]) == ("keep", "restrict", "separate", False)


# --------------------------------------------------- 3. scorecard counts and lists
MISSING = [_lab("Z/gone.jpg", "restrict_sensitive", ["human_remains"], rel="high"), _lab("Z/gone.txt", "keep")]


def _serve(tmp_path, labels=LABELS):
    make_run(tmp_path, FILES, labels)
    httpd = rs.serve(tmp_path / "runs", 0, labels=tmp_path / "labels")
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, f"http://127.0.0.1:{httpd.server_address[1]}"


def test_a_scorecard_row_counts_the_files_its_link_lists(tmp_path):
    httpd, base = _serve(tmp_path, LABELS + MISSING)
    try:
        m = j(base, "/api/runs/demo/score")
        rows = {r["label"]: r for g in m["groups"] for r in g["rows"]}
        linked = [r for r in rows.values() if r["issue"]]
        assert linked
        for r in linked:
            assert r["issue_count"] == j(base, "/api/runs/demo/files?issue=" + r["issue"])["total"], r["label"]
        # the missing files are still reported: in the row's value, and under their own row, which has no list to open
        gone = rows["Labelled files missing from the run"]
        assert gone["value"] == "2" and gone["issue"] is None and gone["issue_count"] == 0
        assert rows["Restriction suggested where the key requires it"]["value"].startswith("1 of 4")
        assert rows["High-relevance files not kept"]["value"] == "1"
        assert rows["High-relevance files not kept"]["issue"] is None      # the one lost file is not in the run
        assert [i["path"] for i in m["issues"]["unmatched"]] == ["Z/gone.jpg", "Z/gone.txt"]
    finally:
        httpd.shutdown()


def test_reviews_of_files_outside_the_run_are_not_scored(server):
    base, run = server
    post(base, {"file_uid": "u1", "decision": "keep"})
    post(base, {"file_uid": "u8", "decision": "leave"})
    before = j(base, "/api/runs/demo/score")["reviewers"]
    assert before["decided_with_key"] == 2
    # a log line for a file this run does not hold, at a path the key labels
    with open(run / "decisions.jsonl", "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"file_uid": "elsewhere", "path": "B/form.docx", "decision": "keep",
                             "at": "2026-12-01T00:00:00+00:00"}) + "\n")
    after = j(base, "/api/runs/demo/score")["reviewers"]
    assert after == before
    assert j(base, "/api/runs/demo/dashboard")["review"]["decided"] == 2


# ----------------------------------------------------------------- 4. intake
@pytest.fixture()
def app(tmp_path):
    jm = JobManager(tmp_path / "runs", tmp_path / "no-sources.json", max_upload_mb=5)
    httpd = rs.serve(tmp_path / "runs", 0, jobs=jm)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}", jm, tmp_path
    httpd.shutdown()


def _job(base, intake=None):
    code, job = call(base, "/api/app/jobs", {"intake": intake or {"title": "T"}, "source": {"kind": "upload"}})
    assert code == 201, job
    return job["id"]


def _zip(members: dict) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in members.items():
            z.writestr(name, data)
    return buf.getvalue()


def _tree(root: Path) -> list[str]:
    return sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file())


def test_an_empty_file_uploads_and_the_folder_carries_on(app):
    base, jm, tmp = app
    jid = _job(base)
    code, job = call(base, f"/api/app/jobs/{jid}/files?path=box/.keep", raw=b"")
    assert code == 200 and job["files_received"] == 1 and job["bytes_received"] == 0, job
    code, job = call(base, f"/api/app/jobs/{jid}/files?path=box/notes.txt", raw=b"minutes")
    assert code == 200 and job["files_received"] == 2
    assert _tree(tmp / "runs" / "_uploads" / jid) == ["box/.keep", "box/notes.txt"]
    assert (tmp / "runs" / "_uploads" / jid / "box" / ".keep").read_bytes() == b""


def test_a_damaged_zip_is_refused_in_plain_words_and_the_server_stays_up(app):
    base, jm, tmp = app
    jid = _job(base)
    code, err = call(base, f"/api/app/jobs/{jid}/files?path=transfer.zip", raw=b"this is not a zip file at all")
    assert code == 400 and "zip" in err["error"] and "Traceback" not in err["error"], err
    cut = _zip({"a.txt": b"x" * 5000, "b.txt": b"y" * 5000})[:300]           # a download that stopped half way
    code, err = call(base, f"/api/app/jobs/{jid}/files?path=transfer.zip", raw=cut)
    assert code == 400 and "zip" in err["error"]
    code, err = call(base, f"/api/app/jobs/{jid}/files?path=empty.zip", raw=_zip({}))
    assert code == 400 and "no files" in err["error"]
    assert _tree(tmp / "runs" / "_uploads") == []                            # nothing left of any of the three
    code, job = call(base, f"/api/app/jobs/{jid}")
    assert code == 200 and job["files_received"] == 0 and job["status"] == "draft"
    code, job = call(base, f"/api/app/jobs/{jid}/files?path=ok.zip", raw=_zip({"a.txt": b"fine"}))
    assert code == 200 and job["files_received"] == 1                        # the same intake can be tried again


def test_a_refused_zip_leaves_none_of_its_members_behind(app):
    base, jm, tmp = app
    jid = _job(base)
    code, job = call(base, f"/api/app/jobs/{jid}/files?path=kept.txt", raw=b"an earlier upload")
    code, err = call(base, f"/api/app/jobs/{jid}/files?path=t.zip",
                     raw=_zip({"ok/first.txt": b"1", "kept.txt": b"overwrite?", "../escape.txt": b"2"}))
    assert code == 400 and "unsafe path" in err["error"]
    root = tmp / "runs" / "_uploads" / jid
    assert _tree(root) == ["kept.txt"] and (root / "kept.txt").read_bytes() == b"an earlier upload"
    assert not (tmp / "runs" / "_uploads" / "escape.txt").exists() and not (tmp / "runs" / "escape.txt").exists()
    assert call(base, f"/api/app/jobs/{jid}")[1]["files_received"] == 1


def test_an_intake_that_never_started_can_be_deleted_and_a_started_one_cannot(app):
    base, jm, tmp = app
    jid = _job(base)
    call(base, f"/api/app/jobs/{jid}/files?path=a.txt", raw=b"hello")
    assert jid in [x["id"] for x in call(base, "/api/app/jobs")[1]]
    code, out = call(base, f"/api/app/jobs/{jid}", method="DELETE")
    assert code == 200 and out == {"deleted": jid}
    assert jid not in [x["id"] for x in call(base, "/api/app/jobs")[1]]
    assert not (tmp / "runs" / "live" / jid).exists() and not (tmp / "runs" / "_uploads" / jid).exists()
    assert call(base, f"/api/app/jobs/{jid}", method="DELETE")[0] == 404
    assert call(base, "/api/app/jobs/..%2F..%2Fetc", method="DELETE")[0] == 404
    # a job that was queued or ran is a record and stays
    jid = _job(base)
    job = jm.get(jid)
    job["status"] = "done"
    jm._save(job)
    code, err = call(base, f"/api/app/jobs/{jid}", method="DELETE")
    assert code == 400 and "never started" in err["error"]
    assert (tmp / "runs" / "live" / jid / "job.json").exists()
    # another site cannot delete through the visitor's browser
    jid = _job(base)
    assert call(base, f"/api/app/jobs/{jid}", method="DELETE", headers={"Origin": "http://evil.example"})[0] == 403
    assert (tmp / "runs" / "live" / jid).exists()


def test_an_abandoned_empty_upload_intake_is_cleared_after_a_day(app):
    base, jm, tmp = app
    empty, with_file, recent = _job(base), _job(base), _job(base)
    call(base, f"/api/app/jobs/{with_file}/files?path=a.txt", raw=b"hello")
    old = (datetime.now(timezone.utc) - timedelta(hours=30)).isoformat(timespec="seconds")
    for jid in (empty, with_file):
        job = jm.get(jid)
        job["created_at"] = old
        jm._save(job)
    listed = [x["id"] for x in call(base, "/api/app/jobs")[1]]
    assert empty not in listed and with_file in listed and recent in listed   # files are never cleared on their own
    assert not (tmp / "runs" / "live" / empty).exists() and not (tmp / "runs" / "_uploads" / empty).exists()
    assert (tmp / "runs" / "_uploads" / with_file / "a.txt").exists()


def test_restriction_status_reaches_the_brief_without_details():
    b = intake_to_brief({"title": "T", "restriction_status": "Known restrictions"}, "j1", "archival_accession", "offline")
    assert b["restriction_status"] == "Known restrictions"
    assert "Known restrictions" in b["notes"] and "no details given" in b["notes"]
    assert b["protect"] == ""                                # recorded, not turned into an access rule
    b = intake_to_brief({"title": "T", "restriction_status": "Known restrictions",
                         "restriction_details": "Personnel files are restricted."}, "j1", "archival_accession", "offline")
    assert b["protect"] == "Personnel files are restricted." and "no details given" not in b["notes"]
    assert "Known restrictions" in b["notes"]
    b = intake_to_brief({"title": "T"}, "j1", "archival_accession", "offline")
    assert b["notes"] == "submitted through the web app" and b["restriction_status"] == ""


def test_restriction_status_is_shown_with_the_run(server):
    base, run = server
    assert "intake_restriction" not in j(base, "/api/runs/demo/dashboard")      # a run made on the command line
    httpd = None
    try:
        tmp = run.parent.parent / "second"
        make_run(tmp)
        (tmp / "runs" / "demo" / "intake.json").write_text(json.dumps(
            {"title": "T", "archivist": "A. Person", "restriction_status": "Known restrictions"}), encoding="utf-8")
        httpd = rs.serve(tmp / "runs", 0, labels=tmp / "labels")
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        d = j(f"http://127.0.0.1:{httpd.server_address[1]}", "/api/runs/demo/dashboard")
        assert d["intake_restriction"] == {"status": "Known restrictions", "details": ""}
        assert "A. Person" not in json.dumps(d)               # only the two restriction answers are read from the form
    finally:
        if httpd:
            httpd.shutdown()


# ------------------------------------------------------------- 5. export log
def test_every_download_of_any_run_is_logged(server):
    base, run = server                                           # an ordinary run, not one the app started
    assert j(base, "/api/runs/demo/exports") == []
    code, body = call(base, "/api/runs/demo/exports", {"by": "QA Reviewer"})
    assert code == 200 and zipfile.ZipFile(io.BytesIO(body)).namelist()
    code, body = call(base, "/api/runs/demo/bundle.zip")         # a plain link still downloads, and is logged unnamed
    assert code == 200
    code, body = call(base, "/api/runs/demo/bundle.zip?by=Old%20Client")
    assert code == 200
    log = j(base, "/api/runs/demo/exports")
    assert [x["by"] for x in log] == ["QA Reviewer", "", "Old Client"]
    assert all("triage.csv" in x["files"] and "decisions_export.csv" in x["files"] and x["at"] for x in log)
    assert len((run / "exports.jsonl").read_text(encoding="utf-8").splitlines()) == 3
    names = zipfile.ZipFile(io.BytesIO(body)).namelist()
    assert "exports.jsonl" not in names                           # who downloaded is not handed to the next downloader


def test_the_export_request_is_checked_like_any_other_write(server):
    base, run = server
    assert call(base, "/api/runs/nope/exports", {"by": "x"})[0] == 404
    assert call(base, "/api/runs/demo/exports", {"by": 5})[0] == 400
    assert call(base, "/api/runs/demo/exports", raw=b'{"by":"x"}')[0] == 415                # not sent as JSON
    assert call(base, "/api/runs/demo/exports", {"by": "x"}, headers={"Origin": "http://evil.example"})[0] == 403
    assert call(base, "/api/runs/demo/exports", {"by": "x" * 5000})[0] == 400
    assert not (run / "exports.jsonl").exists()
    code, _ = call(base, "/api/runs/demo/exports", {})           # no name given: still a download, still logged
    assert code == 200 and [x["by"] for x in j(base, "/api/runs/demo/exports")] == [""]
    call(base, "/api/runs/demo/exports", {"by": "n" * 200})
    assert len(j(base, "/api/runs/demo/exports")[-1]["by"]) == 60


def test_a_client_that_hangs_up_gets_no_traceback(capfd):
    class Boom:
        pass
    srv = rs.ReviewServer.__new__(rs.ReviewServer)
    for exc in (ConnectionResetError(104, "reset"), BrokenPipeError(32, "pipe"), ConnectionAbortedError(103, "abort")):
        try:
            raise exc
        except OSError:
            srv.handle_error(Boom(), ("127.0.0.1", 1))
    assert capfd.readouterr().err == ""
    try:
        raise ValueError("a real bug")
    except ValueError:
        srv.handle_error(Boom(), ("127.0.0.1", 1))
    assert "a real bug" in capfd.readouterr().err                # anything else is still reported


# ---------------------------------------------------------------- 6. caches
def _fresh(base_dir: Path, run: Path):
    """What the server would answer with nothing remembered: a newly loaded run, the log parsed again."""
    data = rs.RunCache(base_dir / "runs").get("demo")
    dec = rs.current(rs.read_decisions(run / "decisions.jsonl"))
    key = base_dir / "labels" / "demo" / "ground_truth.jsonl"
    return {"dashboard": rs.dashboard(data, dec, fresh=True), "score": rs.score_run(data, key, dec, fresh=True),
            "decisions": dec}


def _served(base):
    out = {k: urllib.request.urlopen(f"{base}/api/runs/demo/{k}").read() for k in ("dashboard", "score", "decisions")}
    for q in ("", "?decided=yes", "?decided=pending", "?issue=missed_restrict", "?retention=keep", "?sort=path"):
        out["files" + q] = urllib.request.urlopen(f"{base}/api/runs/demo/files{q}").read()
    out["export.csv"] = urllib.request.urlopen(f"{base}/api/runs/demo/export.csv").read()
    out["summary"] = urllib.request.urlopen(f"{base}/api/runs/demo/summary").read()
    out["history"] = urllib.request.urlopen(f"{base}/api/runs/demo/files/u1").read()
    return out


def _same_as_fresh(base, run):
    got = _served(base)
    again = _served(base)
    assert got == again                                           # a remembered answer is the same answer
    fresh = _fresh(run.parent.parent, run)
    for k in ("dashboard", "score", "decisions"):
        assert got[k] == json.dumps(fresh[k], default=str).encode("utf-8"), k
    return got


def test_remembered_answers_are_byte_for_byte_what_a_fresh_read_gives(server):
    base, run = server
    a = _same_as_fresh(base, run)                                 # no log yet
    assert post(base, {"file_uid": "u1", "retention": "keep", "access_decision": "open"})[0] == 201
    assert post(base, {"file_uid": "u4", "retention": "keep", "needs_review": True})[0] == 201
    b = _same_as_fresh(base, run)                                 # after saves through the server
    assert b["dashboard"] != a["dashboard"] and b["files?decided=yes"] != a["files?decided=yes"]
    assert json.loads(b["dashboard"])["review"] | {"by_decision": 0, "by_retention": 0, "by_access_decision": 0} == \
        {"decided": 1, "pending": 1, "open": 6, "by_decision": 0, "by_retention": 0, "by_access_decision": 0,
         "agree_with_pipeline": 1, "disagree_with_pipeline": 0}
    assert post(base, {"file_uid": "u1", "decision": "restrict"})[0] == 201
    c = _same_as_fresh(base, run)                                 # a revision
    assert len(json.loads(c["history"])["history"]) == 2 and c["score"] != b["score"] or c["dashboard"] != b["dashboard"]

    # the log changed on disk behind the server's back: a line added, then a line removed
    log = run / "decisions.jsonl"
    with open(log, "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"file_uid": "u8", "path": "D/data.xyz", "decision": "leave",
                             "at": "2026-12-20T00:00:00+00:00"}) + "\n")
        fh.write("not json at all\n")
    d = _same_as_fresh(base, run)
    assert json.loads(d["dashboard"])["review"]["decided"] == 2 and json.loads(d["summary"])["log_bad_lines"] == 1
    lines = log.read_text(encoding="utf-8").splitlines(keepends=True)
    log.write_text("".join(lines[:1]), encoding="utf-8")
    e = _same_as_fresh(base, run)
    assert json.loads(e["dashboard"])["review"] == json.loads(a["dashboard"])["review"] | \
        {"decided": 1, "open": 7, "by_decision": {"keep": 1}, "by_retention": {"keep": 1},
         "by_access_decision": {"open": 1}, "agree_with_pipeline": 1}
    log.unlink()
    f = _same_as_fresh(base, run)                                 # and the log removed altogether
    assert f == a
    assert post(base, {"file_uid": "u2", "decision": "keep"})[0] == 201      # a save recreates it
    _same_as_fresh(base, run)


def test_a_changed_answer_key_or_run_is_read_again(server):
    base, run = server
    first = json.loads(_same_as_fresh(base, run)["score"])
    key = run.parent.parent / "labels" / "demo" / "ground_truth.jsonl"
    time.sleep(0.01)
    key.write_text("".join(json.dumps(l) + "\n" for l in LABELS[:3]), encoding="utf-8")
    second = json.loads(_same_as_fresh(base, run)["score"])
    assert second["scored"] == 3 and first["scored"] == 8
    # the run's own table rewritten: the row counts follow
    tri = run / "triage.csv"
    text = tri.read_text(encoding="utf-8").replace(",keep_core,", ",low_value,")
    tri.write_text(text, encoding="utf-8")
    os.utime(tri, (time.time() + 5, time.time() + 5))
    third = json.loads(_same_as_fresh(base, run)["dashboard"])
    assert third["buckets"].get("keep_core") is None and third["buckets"]["low_value"] == 2


def test_the_log_is_parsed_once_while_it_does_not_change(server, monkeypatch):
    base, run = server
    post(base, {"file_uid": "u1", "decision": "keep"})
    calls = []
    real = rs.read_decisions
    monkeypatch.setattr(rs, "read_decisions", lambda *a, **k: calls.append(1) or real(*a, **k))
    scored = []
    real_score = rs._score_run
    monkeypatch.setattr(rs, "_score_run", lambda *a, **k: scored.append(1) or real_score(*a, **k))
    for _ in range(3):
        _served(base)
    assert calls == [] and len(scored) <= 1                       # already parsed by the save above
    post(base, {"file_uid": "u2", "decision": "keep"})          # a save adds to what is remembered
    _served(base)
    assert calls == [] and len(scored) <= 2
    with open(run / "decisions.jsonl", "a", encoding="utf-8") as fh:
        fh.write("\n")
    _served(base)
    assert len(calls) == 1                                        # the file changed: read once more, then remembered
    _served(base)
    assert len(calls) == 1


def test_saves_from_several_browsers_at_once_all_land(server):
    base, run = server
    uids = [f[0] for f in FILES]
    errors = []

    def save(i):
        try:
            code, _ = post(base, {"file_uid": uids[i % len(uids)], "retention": "keep", "note": f"n{i}"})
            if code != 201:
                errors.append(code)
        except Exception as e:                                   # noqa: BLE001
            errors.append(repr(e))
    threads = [threading.Thread(target=save, args=(i,)) for i in range(40)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert len((run / "decisions.jsonl").read_text(encoding="utf-8").splitlines()) == 40
    got = _same_as_fresh(base, run)
    assert json.loads(got["dashboard"])["review"]["decided"] == len(uids)
    assert sum(len(j(base, f"/api/runs/demo/files/{u}")["history"]) for u in uids) == 40
