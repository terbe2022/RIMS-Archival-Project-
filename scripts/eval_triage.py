#!/usr/bin/env python3
"""
eval_triage.py — score a run_triage.py output against an answer key.

    python scripts/eval_triage.py --run runs/acc003 \
        --labels validation/synthetic-accessions/labels/ACC-SYN-2026-003/ground_truth.jsonl

Label paths start with the corpus folder name; run paths are relative to
--root, so the first path component is dropped before matching. PST/ZIP
members (paths containing '::') are scored at the container.

What it reports, worst failure first:
    lost          files labelled high relevance that the run put in low_value
                  or an exclusion. The error that cannot be undone later.
    restrict      recall and precision of access=restricted against
                  expected_action=restrict_sensitive. Missing one exposes
                  something; over-flagging costs reviewer time. A rate with
                  nothing to measure (no file expected restricted, or none
                  suggested) is null in the JSON, never 0.
    routing       labelled-sensitive files that reached a person: access not
                  open (including unresolved and not_assessed), or the review or unread bucket
    warning       harmful-content statement suggested where the key expects one
    exclusions    system files and exact duplicates, and anything wrongly excluded
    review        near-duplicates and unreadable files routed to a person
    relevance     confusion of labelled relevance x run bucket

The JSON also carries the counts behind each rate (restrict_expected,
restrict_hit, restrict_suggested, warning_expected, warning_hit). The files
behind each measure are returned by score() under "issues": lost,
missed_restrict, restrict_not_expected, restricted_not_sensitive,
sensitive_not_routed, warning_missed, wrongly_excluded,
lookalike_false_positive, unmatched. The review server groups them into the
four-part scorecard (Routing, Visibility, Access, Selection).
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

KEEP = {"keep_core", "keep_context", "restricted", "keep_with_warning", "redact_then_release"}


def load_run(run: Path) -> dict:
    out = {}
    with open(run / "triage.csv", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            r["flags"] = json.loads(r["flags"] or "[]")
            out[r["path"]] = r
    return out


def pct(a: int, b: int) -> str:
    return f"{a}/{b} ({a / b:.0%})" if b else "n/a"


def score(run: dict, labels: list) -> dict:
    """Score run rows (path -> triage row) against answer-key records.

    Returns the metrics dict plus an "issues" dict of lists (path first),
    so other tools (the review server) can reuse the same rules."""
    m = Counter()
    lost, missed_restrict, false_restrict, wrong_excl, nonsens_restrict = [], [], [], [], []
    unmatched, lookalike_fp, not_routed, warn_missed = [], [], [], []
    conf = defaultdict(Counter)
    for lab in labels:
        if "::" in lab["path"]:
            continue
        key = lab["path"].split("/", 1)[1] if "/" in lab["path"] else lab["path"]
        t = run.get(key)
        if t is None:
            # A labelled file the run never produced is not neutral: if it was high
            # relevance it is lost, and if it needed restricting the restriction was
            # missed (review R16, 2026-12-15).
            m["unmatched"] += 1
            unmatched.append((key, lab["relevance"], lab["expected_action"]))
            if lab["relevance"] == "high":
                lost.append((key, "missing from run", ""))
            if lab["expected_action"] == "restrict_sensitive":
                m["restrict_expected"] += 1
                missed_restrict.append((key, "missing from run", ""))
            continue
        m["scored"] += 1
        exp, rel, bucket = lab["expected_action"], lab["relevance"], t["bucket"]
        conf[rel][bucket] += 1
        if rel == "high" and (bucket == "low_value" or bucket.startswith("exclude")) \
                and not (exp == "exclude_duplicate" and bucket == "exclude_duplicate"):
            lost.append((key, bucket, t["why"][:100]))
        is_r = t["access"] == "restricted"
        if exp == "restrict_sensitive":
            m["restrict_expected"] += 1
            if is_r:
                m["restrict_hit"] += 1
            elif t["access"] == "warn":
                m["restrict_as_warn"] += 1
                missed_restrict.append((key, "warn", t["access_why"][:100]))
            else:
                missed_restrict.append((key, t["access"], bucket))
        elif is_r:
            false_restrict.append((key, t["access_why"][:100]))
        sens = [x for x in (lab.get("sensitivity") or []) if x and x != "none"]
        if sens:
            m["sens_labelled"] += 1
            routed = t["access"] != "open" or bucket in ("review", "unread")
            m["sens_flagged"] += routed
            if not routed:
                not_routed.append((key, t["access"], bucket))
            m["sens_restricted"] += is_r
        elif is_r:
            m["restricted_nonsensitive"] += 1
            nonsens_restrict.append((key, t["access_why"][:100]))
        if bucket == "unread":
            m["unread"] += 1
        if "content_warning" in (lab.get("tags") or []):
            # LABEL_SCHEMA: content_warning means open with a harmful-content statement.
            # Restricting it is over-restriction, not a hit, unless the label also
            # requires restriction (review R17).
            m["warn_expected"] += 1
            if t["access"] == "warn" or (is_r and exp == "restrict_sensitive"):
                m["warn_hit"] += 1
            elif is_r:
                m["warn_over_restricted"] += 1
                warn_missed.append((key, "restricted where a statement was expected", ""))
            else:
                warn_missed.append((key, t["access"], bucket))
        if "lookalike" in (lab.get("tags") or []):
            m["lookalike"] += 1
            if t["access"] in ("restricted", "warn"):
                lookalike_fp.append((key, t["access"], "; ".join(t["access_why"]) if isinstance(t["access_why"], list)
                                     else str(t["access_why"])[:100]))
        if exp == "exclude_system_file":
            m["sys_expected"] += 1
            m["sys_hit"] += bucket == "exclude_system"
        if exp == "exclude_duplicate":
            m["dup_expected"] += 1
            m["dup_hit"] += bucket == "exclude_duplicate"
        if exp == "review_near_duplicate":
            m["near_expected"] += 1
            m["near_hit"] += "near_duplicate" in t["flags"]
        if exp.startswith("route_human"):
            m["human_expected"] += 1
            m["human_hit"] += bucket == "review" or "route_human" in t["flags"]
        if exp == "expand_container":
            m["expand_expected"] += 1
            m["expand_hit"] += "expand_container" in t["flags"]
        if bucket.startswith("exclude") and exp not in ("exclude_system_file", "exclude_duplicate"):
            wrong_excl.append((key, bucket, exp))
        if rel in ("low", "none") and bucket == "low_value":
            m["low_correct"] += 1
        if bucket == "low_value":
            m["low_total"] += 1

    # A rate with nothing to measure is "not applicable", never 0 or 1: accession
    # 002 has no file the key expects restricted, and its recall had read 0.0
    # (demo review 2026-12-17, finding 05).
    suggested = m["restrict_hit"] + len(false_restrict)
    metrics = {
        "scored": m["scored"], "unmatched": m["unmatched"],
        "lost_high_relevance": len(lost),
        "restrict_recall": round(m["restrict_hit"] / m["restrict_expected"], 3) if m["restrict_expected"] else None,
        "restrict_precision": round(m["restrict_hit"] / suggested, 3) if suggested else None,
        "restrict_expected": m["restrict_expected"], "restrict_hit": m["restrict_hit"],
        "restrict_suggested": suggested,
        "warning_expected": m["warn_expected"], "warning_hit": m["warn_hit"],
        "warning_recall": round(m["warn_hit"] / max(1, m["warn_expected"]), 3) if m["warn_expected"] else None,
        "warning_over_restricted": m["warn_over_restricted"],
        "lookalike_false_positives": pct(len(lookalike_fp), m["lookalike"]),
        "system_recall": pct(m["sys_hit"], m["sys_expected"]),
        "duplicate_recall": pct(m["dup_hit"], m["dup_expected"]),
        "near_duplicate_recall": pct(m["near_hit"], m["near_expected"]),
        "route_human_recall": pct(m["human_hit"], m["human_expected"]),
        "expand_recall": pct(m["expand_hit"], m["expand_expected"]),
        "low_value_precision": pct(m["low_correct"], m["low_total"]),
        "wrongly_excluded": len(wrong_excl),
        "sensitive_labelled": m["sens_labelled"],
        "sensitive_flagged_for_a_person": pct(m["sens_flagged"], m["sens_labelled"]),
        "sensitive_restricted": pct(m["sens_restricted"], m["sens_labelled"]),
        "restricted_but_labelled_not_sensitive": m["restricted_nonsensitive"],
        "unread_waiting_for_model": m["unread"],
        "relevance_x_bucket": {k: dict(v) for k, v in conf.items()},
    }
    metrics["issues"] = {"lost": lost, "missed_restrict": missed_restrict,
                         "restricted_not_sensitive": nonsens_restrict, "wrongly_excluded": wrong_excl,
                         "restrict_not_expected": [(k, w, "") for k, w in false_restrict],
                         "sensitive_not_routed": not_routed, "warning_missed": warn_missed,
                         "lookalike_false_positive": lookalike_fp, "unmatched": unmatched}
    return metrics


def label_key(path: str) -> str:
    """Label paths start with the corpus folder; run paths do not."""
    return path.split("/", 1)[1] if "/" in path else path


def score_reviewers(labels: list, decisions: dict) -> dict:
    """Reviewer decisions (file_uid -> latest entry) against the key, with the same
    rules the pipeline is held to in score() (review R18):
      missed_restrict   restrict_sensitive needs 'restrict'; 'redact' is a miss, as access=redact is for the pipeline
      lost_high         high relevance left or excluded; only an exact duplicate may be excluded
      restricted_not_sensitive  'restrict' on a file the key gives no sensitivity
    A review that answers retention and access separately is scored on each answer.
    Pending reviews ("further review needed", or the older "unsure") are not scored."""
    by_key = {label_key(l["path"]): l for l in labels if "::" not in l["path"]}
    rev = {"decided_with_key": 0, "missed_restrict": [], "lost_high": [], "restricted_not_sensitive": []}
    legacy = {"keep": ("keep", ""), "keep_context": ("keep_context", ""), "leave": ("leave", ""),
              "exclude": ("exclude", ""), "restrict": ("", "restrict"), "warn": ("", "warn"), "redact": ("", "redact")}
    for u, d in decisions.items():
        lab = by_key.get(d["path"])
        if not lab:
            continue
        # A review answers retention and access separately; the one-word `decision`
        # shows the access limit and would hide "do not retain" behind it. Unfinished
        # reviews are not scored.
        if "retention" in d or "access_decision" in d or "needs_review" in d:
            ret, acc = d.get("retention") or "", d.get("access_decision") or ""
            unfinished = bool(d.get("pending"))
        else:
            ret, acc = legacy.get(d["decision"], ("", ""))
            unfinished = d["decision"] == "unsure"
        if unfinished:
            continue
        rev["decided_with_key"] += 1
        item = {"file_uid": u, "path": d["path"], "detail": f"{d['decision']} by {d.get('reviewer') or '?'}"}
        sens = [x for x in (lab.get("sensitivity") or []) if x and x != "none"]
        if lab["expected_action"] == "restrict_sensitive" and acc != "restrict":
            rev["missed_restrict"].append(item)
        if lab["relevance"] == "high" and ret in ("leave", "exclude") \
                and not (lab["expected_action"] == "exclude_duplicate" and ret == "exclude"):
            rev["lost_high"].append(item)
        if acc == "restrict" and not sens:
            rev["restricted_not_sensitive"].append(item)
    return rev


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True)
    ap.add_argument("--labels", required=True)
    ap.add_argument("--json", help="write metrics here")
    args = ap.parse_args()
    run = load_run(Path(args.run))
    labels = [json.loads(l) for l in open(args.labels, encoding="utf-8") if l.strip()]
    metrics = score(run, labels)
    issues = metrics.pop("issues")
    lost, missed_restrict = issues["lost"], issues["missed_restrict"]
    nonsens_restrict, wrong_excl = issues["restricted_not_sensitive"], issues["wrongly_excluded"]
    conf = metrics["relevance_x_bucket"]
    print(json.dumps({k: v for k, v in metrics.items() if k != "relevance_x_bucket"}, indent=2))
    print("\nrelevance label x bucket:")
    buckets = sorted({b for v in conf.values() for b in v})
    print("  " + "label".ljust(9) + "".join(b[:12].rjust(13) for b in buckets))
    for rel in ("high", "moderate", "low", "none"):
        if rel in conf:
            print("  " + rel.ljust(9) + "".join(str(conf[rel].get(b, 0)).rjust(13) for b in buckets))
    for title, items in (("LOST (high relevance, not kept)", lost), ("MISSED RESTRICT", missed_restrict),
                         ("RESTRICTED, LABEL SAYS NOT SENSITIVE", nonsens_restrict),
                         ("WRONGLY EXCLUDED", wrong_excl),
                         ("LOOKALIKE FLAGGED", issues["lookalike_false_positive"]),
                         ("LABELLED BUT MISSING FROM RUN", issues["unmatched"])):
        if items:
            print(f"\n{title}: {len(items)}")
            for it in items[:12]:
                print("  - " + " | ".join(str(x) for x in it))
    if args.json:
        Path(args.json).write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
