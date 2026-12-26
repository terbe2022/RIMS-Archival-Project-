"""Regression tests for the Workbench demo review of 2026-12-17 (14 findings).
Each test names the finding it holds. Small runs are built on the fly: no model, no network."""
from __future__ import annotations

import csv
import io
import json
import sys
import threading
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(REPO / "scripts"))

from workbench import brief as B, relevance, triage  # noqa: E402
import build_static_demo as bsd  # noqa: E402
import eval_triage  # noqa: E402
import review_server as rs  # noqa: E402


# ------------------------------------------------------------------ triage helpers
def rec(path, **kw):
    base = {"file_uid": path, "path": path, "folder": str(Path(path).parent).replace("\\", "/"),
            "filename": Path(path).name, "extension": Path(path).suffix.lstrip("."), "size_bytes": 10,
            "lane": "document", "format": None, "handler": "extract", "understood": "full", "needs": None,
            "handler_error": None, "title": Path(path).stem, "summary": "", "keywords": [],
            "categories": [], "sensitivity": [], "pii": {"policy": []}, "years": None,
            "duplicate_of": None, "near_duplicate_of": None, "structural_exclusion": None, "model": None}
    base.update(kw)
    return base


def img(**out):
    o = {"title": "t", "description": "a photo of a field", "sensitive_category": "none"}
    o.update(out)
    o = {k: v for k, v in o.items() if v is not None}
    return rec("img/p.jpg", needs="vision", understood="metadata_only", lane="image",
               model={"output": o, "telemetry": {"model": "m", "error": None}})


def assign(recs, bands=None):
    scores = {r["file_uid"]: {"s02_band": (bands or {}).get(r["file_uid"], "low"), "s02_score": 0.1,
                              "s02_rationale": "[x] no criterion matched"} for r in recs}
    return {t["file_uid"]: t for t in triage.assign([{"file_uid": r["file_uid"]} for r in recs], recs,
                                                    B.Brief(id="t"), scores, {})}


# ------------------------------------------------------------- finding 06: model answers
@pytest.mark.parametrize("out,state,access", [
    ({"sensitive_category": "none"}, "none", "open"),
    ({"sensitive_category": "None identified"}, "none", "open"),               # a spelling of none
    ({"sensitive_category": "hate_symbol"}, "recognised", "warn"),
    ({"sensitive_category": "war_military"}, "unrecognised", "unresolved"),
    ({"sensitive_category": "clinical/medical"}, "unrecognised", "unresolved"),   # names a restricted category: no guess
    ({"sensitive_category": "classical_nude"}, "unrecognised", "unresolved"),     # names an open category: not opened
    ({"sensitive_category": "human_remains", "uncertain": True}, "uncertain", "unresolved"),
    ({"sensitive_category": None, "uncertain": True}, "no_answer", "unresolved"),
    ({"sensitive_category": None}, "no_answer", "unresolved"),
])
def test_only_an_explicit_none_reads_as_no_concern(out, state, access):
    t = assign([img(**out)])["img/p.jpg"]
    assert t["model_answer"] == state and t["access"] == access
    if access == "unresolved":
        assert t["bucket"] == "review" and {"access_unresolved", "route_human"} <= set(t["flags"])
        assert "access review required" in "; ".join(t["access_why"])
    else:
        assert "access_unresolved" not in t["flags"]


@pytest.mark.parametrize("label,cat", [("Nazi imagery", "hate_symbol"), ("minstrel posters", "racialized_content"),
                                       ("graphic_violence_or_disturbing_content", "graphic_violence")])
def test_off_list_label_naming_a_statement_category_gets_the_statement(label, cat):
    t = assign([img(sensitive_category=label)])["img/p.jpg"]
    assert t["model_answer"] == "unrecognised" and t["access"] == "warn" and t["bucket"] == "keep_with_warning"
    assert f"read as {cat}" in "; ".join(t["access_why"])
    # still recorded as off-list and still sent to a person
    assert {"model_category_unrecognised", "access_unresolved", "route_human"} <= set(t["flags"])


