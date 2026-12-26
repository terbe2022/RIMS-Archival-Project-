"""The static demo is published to a public site, so its builder must fail closed
(security review 2026-12-26, finding 2). Each test plants one kind of private material in a
run and expects either a clean site or a stopped build that leaves no site behind."""
from __future__ import annotations

import csv
import io
import json
import sys
import zipfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(REPO / "scripts"))

import build_static_demo as bsd  # noqa: E402

COLS = ["file_uid", "path", "folder", "filename", "extension", "size_bytes", "bucket", "access", "band", "score",
        "flags", "categories", "why"]
FILES = [("u1", "A/notes.txt", b"Field notes for the survey.\n"),
         ("u2", "A/backup.ini", b"[paths]\nout=S:\\Collections\\exports\nlog=/var/log/backup/run.log\n")]


def make_run(tmp_path: Path, sem_extra: dict | None = None):
    corpus = tmp_path / "corpus"
    run = tmp_path / "runs" / "demo"
    run.mkdir(parents=True)
    for _, path, body in FILES:
        f = corpus / path
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(body)
    with open(run / "triage.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=COLS)
        w.writeheader()
        for uid, path, body in FILES:
            w.writerow({"file_uid": uid, "path": path, "folder": "A", "filename": Path(path).name,
                        "extension": Path(path).suffix.lstrip("."), "size_bytes": len(body), "bucket": "keep_core",
                        "access": "open", "band": "high", "score": 0.9, "flags": "", "categories": "", "why": "test"})
    with open(run / "semantic_layer.jsonl", "w", encoding="utf-8") as fh:
        for uid, path, body in FILES:
            rec = {"file_uid": uid, "path": path, "folder": "A", "filename": Path(path).name,
                   "extension": Path(path).suffix.lstrip("."), "size_bytes": len(body), "lane": "document",
                   "understood": "full", "title": Path(path).stem, "summary": body.decode(), "keywords": [],
                   "categories": [], "sensitivity": [], "pii": {"policy": []}, "model": None}
            if uid == "u1":
                rec.update(sem_extra or {})
            fh.write(json.dumps(rec) + "\n")
    (run / "folders.csv").write_text("folder,files,keep_share,restricted\nA,2,1.0,0\n", encoding="utf-8")
    (run / "run.json").write_text(json.dumps({"root": str(corpus), "files": len(FILES),
                                              "brief": {"purpose": "accession", "id": "T"}}), encoding="utf-8")
    (run / "REPORT.md").write_text(f"# Triage\n\n{len(FILES)} files under `{corpus}`\n", encoding="utf-8")
    return run, corpus


def build(tmp_path, monkeypatch, run, corpus):
    monkeypatch.setattr(bsd, "ALLOWED_ROOT", corpus.resolve())
    out = tmp_path / "site"
    bsd.build({"demo": run}, out)
    return out


def site_text(out: Path) -> str:
    """Every byte the site publishes, bundle members included, as text."""
    parts = []
    for f in sorted(out.rglob("*")):
        if not f.is_file():
            continue
        body = f.read_bytes()
        parts.append(body.decode("latin-1"))
        if f.suffix == ".zip":
            with zipfile.ZipFile(f) as z:
                parts += [z.read(n).decode("latin-1") for n in z.namelist()]
    return "\n".join(parts)


def assert_no_site(tmp_path: Path):
    assert not (tmp_path / "site").exists()
    assert not list(tmp_path.glob(".site*")), "the half-built site was left behind"


def test_clean_run_builds_and_collection_text_is_not_mistaken_for_a_machine_path(tmp_path, monkeypatch):
    run, corpus = make_run(tmp_path)
    out = build(tmp_path, monkeypatch, run, corpus)
    api = out / "static-api" / "runs" / "demo"
    with zipfile.ZipFile(api / "bundle.zip") as z:
        names = set(z.namelist())
        assert json.loads(z.read("run.json"))["root"] == "corpus"
    assert {"triage.csv", "run.json", "REPORT.md", "semantic_layer.jsonl", "folders.csv"} <= names
    text = site_text(out)
    # a config file of the collection names a drive and a log path: that is content, and stays
    assert "S:\\\\Collections\\\\exports" in text and "/var/log/backup/run.log" in text
    for secret in (str(corpus), str(tmp_path), str(REPO)):
        assert secret not in text
    assert_no_site_leftovers = list(tmp_path.glob(".site*"))
    assert not assert_no_site_leftovers


def test_job_and_intake_files_are_never_published(tmp_path, monkeypatch):
    run, corpus = make_run(tmp_path)
    (run / "job.json").write_text(json.dumps({
        "id": "j1", "submitted_by": "jdoe-netid", "work": "/scratch/jobs/j1",
        "source": {"kind": "folder", "path": "/data/archives/REAL_Accession_2026"}}), encoding="utf-8")
    (run / "intake.json").write_text(json.dumps({
        "archivist": "Jane Q. Archivist", "location": "\\\\libfs01\\accessions\\2026\\incoming"}), encoding="utf-8")
    (run / "brief.json").write_text(json.dumps({"contact": "someone"}), encoding="utf-8")
    (run / "decisions.jsonl").write_text(json.dumps({"file_uid": "u1", "decision": "keep", "reviewer": "jdoe"}) + "\n",
                                         encoding="utf-8")
    out = build(tmp_path, monkeypatch, run, corpus)
    with zipfile.ZipFile(out / "static-api" / "runs" / "demo" / "bundle.zip") as z:
        names = set(z.namelist())
    assert not names & {"job.json", "intake.json", "brief.json", "decisions.jsonl"}
    assert all(bsd.bundle_member_allowed(n) for n in names)
    assert not list(out.rglob("job.json")) and not list(out.rglob("intake.json"))
    text = site_text(out)
    for secret in ("jdoe", "REAL_Accession_2026", "Jane Q. Archivist", "libfs01", "/scratch/jobs"):
        assert secret not in text


def test_machine_path_in_a_file_record_stops_the_build(tmp_path, monkeypatch):
    run, corpus = make_run(tmp_path, {"summary": "Copied from /scratch/users/jdoe/staging/notes.txt on ingest."})
    with pytest.raises(SystemExit) as e:
        build(tmp_path, monkeypatch, run, corpus)
    assert "/scratch/users/jdoe" in str(e.value)
    assert_no_site(tmp_path)


@pytest.mark.parametrize("leak", [
    "C:\\Users\\jdoe\\Desktop\\accession\\notes.txt",
    "\\\\libfs01\\accessions\\2026\\notes.txt",
    "file:///Users/jdoe/accession/notes.txt",
    "/home/jdoe/accession/notes.txt",
    "/Users/jdoe/accession/notes.txt",
])
def test_every_kind_of_absolute_location_stops_the_build(tmp_path, monkeypatch, leak):
    run, corpus = make_run(tmp_path, {"title": "notes", "summary": f"source: {leak}"})
    with pytest.raises(SystemExit):
        build(tmp_path, monkeypatch, run, corpus)
    assert_no_site(tmp_path)


def test_non_utf8_member_carrying_a_path_stops_the_build(tmp_path, monkeypatch):
    run, corpus = make_run(tmp_path)
    red = run / "redacted"
    red.mkdir()
    (red / "u1.txt").write_bytes(b"caf\xe9 notes, redacted copy of " + str(corpus).encode() + b"/A/notes.txt\n")
    with pytest.raises(SystemExit) as e:
        build(tmp_path, monkeypatch, run, corpus)
    assert "cannot be checked" in str(e.value)
    assert_no_site(tmp_path)


def test_a_failed_build_also_removes_the_previous_site(tmp_path, monkeypatch):
    run, corpus = make_run(tmp_path)
    out = build(tmp_path, monkeypatch, run, corpus)
    assert (out / "index.html").exists()
    (run / "REPORT.md").write_text("# Triage\n\nrun on host files at /home/jdoe/work/out\n", encoding="utf-8")
    with pytest.raises(SystemExit):
        bsd.build({"demo": run}, out)
    assert_no_site(tmp_path)


def test_reviewer_names_stop_the_build(tmp_path):
    s = bsd.Scrubber([], [])
    api = tmp_path / "static-api"
    api.mkdir()
    (api / "summary.json").write_text(json.dumps({"files": 2, "last": {"reviewer": "jdoe"}}), encoding="utf-8")
    with pytest.raises(SystemExit) as e:
        bsd.verify(api, s)
    assert "reviewer" in str(e.value)
    (api / "summary.json").write_text(json.dumps({"files": 2, "last": {"reviewer": ""}, "reviewers": {"n": 0}}),
                                      encoding="utf-8")
    bsd.verify(api, s)                                    # an empty field and a count are fine
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("decisions_export.csv", "path,decision,reviewer\nA/notes.txt,keep,jdoe\n")
    (api / "bundle.zip").write_bytes(buf.getvalue())
    with pytest.raises(SystemExit) as e:
        bsd.verify(api, s)
    assert "column reviewer" in str(e.value)


def test_verify_refuses_unknown_members_and_unknown_files(tmp_path):
    s = bsd.Scrubber([], [])
    api = tmp_path / "static-api"
    api.mkdir()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("job.json", "{}")
    (api / "bundle.zip").write_bytes(buf.getvalue())
    with pytest.raises(SystemExit) as e:
        bsd.verify(api, s)
    assert "job.json" in str(e.value)
    (api / "bundle.zip").unlink()
    (api / "notes.log").write_text("x", encoding="utf-8")
    with pytest.raises(SystemExit) as e:
        bsd.verify(api, s)
    assert "does not know" in str(e.value)


def test_path_pattern_leaves_relative_paths_and_web_addresses_alone():
    s = bsd.Scrubber([], [])
    fine = {"path": "Documents/Research/Prairie_Bee_Survey/data/raw/pantrap_2016.csv",
            "url": "https://example.org/a/b/c.html", "api": "/api/runs/demo/files/u1/content",
            "text": "ratio 3/4, either/or, 12/16/2026 at 02:00, see http://example.org/x/y and mailto:a@b.org",
            "when": "2026-12-16T02:00:00+00:00", "note": "n/a"}
    assert bsd.member_problems("files.json", json.dumps(fine).encode(), s) == []
    for leak in ("/data/archives/REAL_Accession_2026", "D:/staging/acc", "\\\\srv\\share\\x", "file:///tmp/x/y"):
        assert bsd.member_problems("files.json", json.dumps({"k": f"from {leak} today"}).encode(), s), leak
        assert bsd.member_problems("REPORT.md", f"from {leak} today".encode(), s), leak
    # escaped in JSON, a path is still seen
    assert bsd.member_problems("x.json", b'{"k": "C:\\\\Users\\\\jdoe\\\\x"}', s)
    # binary of an allowed type is not parsed as text, but this build's own paths are still found
    s2 = bsd.Scrubber([Path("/srv/rims/corpus/Desk")], [])
    assert bsd.member_problems("redacted/u1.pdf", b"%PDF-1.4 \xff\xfe /Type/Page", s2) == []
    assert bsd.member_problems("redacted/u1.pdf", b"\xff\xfe /srv/rims/corpus/Desk/a.txt", s2)
    assert bsd.member_problems("redacted/u1.pdf", b"\xff" + "/srv/rims/corpus/Desk".encode("utf-16-le"), s2)


def test_file_list_is_published_in_the_runs_own_order(tmp_path, monkeypatch):
    """The page sorts and exports from files.json as the server does from triage.csv, so the
    two must start from the same order or ties come out differently (differential test)."""
    run, corpus = make_run(tmp_path)
    out = build(tmp_path, monkeypatch, run, corpus)
    items = json.loads((out / "static-api" / "runs" / "demo" / "files.json").read_text(encoding="utf-8"))["items"]
    # both files tie on bucket and score; the server's default list would put backup.ini first
    assert [it["file_uid"] for it in items] == [uid for uid, _, _ in FILES]


def test_listing_a_run_with_no_files_is_not_an_error(monkeypatch):
    calls = []

    def fake_get(base, path):
        calls.append(path)
        return 200, json.dumps({"total": 0, "offset": 0, "items": []}).encode(), "application/json"

    monkeypatch.setattr(bsd, "get", fake_get)
    assert bsd.list_all("http://x/api", "/runs/empty/files") == []
    assert len(calls) == 1


def test_a_page_that_comes_back_empty_before_the_end_still_stops_the_build(monkeypatch):
    monkeypatch.setattr(bsd, "get", lambda base, path: (200, json.dumps({"total": 3, "items": []}).encode(), ""))
    with pytest.raises(SystemExit, match="empty page"):
        bsd.list_all("http://x/api", "/runs/r/files")
