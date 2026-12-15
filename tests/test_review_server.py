"""API tests for scripts/review_server.py: both review UIs are views over this API,
so a feature passes QA here once. Builds a tiny run on the fly, no model, no network."""
from __future__ import annotations

import csv
import json
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
import review_server as rs  # noqa: E402

COLS = ["path", "bucket", "why", "title", "summary", "keywords", "categories", "band", "score", "access",
        "access_why", "flags", "pulled_in_by", "relevance_why", "redacted_copy", "folder", "file_uid"]


def _row(uid, path, bucket, access="open", band="high", score=0.7, flags=(), pulled=""):
    return {"path": path, "bucket": bucket, "why": f"why {uid}", "title": f"title {uid}", "summary": f"summary {uid}",
            "keywords": "[]", "categories": "[]", "band": band, "score": score, "access": access, "access_why": "[]",
            "flags": json.dumps(list(flags)), "pulled_in_by": pulled, "relevance_why": "", "redacted_copy": "",
            "folder": str(Path(path).parent).replace("\\", "/"), "file_uid": uid}


@pytest.fixture()
def server(tmp_path):
    corpus = tmp_path / "corpus"
    (corpus / "A").mkdir(parents=True)
    (corpus / "A" / "notes.txt").write_text("hello archive", encoding="utf-8")
    (corpus / "A" / "page.html").write_text("<script>alert(1)</script>", encoding="utf-8")
    (corpus / "B").mkdir()
    (corpus / "B" / "form.docx").write_bytes(b"PK")
    run = tmp_path / "runs" / "demo"
    (run / "redacted" / "reading_room" / "B").mkdir(parents=True)
    (run / "redacted" / "reading_room" / "B" / "form.docx.txt").write_text("SSN: [SSN]", encoding="utf-8")
    rows = [_row("u1", "A/notes.txt", "keep_core"),
            _row("u2", "A/page.html", "review", band="mid", score=0.4, flags=["route_human"]),
            _row("u3", "B/form.docx", "redact_then_release", access="redact", flags=["contains_pii", "form_with_pii"])]
    with open(run / "triage.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=COLS); w.writeheader(); w.writerows(rows)
    with open(run / "semantic_layer.jsonl", "w", encoding="utf-8") as fh:
        for r, ext in zip(rows, ["txt", "html", "docx"]):
            fh.write(json.dumps({"file_uid": r["file_uid"], "path": r["path"], "extension": ext, "understood": "full",
                                 "needs": None, "summary": r["summary"], "sensitivity": [], "pii": {}}) + "\n")
    (run / "folders.csv").write_text("folder,files,keep_share,restricted\nA,2,0.5,0\nB,1,0,0\n", encoding="utf-8")
    (run / "run.json").write_text(json.dumps({"root": str(corpus), "files": 3, "brief": {"purpose": "accession", "id": "T"}}),
                                  encoding="utf-8")
    key = tmp_path / "labels" / "demo"
    key.mkdir(parents=True)
    with open(key / "ground_truth.jsonl", "w", encoding="utf-8") as fh:
        for lab in [{"path": "corpus/A/notes.txt", "relevance": "high", "sensitivity": [], "expected_action": "keep"},
                    {"path": "corpus/A/page.html", "relevance": "moderate", "sensitivity": [], "expected_action": "route_human_review"},
                    {"path": "corpus/B/form.docx", "relevance": "low", "sensitivity": ["pii_ssn"], "expected_action": "restrict_sensitive"}]:
            fh.write(json.dumps(lab) + "\n")
    httpd = rs.serve(tmp_path / "runs", 0, labels=tmp_path / "labels")
    t = threading.Thread(target=httpd.serve_forever, daemon=True); t.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}", run
    httpd.shutdown()


def get(base, path):
    with urllib.request.urlopen(base + path) as r:
        return r.status, r.headers, r.read()