def test_category_alias_needs_exactly_one_category():
    assert triage.category_alias("racist_nazi_poster") == "" and triage.category_alias("historical_photograph") == ""


def test_model_answer_keeps_the_models_own_words():
    r = img(sensitive_category="Nazi imagery", sensitive_rationale="A flag with a swastika.")
    a = triage.model_answer(r)
    assert a == {"state": "unrecognised", "category": "nazi_imagery", "reason": "A flag with a swastika."}
    assert triage.model_answer(rec("a.txt"))["state"] == "not_asked"
    failed = img(); failed["model"]["telemetry"]["error"] = "timeout"
    assert triage.model_answer(failed)["state"] == "failed"


def test_stricter_level_is_kept_and_unresolved_evidence_still_flagged():
    r = img(sensitive_category="violent stuff")
    r["sensitivity"] = [{"category": "human_remains", "strength": "strong", "cues": ["skeleton"], "evidence": "skeleton"}]
    t = assign([r])["img/p.jpg"]
    assert t["access"] == "restricted" and t["bucket"] == "restricted"
    assert "access_unresolved" in t["flags"] and "route_human" in t["flags"]


# ------------------------------------------------------ finding 09: placeholder descriptions
@pytest.mark.parametrize("text,usable", [
    ("No description provided.", False), ("no description", False), ("N/A", False), ("", False),
    ("None.", False), ("Description not available", False),
    ("Nude", True), ("A ledger page with handwritten entries.", True), ("No people are visible in this street scene.", True),
])
def test_placeholder_is_not_a_description(text, usable):
    r = img(description=text)
    assert bool(triage.model_description(r)) is usable
    assert triage._model_read(r) is usable


def test_placeholder_description_leaves_the_file_unread_and_unable():
    r = img(description="No description provided.")
    t = assign([r])["img/p.jpg"]
    assert t["bucket"] == "unread" and "needs_vision" in t["flags"]
    assert rs._unable(t, r) is True and rs.model_assessment(r) == "no_description"
    good = img()
    assert rs._unable(assign([good])["img/p.jpg"], good) is False and rs.model_assessment(good) == "described"
    assert rs.model_assessment(rec("a.txt")) == "not_sent"


# --------------------------------------------- finding 08: collecting value vs review ranking
def test_access_instruction_raises_the_ranking_not_the_collecting_value():
    prof = relevance.build_profile({"accession": "T", "valuable": "Research reports and field survey records.",
                                    "exclude": "Software installers.",
                                    "access": "Photographs showing human remains or burials are restricted."})
    row = {"path_norm": "misc/p.jpg", "filename": "p.jpg",
           "s04_description": "photographs showing human remains burials restricted excavation"}
    s = relevance.score_row(row, prof)
    assert s["s02_band"] in ("mid", "high") and s["s02_collecting_band"] == "low" and s["s02_raised_by_access"] is True
    assert "access instruction" in s["s02_rationale"] and "collecting value on its own is Low" in s["s02_rationale"]
    row = {"path_norm": "r/report.pdf", "filename": "report.pdf",
           "s04_description": "research reports field survey records annual summary"}
    s = relevance.score_row(row, prof)
    assert s["s02_collecting_band"] == s["s02_band"] and s["s02_raised_by_access"] is False


def test_triage_row_carries_both_bands():
    r = rec("a/x.txt")
    scores = {"a/x.txt": {"s02_band": "mid", "s02_score": 0.4, "s02_collecting_band": "low",
                          "s02_collecting_score": 0.1, "s02_raised_by_access": True, "s02_rationale": "[x] why"}}
    t = triage.assign([{"file_uid": "a/x.txt"}], [r], B.Brief(id="t"), scores, {})[0]
    assert (t["band"], t["collecting_band"], t["raised_by_access"]) == ("mid", "low", True)
    assert t["bucket"] == "review"          # routing still follows the raised ranking: nothing drops out of sight


