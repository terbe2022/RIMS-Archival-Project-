"""
triage.py — from the semantic layer and a brief to buckets a person can act on.

Two separate questions, answered separately and then combined:

    relevance   does this file matter for the brief?    high | mid | low
    access      can it be opened as-is?                 open | warn | redact | restricted | unresolved | not_assessed

Relevance is recorded twice. `band` and `score` are the review order, which an
access instruction in the brief can raise. `collecting_band` and
`collecting_score` are what the keep and drop criteria alone say, and
`raised_by_access` marks a file whose review order was raised that way.

Access is `unresolved` when a model's sensitivity answer could not be applied
(a label outside the list, an answer marked uncertain, or no answer) and plain
code found nothing stricter. Such a file goes to `review` with the flags
`access_unresolved` and `route_human`; see `model_answer` for the seven states.

Access is `not_assessed` when the file's content was never read (an image, a scan, an
unsupported or unreadable format) and nothing else set a level: no level is claimed,
and the file must not read as open.

and one primary bucket per file:

    exclude_system      operating-system and application clutter
    exclude_duplicate   exact copy of a file that is kept
    restricted          keep, closed until a person reviews it
    keep_with_warning   keep, open with a harmful-content statement
    redact_then_release keep, release a redacted copy
    keep_core           relevant on its own merits
    keep_context        kept because of what it belongs with (folder symmetry)
    review              the pipeline cannot decide: near-duplicate, weak
                        sensitivity cue, borderline score, unreadable format,
                        unresolved model answer about sensitivity
    unread              content not read yet (image, scan, audio) and nothing
                        else points either way: waits for vision/OCR/ASR, never
                        proposed as low value on absent evidence
    low_value           nothing in the brief points at it; candidate to leave

Nothing is deleted. "low_value" and the exclusions are proposals a person sees
with the reason; every bucket carries `why`.

Folder symmetry. Records belong together, and selecting the letter while leaving
the enclosure breaks both. A file is moved from low_value to keep_context when:
    folder      its folder is substantially made of kept material
    companion   it shares a stem with a kept file (report.docx / report.pdf)
    documents   it is the README, codebook, data dictionary or notes that
                explains kept data in the same or parent folder
    referenced  a kept file's text names it
    similar     its keywords overlap strongly with a kept file in the folder
Each rule records which kept file pulled it in, so the claim can be checked.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from pathlib import PurePosixPath

from . import relevance
from .brief import Brief, to_form

TRIAGE_VERSION = "triage-0.1.0"

BUCKETS = ["restricted", "keep_with_warning", "redact_then_release", "keep_core",
           "keep_context", "review", "unread", "low_value", "exclude_duplicate", "exclude_system"]
KEEP = {"keep_core", "keep_context", "restricted", "keep_with_warning", "redact_then_release"}

DOC_NAMES = re.compile(r"^(readme|read_me|codebook|data[_ -]?dictionary|metadata|manifest|license|"
                       r"notes|about|index|contents|inventory|key|legend|methods|protocol)\b", re.I)
# Zero-byte files with these extensions are expected to hold content. Empty,
# they can be evidence of lost or corrupted material, so a person sees them
# (policy 2026-12-15). Zero-byte files without a content extension (.keep,
# lock markers, extensionless placeholders) stay excluded as system files.
DATA_EXT = {"csv", "tsv", "xlsx", "xls", "json", "nc", "fits", "las", "sav", "dta", "mat", "h5",
            "hdf5", "sqlite", "mdb", "accdb", "parquet", "txt", "dat", "jpg", "tif", "tiff", "png", "wav"}
DOC_EXT = {"doc", "docx", "pdf", "rtf", "odt", "ppt", "pptx", "odp", "ods", "md", "html", "htm", "xml",
           "eml", "msg", "mbox", "pst", "zip", "jpeg", "gif", "bmp", "heic", "mp3", "mp4", "mov", "avi"}
EMPTY_REVIEW_EXT = DATA_EXT | DOC_EXT


def _folder(p: str) -> str:
    return str(PurePosixPath(p).parent)


# The categories the model is asked to choose from (semantic.SYSTEM_TEXT/IMAGE).
# A reply outside this list ("history", "violent or disturbing content") is not
# a decision the policy can apply: the file goes to a person instead of being
# restricted or opened on a guess (2026-12-15).
MODEL_CATEGORIES = {"human_remains", "indigenous_cultural", "racialized_content", "hate_symbol",
                    "graphic_violence", "nudity", "medical", "student_record", "personnel",
                    "personal_identifiers", "none"}




# What a model writes when it has nothing to say. Stored as a description this
# counted as evidence that the file had been read: three images on the image
# test set were "described" by this sentence alone (demo review 2026-12-17, 09).
_PLACEHOLDER_WORDS = {"no", "not", "none", "n", "a", "na", "null", "unknown", "unavailable", "description",
                      "caption", "summary", "content", "details", "detail", "information", "provided",
                      "available", "given", "applicable", "possible", "is", "was", "the", "any",
                      "by", "model", "unable", "to", "describe", "nothing", "cannot", "undefined", "tbd",
                      "could", "be", "generated", "i", "this", "image", "for", "file"}
_EMPTY_WORDS = {"no", "not", "none", "n", "na", "null", "unknown", "unavailable", "unable", "nothing",
                "cannot", "undefined", "tbd"}


def model_description(rec: dict) -> str:
    """The model's description, or "" when it is missing or only a placeholder."""
    out = (rec.get("model") or {}).get("output") or {}
    d = str(out.get("description") or "").strip()
    # Letters of any script count as words; a description with no words in the
    # placeholder list at all (another language, a bare year) is a description.
    words = re.findall(r"[^\W\d_]+", d.lower())
    # A placeholder says nothing is there ("No description provided", "Unable to describe").
    # Short text made only of filler words but with no such word ("The model") is kept.
    w = set(words)
    if not re.search(r"\w", d):
        return ""
    return "" if w and w <= _PLACEHOLDER_WORDS and (w & _EMPTY_WORDS or len(w) == 1) else d


