"""More tests for the fixes to the Workbench demo review of 2026-12-17: the edges the first
file (test_demo_review_fixes.py) leaves open. Same small runs built on the fly: no model, no network."""
from __future__ import annotations

import csv
import io
import json
import sys
import threading
import urllib.error
import urllib.request
import zipfile
from contextlib import contextmanager
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "tests"))

from workbench import brief as B, relevance, triage  # noqa: E402
import build_static_demo as bsd  # noqa: E402
import eval_triage  # noqa: E402
import review_server as rs  # noqa: E402
from test_demo_review_fixes import (FILES, LABELS, _lab, _t, assign, img, j, make_run, post, rec)  # noqa: E402

P = "img/p.jpg"


def cue(cat, strength="strong"):
    return {"category": cat, "strength": strength, "cues": [cat], "evidence": cat}


# ------------------------------------------------------------- finding 06: model answers
@pytest.mark.parametrize("label", ["none", "None.", "(none)", "'none'", '"None"', "- none -", "none!", " NONE ",
                                   "[none]", "N/A", "No", "None identified.", "no concerns.", "Not sensitive"])
def test_punctuation_and_case_around_none_do_not_change_the_answer(label):
    a = triage.model_answer(img(sensitive_category=label))
    assert a["state"] == "none" and a["category"] == "none"
    t = assign([img(sensitive_category=label)])[P]
    assert t["access"] == "open" and "access_unresolved" not in t["flags"]


@pytest.mark.parametrize("label,kept", [
    ("なし", "なし"), ("нет", "нет"), ("ingen", "ingen"),                   # "none" in another language is not on the list
    ("0", "0"), ("123", "123"), (123, "123"), (True, "true"),               # digits only, wrong types
    ("nothing", "nothing"), ("n.a.", "n.a"),
    ("none; hate_symbol", "none;_hate_symbol"), ("none or nudity", "none_or_nudity"),   # none plus a category is not none
    ("nonexistent", "nonexistent"), ("hate_symbols", "hate_symbols"),
])
def test_anything_that_is_not_plainly_none_goes_to_a_person_in_the_models_words(label, kept):
    a = triage.model_answer(img(sensitive_category=label))
    assert a == {"state": "unrecognised", "category": kept, "reason": ""}
    t = assign([img(sensitive_category=label)])[P]
    assert t["access"] == "unresolved" and t["bucket"] == "review"
    assert {"access_unresolved", "route_human", "model_category_unrecognised"} <= set(t["flags"])
    assert t["model_answer"] == "unrecognised" and t["model_category"] == kept
    assert "not a category on the list" in "; ".join(t["access_why"])


@pytest.mark.parametrize("label", ["", "   ", "\n\t", "...", "?!", "--", "_", 0, False, None, [], {}])
def test_an_empty_answer_is_no_answer_and_never_open(label):
    r = img(sensitive_category=label)
    if label is None:
        r["model"]["output"]["sensitive_category"] = None            # present but null
    a = triage.model_answer(r)
    assert a["state"] == "no_answer" and a["category"] == ""
    t = assign([r])[P]
    assert t["access"] == "unresolved" and "sensitivity question left unanswered" in "; ".join(t["access_why"])


@pytest.mark.parametrize("label,cat,access", [
    ("Hate Symbol", "hate_symbol", "warn"), ("hate-symbol.", "hate_symbol", "warn"),
    ("  HUMAN   REMAINS ", "human_remains", "restricted"), ("(graphic_violence)", "graphic_violence", "warn"),
    ("Indigenous-Cultural!", "indigenous_cultural", "restricted"),
])
def test_a_listed_category_is_recognised_however_it_is_written(label, cat, access):
    assert triage.model_category({"sensitive_category": label}) == cat
    t = assign([img(sensitive_category=label)])[P]
    assert (t["model_answer"], t["model_category"], t["access"]) == ("recognised", cat, access)
    assert "access_unresolved" not in t["flags"]


def test_an_uncertain_none_is_not_read_as_no_concern():
    # The prompt tells the model to set `uncertain` when it cannot support its answer. A "none"
    # the model itself doubts is not an explicit report of no concern (finding 06).
    r = img(sensitive_category="none", uncertain=True)
    t = assign([r])[P]
    assert t["access"] != "open"
    assert "access_unresolved" in t["flags"] and "route_human" in t["flags"]


def test_reason_failure_and_model_free_files():
    r = img(sensitive_category="hate_symbol", sensitive_reason="  An armband.  ")
    assert triage.model_answer(r)["reason"] == "An armband."            # the older field name is read too
    r = img(sensitive_category="hate_symbol", sensitive_rationale="A flag.", sensitive_reason="other")
    assert triage.model_answer(r)["reason"] == "A flag."
    # A failed call is "failed" whatever half an answer came back, and decides nothing.
    bad = img(sensitive_category="human_remains")
    bad["model"]["telemetry"]["error"] = "HTTP 500"
    assert triage.model_answer(bad) == {"state": "failed", "category": "", "reason": ""}
    t = assign([bad])[P]
    assert t["access"] == "not_assessed" and t["model_answer"] == "failed" and "model: " not in "; ".join(t["access_why"])
    assert rs.model_assessment(bad) == "failed"
    empty = rec("a.jpg", model={"output": {}, "telemetry": {"error": None}})
    assert triage.model_answer(empty)["state"] == "failed"
    for none_model in (None, {}):
        plain = rec("a.txt", model=none_model)
        assert triage.model_answer(plain)["state"] == "not_asked" and triage.model_description(plain) == ""
        assert assign([plain])["a.txt"]["model_answer"] == "not_asked"
    assert triage.model_description({}) == "" and triage.model_answer({})["state"] == "not_asked"


# ------------------------------------------------------ finding 09: placeholder descriptions
@pytest.mark.parametrize("text,usable", [
    ("照片中是一片田野。", True), ("Фотография поля.", True), ("صورة لحقل", True),     # letters of any script are words
    ("नहीं", True), ("Nej", True),
    ("1917", True), ("1917-1919", True), (1917, True),                       # a bare year is a description
    ("NO DESCRIPTION PROVIDED", False), ("No description provided.\n", False), ("no\tdescription", False),
    ("(no description)", False), ("Description: none.", False), ("N / A", False), ("null", False),
    ("Unable to describe.", False), ("   ", False), ("\n", False), (0, False), (None, False), (False, False),
    ("No. 12, ledger", True), ("Unknown woman at a loom", True), ("Not a photograph: a typed list of names", True),
])
def test_what_counts_as_a_description(text, usable):
    r = img(description=text)
    if text is None:
        r["model"]["output"]["description"] = None
    d = triage.model_description(r)
    assert bool(d) is usable and triage._model_read(r) is usable
    assert isinstance(d, str) and d == d.strip()
    if usable:
        assert d == str(text).strip()                                   # the model's words, unchanged
    assert rs.model_assessment(r) == ("described" if usable else "no_description")