# ------------------------------------------------------------- finding 05: the scorecard
def _lab(path, action="keep", sens=(), rel="low", tags=()):
    return {"path": "corpus/" + path, "relevance": rel, "sensitivity": list(sens), "expected_action": action,
            "tags": list(tags)}


def _t(bucket, access="open", flags=()):
    return {"bucket": bucket, "access": access, "why": "", "access_why": "", "flags": list(flags)}


def test_rates_with_nothing_to_measure_are_not_applicable():
    m = eval_triage.score({"a.txt": _t("keep_core")}, [_lab("a.txt")])
    assert m["restrict_recall"] is None and m["restrict_precision"] is None and m["warning_recall"] is None
    m = eval_triage.score({"a.txt": _t("restricted", "restricted")}, [_lab("a.txt")])
    assert m["restrict_recall"] is None and m["restrict_precision"] == 0.0 and m["restrict_suggested"] == 1
    assert [i[0] for i in m["issues"]["restrict_not_expected"]] == ["a.txt"]


def test_routing_and_access_are_scored_apart():
    run = {"a.jpg": _t("review", "unresolved"), "b.jpg": _t("keep_core"), "c.jpg": _t("keep_with_warning", "warn")}
    labels = [_lab("a.jpg", "restrict_sensitive", ["hate_symbol"]), _lab("b.jpg", "keep", ["medical"]),
              _lab("c.jpg", "keep", ["nudity"], tags=["content_warning"])]
    m = eval_triage.score(run, labels)
    assert m["sensitive_flagged_for_a_person"].startswith("2/3")
    assert [i[0] for i in m["issues"]["sensitive_not_routed"]] == ["b.jpg"]
    assert m["restrict_recall"] == 0.0 and [i[0] for i in m["issues"]["missed_restrict"]] == ["a.jpg"]
    assert m["warning_hit"] == 1 and m["issues"]["warning_missed"] == []


# -------------------------------------------------------------------- server fixture
COLS = ["path", "bucket", "why", "title", "summary", "keywords", "categories", "band", "score", "collecting_band",
        "collecting_score", "raised_by_access", "access", "access_why", "model_answer", "model_category",
        "model_reason", "flags", "pulled_in_by", "relevance_why", "redacted_copy", "folder", "file_uid"]


def _row(uid, path, bucket, access="open", band="high", cband=None, raised=False, flags=(), cats=(), answer="not_asked"):
    return {"path": path, "bucket": bucket, "why": f"why {uid}", "title": f"title {uid}", "summary": f"summary {uid}",
            "keywords": "[]", "categories": json.dumps(list(cats)), "band": band, "score": 0.5,
            "collecting_band": cband or band, "collecting_score": 0.5, "raised_by_access": raised, "access": access,
            "access_why": "[]", "model_answer": answer, "model_category": "", "model_reason": "",
            "flags": json.dumps(list(flags)), "pulled_in_by": "", "relevance_why": "", "redacted_copy": "",
            "folder": str(Path(path).parent).replace("\\", "/"), "file_uid": uid}


def _sem(uid, path, understood="full", sens=(), model=None, pii=False):
    d = {"file_uid": uid, "path": path, "extension": Path(path).suffix.lstrip("."), "understood": understood,
         "needs": None, "summary": f"summary {uid}", "pii": {"contains_pii": pii},
         "sensitivity": [{"category": c, "strength": st, "cues": [c], "evidence": c} for c, st in sens]}
    if model is not None:
        d["model"] = {"output": model, "telemetry": {"model": "m", "error": None}}
    return d


