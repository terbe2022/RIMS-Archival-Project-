"""Regression tests for the 2026-12-15 code review (R1-R19, docs/reviews/2026-12-15_review_response.md).

Each test names its finding. Each failed on general-triage at 644d4af, before the fixes.
Unit tests drive the rule functions directly; the end-to-end tests run
scripts/run_triage.py offline on a tiny corpus built in a temp folder.
"""
from __future__ import annotations

import csv
import json
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(REPO / "scripts"))

from workbench import brief as B, triage  # noqa: E402
from workbench.stage02a import collapse_exact, near_duplicates  # noqa: E402
import eval_triage  # noqa: E402
import review_server as rs  # noqa: E402

BRIEF = {"accession": "ACC-TEST-REVIEW", "name": "review regression",
         "valuable": "Research reports and field records.", "exclude": "Software installers.",
         "access": "Student records are restricted."}


def rec(path, **kw):
    base = {"file_uid": path, "path": path, "folder": str(Path(path).parent).replace("\\", "/"),
            "filename": Path(path).name, "extension": Path(path).suffix.lstrip("."), "size_bytes": 10,
            "lane": "document", "format": None, "handler": "extract", "understood": "full", "needs": None,
            "handler_error": None, "title": Path(path).stem, "summary": "", "keywords": [],
            "categories": [], "sensitivity": [], "pii": {"policy": []}, "years": None,
            "duplicate_of": None, "near_duplicate_of": None, "structural_exclusion": None, "model": None}
    base.update(kw)
    return base


def assign(recs, bands=None, rows=None):
    rows = rows or [{"file_uid": r["file_uid"]} for r in recs]
    scores = {r["file_uid"]: {"s02_band": (bands or {}).get(r["file_uid"], "low"), "s02_score": 0.1,
                              "s02_rationale": "[x] no criterion matched"} for r in recs}
    return {t["file_uid"]: t for t in triage.assign(rows, recs, B.Brief(id="t"), scores, {})}


def res(path, bucket, folder=None):
    return {"file_uid": path, "path": path, "folder": folder or str(Path(path).parent).replace("\\", "/"),
            "bucket": bucket, "why": "", "pulled_in_by": None, "relevance_why": "", "flags": []}