@pytest.mark.parametrize("text", ["...", "-", "?", "—", "…", "(.)", "n/a...", "***"])
def test_punctuation_alone_is_not_a_description(text):
    r = img(description=text)
    assert triage.model_description(r) == "" and triage._model_read(r) is False
    assert assign([r])[P]["bucket"] == "unread"


def test_a_failed_call_is_not_a_read_even_with_a_description():
    r = img(description="A ledger page.")
    r["model"]["telemetry"]["error"] = "timeout"
    assert triage.model_description(r) == "A ledger page." and triage._model_read(r) is False


# ------------------------------------------------------------- access_for: precedence
@pytest.mark.parametrize("sens,pii,form,out,access,bucket,unresolved", [
    # a stricter plain-code level is kept whatever the model says
    (["human_remains"], [], False, {"sensitive_category": "hate_symbol"}, "restricted", "restricted", False),
    (["human_remains"], [], False, {"sensitive_category": "none"}, "restricted", "restricted", False),
    (["human_remains"], [], False, {"sensitive_category": "Nazi imagery"}, "restricted", "restricted", True),
    (["human_remains"], [], False, {"sensitive_category": None}, "restricted", "restricted", True),
    (["human_remains"], [], False, {"sensitive_category": "nudity", "uncertain": True}, "restricted", "restricted", True),
    ([], [], True, {"sensitive_category": "weird"}, "restricted", "restricted", True),
    # a stricter recognised model answer raises a looser plain-code level
    (["hate_symbol"], [], False, {"sensitive_category": "human_remains"}, "restricted", "restricted", False),
    ([], ["pii_contact"], False, {"sensitive_category": "hate_symbol"}, "warn", "keep_with_warning", False),
    # an unresolved answer never loosens and never replaces a level already found
    (["hate_symbol"], [], False, {"sensitive_category": "human_remains", "uncertain": True}, "warn", "keep_with_warning", True),
    ([], ["pii_contact"], False, {"sensitive_category": "weird"}, "redact", None, True),
    # nothing stricter: "open by policy" plus an unresolved answer is unresolved, not open
    (["nudity"], [], False, {"sensitive_category": None}, "unresolved", "review", True),
    ([], [], False, {"sensitive_category": "nudity"}, "open", None, False),          # recognised, policy says open
])
def test_access_precedence(sens, pii, form, out, access, bucket, unresolved):
    r = img(**out)
    if "sensitive_category" in out and out["sensitive_category"] is None:
        r["model"]["output"]["sensitive_category"] = None
    r["sensitivity"] = [cue(c) for c in sens]
    r["pii"] = {"policy": pii, "form_with_pii": form, "contains_pii": bool(pii)}
    level, why = triage.access_for(r, B.Brief(id="t").effective_policy())
    assert level == access
    t = assign([r])[P]
    assert t["access"] == access and (bucket is None or t["bucket"] == bucket)
    assert ("access_unresolved" in t["flags"]) is unresolved
    assert ("access review required" in "; ".join(why)) is unresolved
    if unresolved:
        assert "route_human" in t["flags"]
    for c in sens + pii:                                               # the plain-code reason is never dropped
        assert c in "; ".join(why)


def test_weak_cues_and_the_briefs_policy():
    r = img(sensitive_category="none")
    r["sensitivity"] = [cue("human_remains", "weak")]
    assert triage.access_for(r, B.Brief(id="t").effective_policy()) == ("open", [])
    # the brief's own policy decides what a recognised answer does
    r = img(sensitive_category="hate_symbol")
    assert triage.access_for(r, B.Brief(id="t", policy={"hate_symbol": "restrict"}).effective_policy())[0] == "restricted"
    assert triage.access_for(r, B.Brief(id="t", policy={"hate_symbol": "open"}).effective_policy())[0] == "open"


@pytest.mark.parametrize("change", [{"handler": "system"}, {"duplicate_of": "other.jpg"},
                                    {"structural_exclusion": "zero_byte", "extension": "tmp"}])
def test_an_excluded_file_keeps_its_bucket_and_its_unsettled_evidence(change):
    r = img(sensitive_category="Nazi imagery")
    r.update(change)
    t = assign([r, rec("other.jpg")], {P: "mid"})[P]
    assert t["bucket"].startswith("exclude") and t["band"] == "none" and t["collecting_band"] == "none"
    assert {"access_unresolved", "route_human", "model_category_unrecognised"} <= set(t["flags"])
    assert t["flags"].count("access_unresolved") == 1 and t["flags"].count("route_human") == 1


def test_flags_are_not_repeated_when_several_rules_route_the_same_file():
    r = img(sensitive_category="Nazi imagery", description="No description provided.")
    t = assign([r])[P]
    assert t["bucket"] == "review"
    assert len(t["flags"]) == len(set(t["flags"]))


# --------------------------------------------- finding 08: collecting value vs review ranking
FORM = {"accession": "T", "valuable": "Research reports and field survey records.", "exclude": "Software installers.",
        "access": "Photographs showing human remains or burials are restricted."}


def test_exclusion_keeps_collecting_value_low_even_when_access_raises_the_ranking():
    prof = relevance.build_profile(FORM)
    s = relevance.score_row({"path_norm": "sw/setup.exe", "filename": "setup.exe",
                             "s04_description": "software installers setup package"}, prof)
    assert (s["s02_band"], s["s02_collecting_band"], s["s02_raised_by_access"]) == ("low", "low", False)
    assert "access instruction" not in s["s02_rationale"]
    s = relevance.score_row({"path_norm": "sw/p.jpg", "filename": "p.jpg",
                             "s04_description": "software installers photographs showing human remains burials restricted"},
                            prof)
    assert s["s02_collecting_band"] == "low" and s["s02_band"] in ("mid", "high") and s["s02_raised_by_access"] is True
    assert s["s02_collecting_score"] <= s["s02_score"]
    # nothing matched at all: low on both, nothing raised
    s = relevance.score_row({"path_norm": "x/menu.txt", "filename": "menu.txt", "s04_description": "lunch menu"}, prof)
    assert (s["s02_band"], s["s02_collecting_band"], s["s02_raised_by_access"]) == ("low", "low", False)
    assert s["s02_collecting_score"] == s["s02_score"]


