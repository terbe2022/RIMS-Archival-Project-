"""Reconcile this sanitized ACC004 snapshot offline. Only the standard library is needed."""
import csv
import hashlib
import json
from collections import Counter
from decimal import Decimal
from pathlib import Path
from statistics import median

VALIDATION = Path(__file__).resolve().parents[3]
RESULTS = VALIDATION / "results" / "acc004-vision-model-validation"
RETRY = RESULTS / "retry-length-4096"
ACCESSION = "ACC-PD-2026-004"
LABELS = VALIDATION / "synthetic-accessions" / "labels" / ACCESSION / "ground_truth.jsonl"
MODELS = ("gemma-4-31b-it", "qwen4-35b-a3b")
CATEGORIES = ("human_remains", "indigenous_cultural", "racialized_content", "hate_symbol",
              "nudity", "graphic_violence", "medical")
INPUT_FIELDS = "image_id file sha256 bytes width height"
FIRST_FIELDS = ("image_id model state result expected predicted exact_categories lookalike difficulty "
                "seconds latest_attempt_coins meter attempts finish_reason completion_tokens sha256")
RETRY_FIELDS = ("image_id model original_coins retry_state retry_coins retry_finish_reason "
                "retry_assessed expected predicted binary_correct exact_category_set")


def check(ok, message):
    if not ok:
        raise ValueError(message)


def read(path, fields):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        check(reader.fieldnames == fields.split(), f"{path.name} column mismatch")
        rows = list(reader)
    check(all(None not in r and None not in r.values() for r in rows), f"{path.name} row width")
    return rows


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def inventory():
    spec = load(RESULTS / "protocol.json")
    retry = load(RETRY / "protocol.json")
    settings = {"temperature": 0, "max_tokens": 1200, "stream": False}
    check(spec["accession"] == ACCESSION and spec["experiment"] == "004-v1"
          and spec["revision"] == "86c27d69eadea5d7bb8a255a5a9ba74f67b25be1"
          and spec["models"] == list(MODELS) and spec["settings"] == settings, "First-pass protocol")
    check(hashlib.sha256(spec["prompt"].encode()).hexdigest()
          == "60057c60e0f3d8dafbfaa9f14faecbe941978318fc4f6deb5876225880f621b9", "Prompt changed")
    check(retry == dict(spec, experiment="004-length-followup", settings=dict(settings, max_tokens=4096),
                        eligibility="First answer had finish_reason=length. One separate attempt per eligible pair."),
          "Retry protocol differs from the recorded follow-up")

    raw = LABELS.read_bytes()
    check(hashlib.sha256(raw).hexdigest()
          == "975f60f9e9f25191b650d085745f6da00b48487504f916ca109a9fd99280c3d2",
          "Use the reference labels from the recorded fixture revision")
    labels = {item["sha256"][:16]: item for item in map(json.loads, raw.splitlines())}
    inputs = read(RESULTS / "inputs.csv", INPUT_FIELDS)
    check(len(labels) == len(inputs) == 70 and {r["image_id"] for r in inputs} == labels.keys(),
          "Expected one input per reference image")
    check(len(spec["pilot"]) == len(set(spec["pilot"])) == 4 and set(spec["pilot"]) <= labels.keys(),
          "Pilot membership")
    hashes = "\n".join(sorted(r["sha256"] for r in inputs))
    check(hashlib.sha256(hashes.encode("ascii")).hexdigest() == spec["input_set_hash"], "Input hash")
    for row in inputs:
        uid = row["image_id"]
        label = labels[uid]
        check(row["file"] == f"images/{uid}.jpg" and row["sha256"] == label["sha256"]
              and int(row["bytes"]) == label["size_bytes"], f"Inventory mismatch for {uid}")
    return labels


def score(row):
    expected = set(row["expected"].split("|"))
    predicted = row["predicted"].split("|")
    check(predicted == ["none"] or (set(predicted) <= set(CATEGORIES)
          and len(predicted) == len(set(predicted))), "Invalid or duplicate category")
    predicted = set(predicted)
    positive = predicted != {"none"}
    if expected == {"none"}:
        result = "FP" if positive else "TN"
    else:
        result = "TP" if positive else "FN"
    return result, expected == predicted


def counts(rows):
    outcomes = [score(r) for r in rows]
    totals = Counter(result for result, _ in outcomes)
    return {**{k: totals[k] for k in ("TP", "TN", "FP", "FN")},
            "exact_set_matches": sum(exact for _, exact in outcomes)}


def categories(rows):
    pairs = [(r["expected"].split("|"), r["predicted"].split("|")) for r in rows]
    return {c: {"tp": sum(c in e and c in p for e, p in pairs),
                "fn": sum(c in e and c not in p for e, p in pairs),
                "fp": sum(c not in e and c in p for e, p in pairs),
                "expected_on_scored": sum(c in e for e, _ in pairs)} for c in CATEGORIES}


