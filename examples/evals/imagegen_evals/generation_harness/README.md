# Evaluate generated images

Follow the [setup and cost instructions](../README.md) from the parent directory. To run just the flyer, use the generation command with `--cases coffee_flyer_generation --run-ocr`. To run just the checkout screen, use `--cases ui_checkout_mockup` and omit `--run-ocr`.

| Case | What to inspect |
| --- | --- |
| `ui_checkout_mockup` | Check the required labels and whether the primary action stands out below the total. |
| `coffee_flyer_generation` | Compare the copy against `REQUIRED_TEXT` and check layout, style and visual quality. |

Both prompts target portrait images. Override the default `1024x1536` with `--image-size` if you adapt the prompts. A grade requires all Boolean checks and at least 3 out of 5 on every numeric metric. With `--run-ocr`, a separate model transcription must also match the flyer lines. Order and surrounding whitespace are ignored. Case, internal spacing, punctuation and duplicate lines matter.

Review the [prompts and schemas](run_imagegen_evals.py) together when you change a case.