def post(base, path, body):
    req = urllib.request.Request(base + path, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def j(base, path):
    return json.loads(get(base, path)[2])


def test_features_lists_every_panel_the_js_knows():
    feats = json.loads((REPO / "web" / "review" / "features.json").read_text(encoding="utf-8"))
    js = (REPO / "web" / "review" / "app.js").read_text(encoding="utf-8")
    for p in feats["panels"]:
        assert f"  {p['id']}(" in js, f"panel {p['id']} has no renderer in app.js"
        assert set(p["ui"]) <= {"queue", "workbench"}
    assert set(feats["shortcuts"].values()) <= set(feats["decisions"]) == rs.DECISIONS


def test_runs_and_summary(server):
    base, _ = server
    runs = j(base, "/api/runs")
    assert [r["run"] for r in runs] == ["demo"]
    s = j(base, "/api/runs/demo/summary")
    assert s["files"] == 3 and s["decided"] == 0


def test_files_filters_sort_and_paging(server):
    base, _ = server
    assert j(base, "/api/runs/demo/files")["total"] == 3
    assert [x["file_uid"] for x in j(base, "/api/runs/demo/files")["items"]][0] == "u2"   # review sorts before keep
    assert j(base, "/api/runs/demo/files?bucket=keep_core")["total"] == 1
    assert j(base, "/api/runs/demo/files?access=redact")["items"][0]["file_uid"] == "u3"
    assert j(base, "/api/runs/demo/files?flag=form_with_pii")["total"] == 1
    assert j(base, "/api/runs/demo/files?folder=A")["total"] == 2
    assert j(base, "/api/runs/demo/files?q=notes")["total"] == 1
    page = j(base, "/api/runs/demo/files?sort=path&limit=1&offset=1")
    assert page["total"] == 3 and len(page["items"]) == 1 and page["items"][0]["path"] == "A/page.html"


def test_detail_has_triage_semantic_and_history(server):
    base, _ = server
    d = j(base, "/api/runs/demo/files/u1")
    assert d["triage"]["path"] == "A/notes.txt" and d["semantic"]["extension"] == "txt" and d["history"] == []


def test_decisions_are_appended_and_latest_wins(server):
    base, run = server
    code, e1 = post(base, "/api/runs/demo/decisions", {"file_uid": "u1", "decision": "keep", "reviewer": "qa"})
    assert code == 201 and e1["agrees_with_pipeline"] is True and e1["supersedes"] is None
    code, e2 = post(base, "/api/runs/demo/decisions", {"file_uid": "u1", "decision": "restrict", "relevance": "high",
                                                      "sensitivity": ["medical"], "note": "changed mind"})
    assert code == 201 and e2["agrees_with_pipeline"] is False and e2["supersedes"] == e1["at"]
    lines = (run / "decisions.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2                                            # nothing overwritten
    assert j(base, "/api/runs/demo/decisions")["u1"]["decision"] == "restrict"
    assert len(j(base, "/api/runs/demo/files/u1")["history"]) == 2
    assert j(base, "/api/runs/demo/files?decided=yes")["total"] == 1
    assert j(base, "/api/runs/demo/summary")["decided"] == 1


@pytest.mark.parametrize("body,msg", [
    ({"file_uid": "nope", "decision": "keep"}, "unknown file_uid"),
    ({"file_uid": "u1", "decision": "burn"}, "decision must be"),
    ({"file_uid": "u1", "decision": "keep", "relevance": "huge"}, "relevance must be"),
    ({"file_uid": "u1", "decision": "keep", "sensitivity": ["aliens"]}, "unknown sensitivity"),
    ({"file_uid": "u1", "decision": "keep", "note": "x" * 2001}, "note longer"),
])
def test_bad_decisions_are_refused(server, body, msg):
    base, run = server
    code, err = post(base, "/api/runs/demo/decisions", body)
    assert code == 400 and msg in err["error"]
    assert not (run / "decisions.jsonl").exists()


def test_export_csv_has_labels(server):
    base, _ = server
    post(base, "/api/runs/demo/decisions", {"file_uid": "u3", "decision": "redact", "sensitivity": ["pii_ssn"]})
    _, h, body = get(base, "/api/runs/demo/export.csv")
    rows = list(csv.DictReader(body.decode().splitlines()))
    assert "text/csv" in h["Content-Type"] and len(rows) == 3
    r3 = next(r for r in rows if r["file_uid"] == "u3")
    assert r3["decision"] == "redact" and r3["sensitivity"] == "pii_ssn" and r3["agrees_with_pipeline"] == "True"


def test_content_is_served_safely(server):
    base, _ = server
    code, h, body = get(base, "/api/runs/demo/files/u1/content")
    assert body == b"hello archive" and h["X-Content-Type-Options"] == "nosniff"
    _, h, _ = get(base, "/api/runs/demo/files/u2/content")
    assert h["Content-Type"].startswith("text/plain") and "sandbox" in h["Content-Security-Policy"]   # html never rendered
    with pytest.raises(urllib.error.HTTPError) as e:
        get(base, "/api/runs/demo/files/u3/content")                  # no preview for docx
    assert e.value.code == 415


def test_redacted_copy(server):
    base, _ = server
    assert j(base, "/api/runs/demo/files/u3/redacted")["text"] == "SSN: [SSN]"
    with pytest.raises(urllib.error.HTTPError) as e:
        get(base, "/api/runs/demo/files/u3/redacted?level=everyone")
    assert e.value.code == 400


def test_unknown_run_and_traversal_are_404(server):
    base, _ = server
    for p in ["/api/runs/nope/summary", "/api/runs/..%2F..%2Fetc/summary", "/api/runs/demo/files/zzz"]:
        with pytest.raises(urllib.error.HTTPError) as e:
            get(base, p)
        assert e.value.code == 404


def test_both_pages_are_served(server):
    base, _ = server
    for page in ("queue.html", "workbench.html", "app.js", "features.json"):
        code, _, body = get(base, f"/review/{page}")
        assert code == 200 and body


def test_score_pipeline_vs_answer_key(server):
    base, run = server
    m = j(base, "/api/runs/demo/score")
    assert m["scored"] == 3 and m["unmatched"] == 0
    assert m["restrict_expected"] == 1 and m["restrict_recall"] == 0
    missed = m["issues"]["missed_restrict"]
    assert [i["file_uid"] for i in missed] == ["u3"] and missed[0]["path"] == "B/form.docx"
    assert m["route_human_recall"].startswith("1/1")
    assert m["reviewers"]["decided_with_key"] == 0


def test_score_reviewers_vs_answer_key(server):
    base, run = server
    post(base, "/api/runs/demo/decisions", {"file_uid": "u3", "decision": "keep", "reviewer": "qa"})
    post(base, "/api/runs/demo/decisions", {"file_uid": "u1", "decision": "leave", "reviewer": "qa"})
    post(base, "/api/runs/demo/decisions", {"file_uid": "u2", "decision": "restrict", "reviewer": "qa"})
    r = j(base, "/api/runs/demo/score")["reviewers"]
    assert r["decided_with_key"] == 3
    assert [i["file_uid"] for i in r["missed_restrict"]] == ["u3"]
    assert [i["file_uid"] for i in r["lost_high"]] == ["u1"]
    assert [i["file_uid"] for i in r["restricted_not_sensitive"]] == ["u2"]
    # a later decision supersedes the earlier one
    post(base, "/api/runs/demo/decisions", {"file_uid": "u3", "decision": "restrict", "reviewer": "qa"})
    assert j(base, "/api/runs/demo/score")["reviewers"]["missed_restrict"] == []


def test_score_without_answer_key_is_404(server, tmp_path):
    base, run = server
    (tmp_path / "labels" / "demo" / "ground_truth.jsonl").unlink()
    with pytest.raises(urllib.error.HTTPError) as e:
        get(base, "/api/runs/demo/score")
    assert e.value.code == 404
