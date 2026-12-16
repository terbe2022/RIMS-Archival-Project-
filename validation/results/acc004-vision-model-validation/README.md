# ACC-PD-2026-004 quantitative results

Gauri Bhasin · 15 December 2026 · [Experiment and offline verification](../../experiments/acc004-vision-model-validation/README.md)

Gemma supplied a usable answer to every image on the first pass. Qwen raised fewer false alarms on the shared sample, but seven responses stopped at the output limit. The separate follow-up recovered those seven assessments. No model has been selected.

## Reading the evidence

- [Quantitative evaluation](quantitative-evaluation.md) compares coverage, sensitivity decisions, exact categories, timing and cost. [First-pass report](first-pass-report.md) covers the original 1,200-token condition only. Both documents are derived analysis.
- [Input inventory](inputs.csv) records 70 image IDs, fingerprints, sizes and dimensions. The `images/<id>.jpg` entries describe private preparation paths. They are not missing repository attachments. Match `sha256` to the [pinned fixture labels](../../synthetic-accessions/labels/ACC-PD-2026-004/ground_truth.jsonl) to identify each source.
- [First-pass protocol](protocol.json), [scores](full_scores.csv) and [summary](full_summary.json) preserve all 140 attempts. Each model and image pair occurs once. An empty prediction on a length stop means unassessed.
- The [retry protocol](retry-length-4096/protocol.json), [scores](retry-length-4096/retry_scores.csv) and [summary](retry-length-4096/retry_summary.json) cover only the seven follow-ups. Join on `image_id` and `model`. Count `original_coins` once in the baseline and add only `retry_coins`. Retry-assisted totals are derived.

The structured exports omit descriptions, evidence text, private paths, blind codes and reviewer data. Files for this study include no source images, response checkpoints, identity keys or standalone review pages. The original fixture contains real historical material. See the [data boundary and limitations](../../experiments/acc004-vision-model-validation/README.md) before considering any further use.

Joanne Kaczmarek completed the [blind description review](archival-description-review.md) of all 70 pairs. The summary compares her preferences with the corresponding models’ sensitivity decisions against the reference labels. Independent frontier judging and self-consistency testing remain open.