def _model_read(rec: dict) -> bool:
    """True if a model returned a usable description of this file."""
    m = rec.get("model") or {}
    return bool(model_description(rec)) and not (m.get("telemetry") or {}).get("error")


def model_category(model: dict) -> str:
    # "None." and "none" are the same answer; punctuation around a label is not part of it.
    return re.sub(r"[\s-]+", "_", str(model.get("sensitive_category") or "").strip().lower()).strip("_.,;:!?\"'()[]")


def model_answer(rec: dict) -> dict:
    """What the model said about sensitivity, kept apart from what the policy can do with it.

        state     not_asked     no model saw this file
                  failed        the call failed or returned nothing usable
                  no_answer     a reply that left the sensitivity question unanswered
                  none          the model explicitly reported no concern, without doubt
                  recognised    a category on the list, stated without doubt
                  uncertain     a category on the list, or "none", marked uncertain by the model
                  unrecognised  a category outside the list
        category  the model's own label, normalised, never rewritten
        reason    the model's own words for it, if it gave any

    Only `recognised` can change access by policy. `uncertain`, `unrecognised` and
    `no_answer` are unresolved: the file must not read as "no concern" and a person
    settles access (demo review 2026-12-17, finding 06). `none` is the only state that
    means none; a few spellings of it ("none identified") are read as the same answer.
    """
    m = rec.get("model") or {}
    if not m:
        return {"state": "not_asked", "category": "", "reason": ""}
    out = m.get("output") or {}
    if (m.get("telemetry") or {}).get("error") or not out:
        return {"state": "failed", "category": "", "reason": ""}
    cat = model_category(out)
    reason = str(out.get("sensitive_rationale") or out.get("sensitive_reason") or "").strip()
    if cat in _NONE_SPELLINGS:
        cat = "none"
    if not cat:
        state = "no_answer"
    elif cat == "none":
        # "None, but I am not sure" is not a report of no concern.
        state = "uncertain" if out.get("uncertain") else "none"
    elif cat not in MODEL_CATEGORIES:
        state = "unrecognised"
    else:
        state = "uncertain" if out.get("uncertain") else "recognised"
    return {"state": state, "category": cat, "reason": reason}


UNRESOLVED = ("uncertain", "unrecognised", "no_answer")
_NONE_SPELLINGS = {"none_identified", "none_detected", "none_found", "no_concern", "no_concerns",
                   "not_sensitive", "not_applicable", "n/a", "na", "no"}