def _score(recs, brief):
    rows = [{"file_uid": r["file_uid"], "path_norm": r["path"], "filename": r["filename"]} for r in recs]
    return triage.score(rows, recs, brief)


BRIEF = B.Brief(id="t", keep=["Conservation reports.", "Field survey records."], drop=["Software installers."],
                protect=["Photographs showing human remains or burials are restricted."])


def test_keep_and_drop_criteria_set_collecting_value_apart_from_the_ranking():
    burial = "photographs showing human remains burials restricted excavation"
    recs = [rec("docs/conservation_report_1999.pdf", title="Conservation report", summary="conservation report on the mural"),
            rec("sw/setup_installer.exe", title="software installer", summary="software installer package"),
            rec("img/burial.jpg", title="burial", summary=burial),
            rec("img/burial_report.jpg", title="conservation report burial", summary="conservation reports " + burial),
            rec("sw/installer_remains.jpg", title="software installer", summary="software installers " + burial),
            rec("misc/x.txt", title="x", summary="lunch menu")]
    s = _score(recs, BRIEF)

    def got(uid):
        v = s[uid]
        return v["s02_band"], v["s02_collecting_band"], v["s02_raised_by_access"]

    assert got("docs/conservation_report_1999.pdf") == ("high", "high", False)
    assert "keep criterion" in s["docs/conservation_report_1999.pdf"]["s02_rationale"]
    assert got("sw/setup_installer.exe") == ("low", "low", False)
    # only the access instruction matched: ranked up for review, collecting value stays Low
    assert got("img/burial.jpg") == ("high", "low", True)
    assert "collecting value on its own is Low" in s["img/burial.jpg"]["s02_rationale"]
    # a keep criterion AND the access instruction: the collecting value is its own, nothing was "raised"
    assert got("img/burial_report.jpg") == ("high", "high", False)
    why = s["img/burial_report.jpg"]["s02_rationale"]
    assert "Conservation reports" in why and "access instruction" in why
    # (The rationale now also states the collecting value whenever the access instruction lifted
    # the place in the review order, so the earlier "not in why" expectation is superseded.)
    # a drop criterion wins on collecting value, and the file is not called "raised" at a low rank
    assert got("sw/installer_remains.jpg") == ("low", "low", False)
    assert "drop criterion" in s["sw/installer_remains.jpg"]["s02_rationale"]
    assert got("misc/x.txt") == ("low", "low", False)
    for v in s.values():                                    # the ranking is never below collecting value
        assert v["s02_collecting_score"] <= v["s02_score"] or v["s02_band"] == "low"
        assert v["s02_raised_by_access"] is (v["s02_band"] != v["s02_collecting_band"])


def test_scores_reach_the_triage_row_and_old_scores_still_work():
    recs = [rec("img/burial.jpg", title="burial", summary="photographs showing human remains burials restricted excavation")]
    s = _score(recs, BRIEF)
    t = triage.assign([{"file_uid": "img/burial.jpg"}], recs, BRIEF, s, {})[0]
    assert (t["band"], t["collecting_band"], t["raised_by_access"]) == ("high", "low", True)
    assert t["collecting_score"] < t["score"]
    # scores written before the two were separated: collecting value falls back to the ranking
    old = {"img/burial.jpg": {"s02_band": "mid", "s02_score": 0.4, "s02_rationale": "[x] why"}}
    t = triage.assign([{"file_uid": "img/burial.jpg"}], recs, BRIEF, old, {})[0]
    assert (t["band"], t["collecting_band"], t["collecting_score"], t["raised_by_access"]) == ("mid", "mid", 0.4, False)
    t = triage.assign([{"file_uid": "img/burial.jpg"}], recs, BRIEF, {}, {})[0]         # no score at all
    assert (t["band"], t["collecting_band"], t["raised_by_access"]) == ("low", "low", False)


# ------------------------------------------------------------- finding 05: eval rates
def test_rates_are_none_only_when_there_is_nothing_to_measure():
    # nothing expected, nothing suggested
    m = eval_triage.score({"a.txt": _t("keep_core")}, [_lab("a.txt")])
    assert (m["restrict_recall"], m["restrict_precision"], m["warning_recall"]) == (None, None, None)
    assert (m["restrict_expected"], m["restrict_hit"], m["restrict_suggested"]) == (0, 0, 0)
    # expected and missed: recall is a real 0.0, precision has nothing to measure
    m = eval_triage.score({"a.txt": _t("keep_core")}, [_lab("a.txt", "restrict_sensitive", ["medical"])])
    assert m["restrict_recall"] == 0.0 and m["restrict_precision"] is None
    # expected and hit
    m = eval_triage.score({"a.txt": _t("restricted", "restricted")}, [_lab("a.txt", "restrict_sensitive", ["medical"])])
    assert m["restrict_recall"] == 1.0 and m["restrict_precision"] == 1.0
    # no labels at all
    m = eval_triage.score({"a.txt": _t("keep_core")}, [])
    assert m["scored"] == 0 and m["restrict_recall"] is None and m["restrict_precision"] is None
    assert all(v == [] for v in m["issues"].values())
    json.dumps(m)                                                    # None rates survive the trip to the page


def test_a_missing_labelled_file_counts_against_recall():
    labels = [_lab("a.txt", "restrict_sensitive", ["medical"]), _lab("gone.txt", "restrict_sensitive", ["medical"], rel="high")]
    m = eval_triage.score({"a.txt": _t("restricted", "restricted")}, labels)
    assert m["unmatched"] == 1 and m["restrict_expected"] == 2 and m["restrict_recall"] == 0.5
    assert m["restrict_precision"] == 1.0
    assert [i[0] for i in m["issues"]["missed_restrict"]] == ["gone.txt"] == [i[0] for i in m["issues"]["unmatched"]]
    # only the missing file: recall 0.0 (not None), since the key did expect a restriction
    m = eval_triage.score({}, labels[1:])
    assert m["restrict_recall"] == 0.0 and m["restrict_precision"] is None and m["scored"] == 0


