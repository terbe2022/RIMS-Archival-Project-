# Synthetic accession 001: live Lumen Gemma image validation

**December 8, 2026 · Reviewer: Gauri Bhasin · Model: `gemma-4-31b-it`**

The Windows pipeline inventoried all 228 source files in the synthetic Achterberg Pollinator Ecology Lab desktop transfer. It routed 46 files to image processing. Lumen returned 29 descriptions across two runs, and the pipeline matched all 29 to their original file IDs. Gauri reviewed all 29 descriptions against their images.

## What happened to the 46 images?

| Image outcome | Files |
| --- | ---: |
| Described in the initial live logo test | 1 |
| Described in the subsequent live batch | 28 |
| Excluded by the pipeline before the vision step (layer 0) | 15 |
| Outside the current vision runner’s format selection | 1 |
| Image preparation failed before a model request | 1 |
| **Total image records** | **46** |

The batch runner reported **28 described, 0 failed**. The 17 images excluded, outside the selector, or unreadable received no Gemma assessment. The other 182 accession files followed the document (55), email (39), tabular (26), AV (9), archive (7), code (3), scientific (2), and unroutable (41) routes.

## Verification and human review

- **Inventory.** Each of the 228 source files passed the SHA-256 check against the fixture inventory and had one matching local inventory record.
- **Result matching.** The offline merge checked the saved description text and model name against the corresponding file ID. Gauri confirmed that PowerShell printed `Merge verified: 228 files, 29 Gemma descriptions, 0 unmatched.`
- **Description review.** Gauri compared all 29 generated descriptions with their source images and reported that the descriptions looked consistent with what she saw. For example, the lab logo description identified the bee, the green circular border, and the words “Achterberg Lab.” The review was a qualitative check of visible content. Sensitivity detection, appraisal decisions, and comparative model accuracy remain separate evaluation questions.

## Run details

The run used Python 3.13 on Windows, the `ACC-SYN-2026-001` research intake, and the locally tested Lumen-enabled vision runner. The runner sent the image and an archival description prompt with collection context. It converted images to RGB JPEG at quality 88 with a maximum edge of 1,400 pixels. The request used temperature 0 and a 400-token output limit. Reference labels stayed outside the model inputs.

The shared project baseline was `b9e14db13351c475cd712375124c4c89d3da49be`. The Windows runner includes the local Lumen changes and has SHA-256 `631764556f51cf7dc4dfa94e6d3de61a92485407209d3678ccca4c218ceeb413`. The recorded upstream fixture revision is `d7a3ed2884b15cb21bac6f3488dc21ec69412801`. [Dataset guide](../synthetic-accessions/START-HERE.md) · [Fixture provenance](../synthetic-accessions/PROVENANCE.json)

To inspect the result locally, open `accession-001-review.csv` and filter **Image result** to **Described by Gemma**. The 29 rows show the source path, file ID, model and description. The unfiltered sheet retains all 228 rows, including the reason each of the 17 remaining images went undescribed.

**Next engineering check.** Inspect the file outside the vision selector and decide whether to support its format. Keep its status distinct from the image that failed preparation when presenting coverage to archivists.