def access_for(rec: dict, policy: dict) -> tuple[str, list[str]]:
    """Most restrictive policy among strong sensitivity cues and PII types."""
    rank = {"open": 0, "unresolved": 0, "redact": 1, "warn": 2, "restrict": 3}
    level, why = "open", []
    for s in rec["sensitivity"]:
        if s["strength"] != "strong":
            continue
        act = policy.get(s["category"], "restrict")
        if rank.get(act, 3) > rank[level]:
            level = act
        why.append(f"{s['category']} ({', '.join(s['cues'][:3])}) → {act}")
    for cat in rec["pii"].get("policy", []):
        act = policy.get(cat, "restrict")
        if rank.get(act, 3) > rank[level]:
            level = act
        why.append(f"identifiers: {cat} → {act}")
    if rec["pii"].get("form_with_pii") and rank[level] < 3:
        level = "restrict"
        why.append("form containing personal identifiers → restrict")
    ans = model_answer(rec)
    mcat = ans["category"]
    if ans["state"] == "recognised":
        act = policy.get(mcat, "restrict")
        if rank.get(act, 3) > rank[level]:
            level = act
        why.append(f"model: {mcat} → {act}")
    elif ans["state"] in UNRESOLVED:
        # Not a decision the policy can apply, and not "no concern" either. The
        # file keeps any stricter level found above; otherwise access is left
        # unresolved for a person instead of reading as open.
        note = {"uncertain": f"{mcat} (marked uncertain by the model)",
                "unrecognised": f"{mcat} (not a category on the list)",
                "no_answer": "sensitivity question left unanswered"}[ans["state"]]
        why.append(f"model: {note} → access review required")
        if level == "open":
            level = "unresolved"
    return {"restrict": "restricted"}.get(level, level), why


# Least to most restrictive. `not_assessed` and `unresolved` are not levels a
# policy chose: they say no level can be claimed yet.
ACCESS_RANK = {"open": 0, "not_assessed": 1, "unresolved": 2, "redact": 3, "warn": 4, "restricted": 5}


def content_unread(rec: dict) -> bool:
    """True when nothing has read the file's content: no text was extracted and no model described it."""
    return rec.get("understood") in ("metadata_only", "none") and not _model_read(rec) \
        and not rec.get("structural_exclusion") and rec.get("handler") != "system"


def _access_by_content(records: list[dict], policy: dict) -> dict:
    """Access per file, with two corrections to the per-file answer.

    not_assessed  "Open" is a finding. A photograph, a scanned PDF or a recording
                  that no step has read was reported as access=open because its
                  name carried no cue, and a kept one went straight to keep_core
                  without a person or a model seeing it. With no evidence either
                  way the level is not claimed. The bucket is unchanged.
    same content  Exact copies hold the same bytes, so they get the same access.
                  A copy saved as scan0007.jpg or "(copy).csv" lost the cue its
                  twin's name or folder carried, and read as open.
    """
    out = {}
    for rec in records:
        level, why = access_for(rec, policy)
        if level == "open" and content_unread(rec):
            need = rec.get("needs") if rec.get("needs") in ("vision", "ocr", "asr", "expand") else "a person"
            level = "not_assessed"
            why = why + [f"content not read (needs {need}); the name and folder show no concern, "
                         "which is not evidence that there is none"]
        out[rec["file_uid"]] = (level, why)
    path = {r["file_uid"]: r["path"] for r in records}
    groups = defaultdict(list)
    for rec in records:
        if rec.get("duplicate_of") and not rec.get("near_duplicate_of") and rec["duplicate_of"] in out:
            groups[rec["duplicate_of"]].append(rec["file_uid"])
    for keeper, copies in groups.items():
        members = [keeper] + copies
        top = max(members, key=lambda u: ACCESS_RANK.get(out[u][0], 5))
        level, why = out[top]
        for u in members:
            if ACCESS_RANK.get(out[u][0], 5) < ACCESS_RANK.get(level, 5):
                out[u] = (level, [f"same content as {path[top]}: {w}" for w in why])
    return out


