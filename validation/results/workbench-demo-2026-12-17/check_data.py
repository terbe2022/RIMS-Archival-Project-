"""Recount the public demo from a clean site checkout. See README for the two revisions."""

import argparse
import csv
import io
import json
import sys
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from zipfile import ZipFile


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def index(rows, column="file_uid"):
    result = {}
    for row in rows:
        key = row[column]
        require(key not in result, f"Duplicate {column}")
        result[key] = row
    return result


def csv_rows(bundle, name):
    return csv.DictReader(io.StringIO(bundle.read(name).decode("utf-8-sig")))


def inspect_images(items, labels, records, triage):
    access = Counter()
    totals = Counter()
    print("004 cases where the access suggestion missed a required restriction")
    for uid, item in items.items():
        label = labels[item["path"]]
        sensitive = bool(set(label["sensitivity"]) - {"none", ""})
        output = records[uid]["model"]["output"]
        suggestion = item["access"]
        access["sensitive" if sensitive else "lookalike", suggestion] += 1
        routed = suggestion != "open" or item["bucket"] in ("review", "unread")
        totals["routed"] += routed
        totals["sensitive routed"] += sensitive and routed
        totals["sensitive on card"] += sensitive and "sensitive" in item["_views"]
        if "content_warning" in label["tags"]:
            totals["warning tags"] += 1
            totals["warnings suggested"] += suggestion == "warn"
            totals["also require restriction"] += label["expected_action"] == "restrict_sensitive"
        totals["unrecognized"] += "model_category_unrecognised" in item["flags"]
        totals["placeholder"] += output.get("description") == "No description provided."
        totals["background"] += "background" in output.get("description", "").lower()
        totals["moderate with access reason"] += (
            item["band"] == "mid" and "access instruction" in triage[uid]["relevance_why"]
        )
        if label["expected_action"] == "restrict_sensitive":
            totals["restriction expected"] += 1
            totals["restriction matched"] += suggestion == "restricted"
            if suggestion != "restricted":
                category, _, filename = item["path"].rpartition("/")
                print(f"  {category}/{filename.split('_')[0]} -> {suggestion}, "
                      f"Need attention = {'attention' in item['_views']}")
    print("Access by reference group", dict(sorted(access.items())))
    print("004 counts", dict(totals))


def replay(server, data, labels, items, dashboard, scorecard):
    """Optional cross-check against the matching application sources."""
    from workbench import brief, triage

    require(server.dashboard(data, {}) == dashboard, "Dashboard mismatch")
    require(server.score_run(data, labels, {}) == scorecard, "Scorecard mismatch")
    profile = brief.Brief(**data["meta"]["brief"])
    policy = profile.effective_policy()
    for uid, item in items.items():
        suggestion = triage.access_for(data["sem"][uid], policy)[0]
        require(item["access"] == suggestion, f"Access mismatch for {uid}")
    for view, predicate in server.VIEWS.items():
        calculated = {r["file_uid"] for r in data["rows"] if predicate(r, data["sem"][r["file_uid"]])}
        published = {uid for uid, item in items.items() if view in item["_views"]}
        require(calculated == published, f"View mismatch for {view}")
    if dashboard["brief"]["id"] == "ACC-PD-2026-004":
        # The bundle retains the fields the lexical scorer needs. Reuse the saved descriptions.
        records = list(data["sem"].values())
        fields = {"file_uid": "file_uid", "path_norm": "path", "filename": "filename",
                  "parent_folder": "folder", "s01_format_name": "format"}
        evidence = [{key: r[source] for key, source in fields.items()} for r in records]
        scores = triage.score(evidence, records, profile)
        for uid, item in items.items():
            require(scores[uid]["s02_score"] == item["score"] and scores[uid]["s02_band"] == item["band"],
                    f"Relevance mismatch for {uid}")