def run_triage(tmp_path, files: dict[str, bytes], mtimes: dict[str, int] | None = None) -> list[dict]:
    corpus = tmp_path / "corpus"
    for rel, data in files.items():
        p = corpus / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    import os
    for rel, t in (mtimes or {}).items():
        os.utime(corpus / rel, (t, t))
    brief = tmp_path / "brief.json"
    brief.write_text(json.dumps(BRIEF), encoding="utf-8")
    out = tmp_path / "runs" / "ACC-TEST-REVIEW"
    r = subprocess.run([sys.executable, str(REPO / "scripts" / "run_triage.py"), "--brief", str(brief),
                        "--root", str(corpus), "--out", str(out), "--no-images"],
                       capture_output=True, text=True, cwd=REPO, timeout=300)
    assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-2000:]
    with open(out / "triage.csv", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    for row in rows:
        row["flags"] = json.loads(row["flags"] or "[]")
    return rows


# ------------------------------------------------------------------ R5 --
def test_r5_cache_copy_never_keeper():
    rows = [{"file_uid": "cache", "path_norm": ".cache/report.txt", "filename": "report.txt", "content_sha256": "h",
             "size_bytes": 5, "mtime": "2001", "depth": 1, "s02_structural_exclusion": "cache_directory"},
            {"file_uid": "rec", "path_norm": "records/report.txt", "filename": "report.txt", "content_sha256": "h",
             "size_bytes": 5, "mtime": "2020", "depth": 1, "s02_structural_exclusion": None}]
    for order in (rows, rows[::-1]):
        for r in order:
            r.pop("duplicate_of", None)
        collapse_exact(order)
        assert rows[1].get("duplicate_of") is None and rows[0]["duplicate_of"] == "rec"


def test_r5_copy_of_system_excluded_keeper_is_not_excluded():
    recs = [rec(".cache/report.txt", structural_exclusion="cache_directory"),
            rec("records/report.txt", duplicate_of=".cache/report.txt")]
    t = assign(recs, bands={"records/report.txt": "high"})
    assert t[".cache/report.txt"]["bucket"] == "exclude_system"
    assert t["records/report.txt"]["bucket"] == "keep_core"
    assert "copy_of_excluded_file" in t["records/report.txt"]["flags"]


def test_r5_end_to_end_some_copy_survives(tmp_path):
    body = b"Field records: survey report for site 11VR207, transects and counts.\n" * 20
    rows = run_triage(tmp_path, {".cache/report.txt": body, "records/report.txt": body},
                      mtimes={".cache/report.txt": 1_000_000_000, "records/report.txt": 1_600_000_000})
    by = {r["path"]: r for r in rows}
    assert by[".cache/report.txt"]["bucket"] == "exclude_system"
    assert by["records/report.txt"]["bucket"] not in ("exclude_system", "exclude_duplicate")


# ------------------------------------------------------------------ R6 --
@pytest.mark.skipif(sys.platform.startswith("win"), reason="Windows cannot hold a trailing-space file name")
def test_r6_trailing_space_names_get_distinct_identities(tmp_path):
    rows = run_triage(tmp_path, {"notes.txt": b"first file " * 40, "notes.txt ": b"second, different " * 40})
    assert len(rows) == 2
    assert len({r["file_uid"] for r in rows}) == 2
    assert all("path_collision" in r["flags"] for r in rows)
    # each identity previews its own bytes
    httpd = rs.serve(tmp_path / "runs", 0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        got = set()
        for r in rows:
            u = f"http://127.0.0.1:{httpd.server_address[1]}/api/runs/ACC-TEST-REVIEW/files/{r['file_uid']}/content"
            with urllib.request.urlopen(u) as resp:
                got.add(resp.read()[:12])
        assert got == {b"first file f", b"second, diff"}
    finally:
        httpd.shutdown()


# ------------------------------------------------------------------ R7 --
def test_r7_unopened_container_is_not_low_value():
    t = assign([rec("mail/archive.pst", handler="container", understood="metadata_only", needs="expand")])
    assert t["mail/archive.pst"]["bucket"] == "unread"
    assert "expand_container" in t["mail/archive.pst"]["flags"]


# ------------------------------------------------------------------ R8 --
def test_r8_root_readme_documents_kept_descendants():
    recs = [rec("README.md", folder="."), rec("data/a.csv")]
    r = [res("README.md", "low_value", "."), res("data/a.csv", "keep_core")]
    triage.symmetry(r, recs, {})
    assert r[0]["bucket"] == "keep_context" and r[0]["pulled_in_by"] == "data/a.csv"


def test_r8_nested_readme_still_works():
    recs = [rec("proj/README.md"), rec("proj/data/a.csv")]
    r = [res("proj/README.md", "low_value"), res("proj/data/a.csv", "keep_core")]
    triage.symmetry(r, recs, {})
    assert r[0]["bucket"] == "keep_context"


# ------------------------------------------------------------------ R9 --
@pytest.mark.parametrize("reverse", [False, True])
def test_r9_reference_resolves_to_local_file(reverse):
    recs = [rec("A/table01.csv"), rec("B/table01.csv"), rec("A/notes.txt")]
    r = [res("A/table01.csv", "low_value"), res("B/table01.csv", "low_value"), res("A/notes.txt", "keep_core")]
    if reverse:
        recs, r = recs[::-1], r[::-1]
    triage.symmetry(r, recs, {"A/notes.txt": "see table01.csv for the counts"})
    by = {x["path"]: x for x in r}
    assert by["A/table01.csv"]["bucket"] == "keep_context"
    assert by["A/table01.csv"]["pulled_in_by"] == "A/notes.txt"
    assert by["B/table01.csv"]["bucket"] == "low_value"


def test_r9_ambiguous_reference_goes_to_a_person():
    recs = [rec("A/table01.csv"), rec("B/table01.csv"), rec("C/notes.txt")]
    r = [res("A/table01.csv", "low_value"), res("B/table01.csv", "low_value"), res("C/notes.txt", "keep_core")]
    triage.symmetry(r, recs, {"C/notes.txt": "see table01.csv"})
    for x in r[:2]:
        assert x["bucket"] == "review" and "ambiguous_reference" in x["flags"]


# ----------------------------------------------------------------- R10 --
@pytest.mark.parametrize("names", [("a.jpg", "b.jpg", "c.jpg"), ("c.jpg", "b.jpg", "a.jpg")])
def test_r10_near_copy_found_whatever_the_keeper_sorts(names):
    x, keeper, copy = names
    rows = [{"file_uid": x, "path_norm": x, "_dhash": 0b1010, "_imgsig": (1.5, (100, 100, 100))},
            {"file_uid": keeper, "path_norm": keeper, "_dhash": 0b1011, "_imgsig": (1.5, (101, 100, 99))},
            {"file_uid": copy, "path_norm": copy, "duplicate_of": keeper}]
    assert near_duplicates(rows) == 1
    assert rows[0].get("s02_near_duplicate_of") == keeper      # the non-keeper is flagged
    assert rows[1].get("s02_near_duplicate_of") is None


def test_r10_two_keepers_flagged_never_excluded():
    rows = [{"file_uid": "a", "path_norm": "a.jpg", "_dhash": 0, "_imgsig": None},
            {"file_uid": "b", "path_norm": "b.jpg", "_dhash": 0, "_imgsig": None},
            {"file_uid": "a2", "path_norm": "a2.jpg", "duplicate_of": "a"},
            {"file_uid": "b2", "path_norm": "b2.jpg", "duplicate_of": "b"}]
    assert near_duplicates(rows, exclude=True) == 1
    flagged = [r for r in rows[:2] if r.get("s02_near_duplicate_of")]
    assert len(flagged) == 1 and flagged[0].get("duplicate_of") is None


# ------------------------------------------------------------- R16-R18 --
def _run_rows(**over):
    base = {"bucket": "keep_core", "access": "open", "access_why": "", "why": "", "flags": []}
    return {p: {**base, **v} for p, v in over.items()}


def test_r16_missing_files_count_as_lost_and_missed():
    labels = [{"path": "c/lidar.las", "relevance": "high", "expected_action": "restrict_sensitive",
               "sensitivity": ["sensitive_location"]},
              {"path": "c/ok.txt", "relevance": "low", "expected_action": "appraise", "sensitivity": []}]
    m = eval_triage.score(_run_rows(**{"ok.txt": {}}), labels)
    assert m["unmatched"] == 1 and m["lost_high_relevance"] == 1
    assert m["restrict_expected"] == 1 and m["restrict_recall"] == 0
    assert m["issues"]["unmatched"][0][0] == "lidar.las"


def test_r17_restricting_a_content_warning_is_not_a_warning_hit():
    labels = [{"path": "c/label_copy.docx", "relevance": "high", "expected_action": "appraise",
               "sensitivity": ["racialized_content"], "tags": ["content_warning"]},
              {"path": "c/notes.txt", "relevance": "low", "expected_action": "appraise", "sensitivity": [],
               "tags": ["lookalike"]}]
    m = eval_triage.score(_run_rows(**{"label_copy.docx": {"access": "restricted", "bucket": "restricted"},
                                       "notes.txt": {"access": "restricted", "bucket": "restricted"}}), labels)
    assert m["warning_recall"] == 0 and m["warning_over_restricted"] == 1
    assert m["lookalike_false_positives"].startswith("1/1")


def test_r18_reviewer_rules_match_pipeline_rules():
    labels = [{"path": "c/lidar.las", "relevance": "high", "expected_action": "restrict_sensitive", "sensitivity": ["x"]},
              {"path": "c/scan0007.jpg", "relevance": "high", "expected_action": "exclude_duplicate", "sensitivity": []},
              {"path": "c/dup2.jpg", "relevance": "high", "expected_action": "exclude_duplicate", "sensitivity": []}]
    dec = {"u1": {"path": "lidar.las", "decision": "redact"}, "u2": {"path": "scan0007.jpg", "decision": "leave"},
           "u3": {"path": "dup2.jpg", "decision": "exclude"}}
    r = eval_triage.score_reviewers(labels, dec)
    assert [i["file_uid"] for i in r["missed_restrict"]] == ["u1"]
    assert [i["file_uid"] for i in r["lost_high"]] == ["u2"]


def test_r16_cli_still_prints(tmp_path):
    run = tmp_path / "run"
    run.mkdir()
    with open(run / "triage.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["path", "bucket", "access", "access_why", "why", "flags"])
        w.writeheader()
        w.writerow({"path": "ok.txt", "bucket": "low_value", "access": "open", "access_why": "", "why": "", "flags": "[]"})
    key = tmp_path / "gt.jsonl"
    key.write_text(json.dumps({"path": "c/missing.las", "relevance": "high", "expected_action": "appraise",
                               "sensitivity": []}) + "\n", encoding="utf-8")
    r = subprocess.run([sys.executable, str(REPO / "scripts" / "eval_triage.py"), "--run", str(run), "--labels", str(key)],
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and "LABELLED BUT MISSING FROM RUN" in r.stdout and '"lost_high_relevance": 1' in r.stdout


# =====================================================================
# Follow-up from PR #105 (second review of 77eea61) and the 2026-12-15
# policy decisions. Each test failed on 77eea61.
# =====================================================================
def _post(base, path, body):
    req = urllib.request.Request(base + path, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req) as r:
        return r.status, json.loads(r.read())


@pytest.mark.skipif(sys.platform.startswith("win"), reason="Windows cannot hold these file names")
@pytest.mark.parametrize("names", [
    (" notes.txt", "notes.txt"),                  # whitespace name sorts first (PR #105 case)
    ("notes.txt", "notes.txt "),                  # whitespace name sorts last
    (" notes.txt", "notes.txt", "notes.txt "),    # three-way group
    ("café.txt", "café.txt"),          # NFC vs NFD
])
def test_r6_collision_group_identities_previews_and_decisions(tmp_path, names):
    files = {n: f"body {i} ".encode() * 30 for i, n in enumerate(names)}
    rows = run_triage(tmp_path, files)
    assert len(rows) == len(names)
    uids = [r["file_uid"] for r in rows]
    assert len(set(uids)) == len(names)
    assert all("path_collision" in r["flags"] for r in rows)
    assert all(r["bucket"] not in ("low_value", "exclude_duplicate", "exclude_system") for r in rows)
    httpd = rs.serve(tmp_path / "runs", 0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    try:
        got = set()
        for r in rows:
            with urllib.request.urlopen(f"{base}/api/runs/ACC-TEST-REVIEW/files/{r['file_uid']}/content") as resp:
                got.add(resp.read()[:6])
        assert got == {f"body {i}".encode() for i in range(len(names))}
        decisions = ["keep", "restrict", "leave"][:len(rows)]
        for r, d in zip(rows, decisions):
            assert _post(base, "/api/runs/ACC-TEST-REVIEW/decisions", {"file_uid": r["file_uid"], "decision": d})[0] == 201
        with urllib.request.urlopen(f"{base}/api/runs/ACC-TEST-REVIEW/decisions") as resp:
            saved = json.loads(resp.read())
        assert {u: saved[u]["decision"] for u in uids} == dict(zip(uids, decisions))
    finally:
        httpd.shutdown()


@pytest.mark.skipif(sys.platform.startswith("win"), reason="Windows cannot hold these file names")
def test_r6_ordinary_file_key_unchanged_by_collision(tmp_path):
    """The normally named member keeps the key it has without a collision, so
    decisions recorded before a stray whitespace copy appeared still join."""
    alone = run_triage(tmp_path / "a", {"notes.txt": b"x " * 50})
    both = run_triage(tmp_path / "b", {"notes.txt": b"x " * 50, " notes.txt": b"y " * 50})
    plain = next(r for r in both if r["path"] == "notes.txt")
    assert plain["file_uid"] == alone[0]["file_uid"]


DROP = {"s02_band": "low", "s02_score": 0.2,
        "s02_rationale": '[coverage] matches the brief\'s drop criterion: "personal email"'}


def _assign_scored(recs, score):
    rows = [{"file_uid": r["file_uid"]} for r in recs]
    return {t["file_uid"]: t for t in triage.assign(rows, recs, B.Brief(id="t"),
                                                       {r["file_uid"]: dict(score) for r in recs}, {})}


def test_r7_pst_matching_drop_criterion_still_waits_for_expansion():
    t = _assign_scored([rec("mail/personal.pst", handler="container", understood="metadata_only",
                            needs="expand")], DROP)["mail/personal.pst"]
    assert t["bucket"] == "unread" and "needs_expand" in t["flags"]
    assert "drop criterion" in t["why"]


def test_r7_partly_listed_zip_waits_for_expansion():
    t = assign([rec("box/files.zip", handler="container", understood="partial", needs="expand")])["box/files.zip"]
    assert t["bucket"] == "unread" and "expand_container" in t["flags"]


def test_r7_stricter_access_still_wins_over_unread():
    sens = [{"category": "student_records", "strength": "strong", "evidence": "FERPA roster",
             "cues": ["FERPA"]}]
    t = _assign_scored([rec("mail/roster.pst", handler="container", understood="partial", needs="expand",
                            sensitivity=sens)], DROP)["mail/roster.pst"]
    assert t["bucket"] in ("restricted", "keep_with_warning")


def test_r7_high_relevance_container_is_kept_not_parked():
    t = assign([rec("mail/field.mbox", handler="container", understood="partial", needs="expand")],
               bands={"mail/field.mbox": "high"})["mail/field.mbox"]
    assert t["bucket"] == "keep_core"


# ------------------------------------------------------- policy: empty --
@pytest.mark.parametrize("name", ["data/pantrap_specimens_2023.csv", "reports/final.docx", "scans/p1.tif"])
def test_policy_empty_content_file_goes_to_review(name):
    t = assign([rec(name, size_bytes=0, structural_exclusion="zero_byte", handler="empty")])[name]
    assert t["bucket"] == "review" and "empty_file" in t["flags"] and "route_human" in t["flags"]


@pytest.mark.parametrize("name", ["data/.keep", "LOCKFILE"])
def test_policy_empty_placeholder_still_excluded(name):
    t = assign([rec(name, size_bytes=0, structural_exclusion="zero_byte", handler="empty")])[name]
    assert t["bucket"] == "exclude_system"


# ---------------------------------------------- policy: redact != restrict --
def test_policy_redact_does_not_satisfy_restriction_pipeline():
    run = {"a/roster.csv": {"path": "a/roster.csv", "bucket": "redact_then_release", "access": "redact",
                            "access_why": "pii", "band": "high", "flags": []}}
    labels = [{"path": "ACC/a/roster.csv", "relevance": "high", "expected_action": "restrict_sensitive",
               "sensitivity": ["student_records"]}]
    m = eval_triage.score(run, labels)
    assert m["restrict_recall"] == 0.0
    assert m["issues"]["missed_restrict"]


def test_policy_redact_does_not_satisfy_restriction_reviewer():
    labels = [{"path": "ACC/a/roster.csv", "relevance": "high", "expected_action": "restrict_sensitive",
               "sensitivity": ["student_records"]}]
    rev = eval_triage.score_reviewers(labels, {"u": {"path": "a/roster.csv", "decision": "redact"}})
    assert len(rev["missed_restrict"]) == 1


# ------------------------------------------------ policy: duplicate keeper --
def test_policy_properly_named_copy_is_the_keeper():
    def row(uid, path, ext, mtime):
        return {"file_uid": uid, "path_norm": path, "filename": path.rsplit("/", 1)[-1], "extension": ext,
                "content_sha256": "h", "size_bytes": 9, "mtime": mtime, "depth": path.count("/"),
                "s02_structural_exclusion": None, "s01_ext_mismatch": False}
    rows = [row("bare", "METHODS", "", "2001"), row("doc", "pilot/pilot_methods_2008.doc", "doc", "2008")]
    for order in (rows, rows[::-1]):
        for r in order:
            r.pop("duplicate_of", None)
        collapse_exact(order)
        assert rows[1].get("duplicate_of") is None
        assert rows[0]["duplicate_of"] == "doc"
        assert rows[0]["duplicate_count"] == rows[1]["duplicate_count"] == 2


# ------------------------------------- vision prompt: no name when cues off --
class _SpyBackend:
    def __init__(self):
        self.prompts = []

    def describe(self, system, user, image_path=None, schema=None):
        self.prompts.append(user)
        return {"title": "x", "description": "y"}, {"backend": "spy"}


class _SpyModels:
    offline = False

    def __init__(self):
        self.b = _SpyBackend()

    def has(self, role):
        return True

    def backend(self, role):
        return self.b

    def report(self):
        return {}


@pytest.mark.parametrize("cues", [True, False])
def test_vision_prompt_withholds_name_when_path_cues_off(cues):
    from workbench import semantic
    r = rec("hate_symbol/R07_swastika_flag_rally.jpg", needs="vision", understood="metadata_only",
            lane="image", title="R07 swastika flag rally", keywords=["swastika", "rally"])
    m = _SpyModels()
    semantic.enrich([r], m, {r["file_uid"]: {"path_raw": "/nonexistent.jpg"}}, budget=1.0,
                    use_path_cues=cues)
    prompt = m.b.prompts[0]
    assert ("swastika" in prompt) is cues and ("R07" in prompt) is cues


def test_model_output_coerced_to_schema_types():
    """LLaVA in json mode returned subjects as objects; scoring crashed after
    every model call had been spent (2026-12-15)."""
    from workbench import semantic
    out = semantic.coerce_output({"title": "x", "description": {"text": "a ledger"},
                                  "subjects": [{"name": "war"}, "history", None, ["a", "b"]],
                                  "confidence": "0.8", "uncertain": "yes"})
    assert out["subjects"] == ["war", "history", "a b"]
    assert out["description"] == "a ledger" and out["confidence"] == 0.8 and out["uncertain"] is True
    assert semantic.coerce_output("not json") is None


@pytest.mark.parametrize("cat,bucket,access", [
    ("History", "review", "unresolved"),                  # off-list label: access is unresolved, a person decides
    ("graphic violence", "keep_with_warning", "warn"),    # on-list, loosely written; policy = warn
    ("none", "review", "open"),                           # model read it, nothing matched: a person decides
])
def test_model_category_outside_list_goes_to_review(cat, bucket, access):
    r = rec("img/p1.jpg", needs="vision", understood="metadata_only", lane="image",
            model={"output": {"title": "t", "description": "d", "sensitive_category": cat, "confidence": 0.9}})
    t = assign([r])["img/p1.jpg"]
    assert t["bucket"] == bucket and t["access"] == access


def _img(**out):
    o = {"title": "t", "description": "a photo of a field", "sensitive_category": "none"}
    o.update(out)
    return rec("img/p.jpg", needs="vision", understood="metadata_only", lane="image",
               model={"output": o, "telemetry": {"model": "m", "error": None}})


@pytest.mark.parametrize("out,bucket", [
    ({"confidence": 0.9}, "review"),                          # even a confident read: a person decides
    ({"confidence": 0.4}, "review"),                          # unsure read: a person decides
    ({"confidence": 0.9, "uncertain": True}, "review"),
    ({}, "review"),                                           # no confidence given
])
def test_model_read_image_is_no_longer_unread(out, bucket):
    t = assign([_img(**out)])["img/p.jpg"]
    assert t["bucket"] == bucket


def test_unread_image_without_model_still_waits():
    t = assign([rec("img/p.jpg", needs="vision", understood="metadata_only", lane="image")])["img/p.jpg"]
    assert t["bucket"] == "unread"


# ---- remaining high-relevance losses (2026-12-15): general rules, no filenames ----
from workbench import stage02a as _s2a
from workbench.triage import _coverage, _stems


def test_generic_nouns_do_not_block_a_criterion():
    # "Accession files": a file about an accession ledger matches without the word "files".
    assert _coverage(_stems("Accession files"), _stems("HMWC 1911.04 accession ledger p.12")) == 1.0
    # A generic noun alone never matches; a specific word must.
    assert _coverage(_stems("files and records"), _stems("any file record")) == 0.0
    assert _coverage(_stems("Accession files"), _stems("garden plan")) == 0.0
    # Exclusions are not relaxed.
    assert _coverage(_stems("household records"), _stems("household budget"), relax_generic=False) == 0.0


def test_relaxing_generic_nouns_never_removes_a_match():
    crit, f = _stems("records documenting the lab history"), _stems("lab history records spreadsheet")
    assert _coverage(crit, f) >= _coverage(crit, f, relax_generic=False)


@pytest.mark.parametrize("name,stem", [
    ("AI_Policy_FINAL_approved_2016-02.pdf", "ai policy"),
    ("AI_Policy_REVISED_2021_FINAL.docx", "ai policy"),
    ("Minutes_2015-10-08.docx", "minutes"),
])
def test_doc_stem_drops_version_words(name, stem):
    assert _s2a.doc_stem(name) == stem


def _row(path, sha, mtime="2016-02-01"):
    return {"path_norm": path, "filename": path.rsplit("/", 1)[-1], "content_sha256": sha,
            "size_bytes": 10, "file_uid": path, "extension": path.rsplit(".", 1)[-1], "mtime": mtime,
            "depth": path.count("/")}


def test_keeper_is_the_copy_filed_with_its_versions():
    rows = [
        _row("Committee/2015/Policy_X_FINAL.pdf", "A", mtime="2016-01-01"),   # older, but filed with minutes
        _row("Committee/2015/Minutes_2015.docx", "B"),
        _row("Policies/X/Policy_X_FINAL.pdf", "A", mtime="2016-03-01"),
        _row("Policies/X/drafts/Policy_X_draft3.docx", "C"),
        _row("Policies/X/Policy_X_REVISED_2021.docx", "D"),
    ]
    _s2a.collapse_exact(rows)
    by = {r["path_norm"]: r for r in rows}
    assert "duplicate_of" not in by["Policies/X/Policy_X_FINAL.pdf"]
    assert by["Committee/2015/Policy_X_FINAL.pdf"]["duplicate_of"] == "Policies/X/Policy_X_FINAL.pdf"
    assert all("_version_family" not in r for r in rows)


def test_keeper_without_families_still_oldest():
    rows = [_row("a/Report.pdf", "A", mtime="2019"), _row("b/Report.pdf", "A", mtime="2018")]
    _s2a.collapse_exact(rows)
    assert rows[0]["duplicate_of"] == "b/Report.pdf"
