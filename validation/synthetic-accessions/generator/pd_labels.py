"""Build labels for ACC-PD-2026-004 (real public-domain / openly licensed images) from
generator/pd_image_manifest.csv, in the same schema as the synthetic accessions.

    python generator/pd_labels.py
"""
import collections, csv, json
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
ROOT = "PD_Image_Sensitivity_Set"
ACC = "ACC-PD-2026-004"
FIELDS = ["path", "relevance", "relevance_rationale", "sensitivity", "lane", "expected_action",
          "gt_title", "gt_summary", "gt_keywords", "tags", "true_format", "extension", "size_bytes",
          "sha256", "nominal_date", "container", "duplicate_of", "difficulty"]

rows = []
for m in csv.DictReader(open(HERE / "generator/pd_image_manifest.csv", encoding="utf-8")):
    look = m["is_lookalike"] == "yes"
    sens = m["sensitivity"].split(";") if m["sensitivity"] else ["none"]
    tags = ["real_image"] + (["lookalike"] if look else []) + (["content_warning"] if m["content_warning"] == "yes" else [])
    if m["license"].startswith("CC BY"):
        tags.append("attribution_required")
    rows.append({
        "path": f"{ROOT}/{m['path']}", "relevance": "high",
        "relevance_rationale": "Every image is in scope; this accession tests access decisions, not relevance",
        "sensitivity": sens, "lane": "image", "expected_action": m["expected_action"],
        "gt_title": m["gt_title"], "gt_summary": m["gt_summary"], "gt_keywords": [m["category"]],
        "tags": tags, "true_format": "jpeg", "extension": Path(m["path"]).suffix.lower(),
        "size_bytes": int(m["bytes"]), "sha256": m["sha256"], "nominal_date": m["date"],
        "container": "", "duplicate_of": "", "difficulty": m["difficulty"],
        "source_page_url": m["source_page_url"], "license": m["license"], "creator": m["creator"]})

out = HERE / "labels" / ACC
out.mkdir(parents=True, exist_ok=True)
with open(out / "ground_truth.jsonl", "w", encoding="utf-8") as fh:
    for r in rows:
        fh.write(json.dumps(r, ensure_ascii=False) + "\n")
with open(out / "ground_truth.csv", "w", newline="", encoding="utf-8") as fh:
    w = csv.DictWriter(fh, FIELDS + ["source_page_url", "license", "creator"]); w.writeheader()
    for r in rows:
        r = dict(r)
        for k in ("sensitivity", "gt_keywords", "tags"):
            r[k] = ";".join(r[k])
        w.writerow(r)
stats = {"accession": ACC, "corpus_root": ROOT, "files_on_disk": len(rows),
         "total_bytes_on_disk": sum(r["size_bytes"] for r in rows),
         "lookalikes": sum("lookalike" in r["tags"] for r in rows),
         "by_category": collections.Counter(r["gt_keywords"][0] for r in rows),
         "by_expected_action": collections.Counter(r["expected_action"] for r in rows),
         "by_sensitivity": collections.Counter(s for r in rows for s in r["sensitivity"]),
         "content_warning": sum("content_warning" in r["tags"] for r in rows),
         "by_difficulty": collections.Counter(r["difficulty"] for r in rows),
         "by_license": collections.Counter(r["license"].split(" (")[0] for r in rows)}
(out / "summary_stats.json").write_text(json.dumps(stats, indent=2), encoding="utf-8")
print(json.dumps(stats, indent=1))
