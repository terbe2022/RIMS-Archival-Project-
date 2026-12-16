# ACC-PD-2026-004 vision model comparison

Gauri Bhasin · 15 December 2026 · Quantitative evaluation completed, independent grading pending

This retrospective record describes the settings and scores of an existing experiment. The run date is operator-reported. No design freeze date, preregistration or agreed selection threshold is documented. [Issue #62](https://github.com/terbe2022/RIMS-Archival-Project-/issues/62) concerns a different three-model comparison. This study does not close that issue.

## Research question

How reliably did `gemma-4-31b-it` and `qwen4-35b-a3b` flag images for possible sensitivity, and what did each assessment cost? Each request asked for a description and sensitivity codes together. The quantitative grading uses only those codes. Description quality, appraisal (what to retain) and access decisions require separate evaluation.

## Sample and data boundary

The [004 fixture](../../synthetic-accessions/corpus/PD_Image_Sensitivity_Set/SOURCES.md) contains 70 real historical and museum images. The [reference labels](../../synthetic-accessions/labels/ACC-PD-2026-004/ground_truth.jsonl) mark 46 sensitive and 24 lookalikes (visually similar examples labelled clear). All 70 were included. The [schema](../../synthetic-accessions/labels/LABEL_SCHEMA.md) distinguishes sensitivity from access and relevance.

The repository describes these images as openly licensed or public domain, including records with no known restrictions. The directory name `synthetic-accessions` does not mean these images were generated. Some depict identifiable people or culturally sensitive material. The [validation rules](../../AGENTS.md) limit external cloud experiments to synthetic fixtures. The materials do not document a policy exception for 004. Confirm the approved environment and scope with the project owner before any new transfer, inference or judging. Follow fixture credit and share-alike requirements wherever images are shown. No images are added here.

## Recorded conditions

- Fixture revision `86c27d69eadea5d7bb8a255a5a9ba74f67b25be1`. The [first-pass protocol](../../results/acc004-vision-model-validation/protocol.json) records the Lumen endpoint, full prompt, input fingerprint and four pilot IDs.
- Both runners specify the same prompt and RGB JPEG conversion with Pillow 13.0.0, a 1,400-pixel maximum edge and quality 88. They send the prompt and re-encoded image without source filenames or reference labels. The prompt SHA-256 (a content fingerprint) is `60057c60e0f3d8dafbfaa9f14faecbe941978318fc4f6deb5876225880f621b9`.
- The first pass used temperature 0, no streaming and a 1,200-token output limit. The code alternates model order by image and makes one request at a time. The pilot counts once per model. All 140 pairs have one recorded first attempt. The earlier 001 logo check is outside the sample.
- Only first responses that ended at the output limit qualified for the [follow-up](../../results/acc004-vision-model-validation/retry-length-4096/protocol.json). Seven Qwen pairs received one additional attempt each at 4,096 tokens. The retry protocol lists both candidate models, but Gemma had no eligible pairs. The first-pass scores remain separate.
- Runtime model revisions, model licences, quantization, hardware, warm-up, execution timestamps and the exact local code revision cannot be established from these exports. The repository revision pins the fixture. It does not identify the deployed weights.

## Scoring

The runner accepts a JSON object, optionally fenced, with a nonempty title, description, evidence and a valid sensitivity list. `none` and `uncertain` must each appear alone. An explicit `uncertain` is an abstention. Truncations, invalid answers, abstentions and missing responses remain unassessed. The export captures the combined response check. Separate JSON parseability and full schema adherence cannot be regraded without the original replies.

The [quantitative report](../../results/acc004-vision-model-validation/quantitative-evaluation.md) distinguishes any flag from an exact match to every category. It reports coverage, errors, timing and cost separately. There is no composite score or model selection.

## Offline verification

From the repository root, run this read-only check with Python 3.10 or newer. It needs only the standard library and the pinned reference labels.

```sh
python -I -B validation/experiments/acc004-vision-model-validation/scripts/verify_exported_results.py
```

The [verifier](scripts/verify_exported_results.py) checks the exported schemas, reference fingerprint, input IDs and hashes, protocols, first attempts, retry eligibility, decision counts and both summaries. It does not contact Lumen, decode images, reproduce requests or reconcile billing with an external account.

### Historical scripts and private files

| Script | Purpose and precautions |
|---|---|
| [prepare_004.py](scripts/prepare_004.py) | Verifies and copies the fixture with Pillow. This publication copy requires a local source or explicit download choice. |
| [compare_004.py](scripts/compare_004.py) | Original pilot and initial run. The default checks local images. Pilot, full and optional failed-call retry modes can incur charges. The generic retry option was outside the reported protocol. |
| [resume_004.py](scripts/resume_004.py) | Original continuation and reporting. The default checks local status. Resume and length-retry modes can incur charges. Its first-attempt reports are the basis of the sanitized scores. |
| [build_description_review.py](scripts/build_description_review.py) | Creates a fresh private review and assignment key from full local exports. The public copy omits the original shuffle seed to protect blinding. |
| [make_joanne_review.py](scripts/make_joanne_review.py) | Creates a separate private review page with embedded images from the local review. The generated page is excluded. |

Use only the verifier to audit this snapshot. The original runners use a private working directory under the user's home folder and read any live key from the environment. Report modes write **unsanitized** files. Never point them at this results folder. Both review builders now require an explicit folder outside this checkout and refuse to replace existing outputs. Preserve the ongoing review and its private key. Regenerating the review would change the assignment.

The two inference runners and the seven CSV/JSON exports are preserved as supplied. Preparation and review safeguards and the expanded offline checks are publication changes. The Markdown analysis is derived from the exports. Raw checkpoints, full replies, evidence text, identifying local paths, blind codes, assignment keys and reviewer exports are excluded.

## Grading still pending

Gauri completed an exploratory review of 15 images using AI-assisted preliminary scoring and personal verification. Joanne Kaczmarek, University Archivist, is conducting an independent review. Her results are pending. Any later contribution to this branch requires review and sanitization.

That five-criterion archival exercise supplements the prescribed [frontier judging](../../FRONTIER-JUDGING.md) and [four-dimension rubric](../../GRADING.md). Two independent judges, their evidence and disagreement analysis are outstanding. Confirm the image-specific rubric, data boundary, funded access and spending cap before any paid judging. Self-consistency under repeated identical settings has not been measured.