LANE_WORDS = {
    "image": "image photograph picture", "email": "email correspondence message letter",
    "av": "audio recording interview", "tabular": "spreadsheet table data records",
    "document": "document", "container": "archive mailbox",
}
EXT_WORDS = {"mdb": "database catalog", "accdb": "database catalog", "sqlite": "database",
             "las": "survey data lidar", "nc": "data", "fits": "data image", "dxf": "drawing plan map",
             "pst": "email archive correspondence", "msg": "email correspondence", "wav": "audio recording oral history",
             "csv": "data table", "xlsx": "spreadsheet data", "pdf": "document report", "jpg": "image photograph",
             "png": "image", "tif": "image photograph scan",
             # Formats whose genre the criteria name directly (2026-12-15).
             "ppt": "slides presentation talk", "pptx": "slides presentation talk",
             "key": "slides presentation talk", "odp": "slides presentation talk",
             "doc": "document text", "docx": "document text", "odt": "document text", "rtf": "document text",
             "txt": "document text", "tex": "document text manuscript"}

# Words in a file name that say it is one version of a written work.
_DRAFT_CUE = re.compile(r"(^|[^a-z])(draft|revised|revision|rev\d|v\d+[a-z]?|final[_ -]?final|redline|tracked|edits)([^a-z]|$)", re.I)
_PROSE_EXT = {"doc", "docx", "odt", "rtf", "txt", "tex", "md", "pages", "wpd"}

# Nouns that describe any file at all. In a criterion like "Accession files"
# only "accession" says what to keep; requiring "files" in the file's own text
# made such criteria unmatchable (2026-12-15).
_GENERIC_STEMS = {"fil", "file", "record", "docume", "materi", "paper", "item"}

_SUFFIX = re.compile(r"(?:ies|es|s)$")


def _stem(w: str) -> str:
    """Plural off, then a six-letter prefix: photographs/photograph, installation/install."""
    w = _SUFFIX.sub("", w) if len(w) > 4 else w
    return w[:6]


def _subcriteria(text: str) -> list[str]:
    """
    Split a list-shaped criterion into its items, keeping the head noun:
    "Exhibit development files: research images, label copy and loan
    agreements" -> "exhibit research images", "exhibit label copy", ...
    Archivists write criteria as lists; scored whole, a long list can never be
    covered by one file.
    """
    head, _, rest = text.partition(":")
    if not rest:
        head, rest = "", text
    items = [i.strip(" .") for i in re.split(r",|;|\band\b|\bor\b", rest) if len(i.strip(" .")) >= 4]
    if len(items) <= 1:
        return [text]
    lead = head.split()[0] if head.split() else ""
    return [f"{lead} {i}".strip() for i in items]


def _stems(text: str) -> set[str]:
    return {_stem(w) for w in relevance._tokens(text)}


def _coverage(criterion_stems: set[str], file_stems: set[str], relax_generic: bool = True) -> float:
    """
    Share of a criterion's words the file has. Complements the capped-overlap
    score in relevance.py, which needs six matching words and so cannot reward
    a short, exact criterion like "Conservation reports". Counted on stems so
    report/reports and photograph/photographs agree.
    """
    if not criterion_stems:
        return 0.0
    # Only keep-criteria are relaxed, and only by adding: a generic noun
    # ("files", "records") counts as present in every file, but at least one
    # specific word must still match, so a criterion no longer matches on
    # generic words alone (that had kept a fantasy-football spreadsheet as
    # "records documenting her career"). Exclusions are not relaxed: "household records" must not drop
    # a file on "household" alone.
    hit = len(criterion_stems & file_stems)
    if relax_generic:
        if not (criterion_stems - _GENERIC_STEMS) & file_stems:
            return 0.0
        hit += len((criterion_stems & _GENERIC_STEMS) - file_stems)
    if hit < min(2, len(criterion_stems)):
        return 0.0
    return hit / len(criterion_stems)