def test_a_statement_expected_but_restricted_or_missed_is_listed():
    labels = [_lab("a.jpg", "keep", ["nudity"], tags=["content_warning"]),
              _lab("b.jpg", "keep", ["nudity"], tags=["content_warning"]),
              _lab("c.jpg", "keep", ["nudity"], tags=["content_warning"])]
    run = {"a.jpg": _t("restricted", "restricted"), "b.jpg": _t("keep_core"), "c.jpg": _t("keep_with_warning", "warn")}
    m = eval_triage.score(run, labels)
    assert (m["warning_expected"], m["warning_hit"], m["warning_over_restricted"]) == (3, 1, 1)
    assert m["warning_recall"] == round(1 / 3, 3)
    assert sorted(i[0] for i in m["issues"]["warning_missed"]) == ["a.jpg", "b.jpg"]
    assert [i[0] for i in m["issues"]["sensitive_not_routed"]] == ["b.jpg"]


def test_reviewers_are_scored_on_finished_reviews_and_on_the_right_question():
    labels = [_lab("a.jpg", "restrict_sensitive", ["medical"], rel="high"), _lab("b.txt", "keep"),
              _lab("c.txt", "restrict_sensitive", ["medical"]), _lab("d.txt", "keep", rel="high")]
    dec = {
        # do not retain + restrict: the one-word summary says "restrict" and hid the loss
        "ua": {"path": "a.jpg", "decision": "restrict", "retention": "exclude", "access_decision": "restrict", "pending": False},
        "ub": {"path": "b.txt", "decision": "restrict", "retention": "keep", "access_decision": "restrict", "pending": False},
        "uc": {"path": "c.txt", "decision": "keep", "retention": "keep", "access_decision": "", "pending": True},  # unfinished
        "ud": {"path": "d.txt", "decision": "unsure"},                                                              # legacy unsure
        "ux": {"path": "not/in/key.txt", "decision": "keep"},
    }
    rev = eval_triage.score_reviewers(labels, dec)
    assert rev["decided_with_key"] == 2
    assert [i["file_uid"] for i in rev["lost_high"]] == ["ua"] and rev["missed_restrict"] == []
    assert [i["file_uid"] for i in rev["restricted_not_sensitive"]] == ["ub"]
    # legacy one-word entries are read as before
    rev = eval_triage.score_reviewers(labels, {"uc": {"path": "c.txt", "decision": "redact"},
                                               "ud": {"path": "d.txt", "decision": "leave"},
                                               "ua": {"path": "a.jpg", "decision": "restrict"}})
    assert rev["decided_with_key"] == 3
    assert [i["file_uid"] for i in rev["missed_restrict"]] == ["uc"] and [i["file_uid"] for i in rev["lost_high"]] == ["ud"]


# -------------------------------------------------------------------- server fixture
@contextmanager
def serving(tmp_path, files=FILES, labels=LABELS):
    run, corpus = make_run(tmp_path, files, labels)
    httpd = rs.serve(tmp_path / "runs", 0, labels=tmp_path / "labels")
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{httpd.server_address[1]}", run
    finally:
        httpd.shutdown()


@pytest.fixture()
def server(tmp_path):
    with serving(tmp_path) as s:
        yield s


def ids(base, q=""):
    return {i["file_uid"] for i in j(base, "/api/runs/demo/files?limit=2000&" + q)["items"]}


def legacy(uid, path, decision, at):
    return json.dumps({"file_uid": uid, "path": path, "decision": decision, "at": f"2026-12-01T00:00:{at:02d}+00:00"}) + "\n"


def export_rows(base):
    with urllib.request.urlopen(base + "/api/runs/demo/export.csv") as r:
        return {x["file_uid"]: x for x in csv.DictReader(io.StringIO(r.read().decode("utf-8")))}


ALL = {f[0] for f in FILES}


# ------------------------------------------------ finding 11: pending and decided
@pytest.mark.parametrize("word,state,ret,acc", [
    ("keep", "decided", "keep", ""), ("keep_context", "decided", "keep_context", ""), ("leave", "decided", "leave", ""),
    ("exclude", "decided", "exclude", ""), ("restrict", "decided", "", "restrict"), ("warn", "decided", "", "warn"),
    ("redact", "decided", "", "redact"), ("unsure", "pending", "", ""),
])
def test_each_legacy_one_word_decision_reads_the_same_from_the_log_and_from_a_post(server, word, state, ret, acc):
    base, run = server
    (run / "decisions.jsonl").write_text(legacy("u1", "A/notes.txt", word, 0), encoding="utf-8")
    code, e = post(base, {"file_uid": "u2", "decision": word})
    assert code == 201 and e["answers"] == "single" and e["decision"] == word
    assert (e["retention"], e["access_decision"], e["pending"]) == (ret, acc, state == "pending")
    items = {i["file_uid"]: i for i in j(base, "/api/runs/demo/files")["items"]}
    for u in ("u1", "u2"):
        assert (items[u]["review"], items[u]["retention"], items[u]["access_decision"], items[u]["decision"]) == \
            (state, ret, acc, word)
        assert items[u]["needs_review"] is (word == "unsure")
    assert items["u3"]["review"] is None and items["u3"]["decision"] is None and "retention" not in items["u3"]
    r = j(base, "/api/runs/demo/dashboard")["review"]
    n = 2 if state == "decided" else 0
    assert (r["decided"], r["pending"], r["open"]) == (n, 2 - n, 6)
    assert r["by_decision"] == {word: 2}
    assert r["by_retention"] == ({ret: 2} if ret else {}) and r["by_access_decision"] == ({acc: 2} if acc else {})
    assert ids(base, "decided=" + ("yes" if state == "decided" else "pending")) == {"u1", "u2"}
    assert ids(base, "decided=no") == ALL - {"u1", "u2"}


