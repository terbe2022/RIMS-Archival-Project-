#!/usr/bin/env python3
"""
run_triage.py — any folder, any brief, end to end.

    python scripts/run_triage.py --brief briefs/examples/research_question_bees.json \
        --root /data/drive_copy --out runs/triage-bees

    # an archives intake form works as a brief unchanged
    python scripts/run_triage.py --brief intake/ACC-SYN-2026-003.json \
        --root validation/synthetic-accessions/corpus/HMWC_Curatorial_Share --out runs/acc003

Stages:
    1  crawl        hash, identify format (stage01)
    2  reduce       system files, exact duplicates, near-duplicates to review (stage02a)
    3  route+peek   lane per file, then a format handler reads what it can (handlers)
    4  semantic     title, summary, keywords, categories, sensitivity, PII (semantic)
    5  score        relevance against the brief (relevance via triage.score)
    6  model        optional, budgeted: only files the CPU pass was unsure about
    7  triage       access level + bucket + folder symmetry (triage)
    8  redact       redacted text copies for kept files holding identifiers
    9  write        semantic_layer.jsonl, triage.csv, folders.csv, ranked.csv,
                    pii_locations.csv, run.json, REPORT.md

triage.csv columns: path, bucket, why, title, summary, keywords, categories,
band, score (review order), collecting_band, collecting_score, raised_by_access
(collecting value apart from review order), access (open | warn | redact |
restricted | unresolved), access_why, model_answer, model_category,
model_reason (the model's sensitivity answer as given), flags, pulled_in_by,
relevance_why, redacted_copy, folder, file_uid.

Offline by default. --model-profile picks a backend from
config/model_profiles.json; remote profiles also need --allow-remote.
--reuse-model-outputs re-triages with the model answers of an earlier run and
calls no model. --received YYYY-MM-DD stamps the run with that date instead of
today; file identifiers derive from it, so a rebuild of a published run passes
the original date.
Originals are only read, never moved, changed or copied.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
import time
from collections import Counter
from datetime import date, datetime, timezone
from pathlib import Path, PurePosixPath

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "src"))

from workbench import brief as B                    # noqa: E402
from workbench import handlers, lanes, models, redaction, semantic, stage01, stage02a, triage  # noqa: E402
from workbench.schema import manifest as M          # noqa: E402


def accession_for(b: B.Brief, root: Path, received: date | None = None) -> dict:
    """A run identity for any brief. Archival accessions carry their registry
    fields through the existing runner; a general brief gets a plain one."""
    received = received or date.today()
    uid = f"RUN-{B_slug(b.id)}-{received:%Y%m%d}"
    return {"accession_uid": uid, "record_series": "000000", "record_group": None,
            "series": None, "subseries": None, "accession_type": b.appraisal_ruleset,
            "source_label": b.title or b.id, "source_media": "share", "source_ref": str(root),
            "source_received": received, "_process_classes": [], "_source_folder": root.name}


def B_slug(s: str) -> str:
    import re
    return re.sub(r"[^A-Za-z0-9]+", "-", s).strip("-")[:40] or "brief"


def write_csv(path: Path, rows: list[dict], cols: list[str]) -> None:
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({k: (json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict)) else v)
                        for k, v in r.items()})


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--brief", required=True, help="brief JSON or archives intake form JSON")
    ap.add_argument("--root", required=True, help="folder to triage (read only)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--model-profile", default=None, help="name in config/model_profiles.json (default: brief's, else offline)")
    ap.add_argument("--allow-remote", action="store_true", help="permit a remote model profile (e.g. lumen)")
    ap.add_argument("--model-budget", type=float, default=None, help="max share of files sent to a model")
    ap.add_argument("--no-images", action="store_true", help="skip perceptual hashing")
    ap.add_argument("--reuse-model-outputs", metavar="SEMANTIC_LAYER_JSONL",
                    help="re-triage using model outputs saved in an earlier run (matched by path); no model calls")
    ap.add_argument("--no-path-cues", action="store_true",
                    help="ignore folder/file names as sensitivity evidence (for evaluation sets whose folders name the answer)")
    ap.add_argument("--name-detector", default="heuristic", choices=["heuristic", "spacy", "presidio"])
    ap.add_argument("--embeddings", action="store_true", help="sentence-transformer relevance (CPU, slower)")
    ap.add_argument("--top", type=int, default=50, help="rows in ranked.csv")
    ap.add_argument("--received", metavar="YYYY-MM-DD", default=None, type=date.fromisoformat,
                    help="date the run identity is stamped with (default: today). File identifiers derive from "
                         "it, so pass the original date to rebuild a published run with the same identifiers")
    ap.add_argument("--exclude-glob", action="append", default=[],
                    help="leave matching paths out of the run entirely (e.g. a test set's SOURCES.md); repeatable")
    args = ap.parse_args()

    t0 = time.perf_counter()
    b = B.load(args.brief)
    root = Path(args.root)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    profile = args.model_profile or b.model_profile or "offline"
    budget = b.model_budget if args.model_budget is None else args.model_budget
    try:
        mdl = models.Models(profile, allow_remote=args.allow_remote)
    except models.RemoteNotAllowed as e:
        print(f"refused: {e}", file=sys.stderr)
        return 3

    timings = {}
    acc = accession_for(b, root, args.received)
    print(f"brief {b.id} ({b.purpose}) · root {root} · models {profile}")

    s = time.perf_counter()
    rows = stage01.crawl(root, acc)
    if args.exclude_glob:
        import fnmatch
        before = len(rows)
        rows = [r for r in rows if not any(fnmatch.fnmatch(r["path_norm"], g) for g in args.exclude_glob)]
        print(f"  · left out {before - len(rows)} files matching {args.exclude_glob}")
    timings["crawl"] = time.perf_counter() - s
    print(f"  1 crawl     {len(rows)} files")

    s = time.perf_counter()
    red = stage02a.run(rows, acc, do_images=not args.no_images)
    timings["reduce"] = time.perf_counter() - s
    print(f"  2 reduce    exact dupes {red.get('exact_duplicates')}, near {red.get('near_duplicates')} (to review)")

    s = time.perf_counter()
    lanes.plan(rows, acc)
    peeks = {r["file_uid"]: handlers.peek(r) for r in rows}
    text_by_uid = {u: p["text"] for u, p in peeks.items()}
    timings["peek"] = time.perf_counter() - s
    und = Counter(p["understood"] for p in peeks.values())
    print(f"  3 peek      understood {dict(und)}")

    s = time.perf_counter()
    records = semantic.build(rows, peeks, name_detector=args.name_detector,
                             categories_file=b.categories_file or None,
                             use_path_cues=not args.no_path_cues)
    timings["semantic"] = time.perf_counter() - s

    s = time.perf_counter()
    scores = triage.score(rows, records, b, use_embeddings=args.embeddings)
    results = triage.assign(rows, records, b, scores, text_by_uid)
    timings["score+triage"] = time.perf_counter() - s

    enrich_report = {"called": 0, "reason": "offline profile; deterministic layer only"}
    if args.reuse_model_outputs:
        # Re-triage with model outputs saved by an earlier run: no model calls.
        prior = {}
        for line in open(args.reuse_model_outputs, encoding="utf-8"):
            r = json.loads(line)
            if r.get("model"):
                prior[r["path"]] = r["model"]
        n = 0
        for rec in records:
            if rec["path"] in prior:
                rec["model"] = prior[rec["path"]]
                n += 1
        scores = triage.score(rows, records, b, use_embeddings=args.embeddings)
        results = triage.assign(rows, records, b, scores, text_by_uid)
        enrich_report = {"called": 0, "reused": n, "reason": f"model outputs reused from an earlier run ({Path(args.reuse_model_outputs).name}); no model was called"}
    elif not mdl.offline:
        s = time.perf_counter()
        rows_by = {r["file_uid"]: r for r in rows}
        tr_by = {t["file_uid"]: t for t in results}
        enrich_report = semantic.enrich(records, mdl, rows_by, context=f"{b.question} {b.about}",
                                        budget=budget, triage_rows=tr_by, text_by_uid=text_by_uid,
                                        use_path_cues=not args.no_path_cues)
        scores = triage.score(rows, records, b, use_embeddings=args.embeddings)
        results = triage.assign(rows, records, b, scores, text_by_uid)
        timings["model"] = time.perf_counter() - s
    print(f"  6 model     {enrich_report.get('called', 0)} calls ({profile})")

    # 8 redacted copies, mirroring the original folder structure
    s = time.perf_counter()
    rec_by = {r["file_uid"]: r for r in records}
    pii_rows, n_red = [], 0
    for t in results:
        rec = rec_by[t["file_uid"]]
        if not rec["pii"].get("contains_pii") and not rec["pii"].get("indirect"):
            continue
        for f in rec["pii"].get("fields", []):
            pii_rows.append({"path": rec["path"], "type": f["type"], "field": f["field"],
                             "start": f["start"], "end": f["end"], "is_form": rec["pii"]["is_form"],
                             "bucket": t["bucket"]})
        if t["bucket"] in triage.KEEP and rec["pii"].get("contains_pii"):
            ents = redaction.detect(text_by_uid[t["file_uid"]], name_detector=args.name_detector)
            for level in ("reading_room", "open_web"):
                dest = out / "redacted" / level / (rec["path"] + ".txt")
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_text(redaction.apply(text_by_uid[t["file_uid"]], ents, level),
                                encoding="utf-8", errors="replace")
            t["redacted_copy"] = str((out / "redacted" / "reading_room" / (rec["path"] + ".txt")).relative_to(out))
            n_red += 1
    timings["redact"] = time.perf_counter() - s

    # 9 write
    with open(out / "semantic_layer.jsonl", "w", encoding="utf-8") as fh:
        for rec in records:
            fh.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
    tcols = ["path", "bucket", "why", "band", "score", "collecting_band", "collecting_score", "raised_by_access",
             "access", "access_why", "model_answer", "model_category", "model_reason", "flags", "pulled_in_by",
             "relevance_why", "redacted_copy", "folder", "file_uid"]
    for t in results:
        rec = rec_by[t["file_uid"]]
        t["title"], t["summary"], t["keywords"] = rec["title"], rec["summary"], rec["keywords"]
        t["categories"] = [c["category"] for c in rec["categories"]]
    write_csv(out / "triage.csv", sorted(results, key=lambda t: (triage.BUCKETS.index(t["bucket"]), -t["score"])),
              tcols[:3] + ["title", "summary", "keywords", "categories"] + tcols[3:])
    fold = triage.folders(results, records)
    write_csv(out / "folders.csv", fold, ["folder", "files", "keep_share", "restricted", "review", "bytes",
                                          "top_keywords", "years", "buckets"])
    ranked = sorted([t for t in results if t["bucket"] not in ("exclude_system", "exclude_duplicate")],
                    key=lambda t: -t["score"])[:args.top]
    write_csv(out / "ranked.csv", ranked, ["score", "path", "title", "summary", "bucket", "access", "relevance_why"])
    write_csv(out / "pii_locations.csv", pii_rows, ["path", "type", "field", "is_form", "bucket", "start", "end"])

    buckets = Counter(t["bucket"] for t in results)
    sym = Counter(t["why"].split("]")[0].strip("[") for t in results if t["bucket"] == "keep_context")
    run = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "brief": b.to_dict(), "root": str(Path(root).resolve()), "files": len(rows),
        "buckets": {k: buckets.get(k, 0) for k in triage.BUCKETS},
        "folder_symmetry": dict(sym), "understood": dict(und),
        "access": dict(Counter(t["access"] for t in results)),
        "pii_files": sum(1 for r in records if r["pii"].get("contains_pii")),
        "forms_with_pii": sum(1 for r in records if r["pii"].get("form_with_pii")),
        "redacted_copies": n_red, "reduction": {k: red.get(k) for k in ("exact_duplicates", "near_duplicates")},
        "models": mdl.describe(), "model_calls": enrich_report,
        "seconds": {k: round(v, 2) for k, v in timings.items()},
        "total_seconds": round(time.perf_counter() - t0, 2),
        "versions": {"semantic": semantic.SEMANTIC_VERSION, "triage": triage.TRIAGE_VERSION},
    }
    (out / "run.json").write_text(json.dumps(run, indent=2, default=str), encoding="utf-8")
    write_report(out / "REPORT.md", run, results, fold, ranked)
    print(f"  7 triage    {dict(buckets)}")
    print(f"  8 redact    {n_red} redacted copies; {run['forms_with_pii']} forms with identifiers")
    print(f"  9 wrote     {out}  ({run['total_seconds']} s)")
    return 0


def write_report(path: Path, run: dict, results: list[dict], fold: list[dict], ranked: list[dict]) -> None:
    b = run["brief"]
    L = [f"# Triage: {b.get('title') or b['id']}", "",
         f"Purpose: **{b['purpose']}** · {run['files']} files under `{run['root']}` · "
         f"models: {run['models']['profile']} · {run['total_seconds']} s", ""]
    if b.get("question"):
        L += [f"Question: {b['question']}", ""]
    L += ["## Buckets", "", "| bucket | files |", "|---|---|"]
    L += [f"| {k} | {v} |" for k, v in run["buckets"].items() if v]
    L += ["", f"Kept by folder symmetry: {run['folder_symmetry'] or 'none'}",
          f"Files holding personal identifiers: {run['pii_files']} ({run['forms_with_pii']} forms); "
          f"redacted copies written: {run['redacted_copies']}",
          f"How well files were read: {run['understood']}", "",
          "## Most relevant", "", "| score | file | bucket | why |", "|---|---|---|---|"]
    for t in ranked[:15]:
        L.append(f"| {t['score']:.2f} | {t['path']} | {t['bucket']} | {str(t['relevance_why'])[:110]} |")
    L += ["", "## Folders (highest share kept first)", "", "| folder | files | kept | restricted | review | keywords |",
          "|---|---|---|---|---|---|"]
    for f in fold[:15]:
        L.append(f"| {f['folder']} | {f['files']} | {f['keep_share']:.0%} | {f['restricted']} | {f['review']} | "
                 f"{', '.join(f['top_keywords'][:4])} |")
    L += ["", "## Needs a person", ""]
    for t in [t for t in results if t["bucket"] in ("restricted", "review")][:25]:
        L.append(f"- **{t['bucket']}** `{t['path']}` — {str(t['why'])[:160]}")
    L += ["", "Nothing was deleted, moved or changed. low_value and exclusions are proposals."]
    path.write_text("\n".join(L) + "\n", encoding="utf-8")


if __name__ == "__main__":
    sys.exit(main())
