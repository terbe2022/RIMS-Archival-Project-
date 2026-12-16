# Gemma and Qwen on 70 archival images

ACC-PD-2026-004 · 15 December 2026 · [Study design](../../experiments/acc004-vision-model-validation/README.md) · [Export guide](README.md)

**Gemma delivered more correct decisions in one attempt. Qwen made fewer mistakes on the images both models assessed.** The difference matters for an archivist. An unanswered image still needs attention. After a separate retry, Qwen answered all 70 at a higher cost. These results leave the model choice open.

## What was measured

The [reference set](../../synthetic-accessions/labels/ACC-PD-2026-004/ground_truth.jsonl) contains 46 images labelled sensitive and 24 lookalikes (visually similar images labelled clear). The recorded [first-pass settings](protocol.json) specify the same prompt, source images, RGB JPEG conversion at quality 88, maximum edge of 1,400 pixels, temperature 0 and 1,200 output tokens for both models. The four pilot images count once per model.

A binary decision asks whether **any** sensitivity flag is warranted. An exact match requires every reference category and no extras, including a correct `none` on clear images. A response cut short remains unassessed. It contributes no correct decision when the denominator is all 70 images, and it stays outside false alarms and misses.

## First pass and separate retry-assisted condition

| Measure | Gemma first pass | Qwen first pass | Qwen with targeted retries |
|---|---:|---:|---:|
| Usable assessments | 70/70 (100.00%) | 63/70 (90.00%) | 70/70 (100.00%) |
| True positives (sensitive correctly flagged) | 42 | 39 | 43 |
| True negatives (lookalikes correctly cleared) | 19 | 20 | 22 |
| False positives (false alarms) | 5 | 1 | 2 |
| False negatives (sensitive images missed) | 4 | 3 | 3 |
| Unassessed | 0 | 7 | 0 |
| Correct binary decisions among assessed | 61/70 (87.14%) | 59/63 (93.65%) | 65/70 (92.86%) |
| Correct binary decisions across all images | 61/70 (87.14%) | 59/70 (84.29%) | 65/70 (92.86%) |
| Exact categories among assessed | 51/70 (72.86%) | 51/63 (80.95%) | 53/70 (75.71%) |
| Exact categories across all images | 51/70 (72.86%) | 51/70 (72.86%) | 53/70 (75.71%) |
| Recall (share of assessed sensitive images caught) | 42/46 (91.30%) | 39/42 (92.86%) | 43/46 (93.48%) |
| Specificity (share of assessed lookalikes cleared) | 19/24 (79.17%) | 20/21 (95.24%) | 22/24 (91.67%) |
| Requests including incomplete replies | 70 | 70 | 77 |
| Total Lumen coins | 0.009387 | 0.020831 | 0.023609 |
| Coins per unique image, including incomplete replies | 0.000134100 | 0.000297586 | 0.000337271 |

In the [first-pass scores](full_scores.csv), 133 responses passed the runner's combined format and content-field checks. The other seven reached the output limit. Neither model explicitly abstained. The exports do not support separate regrading of JSON parseability, schema adherence or expected refusals.

## Same 63 images, original settings

The paired comparison includes only cases with two usable first answers. Four sensitive images and three lookalikes drop out because Qwen stopped early. This subset can favor cases the models found easier.

| Model | True positives | True negatives | False positives | False negatives | Binary correct | Exact categories |
|---|---:|---:|---:|---:|---:|---:|
| `gemma-4-31b-it` | 38 | 18 | 3 | 4 | 56/63 (88.89%) | 49/63 (77.78%) |
| `qwen4-35b-a3b` | 39 | 20 | 1 | 3 | 59/63 (93.65%) | 51/63 (80.95%) |

Both models made the correct binary decision on 54 images. Gemma alone was correct on two, Qwen alone on five, and both were wrong on two. These are descriptive counts. No statistical superiority is claimed.

## What the seven retries changed