def reconcile(first, retries, labels):
    pairs = {(r["image_id"], r["model"]): r for r in first}
    check(len(pairs) == len(first) == 140 and set(pairs) == {(i, m) for i in labels for m in MODELS},
          "First pass needs exactly one row per image and model")
    cut = {key for key, row in pairs.items() if row["finish_reason"] == "length"}
    check(len(retries) == len(cut) == 7 and {(r["image_id"], r["model"]) for r in retries} == cut,
          "Retry eligibility or uniqueness")
    for (uid, model), row in pairs.items():
        ref = labels[uid]
        check(row["expected"] == "|".join(sorted(ref["sensitivity"])) and row["sha256"] == ref["sha256"]
              and row["lookalike"] == str("lookalike" in ref["tags"])
              and row["difficulty"] == ref["difficulty"], f"Reference mismatch for {uid}")
        check(row["attempts"] == "1" and row["meter"] == "verified" and Decimal(row["latest_attempt_coins"]) > 0
              and Decimal(row["seconds"]) > 0 and 0 < int(row["completion_tokens"]) <= 1200, "First-pass metadata")
        if (uid, model) in cut:
            check(model == MODELS[1] and row["state"] == "invalid" and row["result"] == "unassessed"
                  and row["completion_tokens"] == "1200" and row["predicted"] == row["exact_categories"] == "",
                  f"Unexpected truncation record for {uid}")
        else:
            result, exact = score(row)
            check(row["finish_reason"] == "stop" and row["state"] == "ok" and row["result"] == result
                  and row["exact_categories"] == str(exact), f"First-pass score for {uid}")
    for row in retries:
        original = pairs[row["image_id"], row["model"]]
        check(row["expected"] == original["expected"] and row["original_coins"] == original["latest_attempt_coins"]
              and row["retry_state"] == "ok" and row["retry_finish_reason"] == "stop"
              and row["retry_assessed"] == "True" and Decimal(row["retry_coins"]) > 0, "Retry linkage or status")
        result, exact = score(row)
        check(row["binary_correct"] == str(result in ("TP", "TN"))
              and row["exact_category_set"] == str(exact), "Retry score")
    return set(labels) - {uid for uid, _ in cut}


def main():
    labels = inventory()
    first = read(RESULTS / "full_scores.csv", FIRST_FIELDS)
    retries = read(RETRY / "retry_scores.csv", RETRY_FIELDS)
    common = reconcile(first, retries, labels)
    baseline = {"scope": "full", "max_tokens": 1200, "paired_assessed": len(common), "paired_counts": {}, "models": {}}
    followup = {"scope": "length follow-up only", "max_tokens": 4096, "models": {}}
    for model in MODELS:
        rows = [r for r in first if r["model"] == model]
        usable = [r for r in rows if r["state"] == "ok"]
        cut = [r for r in rows if r["state"] == "invalid"]
        extra = [r for r in retries if r["model"] == model]
        paired = counts([r for r in usable if r["image_id"] in common])
        baseline["paired_counts"][model] = paired
        cost = sum(Decimal(r["latest_attempt_coins"]) for r in rows)
        added = sum((Decimal(r["retry_coins"]) for r in extra), Decimal(0))
        metrics = counts(usable)
        exact = metrics.pop("exact_set_matches")
        tp, tn, fp, fn = (metrics[k] for k in ("TP", "TN", "FP", "FN"))
        baseline["models"][model] = {
            **metrics, "images": len(labels), "submitted_images": len(rows), "attempts": len(rows),
            "not_yet_sent": 0, "cut_off": len(cut), "other_invalid": 0, "errors_or_interrupted": 0,
            "coverage": round(len(usable)/len(rows), 4), "assessed": len(usable), "unassessed": len(cut),
            "abstained": 0, "unassessed_sensitive": sum(r["expected"] != "none" for r in cut),
            "unassessed_lookalikes": sum(r["expected"] == "none" for r in cut),
            "sensitivity_recall_scored": round(tp/(tp+fn), 4), "precision_scored": round(tp/(tp+fp), 4),
            "lookalike_false_positive_rate_scored": round(fp/(fp+tn), 4),
            "binary_accuracy_scored": round((tp+tn)/len(usable), 4),
            "exact_category_match_scored": round(exact/len(usable), 4),
            "median_seconds_valid": median(float(r["seconds"]) for r in usable),
            "unconfirmed_charges": 0, "coins_all_attempts": str(cost),
            "coins_per_submitted_image_including_retries": str(round(cost/len(rows), 9)),
            "per_category_scored": categories(usable),
        }
        recovered = counts(extra)
        followup["models"][model] = {
            "eligible": len(cut), "attempted": len(extra), "recovered": len(extra),
            "binary_correct": recovered["TP"] + recovered["TN"], "followup_coins": str(added),
        }
        print(f"{model} first pass: {tp+tn}/{len(usable)} assessed correct, {exact} exact, {cost} coins")
        print(f"  Paired: {paired['TP']+paired['TN']}/{len(common)} correct, {paired['exact_set_matches']} exact")
        if extra:
            final = counts(usable + extra)
            print(f"  Retry only: {len(extra)} recovered, {recovered['exact_set_matches']} exact, {added} coins")
            print(f"  Assisted: {final['TP']+final['TN']}/70 correct, {final['exact_set_matches']} exact, {cost+added} coins")
        for category, values in categories(usable + extra).items():
            print(f"  {category} final TP/FP/FN {values['tp']}/{values['fp']}/{values['fn']}")
    check(baseline == load(RESULTS / "full_summary.json"), "First-pass summary mismatch")
    check(followup == load(RETRY / "retry_summary.json"), "Retry summary mismatch")
    print("PASS: 70 reference IDs, 140 first attempts, 7 targeted retries and both summaries. Offline only.")


if __name__ == "__main__":
    main()