def inspect_run(site, run, inventory, server):
    base = f"static-api/runs/{run['run']}"
    folder = site / "docs/workbench-demo" / base
    dashboard = read(folder / "dashboard.json")
    accession = dashboard["brief"]["id"]
    key = site / "validation/synthetic-accessions/labels" / accession / "ground_truth.jsonl"
    raw = [json.loads(line) for line in key.read_text(encoding="utf-8-sig").splitlines() if line.strip()]
    # Fixture labels include the source directory and may include nested archive members.
    labels = index((dict(r, path=r["path"].split("/", 1)[-1]) for r in raw if "::" not in r["path"]), "path")
    items = index(read(folder / "files.json")["items"])
    require(len(items) == dashboard["total"] == run["files"], f"{accession} file count")
    require(labels.keys() == index(items.values(), "path").keys(), f"{accession} key coverage")
    with ZipFile(folder / "bundle.zip") as bundle:
        require(bundle.testzip() is None, f"{accession} ZIP integrity")
        meta = json.loads(bundle.read("run.json"))
        triage = index(csv_rows(bundle, "triage.csv"))
        exports = index(csv_rows(bundle, "decisions_export.csv"))
        records = index(json.loads(line) for line in bundle.read("semantic_layer.jsonl").splitlines() if line)
    require(items.keys() == triage.keys() == exports.keys() == records.keys(), f"{accession} IDs")
    for uid, item in items.items():
        row = triage[uid]
        for field in ("flags", "keywords", "categories", "access_why"):
            row[field] = json.loads(row[field] or "[]")
        row["score"] = float(row["score"])
        for field in ("path", "band", "bucket", "access", "score"):
            value = exports[uid][field]
            require(item[field] == row[field] == (float(value) if field == "score" else value),
                    f"{accession} disagrees on {field} for {uid}")
        require(f"{base}/files/{uid}.json" in inventory, f"Missing detail for {uid}")

    absent = {uid for uid in items if f"{base}/files/{uid}/content" not in inventory}
    attention = {uid for uid, item in items.items() if "attention" in item["_views"]}
    print(accession, "files", len(items), "nested excluded", len(raw) - len(labels),
          "missing originals", len(absent), "of which restricted",
          sum(items[uid]["access"] == "restricted" for uid in absent),
          "missing in Need attention", f"{len(absent & attention)}/{len(attention)}",
          "ZIP decisions", sum(bool(row["decision"]) for row in exports.values()),
          "standalone CSV", f"{base}/export.csv" in inventory)
    if accession == "ACC-PD-2026-004":
        inspect_images(items, labels, records, triage)
    if server:
        data = {"meta": meta, "rows": list(triage.values()), "sem": records}
        replay(server, data, key, items, dashboard, read(folder / "score.json"))
        for uid, item in items.items():
            allowed = Path(item["path"]).suffix[1:].lower() in server.PREVIEW_EXT
            require(allowed == (uid not in absent), f"Preview format mismatch for {uid}")


def exercise_paging(server):
    # Call the list method in memory. No server starts and no site is built.
    handler = server.make_handler(None)
    stub = SimpleNamespace(_json=lambda status, payload: payload)
    rows = [dict(file_uid=str(i), path=f"item-{i}.txt", bucket="review", access="open",
                 score=0.5, band="mid", flags=[]) for i in range(2001)]
    with TemporaryDirectory() as temp:
        data = {"rows": rows, "sem": {}}
        log = Path(temp) / "empty.jsonl"
        pages = [handler._files(stub, data, log, {"limit": "2000", "offset": str(offset)})
                 for offset in (0, 2000)]
    ids = [row["file_uid"] for page in pages for row in page["items"]]
    require(len(ids) == len(set(ids)) == pages[0]["total"] == len(rows), "Pagination mismatch")
    print("Synthetic pages", [len(page["items"]) for page in pages], "unique IDs", len(ids))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("site", type=Path, help="Clean checkout of the Pages revision")
    parser.add_argument("--logic", type=Path, help="Also run the trusted general-triage code")
    parser.add_argument("--paths", type=Path,
                        help="Sparse copy only. One tracked path per line relative to docs/workbench-demo")
    args = parser.parse_args()
    demo = args.site / "docs/workbench-demo"
    if args.paths:
        inventory = set(args.paths.read_text(encoding="utf-8").splitlines())
    else:
        inventory = {p.relative_to(demo).as_posix() for p in demo.rglob("*") if p.is_file()}
    server = None
    if args.logic:
        sys.path.insert(0, str(args.logic.resolve() / "scripts"))
        import review_server as server

    runs = read(demo / "static-api/runs.json")
    require(len(index(runs, "run")) == 4, "Expected the four public runs")
    for run in sorted(runs, key=lambda r: r["run"][-3:]):
        inspect_run(args.site, run, inventory, server)
    if server:
        print("Reproduced all dashboards, scorecards, named views, access suggestions and 004 scores.")
        exercise_paging(server)


if __name__ == "__main__":
    main()