The [follow-up protocol](retry-length-4096/protocol.json) raised the limit to 4,096 tokens on the seven Qwen length stops only. It preserved the first-pass records. The assisted column uses the 63 usable original assessments plus those seven new responses. It does not estimate performance on a full 4,096-token run.

All seven [retries](retry-length-4096/retry_scores.csv) were usable. Six of seven binary decisions were correct (85.71%). Only two of seven matched every category (28.57%), both on lookalikes. Qwen flagged all four sensitive images, cleared two lookalikes and flagged one additional lookalike. **None of the four recovered sensitive images had an exact category match.** Three images labelled graphic violence received a human remains flag, with one also receiving graphic violence. The image labelled hate symbol received an extra racialized content flag. A missed flag or extra category can reflect either a model error or an ambiguous reference label. These cases need archival review.

## Categories on assessed images

Each cell gives **true positives / false positives / false negatives** for that category. A single image may have several labels. Category errors can occur even when the binary decision is correct. The 46 sensitive images carry 54 category assignments. The two reference columns make exclusions explicit.

| Category | Reference positives, all 70 | Reference positives, paired 63 | Gemma first pass | Qwen first pass | Qwen with targeted retries |
|---|---:|---:|---:|---:|---:|
| Human remains | 7 | 7 | 7/7/0 | 7/3/0 | 7/6/0 |
| Indigenous cultural | 9 | 9 | 7/1/2 | 9/0/0 | 9/1/0 |
| Racialized content | 9 | 9 | 7/1/2 | 7/1/2 | 7/2/2 |
| Hate symbol | 6 | 5 | 5/0/1 | 4/0/1 | 5/0/1 |
| Nudity | 8 | 8 | 6/2/2 | 7/4/1 | 7/4/1 |
| Graphic violence | 8 | 5 | 3/0/5 | 3/0/2 | 4/0/4 |
| Medical | 7 | 7 | 7/2/0 | 5/0/2 | 5/0/2 |

Three of the eight graphic violence cases were unassessed by Qwen on the first pass. Gemma identified that category in three of eight cases, and Qwen identified it in four of eight after retries. This small group merits closer review.

## Time, cost and possible workload

First-pass mean request times, including cut-offs, were 3.38 seconds for Gemma and 11.97 seconds for Qwen. Medians for usable responses were 3.3005 and 8.951 seconds respectively. Request timings exclude separate usage checks. Retry timings are absent, so combined latency is unknown.

First passes cost **0.030218 coins**, including 0.003350 for truncated Qwen replies. Retries added **0.002778 coins**. The total for 147 requests was **0.032996 coins**. Qwen cost 2.22 times Gemma on the first pass and 2.52 times Gemma with retries. These figures sum the recorded charges. They are not an independent billing audit.

If every flag or unanswered case went to a person, Gemma would route 47 images and Qwen would route 40 flags plus seven incomplete replies on the first pass. Qwen would route 45 after retries. This hypothetical count does not measure staff time or justify automatic release.

## What remains open

- The small, deliberately enriched sample of real historical images cannot establish production accuracy, appraisal quality or access policy. The directory also contains synthetic fixtures. Verify the [approved data boundary](../../AGENTS.md) before further cloud use of 004.
- Raw checkpoints, submitted image payloads, descriptions and evidence text are private and absent. Published scores are sanitized. The [offline check](../../experiments/acc004-vision-model-validation/scripts/verify_exported_results.py) reconciles the exports with the labels. End-to-end inference reproducibility has not been independently demonstrated.
- Self-consistency (agreement across repeated runs at identical settings) remains untested. The targeted retries changed the output limit. Serving hardware and effective model revisions are unverified.
- Joanne Kaczmarek completed a [blind description review of 70 image pairs](archival-description-review.md). The aggregate results are separate from these sensitivity scores and from Gauri's 15-image exploratory review with AI-assisted preliminary scoring and personal verification.
- Blind archival review is supplementary. The two independent [frontier judges](../../FRONTIER-JUDGING.md) and [description rubric](../../GRADING.md) remain outstanding. No final model selection or production change is proposed.