def test_mixed_history_of_old_and_new_entries(server):
    base, run = server
    (run / "decisions.jsonl").write_text(
        legacy("u1", "A/notes.txt", "keep", 0) + legacy("u2", "A/page.html", "restrict", 1)
        + legacy("u3", "B/form.docx", "unsure", 2) + legacy("u4", "C/skull.jpg", "unsure", 3)
        + legacy("u4", "C/skull.jpg", "restrict", 4)                      # a later line replaces the earlier one
        + "not json at all\n" + json.dumps({"file_uid": "u5"}) + "\n"     # unreadable lines decide nothing
        + legacy("zz", "gone.txt", "keep", 5),                            # a file that is not in this run
        encoding="utf-8")
    r = j(base, "/api/runs/demo/dashboard")["review"]
    assert (r["decided"], r["pending"], r["open"]) == (3, 1, 4)
    assert j(base, "/api/runs/demo/summary")["log_bad_lines"] == 2
    # access answered on top of a legacy "keep": retention is not lost
    code, e = post(base, {"file_uid": "u1", "access_decision": "warn"})
    assert code == 201 and (e["retention"], e["access_decision"], e["pending"], e["decision"]) == ("keep", "warn", False, "warn")
    assert e["supersedes"] == "2026-12-01T00:00:00+00:00"
    # retention answered on top of a legacy "restrict": the access answer is not lost
    code, e = post(base, {"file_uid": "u2", "retention": "exclude"})
    assert (e["retention"], e["access_decision"], e["pending"], e["decision"]) == ("exclude", "restrict", False, "restrict")
    # a legacy "unsure" carries "further review needed" until it is taken off
    code, e = post(base, {"file_uid": "u3", "retention": "keep"})
    assert (e["retention"], e["needs_review"], e["pending"]) == ("keep", True, True)
    code, e = post(base, {"file_uid": "u3", "needs_review": False})
    assert (e["retention"], e["needs_review"], e["pending"], e["decision"]) == ("keep", False, False, "keep")
    r = j(base, "/api/runs/demo/dashboard")["review"]
    assert (r["decided"], r["pending"], r["open"]) == (4, 0, 4)
    assert r["by_retention"] == {"keep": 2, "exclude": 1} and r["by_access_decision"] == {"warn": 1, "restrict": 2}
    assert ids(base, "retention=keep") == {"u1", "u3"} and ids(base, "access_decision=restrict") == {"u2", "u4"}
    assert ids(base, "decision=restrict") == {"u2", "u4"} and ids(base, "decision=warn") == {"u1"}
    hist = j(base, "/api/runs/demo/files/u3")["history"]
    assert [h["decision"] for h in hist] == ["unsure", "keep", "keep"] and "answers" not in hist[0]
    assert [h["decision"] for h in j(base, "/api/runs/demo/files/u4")["history"]] == ["unsure", "restrict"]


def test_needs_review_carries_over_until_it_is_answered(server):
    base, _ = server
    code, e = post(base, {"file_uid": "u1", "needs_review": True})                # only "further review needed"
    assert code == 201 and (e["retention"], e["access_decision"], e["pending"], e["decision"]) == ("", "", True, "unsure")
    e = post(base, {"file_uid": "u1", "retention": "keep"})[1]
    assert e["needs_review"] is True and e["pending"] is True                     # left out: kept
    e = post(base, {"file_uid": "u1", "access_decision": "open"})[1]
    assert (e["retention"], e["access_decision"], e["needs_review"], e["pending"]) == ("keep", "open", True, True)
    e = post(base, {"file_uid": "u1", "needs_review": False})[1]
    assert (e["retention"], e["access_decision"], e["needs_review"], e["pending"]) == ("keep", "open", False, False)
    e = post(base, {"file_uid": "u1", "needs_review": True, "note": "ask the donor"})[1]    # and can be put back
    assert (e["retention"], e["access_decision"], e["pending"]) == ("keep", "open", True)
    # it belongs to one file only
    e = post(base, {"file_uid": "u2", "retention": "leave"})[1]
    assert e["needs_review"] is False and e["pending"] is False
    # a retention answer can be taken back, which reopens the review
    e = post(base, {"file_uid": "u2", "retention": "", "access_decision": "redact"})[1]
    assert (e["retention"], e["access_decision"], e["pending"], e["decision"]) == ("", "redact", True, "redact")
    r = j(base, "/api/runs/demo/dashboard")["review"]
    assert (r["decided"], r["pending"], r["open"]) == (0, 2, 6)
    assert ids(base, "decided=pending") == {"u1", "u2"} and ids(base, "decided=yes") == set()


def test_requests_that_answer_nothing_or_answer_wrongly_are_refused_and_not_logged(server):
    base, run = server
    bad = [{"file_uid": "u1", "needs_review": False}, {"file_uid": "u1", "retention": ""},
           {"file_uid": "u1", "retention": None, "access_decision": None},
           {"file_uid": "u1", "retention": "keep", "decision": "maybe"},          # a wrong summary word beside good answers
           {"file_uid": "u1", "retention": "restrict"}, {"file_uid": "u1", "access_decision": "keep"},
           {"file_uid": "u1", "retention": "Keep"}, {"file_uid": "u1", "retention": ["keep"]},
           {"file_uid": "u1", "retention": "keep", "needs_review": None}, {"file_uid": "u1", "needs_review": 1},
           {"file_uid": "u1", "retention": "keep", "description_correction": "x" * 2001},
           {"file_uid": "u1", "retention": "keep", "description_correction": 5},
           {"file_uid": "u1", "retention": "keep", "note": "x" * 2001},
           {"file_uid": "nope", "retention": "keep"}, {"retention": "keep"}, {"file_uid": "u1"},
           {"file_uid": "u1", "decision": ""}, ["u1"]]
    for body in bad:
        code, e = post(base, body)
        assert code == 400 and e["error"], body
    assert not (run / "decisions.jsonl").exists()
    assert j(base, "/api/runs/demo/dashboard")["review"]["open"] == 8
    assert post(base, {"file_uid": "u1", "retention": "keep", "description_correction": "x" * 2000})[0] == 201
    # "open" is an access answer, and with retention it finishes the review
    e = post(base, {"file_uid": "u2", "retention": "leave", "access_decision": "open"})[1]
    assert (e["decision"], e["pending"]) == ("leave", False)