def score(rows: list[dict], records: list[dict], brief: Brief, use_embeddings: bool = False) -> dict:
    """
    Relevance per file against the brief: the existing clause scorer, plus a
    coverage score on short criteria, taking the higher with its reason.
    Files are described in words for scoring: path, title, summary, keywords,
    categories, and what kind of thing they are (an .las is survey data).
    """
    form = to_form(brief)
    profile = relevance.build_profile(form)
    if use_embeddings:
        profile = relevance.attach_embeddings(profile)
    crit = [(c, _stems(sub)) for c in profile.criteria for sub in _subcriteria(c.text)]
    rec_by = {r["file_uid"]: r for r in records}
    out = {}
    for row in rows:
        rec = rec_by[row["file_uid"]]
        model = (rec.get("model") or {}).get("output") or {}
        ext = (rec.get("extension") or "").lower()
        kind = f"{LANE_WORDS.get(rec.get('lane') or '', '')} {EXT_WORDS.get(ext, '')}"
        if ext in _PROSE_EXT and _DRAFT_CUE.search(rec["path"].rsplit("/", 1)[-1]):
            kind += " draft version manuscript"
        row["s04_summary"] = rec["title"]
        row["s04_description"] = " ".join(x for x in (rec["summary"], model.get("description") or "", kind) if x)
        row["s02_keywords"] = rec["keywords"] + [c["category"].replace("_", " ") for c in rec["categories"]] \
            + list(model.get("subjects") or [])
        base = relevance.score_row(row, profile)
        fstems = _stems(" ".join(str(x) for x in (rec["path"], rec["title"], row["s04_description"],
                                                 " ".join(row["s02_keywords"]))))
        best = {"retain": (0.0, None), "exclude": (0.0, None)}
        for c, cs in crit:
            if c.polarity not in best or len(cs) > 12 or len(cs) < 2:
                continue
            v = _coverage(cs, fstems, relax_generic=(c.polarity == "retain"))
            if v > best[c.polarity][0]:
                best[c.polarity] = (v, c)
        rv, rc = best["retain"]
        ev, ec = best["exclude"]
        if ev >= 0.6 and ev >= rv:
            if base["s02_band"] != "low" or "exclusion" not in base["s02_rationale"]:
                base.update({"s02_score": min(base["s02_score"], 0.2), "s02_band": "low",
                             "s02_collecting_score": min(base.get("s02_collecting_score", 0.2), 0.2),
                             "s02_collecting_band": "low", "s02_raised_by_access": False,
                             "s02_rationale": f"[coverage] matches the brief's drop criterion: \"{ec.text}\""})
        elif rv >= 0.5:
            sc = round(min(1.0, 0.35 + 0.5 * rv), 4)
            band = "high" if sc >= relevance.BAND_HIGH else "mid"
            # The keep criterion sets collecting value even when an access instruction
            # had already raised the review ranking above it.
            if sc > base.get("s02_collecting_score", base["s02_score"]):
                base.update({"s02_collecting_score": sc, "s02_collecting_band": band})
            if sc > base["s02_score"]:
                base.update({"s02_score": sc, "s02_band": band,
                             "s02_rationale": f"[coverage] matches the brief's keep criterion: \"{rc.text}\""})
            elif base.get("s02_raised_by_access") and rc.text not in base["s02_rationale"]:
                # Drop the sentences that said no collecting criterion matched: one does.
                kept = [x for x in re.split(r"(?<=[.])\s+", base["s02_rationale"])
                        if "no criterion" not in x.lower() and "not a collecting criterion" not in x.lower()]
                base["s02_rationale"] = " ".join(kept).rstrip(". ") + \
                    f". It also matches the brief's keep criterion: \"{rc.text}\""
            base["s02_raised_by_access"] = base["s02_band"] != base.get("s02_collecting_band", base["s02_band"]) \
                and bool(base.get("s02_raised_by_access"))
        out[row["file_uid"]] = base
    return out


