# Evaluate image edits

Follow the [setup and cost instructions](../README.md) from the parent directory. Add `--cases logo_year_edit` to the editing command to try one precise text change. The case keeps its original ID for comparison with earlier runs.

| Case | References in the repository's `images/` folder | Passing grade |
| --- | --- | --- |
| `vto_jacket_tryon` | `base_woman.png` and `jacket.png` | At least 3 out of 5 each for facial similarity, garment fidelity and body shape preservation. |
| `logo_year_edit` | `logo_generation_1.png` | At least 4 out of 5 each for the FIELD to BUTTER edit, preservation outside the edit and style consistency. |

The judge receives the references in order, followed by one edited candidate. Look at the originals alongside the candidate before trusting the grade. Change the [instructions, criteria and schema](run_imagegen_evals.py) together for your own workflow.