# ------------------------------------------------------------------ export.csv
def test_export_has_one_row_per_file_whatever_its_review_state(server):
    base, run = server
    (run / "decisions.jsonl").write_text(legacy("u2", "A/page.html", "restrict", 0) + legacy("u3", "B/form.docx", "unsure", 1)
                                         + legacy("zz", "gone.txt", "keep", 2), encoding="utf-8")
    post(base, {"file_uid": "u1", "retention": "keep", "access_decision": "open", "reviewer": "qa", "note": "a, \"b\"\nc",
                "sensitivity": ["medical", "other"], "relevance": "high", "description_correction": "It is 1911."})
    post(base, {"file_uid": "u5", "retention": "keep", "needs_review": True})
    post(base, {"file_uid": "u4", "access_decision": "restrict"})                  # access only: pending
    post(base, {"file_uid": "u6", "retention": "exclude", "access_decision": "redact"})
    rows = export_rows(base)
    assert set(rows) == ALL and "zz" not in rows

    def got(u):
        x = rows[u]
        return x["decision"], x["retention"], x["access_decision"], x["review_status"]

    assert got("u1") == ("keep", "keep", "open", "decided")
    assert got("u6") == ("redact", "exclude", "redact", "decided")       # the one-word column hides "exclude"; these do not
    assert got("u5") == ("keep", "keep", "", "pending")
    assert got("u4") == ("restrict", "", "restrict", "pending")
    assert got("u2") == ("restrict", "", "restrict", "decided")          # legacy lines
    assert got("u3") == ("unsure", "", "", "pending")
    for u in ("u7", "u8"):                                               # nothing saved: every review column is blank
        assert got(u) == ("", "", "", "")
        assert all(rows[u][k] == "" for k in ("relevance", "sensitivity", "reviewer", "note", "at",
                                              "description_correction", "agrees_with_pipeline"))
        assert rows[u]["path"] and rows[u]["bucket"]
    u1 = rows["u1"]
    assert (u1["note"], u1["sensitivity"], u1["relevance"], u1["reviewer"]) == ("a, \"b\"\nc", "medical;other", "high", "qa")
    assert u1["description_correction"] == "It is 1911." and u1["path"] == "A/notes.txt" and u1["bucket"] == "keep_core"
    # the status column agrees with the dashboard and the list
    r = j(base, "/api/runs/demo/dashboard")["review"]
    status = [x["review_status"] for x in rows.values()]
    assert (status.count("decided"), status.count("pending"), status.count("")) == (r["decided"], r["pending"], r["open"])
    assert {u for u, x in rows.items() if x["review_status"] == "pending"} == ids(base, "decided=pending")
    # the copy in the download is the same table
    with urllib.request.urlopen(base + "/api/runs/demo/bundle.zip") as resp:
        z = zipfile.ZipFile(io.BytesIO(resp.read()))
    inside = {x["file_uid"]: x for x in csv.DictReader(io.StringIO(z.read("decisions_export.csv").decode("utf-8")))}
    assert inside == rows


def test_export_with_no_reviews_lists_every_file_blank(server):
    base, _ = server
    rows = export_rows(base)
    assert set(rows) == ALL
    assert all(x["review_status"] == x["decision"] == x["retention"] == x["access_decision"] == "" for x in rows.values())


# ------------------------------------------------- finding 07: every list filter
UNKNOWN = ["bucket=nope", "access=nope", "band=nope", "category=nope", "sens=nope", "cue=nope", "understood=nope",
           "assessed=nope", "issue=nope", "retention=nope", "access_decision=nope", "decision=nope", "flag=nope",
           "folder=nope", "q=zzzzzz", "bucket=", "bucket=keep", "band=HIGH", "category=gran", "sens=human", "flag=route",
           "folder=A/notes.txt", "folder=AB", "access=open%20", "understood=metadata"]


@pytest.mark.parametrize("q", UNKNOWN)
def test_a_value_no_file_has_gives_an_empty_list_not_an_error(server, q):
    base, _ = server
    post(base, {"file_uid": "u1", "retention": "keep"})
    got = j(base, "/api/runs/demo/files?" + q)
    if q == "bucket=":
        assert got["total"] == 8                                      # an empty value is no filter
    else:
        assert got == {"total": 0, "offset": 0, "items": []}


SINGLE = {
    "bucket=review": {"u2", "u5"}, "bucket=review,restricted,nope": {"u2", "u4", "u5"},
    "access=unresolved": {"u5"}, "access=restricted,unresolved,warn,redact": {"u3", "u4", "u5", "u7"},
    "access=open": {"u1", "u2", "u6", "u8"},
    # collecting value, with files nobody could assess counted apart
    "band=high": {"u1", "u3"}, "band=mid": {"u2"}, "band=low": {"u4", "u5", "u7"}, "band=unable": {"u6", "u8"},
    "band=high,mid,low,unable,none": ALL, "band=none": set(),
    "raised=yes": {"u4"},
    "view=relevant": {"u1", "u3"}, "view=unable": {"u6", "u8"},
    "view=sensitive": {"u3", "u4", "u5", "u7"}, "view=attention": {"u2", "u3", "u4", "u5", "u6", "u7"},
    "category=grant": {"u1", "u2"}, "category=report": {"u1"},
    "sens=human_remains": {"u4"}, "sens=racialized_content": {"u7"}, "sens=medical": set(),     # medical is only a weak cue
    "cue=medical": {"u2", "u7"}, "cue=human_remains": set(),
    "understood=full": {"u1", "u2", "u3"}, "understood=metadata_only,none": {"u4", "u5", "u6", "u7", "u8"},
    "assessed=described": {"u4", "u5", "u7"}, "assessed=no_description": {"u6"}, "assessed=not_sent": {"u1", "u2", "u3", "u8"},
    "assessed=described,no_description,failed,not_sent": ALL, "assessed=failed": set(),
    "flag=route_human": {"u2", "u5"}, "flag=access_unresolved": {"u5"},
    "folder=C": {"u4", "u5", "u6", "u7"}, "folder=C/": {"u4", "u5", "u6", "u7"}, "folder=A": {"u1", "u2"},
    "q=SKULL": {"u4"}, "q=theatre+poster": {"u7"}, "q=.jpg": {"u4", "u5", "u6", "u7"},
    "issue=missed_restrict": {"u3", "u5"}, "issue=sensitive_not_routed": {"u8"},
    "decided=yes": {"u1", "u4"}, "decided=pending": {"u2", "u5"}, "decided=no": {"u3", "u6", "u7", "u8"},
    "retention=keep": {"u1", "u5"}, "retention=exclude": {"u4"}, "retention=leave": set(),
    "access_decision=restrict": {"u4"}, "access_decision=open": {"u1"}, "access_decision=warn": set(),
    "decision=keep": {"u1", "u5"}, "decision=restrict": {"u4"}, "decision=unsure": {"u2"},
}


def _review_some(base):
    post(base, {"file_uid": "u1", "retention": "keep", "access_decision": "open"})
    post(base, {"file_uid": "u4", "retention": "exclude", "access_decision": "restrict"})
    post(base, {"file_uid": "u5", "retention": "keep", "needs_review": True})
    post(base, {"file_uid": "u2", "decision": "unsure"})