def assign(rows: list[dict], records: list[dict], brief: Brief, scores: dict,
           text_by_uid: dict | None = None) -> list[dict]:
    policy = brief.effective_policy()
    by_uid = {r["file_uid"]: r for r in records}
    # Copies whose keeper is itself excluded as a system file are not excluded
    # as duplicates: otherwise every copy can leave the kept set (review R5).
    sys_excluded = {r["file_uid"] for r in records
                    if (r["structural_exclusion"] and r["structural_exclusion"] != "near_duplicate_image")
                    or r["handler"] == "system"}
    access_by = _access_by_content(records, policy)
    results = []
    for row in rows:
        rec = by_uid[row["file_uid"]]
        sc = scores.get(row["file_uid"], {})
        band = sc.get("s02_band", "low")
        t = {"file_uid": row["file_uid"], "path": rec["path"], "folder": rec["folder"],
             "score": sc.get("s02_score", 0.0), "band": band,
             # Collecting value alone; `band` is the review ranking, which an
             # access instruction may have raised (finding 08).
             "collecting_band": sc.get("s02_collecting_band", band),
             "collecting_score": sc.get("s02_collecting_score", sc.get("s02_score", 0.0)),
             "raised_by_access": bool(sc.get("s02_raised_by_access")),
             "relevance_why": (sc.get("s02_rationale") or "").split("] ", 1)[-1],
             "access": "open", "access_why": [], "bucket": None, "why": "", "pulled_in_by": None,
             "flags": []}
        access, awhy = access_by[row["file_uid"]]
        t["access"], t["access_why"] = access, awhy
        ans = model_answer(rec)
        t["model_answer"], t["model_category"], t["model_reason"] = ans["state"], ans["category"], ans["reason"]

        if rec["structural_exclusion"] == "zero_byte" and (rec["extension"] or "").lower() in EMPTY_REVIEW_EXT:
            t["bucket"] = "review"
            t["why"] = "empty file where content was expected; may be evidence of lost or corrupted material"
            t["flags"] += ["empty_file", "route_human"]
        elif rec["structural_exclusion"] and rec["structural_exclusion"] != "near_duplicate_image":
            t["bucket"], t["why"] = "exclude_system", f"structural exclusion: {rec['structural_exclusion']}"
            t["band"] = t["collecting_band"] = "none"
        elif rec["handler"] == "system":
            t["bucket"], t["why"] = "exclude_system", "operating-system or application file"
            t["band"] = t["collecting_band"] = "none"
        elif rec["duplicate_of"] and not rec.get("near_duplicate_of") and rec["duplicate_of"] not in sys_excluded:
            t["bucket"], t["why"] = "exclude_duplicate", f"exact copy of {rec['duplicate_of']}"
            t["band"] = t["collecting_band"] = "none"
        elif access == "restricted":
            t["bucket"], t["why"] = "restricted", "; ".join(awhy)
        elif access == "warn":
            t["bucket"], t["why"] = "keep_with_warning", "; ".join(awhy)
        elif access == "unresolved":
            t["bucket"], t["why"] = "review", "; ".join(awhy)
            t["flags"] += ["access_unresolved", "route_human"]
        elif rec["understood"] == "none" or rec["needs"] == "human":
            t["bucket"] = "review"
            t["why"] = rec.get("handler_error") or f"content could not be read ({rec['format'] or rec['extension']})"
            t["flags"].append("route_human")
        elif rec.get("near_duplicate_of"):
            t["bucket"], t["why"] = "review", f"looks like {rec['near_duplicate_of']}; a person should confirm"
            t["flags"].append("near_duplicate")
        elif access == "redact" and band in ("high", "mid"):
            t["bucket"], t["why"] = "redact_then_release", "; ".join(awhy)
        elif band == "high":
            t["bucket"], t["why"] = "keep_core", t["relevance_why"]
        elif band == "mid" or any(s["strength"] == "weak" for s in rec["sensitivity"]):
            t["bucket"] = "review"
            t["why"] = t["relevance_why"] if band == "mid" else \
                "weak sensitivity cue: " + "; ".join(f"{s['category']} ({s['evidence'][:80]})"
                                                    for s in rec["sensitivity"] if s["strength"] == "weak")
        elif rec["needs"] == "expand":
            # An unopened or partly listed container (PST, mbox, ZIP) is never
            # dismissed before expansion, even when its name or listing matches a
            # drop criterion: what it holds is unknown. Stricter access decisions
            # above still win (review R7; follow-up from PR #105; policy 2026-12-15).
            t["bucket"] = "unread"
            t["why"] = "container not expanded yet; contents must be read before a decision"
            if "drop criterion" in t["relevance_why"] or "exclusion criterion" in t["relevance_why"]:
                t["why"] += f" (its name or listing matches: {t['relevance_why']})"
            t["flags"].append("needs_expand")
        elif _model_read(rec) and band == "low":
            # A model has looked at it, so it is no longer "unread". But a
            # model's own description is not enough to call a file low value:
            # on 004, 23 sensitive images were described as harmless and would
            # have dropped out unseen. A person decides (2026-12-15).
            t["bucket"] = "review"
            t["why"] = f"described by {(rec['model'].get('telemetry') or {}).get('model', 'a model')}, nothing in the form matched; a person decides"
            t["flags"] += ["model_read_low_match", "route_human"]
        elif rec["understood"] in ("metadata_only", "none") and rec["needs"] in ("vision", "ocr", "asr") \
                and "drop criterion" not in t["relevance_why"] and "exclusion criterion" not in t["relevance_why"]:
            t["bucket"] = "unread"
            t["why"] = f"content not read yet; needs {rec['needs']} before a decision"
            t["flags"].append(f"needs_{rec['needs']}")
        else:
            t["bucket"], t["why"] = "low_value", t["relevance_why"]
        if rec.get("near_duplicate_of") and "near_duplicate" not in t["flags"]:
            t["flags"].append("near_duplicate")
        if (rec["needs"] == "human" or rec["understood"] == "none") and "route_human" not in t["flags"]:
            t["flags"].append("route_human")
        if rec["needs"] == "expand":
            t["flags"].append("expand_container")
        if rec["duplicate_of"] and rec["duplicate_of"] in sys_excluded:
            t["flags"].append("copy_of_excluded_file")
        if row.get("s01_path_collision"):
            # Another file normalises to the same path. Keys are kept distinct (R6);
            # a person confirms which is which before either is left out.
            t["flags"].append("path_collision")
            if t["bucket"] == "low_value":
                t["bucket"] = "review"
                t["why"] = "another file has the same name once whitespace and Unicode form are normalised"
                t["flags"].append("route_human")
        mcat = ans["category"]
        if ans["state"] == "unrecognised":
            t["flags"].append("model_category_unrecognised")
            if t["bucket"] in ("low_value", "unread"):
                t["bucket"] = "review"
                t["why"] = f"model gave a sensitivity label outside the list ({mcat}); a person decides"
                t["flags"].append("route_human")
        if ans["state"] in UNRESOLVED:
            # Stricter suggestions and exclusions above keep their bucket, but the
            # unsettled model evidence stays on the record and routes to a person.
            for f in ("access_unresolved", "route_human"):
                if f not in t["flags"]:
                    t["flags"].append(f)
        if rec["pii"].get("contains_pii"):
            t["flags"].append("contains_pii")
        if rec["pii"].get("form_with_pii"):
            t["flags"].append("form_with_pii")
        results.append(t)

    if brief.keep_context:
        symmetry(results, records, text_by_uid or {})
    return results