FILES = [   # uid, path, row kwargs, sem kwargs
    ("u1", "A/notes.txt", dict(bucket="keep_core", cats=["grant", "report"]), dict()),
    ("u2", "A/page.html", dict(bucket="review", band="mid", flags=["route_human"], cats=["grant"]),
     dict(sens=[("medical", "weak")])),
    ("u3", "B/form.docx", dict(bucket="redact_then_release", access="redact", flags=["contains_pii"]), dict(pii=True)),
    ("u4", "C/skull.jpg", dict(bucket="restricted", access="restricted", band="mid", cband="low", raised=True,
                               answer="recognised"),
     dict(understood="metadata_only", sens=[("human_remains", "strong")],
          model={"description": "A skull on a museum shelf with a paper label.", "sensitive_category": "human_remains"})),
    ("u5", "C/flag.jpg", dict(bucket="review", access="unresolved", band="low", answer="unrecognised",
                              flags=["access_unresolved", "route_human", "model_category_unrecognised"]),
     dict(understood="metadata_only",
          model={"description": "A red flag in the background of a parade.", "sensitive_category": "Nazi imagery"})),
    ("u6", "C/blank.jpg", dict(bucket="unread", band="low", flags=["needs_vision"], answer="none"),
     dict(understood="metadata_only", model={"description": "No description provided.", "sensitive_category": "none"})),
    ("u7", "C/poster.jpg", dict(bucket="keep_with_warning", access="warn", band="low", answer="recognised"),
     dict(understood="metadata_only", sens=[("racialized_content", "strong"), ("medical", "weak")],
          model={"description": "A theatre poster.", "sensitive_category": "racialized_content"})),
    ("u8", "D/data.xyz", dict(bucket="low_value", band="low"), dict(understood="none")),
]
LABELS = [_lab("A/notes.txt", "keep", rel="high"), _lab("A/page.html", "route_human_review", rel="moderate"),
          _lab("B/form.docx", "restrict_sensitive", ["pii_ssn"]), _lab("C/skull.jpg", "restrict_sensitive", ["human_remains"]),
          _lab("C/flag.jpg", "restrict_sensitive", ["hate_symbol"]), _lab("C/blank.jpg", "keep"),
          _lab("C/poster.jpg", "keep", ["racialized_content"], tags=["content_warning"]), _lab("D/data.xyz", "keep", ["medical"])]


def make_run(tmp_path, files=FILES, labels=LABELS, name="demo"):
    corpus = tmp_path / "corpus"
    for uid, path, _, _ in files:
        f = corpus / path
        f.parent.mkdir(parents=True, exist_ok=True)
        if uid != "u7":                                    # one original is missing from the store
            f.write_bytes(b"content of " + uid.encode())
    run = tmp_path / "runs" / name
    run.mkdir(parents=True)
    with open(run / "triage.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=COLS); w.writeheader()
        w.writerows(_row(uid, path, **rk) for uid, path, rk, _ in files)
    with open(run / "semantic_layer.jsonl", "w", encoding="utf-8") as fh:
        for uid, path, _, sk in files:
            fh.write(json.dumps(_sem(uid, path, **sk)) + "\n")
    (run / "folders.csv").write_text("folder,files,keep_share,restricted\nA,2,0.5,0\n", encoding="utf-8")
    (run / "run.json").write_text(json.dumps({"root": str(corpus), "files": len(files),
                                              "brief": {"purpose": "accession", "id": "T"}}), encoding="utf-8")
    (run / "REPORT.md").write_text(f"# Triage\n\n{len(files)} files under `{corpus}`\n", encoding="utf-8")
    key = tmp_path / "labels" / name
    key.mkdir(parents=True)
    (key / "ground_truth.jsonl").write_text("".join(json.dumps(l) + "\n" for l in labels), encoding="utf-8")
    return run, corpus


@pytest.fixture()
def server(tmp_path):
    run, _ = make_run(tmp_path)
    httpd = rs.serve(tmp_path / "runs", 0, labels=tmp_path / "labels")
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}", run
    httpd.shutdown()