def test_each_filter_returns_exactly_its_files_and_filters_combine_by_intersection(server):
    base, _ = server
    _review_some(base)
    wrong = {q: sorted(ids(base, q)) for q, want in SINGLE.items() if ids(base, q) != want}
    assert not wrong, wrong
    # every pair of filters on different parameters gives the files both lists have
    qs = list(SINGLE)
    wrong = []
    for a in qs:
        for b in qs:
            if a < b and a.split("=")[0] != b.split("=")[0]:
                want = SINGLE[a] & SINGLE[b]
                got = j(base, f"/api/runs/demo/files?limit=2000&{a}&{b}")
                if {i["file_uid"] for i in got["items"]} != want or got["total"] != len(want):
                    wrong.append((a, b))
    assert not wrong, wrong[:10]
    # the examples a reviewer would actually click through
    assert ids(base, "view=attention&band=low&assessed=described&folder=C") == {"u4", "u5", "u7"}
    assert ids(base, "view=sensitive&access=unresolved&decided=pending&retention=keep&q=parade") == {"u5"}
    assert ids(base, "category=grant&bucket=review&cue=medical&understood=full&decision=unsure") == {"u2"}
    assert ids(base, "raised=yes&sens=human_remains&issue=missed_restrict") == set()
    assert ids(base, "band=high,mid&category=grant,report") == set()            # category takes one name, not a list


def test_paging_and_sorting_do_not_change_what_a_filter_returns(server):
    base, _ = server
    want = SINGLE["view=attention"]
    seen = []
    for off in range(0, 8, 2):
        page = j(base, f"/api/runs/demo/files?view=attention&limit=2&offset={off}")
        assert page["total"] == len(want) and page["offset"] == off
        seen += [i["file_uid"] for i in page["items"]]
    assert len(seen) == len(set(seen)) and set(seen) == want
    assert j(base, "/api/runs/demo/files?view=attention&offset=50")["items"] == []
    for sort in ("score", "path", "priority", "nope"):
        assert ids(base, "view=attention&sort=" + sort) == want
    assert [i["path"] for i in j(base, "/api/runs/demo/files?folder=C&sort=path")["items"]] == \
        ["C/blank.jpg", "C/flag.jpg", "C/poster.jpg", "C/skull.jpg"]
    # the list carries what the screen needs to explain each row
    items = {i["file_uid"]: i for i in j(base, "/api/runs/demo/files")["items"]}
    assert (items["u4"]["band"], items["u4"]["collecting_band"], items["u4"]["raised_by_access"]) == ("mid", "low", True)
    assert items["u1"]["raised_by_access"] is False and items["u6"]["unable"] is True and items["u4"]["unable"] is False
    assert {u: i["assessed"] for u, i in items.items()} == {
        "u1": "not_sent", "u2": "not_sent", "u3": "not_sent", "u8": "not_sent", "u4": "described", "u5": "described",
        "u7": "described", "u6": "no_description"}