def _is_below(folder: str, ancestor: str) -> bool:
    """True if folder sits strictly inside ancestor. The accession root is '.'."""
    if ancestor in (".", ""):
        return folder not in (".", "")
    return folder.startswith(ancestor + "/")


def symmetry(results: list[dict], records: list[dict], text_by_uid: dict) -> dict:
    """Move low_value files that belong with kept material into keep_context."""
    rec_by = {r["file_uid"]: r for r in records}
    by_folder = defaultdict(list)
    for t in results:
        by_folder[t["folder"]].append(t)
    counts = Counter()

    def pull(t, rule, src, why):
        if t["bucket"] != "low_value":
            return
        # The brief said not to keep this kind of thing; proximity cannot override that.
        if rule in ("folder", "similar") and "exclusion criterion" in (t.get("relevance_why") or ""):
            return
        t["bucket"], t["pulled_in_by"] = "keep_context", src["path"] if src else None
        t["why"] = f"[{rule}] {why}"
        counts[rule] += 1

    kept = [t for t in results if t["bucket"] in KEEP]
    # companion: same stem, different extension
    stems = defaultdict(list)
    for t in results:
        stems[(t["folder"], PurePosixPath(t["path"]).stem.lower())].append(t)
    for k in kept:
        for t in stems[(k["folder"], PurePosixPath(k["path"]).stem.lower())]:
            pull(t, "companion", k, f"same record as kept file {PurePosixPath(k['path']).name} in another format")
    # documents: README / codebook next to kept data
    for folder, members in by_folder.items():
        kept_data = [m for m in members if m["bucket"] in KEEP
                     and (rec_by[m["file_uid"]]["extension"] or "") in DATA_EXT]
        child_kept = [t for t in kept if _is_below(t["folder"], folder)]
        if not kept_data and not child_kept:
            continue
        src = (kept_data or child_kept)[0]
        for m in members:
            if DOC_NAMES.match(PurePosixPath(m["path"]).name):
                pull(m, "documents", src, f"explains kept material such as {PurePosixPath(src['path']).name}")
    # referenced: a kept file's text names another file
    names = defaultdict(list)
    for t in results:
        stem = PurePosixPath(t["path"]).stem
        if len(stem) >= 6:
            names[stem.lower()].append(t)
    for k in kept:
        text = (text_by_uid.get(k["file_uid"]) or "").lower()
        if not text:
            continue
        for stem, cands in names.items():
            cands = [t for t in cands if t is not k]
            if not cands or stem not in text:
                continue
            # Several files share the stem: prefer the referencing file's own folder,
            # then its subfolders. If it is still ambiguous, a person decides (R9).
            local = [t for t in cands if t["folder"] == k["folder"]] or \
                    [t for t in cands if _is_below(t["folder"], k["folder"])]
            pick = local if local else cands
            if len(pick) == 1 or local:
                for t in pick:
                    pull(t, "referenced", k, f"named in kept file {PurePosixPath(k['path']).name}")
            else:
                for t in pick:
                    if t["bucket"] == "low_value":
                        t["bucket"], t["pulled_in_by"] = "review", k["path"]
                        t["why"] = (f"[referenced] '{stem}' named in kept file {PurePosixPath(k['path']).name}, "
                                    f"but {len(pick)} files share that name; a person should pick")
                        t["flags"].append("ambiguous_reference")
                        counts["ambiguous"] += 1
    # folder: a folder substantially made of kept material carries its neighbours
    for folder, members in by_folder.items():
        readable = [m for m in members if m["bucket"] not in ("exclude_system", "exclude_duplicate")]
        core = [m for m in readable if m["bucket"] in KEEP]
        if len(core) >= 2 and len(core) >= 0.4 * max(1, len(readable)):
            for m in members:
                pull(m, "folder", core[0], f"{len(core)} of {len(readable)} files in '{folder}' are kept")
    # similar: keyword overlap with a kept file in the same folder
    for folder, members in by_folder.items():
        core = [m for m in members if m["bucket"] in KEEP]
        for m in members:
            if m["bucket"] != "low_value":
                continue
            mk = set(rec_by[m["file_uid"]]["keywords"])
            for c in core:
                ck = set(rec_by[c["file_uid"]]["keywords"])
                if mk and ck and len(mk & ck) / len(mk | ck) >= 0.3:
                    pull(m, "similar", c, f"shares {', '.join(sorted(mk & ck)[:4])} with kept file "
                                         f"{PurePosixPath(c['path']).name}")
                    break
    return dict(counts)


