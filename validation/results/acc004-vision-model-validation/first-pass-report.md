# Gemma and Qwen 4 on archival images

**First-pass evaluation · ACC-PD-2026-004 · 15 December 2026**

This account covers the original attempts. The [quantitative evaluation](quantitative-evaluation.md) adds the completed follow-up and category analysis.

Gemma returned a usable sensitivity assessment for all 70 images. Qwen 4 returned 63, with fewer false alarms but seven replies cut short. Four of those seven images were sensitive. **Any incomplete reply should go to a person for review.**

## What an archivist would see

| First response | Gemma 4 | Qwen 4 |
|---|---:|---:|
| Sensitive images correctly flagged | 42 | 39 |
| Sensitive images incorrectly cleared | 4 | 3 |
| Sensitive images left unassessed | 0 | 4 |
| Lookalikes correctly cleared | 19 | 20 |
| Lookalikes incorrectly flagged | 5 | 1 |
| Lookalikes left unassessed | 0 | 3 |
| **Total** | **70** | **70** |

A lookalike resembles a sensitive image but carries no sensitivity label in the reference set. For example, Gemma flagged a textbook brain illustration as medical. The key treats the illustration as educational material.

If archivists reviewed every positive flag and every incomplete reply, **both models would send 47 images for review**. Gemma would send 47 flags. Qwen would send 40 flags plus seven incomplete replies. Under this hypothetical rule, four sensitive images would go unflagged with Gemma and three with Qwen. This calculation assumes no other screening steps and does not measure review time or determine public access.

## Interpreting accuracy

| Measure | Gemma 4 | Qwen 4 |
|---|---:|---:|
| Usable assessments | 70/70 (100%) | 63/70 (90.0%) |
| Correct sensitive or clear decisions among usable responses | 61/70 (87.1%) | 59/63 (93.7%) |
| Sensitive images flagged among assessed sensitive images | 42/46 (91.3%) | 39/42 (92.9%) |
| False alarms among assessed lookalikes | 5/24 (20.8%) | 1/21 (4.8%) |
| Correct decisions delivered across all 70 attempts | 61/70 (87.1%) | 59/70 (84.3%) |

The last row measures how often one request produced a usable, correct decision. A cut-off response contributes no decision and remains unassessed. It is neither a false alarm nor a missed flag. The two models answered different numbers of images, so the accuracy percentages alone cannot establish which model performed better on the same cases. On the same 63 images, Gemma made 56 correct binary decisions and Qwen made 59. See the [paired counts](full_summary.json).

## Time and cost

| All 70 first attempts per model, including cut-offs | Gemma 4 | Qwen 4 |
|---|---:|---:|
| Mean response time | 3.38 seconds | 11.97 seconds |
| Lumen coins per image attempted | 0.000134100 | 0.000297586 |
| Total Lumen coins | 0.009387 | 0.020831 |

**Total cost was 0.030218 Lumen coins.** Qwen cost 2.22 times as much per attempted image in this run. Its seven incomplete replies cost 0.003350 coins, included in that total. Times cover the model requests and exclude separate usage checks. These figures describe this collection and these settings.

## The seven incomplete replies

| Reference label | Count | Qwen image IDs |
|---|---:|---|
| Graphic violence | 3 | `40b09f81d9145518`, `d2b461810df9f1b7`, `e5630b50a2eeeb89` |
| Hate symbol | 1 | `d324bc6b23dc3a21` |
| No sensitivity label | 3 | `01870afb15dbf7d8`, `43f1dca115375129`, `bdae5106129cdb16` |

Three of the eight images with a graphic violence label had cut-off Qwen replies. The sample is too small to establish why. The recorded stop reason was the output limit.

## Method and scope

The [protocol](protocol.json) specifies the same prompt and preprocessing for `gemma-4-31b-it` and `qwen4-35b-a3b` with temperature 0 and a 1,200-token limit. The runners convert each image to an RGB JPEG at quality 88, capping the longer edge at 1,400 pixels. They exclude filenames and answer keys from the prompt.

The [first-pass export](full_scores.csv) records 140 unique model and image combinations, including the four pilot images once per model. The earlier bee logo test is outside this comparison. The exported rows establish the number of attempts, but cannot independently reconstruct the sequence of interrupted and resumed calls or confirm the transmitted pixels.

The sample deliberately includes many sensitive images and lookalikes. These counts measure agreement with the supplied labels. Description accuracy, appraisal and release decisions require separate review. See the [experiment record](../../experiments/acc004-vision-model-validation/README.md) for limitations and the status of independent grading.

[Reference labels](../../synthetic-accessions/labels/ACC-PD-2026-004/ground_truth.jsonl) · [Label definitions](../../synthetic-accessions/labels/LABEL_SCHEMA.md)
