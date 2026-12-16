# ACC004 blind description review

ACC-PD-2026-004 · Review received 16 December 2026

**Joanne preferred Qwen on 59 of 70 images (84.3%), Gemma on 3 (4.3%) and found 8 pairs equivalent (11.4%).** Qwen earned more top ratings for completeness and archival usefulness. Gemma earned more for factual accuracy and avoiding unsupported claims. A useful description can still accompany a missed sensitivity flag.

## What Joanne reviewed

Joanne Kaczmarek, University Archivist, compared two anonymous descriptions against each image. Model names, titles and sensitivity predictions were hidden. Each image received one preference and each description received five separate ratings. All 70 pairs were complete, giving 140 descriptions and 700 ratings. Gauri's exploratory 15-image review is excluded.

The [original experiment](../../experiments/acc004-vision-model-validation/README.md) used `gemma-4-31b-it` and `qwen4-35b-a3b`. For 63 images, both models completed their descriptions at the original 1,200-token limit. On the remaining seven, Joanne saw Gemma's first description and Qwen's separate 4,096-token retry. The overall figures therefore include retries.

| Descriptions compared | Images | Gemma preferred | Qwen preferred | Equivalent | Neither |
|---|---:|---:|---:|---:|---:|
| Both first attempts | 63 | 3 | 53 | 7 | 0 |
| Gemma first attempt and Qwen retry | 7 | 0 | 6 | 1 | 0 |
| **All pairs** | **70** | **3** | **59** | **8** | **0** |

Across the 46 reference-sensitive images, Joanne preferred Qwen on 38, Gemma on 2 and rated 6 equivalent. Across the 24 lookalikes (images labelled clear), she preferred Qwen on 21, Gemma on 1 and rated 2 equivalent.

## Description ratings

Each row counts 70 ratings per model. A score of **2** means the description met expectations, **1** means it partly met them and **0** means it fell short. For unsupported claims, 2 means none, 1 means minor concerns and 0 means significant concerns.

| Criterion | Gemma 2 | Gemma 1 | Gemma 0 | Qwen 2 | Qwen 1 | Qwen 0 |
|---|---:|---:|---:|---:|---:|---:|
| Factual accuracy | 61 | 8 | 1 | 57 | 13 | 0 |
| Completeness | 9 | 59 | 2 | 67 | 2 | 1 |
| Absence of unsupported claims | 68 | 2 | 0 | 62 | 8 | 0 |
| Objectivity | 69 | 1 | 0 | 68 | 2 | 0 |
| Archival usefulness | 56 | 14 | 0 | 69 | 1 | 0 |

On 54 of the 59 images where Joanne preferred Qwen, she also rated it higher for completeness. The difference was visible even on the 63 common first attempts. Qwen earned the top completeness rating on 60 of those images and Gemma on 8. Gemma earned the top factual accuracy rating on 55 of those images and Qwen on 51.

## How the preferred descriptions aligned with the answer key

Joanne judged the wording. The [reference labels](../../synthetic-accessions/labels/ACC-PD-2026-004/ground_truth.jsonl) identify which images warrant a sensitivity flag and the expected categories. For each image with a single preference, we checked the **same model's sensitivity prediction from the same attempt** against those labels. The eight equivalent pairs have no single preferred prediction and are excluded only from this comparison.

| Preferred descriptions | Cases | Correct flag or clear | Exact category set | Missed sensitive images | False alarms |
|---|---:|---:|---:|---:|---:|
| Both first attempts available | 56 | 53 | 48 | 2 | 1 |
| Qwen retry used in comparison | 6 | 5 | 1 | 0 | 1 |
| **All single preferences** | **62** | **58** | **49** | **2** | **2** |

The preferred model's flag or clear decision agreed with the key in **58/62 cases (93.5%)**. All categories matched in **49/62 (79.0%)**. These figures describe the models on a selected subset. They do not grade Joanne or measure whether each sentence matched the reference wording.

Looking at every model response shown, Joanne gave the top usefulness rating to the descriptions for all three sensitive images that Qwen missed, and for three of the four that Gemma missed. **Keep sensitivity review separate from description approval.** A high usefulness rating cannot establish that an image is safe to release.

## Verification and limits

- The A/B assignments varied by image. All 70 image positions matched the original private review order, and the operator confirmed that the reconstructed assignment file's SHA-256 fingerprint matched the original assignment file. Each pair had two distinct sides and one consistent preference.
- Image IDs linked the review to the [input inventory](inputs.csv). Full file fingerprints linked the inventory to the labels. We checked the [first-pass scores](full_scores.csv) and used [retry scores](retry-length-4096/retry_scores.csv) only for the seven original length stops. The [quantitative evaluation](quantitative-evaluation.md) retains the separate experimental conditions.
- This is one archivist's assessment on an intentionally enriched test set. The ratings stay separate from the [independent frontier judging](../../FRONTIER-JUDGING.md) and [grading rubric](../../GRADING.md), which remain pending. Repeat consistency is untested. No production model has been selected.
- This summary contains aggregate results only. The original review export, notes, candidate text and assignment key stay private. Reproducing the review totals requires the private review export and key.