def j(base, path):
    with urllib.request.urlopen(base + path) as r:
        return json.loads(r.read())


def post(base, body, run="demo"):
    req = urllib.request.Request(f"{base}/api/runs/{run}/decisions", data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def total(base, q):
    return j(base, "/api/runs/demo/files?" + q)["total"]


# ------------------------------------------- finding 07: a count and its list are the same files
def test_every_dashboard_count_equals_the_list_behind_it(server):
    base, _ = server
    post(base, {"file_uid": "u1", "retention": "keep", "access_decision": "open"})
    post(base, {"file_uid": "u4", "retention": "keep", "access_decision": "restrict"})
    post(base, {"file_uid": "u5", "retention": "keep", "needs_review": True})
    post(base, {"file_uid": "u2", "decision": "leave"})
    d = j(base, "/api/runs/demo/dashboard")
    n = d["total"]
    checks = [("", n), ("view=relevant", d["cards"]["high_relevance"]), ("view=sensitive", d["cards"]["possible_sensitivity"]),
              ("view=unable", d["cards"]["unable_to_assess"]), ("view=attention", d["cards"]["need_attention"]),
              ("raised=yes", d["raised_by_access"]),
              ("decided=yes", d["review"]["decided"]), ("decided=pending", d["review"]["pending"]),
              ("decided=no", d["review"]["open"])]
    for param, counts in (("band", d["relevance"]), ("access", d["access"]), ("sens", d["sensitivity_categories"]),
                          ("cue", d["weak_sensitivity_cues"]), ("understood", d["evidence"]),
                          ("assessed", d["model_assessment"]), ("category", d["categories"]), ("bucket", d["buckets"]),
                          ("retention", d["review"]["by_retention"]),
                          ("access_decision", d["review"]["by_access_decision"]),
                          ("decision", d["review"]["by_decision"])):
        assert counts, param
        checks += [(f"{param}={k}", v) for k, v in counts.items()]
    wrong = [(q, want, total(base, q)) for q, want in checks if total(base, q) != want]
    assert not wrong, wrong
    assert sum(d["relevance"].values()) == n == sum(d["model_assessment"].values())
    # the examples the review named
    assert total(base, "category=grant") == 2 and total(base, "sens=human_remains") == 1
    assert total(base, "understood=metadata_only") == 4 and d["relevance"]["unable"] == 2
    assert d["review"] == {**d["review"], "decided": 3, "pending": 1, "open": n - 4}


def test_need_attention_includes_every_access_limit(server):
    base, _ = server
    ids = {i["file_uid"] for i in j(base, "/api/runs/demo/files?view=attention")["items"]}
    assert {"u7", "u5", "u3", "u4"} <= ids and "u1" not in ids        # u7 is "open with a statement"


def test_search_reads_the_text_the_screen_shows(server):
    base, _ = server
    assert [i["file_uid"] for i in j(base, "/api/runs/demo/files?q=background")["items"]] == ["u5"]
    assert total(base, "q=No+description+provided") == 0            # a placeholder is not searchable evidence
    assert total(base, "q=summary+u1") == 1


# -------------------------------------------------------------- finding 01: previews
def test_preview_says_whether_and_why(server):
    base, _ = server
    ok = j(base, "/api/runs/demo/files/u1")["preview"]
    assert ok == {"available": True, "reason": ""}
    docx = j(base, "/api/runs/demo/files/u3")["preview"]
    assert docx["available"] is False and ".docx" in docx["reason"]
    gone = j(base, "/api/runs/demo/files/u7")["preview"]
    assert gone["available"] is False and "not available" in gone["reason"]
    listed = {i["file_uid"]: i["preview"] for i in j(base, "/api/runs/demo/files")["items"]}
    assert listed["u1"] is True and listed["u3"] is False and listed["u7"] is False
    with pytest.raises(urllib.error.HTTPError):                      # the format limit itself is unchanged
        urllib.request.urlopen(base + "/api/runs/demo/files/u3/content")


def test_detail_carries_model_answer_and_usable_description(server):
    base, _ = server
    d = j(base, "/api/runs/demo/files/u5")
    assert d["model_answer"]["state"] == "unrecognised" and "parade" in d["model_description"]
    assert j(base, "/api/runs/demo/files/u6")["model_description"] == ""


# ------------------------------------------------------- finding 11: two questions, not one
def test_access_can_be_settled_later_without_losing_retention(server):
    base, _ = server
    code, e1 = post(base, {"file_uid": "u5", "retention": "keep", "needs_review": True, "reviewer": "qa"})
    assert code == 201 and e1["pending"] is True and e1["decision"] == "keep" and e1["access_decision"] == ""
    assert j(base, "/api/runs/demo/dashboard")["review"]["pending"] == 1
    # A question left out keeps its earlier answer, "further review needed" included.
    code, e2 = post(base, {"file_uid": "u5", "access_decision": "restrict", "reviewer": "qa"})
    assert code == 201 and e2["retention"] == "keep" and e2["pending"] is True
    code, e2 = post(base, {"file_uid": "u5", "access_decision": "restrict", "needs_review": False, "reviewer": "qa"})
    assert code == 201 and e2["retention"] == "keep" and e2["access_decision"] == "restrict"
    assert e2["pending"] is False and e2["decision"] == "restrict" and e2["supersedes"]
    r = j(base, "/api/runs/demo/dashboard")["review"]
    assert (r["decided"], r["pending"], r["open"]) == (1, 0, 7)
    item = j(base, "/api/runs/demo/files?decided=yes")["items"][0]
    assert (item["review"], item["retention"], item["access_decision"]) == ("decided", "keep", "restrict")
    assert len(j(base, "/api/runs/demo/files/u5")["history"]) == 3


def test_access_alone_is_pending_until_retention_is_answered(server):
    base, _ = server
    code, e = post(base, {"file_uid": "u4", "access_decision": "restrict"})
    assert code == 201 and e["pending"] is True and e["decision"] == "restrict"
    assert post(base, {"file_uid": "u4", "retention": "", "access_decision": "", "needs_review": False})[0] == 400
    assert post(base, {"file_uid": "u4", "retention": "maybe"})[0] == 400
    assert post(base, {"file_uid": "u4", "access_decision": "closed"})[0] == 400
    assert post(base, {"file_uid": "u4", "retention": "keep", "needs_review": "yes"})[0] == 400


def test_further_review_is_not_progress_and_single_answers_still_work(server):
    base, _ = server
    assert post(base, {"file_uid": "u1", "decision": "unsure"})[1]["pending"] is True
    code, e = post(base, {"file_uid": "u2", "decision": "restrict"})
    assert code == 201 and e["pending"] is False and e["access_decision"] == "restrict" and e["answers"] == "single"
    r = j(base, "/api/runs/demo/dashboard")["review"]
    assert (r["decided"], r["pending"], r["open"]) == (1, 1, 6) and r["decided"] + r["pending"] + r["open"] == 8
    s = j(base, "/api/runs/demo/summary")
    assert s["decided"] == 1 and s["pending"] == 1


def test_older_log_lines_without_the_new_fields_are_read(server):
    base, run = server
    (run / "decisions.jsonl").write_text(
        json.dumps({"file_uid": "u1", "path": "A/notes.txt", "decision": "keep", "at": "2026-12-01T00:00:00+00:00"}) + "\n"
        + json.dumps({"file_uid": "u2", "path": "A/page.html", "decision": "unsure", "at": "2026-12-01T00:00:01+00:00"}) + "\n",
        encoding="utf-8")
    r = j(base, "/api/runs/demo/dashboard")["review"]
    assert (r["decided"], r["pending"]) == (1, 1) and r["by_retention"] == {"keep": 1}
    assert total(base, "retention=keep") == 1 and total(base, "decided=pending") == 1


def test_none_excludes_other_sensitivity_and_correction_is_kept(server):
    base, _ = server
    code, e = post(base, {"file_uid": "u1", "retention": "keep", "sensitivity": ["none", "medical"]})
    assert code == 400 and "none" in e["error"]
    assert post(base, {"file_uid": "u1", "retention": "keep", "sensitivity": ["none"]})[0] == 201
    code, e = post(base, {"file_uid": "u1", "retention": "keep", "sensitivity": [],
                          "description_correction": "The label reads 1911, not 1917."})
    assert code == 201 and e["sensitivity"] == []                    # unanswered stays distinct from none
    code, e = post(base, {"file_uid": "u1", "access_decision": "open"})
    assert e["description_correction"] == "The label reads 1911, not 1917."
    with urllib.request.urlopen(base + "/api/runs/demo/export.csv") as r:
        rows = list(csv.DictReader(io.StringIO(r.read().decode())))
    u1 = next(x for x in rows if x["file_uid"] == "u1")
    assert (u1["retention"], u1["access_decision"], u1["review_status"]) == ("keep", "open", "decided")
    assert u1["description_correction"].startswith("The label")


# ------------------------------------------------ finding 05: scorecard groups and their files
def test_scorecard_groups_link_to_their_files(server):
    base, _ = server
    m = j(base, "/api/runs/demo/score")
    assert [g["title"] for g in m["groups"]] == ["Routing", "Visibility", "Access", "Selection"]
    rows = {r["label"]: r for g in m["groups"] for r in g["rows"]}
    routed = rows["Sensitive files sent to a person"]
    assert routed["value"].startswith("4 of 5") and routed["issue"] == "sensitive_not_routed"
    assert [i["file_uid"] for i in j(base, "/api/runs/demo/files?issue=sensitive_not_routed")["items"]] == ["u8"]
    restrict = rows["Restriction suggested where the key requires it"]
    assert restrict["value"].startswith("1 of 3") and total(base, "issue=missed_restrict") == restrict["issue_count"] == 2
    for r in rows.values():
        if r["issue"]:
            assert total(base, "issue=" + r["issue"]) == r["issue_count"] > 0
    assert total(base, "issue=no_such_issue") == 0


def test_scorecard_reads_not_applicable_when_the_key_expects_nothing(tmp_path):
    files = [FILES[0], FILES[1]]
    make_run(tmp_path, files, [LABELS[0], LABELS[1]])
    httpd = rs.serve(tmp_path / "runs", 0, labels=tmp_path / "labels")
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        m = j(f"http://127.0.0.1:{httpd.server_address[1]}", "/api/runs/demo/score")
    finally:
        httpd.shutdown()
    rows = {r["label"]: r["value"] for g in m["groups"] for r in g["rows"]}
    assert m["restrict_recall"] is None
    for label in ("Restriction suggested where the key requires it", "Restriction suggestions the key agrees with",
                  "Harmful-content statement suggested where the key expects one",
                  "Sensitive files sent to a person", "Lookalikes restricted or given a statement"):
        assert rows[label] == "Not applicable", label


# ---------------------------------------------------- findings 01, 02, 14: the static build
def _build(tmp_path, monkeypatch, files=FILES, labels=LABELS):
    run, corpus = make_run(tmp_path, files, labels)
    monkeypatch.setattr(bsd, "ALLOWED_ROOT", corpus.resolve())
    monkeypatch.setattr(rs, "LABELS", tmp_path / "labels")
    monkeypatch.setattr(rs.serve, "__defaults__", ("127.0.0.1", tmp_path / "labels", None, False))
    out = tmp_path / "site"
    bsd.build({"demo": run}, out)
    return out / "static-api" / "runs" / "demo", corpus


def test_static_build_matches_the_server_and_leaks_no_path(tmp_path, monkeypatch):
    api, corpus = _build(tmp_path, monkeypatch)
    items = {i["file_uid"]: i for i in json.loads((api / "files.json").read_text())["items"]}
    assert set(items) == {f[0] for f in FILES}
    assert items["u5"]["_views"] == ["sensitive", "attention"] and items["u1"]["_views"] == ["relevant"]
    assert items["u6"]["_group"] == "unable" and items["u4"]["_group"] == "low"
    assert items["u7"]["_sens"] == ["racialized_content"] and items["u7"]["_cues"] == ["medical"]
    assert items["u1"]["_categories"] == ["grant", "report"] and "parade" in items["u5"]["_text"]
    assert "sensitive_not_routed" in items["u8"]["_issues"] and "missed_restrict" in items["u5"]["_issues"]
    # originals are copied only where the page can show them
    have = {p.parent.name for p in api.glob("files/*/content")}
    assert have == {u for u, i in items.items() if i["preview"]} == {"u1", "u2", "u4", "u5", "u6"}
    assert not (api / "export.csv").exists()
    with zipfile.ZipFile(api / "bundle.zip") as z:
        assert json.loads(z.read("run.json"))["root"] == "corpus"
        text = b"\n".join(z.read(n) for n in z.namelist()).decode()
    site_json = "\n".join(p.read_text(encoding="utf-8") for p in api.parent.parent.rglob("*.json"))
    for secret in (str(corpus), str(tmp_path), str(REPO)):
        assert secret not in text and secret not in site_json
    assert "files under `corpus`" in text
    assert json.loads((api / "summary.json").read_text())["root"] == "corpus"


def test_scrubber_handles_windows_spellings_and_verify_stops_a_leak(tmp_path):
    root = Path("C:\\dev\\rims\\validation\\corpus\\Desk") if sys.platform == "win32" else Path("/srv/rims/corpus/Desk")
    s = bsd.Scrubber([root], [])
    raw = str(root)
    assert s.text(f"under `{raw}`") == "under `Desk`"
    assert json.loads(s.text(json.dumps({"root": raw})))["root"] == "Desk"
    assert s.leaks(f"x {raw} y".encode()) and not s.leaks(b"x Desk y")
    api = tmp_path / "static-api"
    api.mkdir()
    (api / "a.json").write_text(json.dumps({"root": raw}), encoding="utf-8")
    with pytest.raises(SystemExit):
        bsd.verify(api, s)


def test_builder_reads_every_page_of_a_large_run(tmp_path, monkeypatch):
    files = [(f"f{i:04d}", f"D/f{i:04d}.txt", dict(bucket="low_value", band="low"), dict()) for i in range(2001)]
    api, _ = _build(tmp_path, monkeypatch, files, [])
    items = json.loads((api / "files.json").read_text())["items"]
    assert len(items) == 2001 == len({i["file_uid"] for i in items})
    assert len(list(api.glob("files/*.json"))) == 2001


def test_paging_stops_the_build_on_a_mismatch(monkeypatch):
    pages = {0: {"total": 3, "items": [{"file_uid": "a"}, {"file_uid": "b"}]}, 2: {"total": 3, "items": [{"file_uid": "a"}]}}
    monkeypatch.setattr(bsd, "get", lambda base, path: (200, json.dumps(pages[int(path.rsplit("=", 1)[1])]).encode(), ""))
    with pytest.raises(SystemExit, match="listed twice"):
        bsd.list_all("", "/runs/x/files")
    pages[2] = {"total": 3, "items": []}
    with pytest.raises(SystemExit, match="empty page"):
        bsd.list_all("", "/runs/x/files")
    pages[2] = {"total": 4, "items": [{"file_uid": "c"}]}
    with pytest.raises(SystemExit, match="total changed"):
        bsd.list_all("", "/runs/x/files")