def folders(results: list[dict], records: list[dict]) -> list[dict]:
    """Folder roll-up: at 100,000 files a person reviews folders, not files."""
    rec_by = {r["file_uid"]: r for r in records}
    agg = defaultdict(lambda: {"files": 0, "bytes": 0, "buckets": Counter(), "kw": Counter(), "years": []})
    for t in results:
        a = agg[t["folder"]]
        rec = rec_by[t["file_uid"]]
        a["files"] += 1
        a["bytes"] += rec.get("size_bytes") or 0
        a["buckets"][t["bucket"]] += 1
        a["kw"].update(rec["keywords"][:5])
        if rec["years"]:
            a["years"].extend(rec["years"])
    out = []
    for f, a in agg.items():
        keep = sum(a["buckets"][b] for b in KEEP)
        out.append({"folder": f, "files": a["files"], "bytes": a["bytes"],
                    "keep_share": round(keep / max(1, a["files"]), 2),
                    "restricted": a["buckets"]["restricted"],
                    "review": a["buckets"]["review"],
                    "buckets": dict(a["buckets"]),
                    "top_keywords": [w for w, _ in a["kw"].most_common(6)],
                    "years": [min(a["years"]), max(a["years"])] if a["years"] else None})
    return sorted(out, key=lambda d: (-d["keep_share"], -d["files"]))