def test_a_run_made_before_the_new_columns_still_lists_counts_and_filters(tmp_path):
    run, _ = make_run(tmp_path)
    rows = list(csv.DictReader(open(run / "triage.csv", encoding="utf-8")))
    old = [c for c in rows[0] if c not in ("collecting_band", "collecting_score", "raised_by_access", "model_answer",
                                           "model_category", "model_reason")]
    with open(run / "triage.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=old, extrasaction="ignore")
        w.writeheader(); w.writerows(rows)
    meta = json.loads((run / "run.json").read_text(encoding="utf-8"))
    del meta["root"]                                                   # and no recorded place for the originals
    (run / "run.json").write_text(json.dumps(meta), encoding="utf-8")
    httpd = rs.serve(tmp_path / "runs", 0, labels=tmp_path / "labels")
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    try:
        d = j(base, "/api/runs/demo/dashboard")
        # with no separate collecting value, the relevance bars fall back to the ranking
        assert d["relevance"] == {"high": 2, "mid": 2, "low": 2, "none": 0, "unable": 2} and d["raised_by_access"] == 0
        assert ids(base, "band=mid") == {"u2", "u4"} and ids(base, "raised=yes") == set()
        assert sum(d["relevance"].values()) == d["total"] == 8
        item = next(i for i in j(base, "/api/runs/demo/files")["items"] if i["file_uid"] == "u4")
        assert item["collecting_band"] == "mid" and item["raised_by_access"] is False and item["preview"] is False
        # the model's answer is worked out from what it wrote
        det = j(base, "/api/runs/demo/files/u5")
        assert det["model_answer"] == {"state": "unrecognised", "category": "nazi_imagery", "reason": ""}
        assert det["preview"] == {"available": False, "reason": "The original is not stored with this run."}
        assert j(base, "/api/runs/demo/files/u1")["model_answer"]["state"] == "not_asked"
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(base + "/api/runs/demo/files/u1/content")
        assert e.value.code == 404
    finally:
        httpd.shutdown()


# ------------------------------------------------ finding 05: scorecard denominators
MISSING = [_lab("Z/gone.jpg", "restrict_sensitive", ["human_remains"], rel="high"),
           _lab("Z/gone.txt", "keep", ["medical"], tags=["content_warning"]),
           _lab("arch.zip::inner.txt", "restrict_sensitive", ["medical"])]            # a container member: never scored


def _rows(m):
    return {r["label"]: r for g in m["groups"] for r in g["rows"]}


def test_scorecard_denominators_when_labelled_files_are_missing_from_the_run(tmp_path):
    with serving(tmp_path) as (base, _):
        plain = _rows(j(base, "/api/runs/demo/score"))
    with serving(tmp_path / "b", FILES, LABELS + MISSING) as (base, _):
        m = j(base, "/api/runs/demo/score")
        rows = _rows(m)
        listed = {k: j(base, "/api/runs/demo/files?issue=" + k)["total"] for k in m["issues"]}
    assert m["scored"] == 8 and m["unmatched"] == 2
    assert rows["Labelled files missing from the run"]["value"] == "2"
    # Routing and visibility are about files in the run: a missing file can be on no card,
    # so it must not enter those denominators.
    for label in ("Sensitive files sent to a person", "Sensitive files on the Possible sensitivity card",
                  "Sensitive files in Need attention", "Files needing restriction in Need attention",
                  "Harmful-content statement suggested where the key expects one",
                  "Restriction suggestions the key agrees with"):
        assert rows[label]["value"] == plain[label]["value"], label
    assert rows["Sensitive files sent to a person"]["value"].startswith("4 of 5")
    assert rows["Files needing restriction in Need attention"]["value"].startswith("3 of 3")
    # A restriction the key requires on a file the run never produced is a miss (review R16).
    assert plain["Restriction suggested where the key requires it"]["value"].startswith("1 of 3")
    assert rows["Restriction suggested where the key requires it"]["value"].startswith("1 of 4")
    assert m["restrict_recall"] == 0.25
    assert rows["High-relevance files not kept"]["value"] == "1"
    assert [i["path"] for i in m["issues"]["unmatched"]] == ["Z/gone.jpg", "Z/gone.txt"]
    for r in rows.values():
        assert "%" not in r["value"] or " of " in r["value"] or "/" in r["value"]
        assert not r["value"].startswith("-")
    assert listed["sensitive_not_routed"] == 1 and listed["restrict_expected_not_in_need_attention"] == 0


def test_a_scorecard_row_never_promises_more_files_than_its_list_shows(tmp_path):
    # The row's link opens ?issue=<name>; the number beside it has to be the length of that list,
    # also when a labelled file is missing from the run (finding 07: a count and its list).
    with serving(tmp_path, FILES, LABELS + MISSING) as (base, _):
        m = j(base, "/api/runs/demo/score")
        wrong = [(r["label"], r["issue_count"], j(base, "/api/runs/demo/files?issue=" + r["issue"])["total"])
                 for r in _rows(m).values() if r["issue"]]
    assert wrong
    assert [w for w in wrong if w[1] != w[2]] == []


def test_scorecard_when_no_labelled_file_is_in_the_run(tmp_path):
    with serving(tmp_path, FILES, MISSING) as (base, _):
        m = j(base, "/api/runs/demo/score")
        assert j(base, "/api/runs/demo/files?issue=unmatched")["total"] == 0
    rows = _rows(m)
    assert m["scored"] == 0 and m["unmatched"] == 2
    for label in ("Sensitive files sent to a person", "Sensitive files on the Possible sensitivity card",
                  "Sensitive files in Need attention", "Files needing restriction in Need attention",
                  "Restriction suggestions the key agrees with",
                  "Harmful-content statement suggested where the key expects one",
                  "Lookalikes restricted or given a statement"):
        assert rows[label]["value"] == "Not applicable", label
    assert rows["Restriction suggested where the key requires it"]["value"].startswith("0 of 1")
    assert m["restrict_recall"] == 0.0 and m["restrict_precision"] is None


def test_issue_filter_and_score_without_an_answer_key(tmp_path):
    make_run(tmp_path)
    (tmp_path / "labels" / "demo" / "ground_truth.jsonl").unlink()
    httpd = rs.serve(tmp_path / "runs", 0, labels=tmp_path / "labels")
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    try:
        assert j(base, "/api/runs/demo/files?issue=missed_restrict") == {"total": 0, "offset": 0, "items": []}
        assert j(base, "/api/runs/demo/files")["total"] == 8
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(base + "/api/runs/demo/score")
        assert e.value.code == 404
    finally:
        httpd.shutdown()


def test_score_groups_alone_reads_not_applicable_for_empty_denominators():
    m = eval_triage.score({"a.txt": _t("keep_core")}, [_lab("a.txt")])
    m["issues"] = {k: [] for k in list(m["issues"]) + ["sensitive_not_on_sensitivity_card",
                                                       "sensitive_not_in_need_attention",
                                                       "restrict_expected_not_in_need_attention"]}
    rows = {r["label"]: r for g in rs.score_groups(m, 0, 0) for r in g["rows"]}
    assert all(r["issue"] is None and r["issue_count"] == 0 for r in rows.values())
    assert [l for l, r in rows.items() if r["value"] == "Not applicable"] == [
        "Sensitive files sent to a person", "Files the key says a person must review",
        "Sensitive files on the Possible sensitivity card", "Sensitive files in Need attention",
        "Files needing restriction in Need attention", "Restriction suggested where the key requires it",
        "Restriction suggestions the key agrees with", "Harmful-content statement suggested where the key expects one",
        "Lookalikes restricted or given a statement"]
    assert not any("n/a" in str(r["value"]) for r in rows.values())
    assert rows["High-relevance files not kept"]["value"] == "0"
    # with a real denominator the same rows count
    rows = {r["label"]: r for g in rs.score_groups(m, 4, 2) for r in g["rows"]}
    assert rows["Sensitive files sent to a person"]["value"] == "4 of 4 (100%)"
    assert rows["Files needing restriction in Need attention"]["value"] == "2 of 2 (100%)"


# ------------------------------------------------- finding 02: no machine path in the site
# The builder's leak rules were rewritten after these tests were written (an allowlist of
# bundle members, one path rule for every published text). Their tests are in
# tests/test_static_builder_leaks.py; the ones that stood here tested the earlier helpers.


def test_build_refuses_runs_it_must_not_publish(tmp_path, monkeypatch):
    run, corpus = make_run(tmp_path)
    monkeypatch.setattr(bsd, "ALLOWED_ROOT", (tmp_path / "elsewhere").resolve())
    with pytest.raises(SystemExit, match="refusing to publish"):
        bsd.build({"demo": run}, tmp_path / "site")
    monkeypatch.setattr(bsd, "ALLOWED_ROOT", corpus.resolve())
    for name in ("Demo", "demo run", "../demo", "", "-demo", "d" * 42):
        with pytest.raises(SystemExit, match="lowercase"):
            bsd.build({name: run}, tmp_path / "site")
    assert not (tmp_path / "site").exists()


def test_paging_stops_on_a_server_error_or_a_short_total(monkeypatch):
    monkeypatch.setattr(bsd, "get", lambda base, path: (500, b"", ""))
    with pytest.raises(SystemExit, match="HTTP 500 at offset 0"):
        bsd.list_all("", "/runs/x/files")
    page = {"total": 1, "items": [{"file_uid": "a"}, {"file_uid": "b"}]}            # more files than the server reports
    monkeypatch.setattr(bsd, "get", lambda base, path: (200, json.dumps(page).encode(), ""))
    with pytest.raises(SystemExit, match="2 distinct files listed, 1 reported"):
        bsd.list_all("", "/runs/x/files")
    seen = []
    pages = {0: {"total": 3, "items": [{"file_uid": "a"}, {"file_uid": "b"}]}, 2: {"total": 3, "items": [{"file_uid": "c"}]}}

    def get(base, path):
        seen.append(path)
        return 200, json.dumps(pages[int(path.rsplit("=", 1)[1])]).encode(), ""
    monkeypatch.setattr(bsd, "get", get)
    assert [i["file_uid"] for i in bsd.list_all("", "/runs/x/files?view=attention")] == ["a", "b", "c"]
    assert seen == ["/runs/x/files?view=attention&limit=2000&offset=0", "/runs/x/files?view=attention&limit=2000&offset=2"]


def test_paging_an_empty_list_is_not_an_error(monkeypatch):
    monkeypatch.setattr(bsd, "get", lambda base, path: (200, json.dumps({"total": 0, "items": []}).encode(), ""))
    assert bsd.list_all("", "/runs/x/files") == []
