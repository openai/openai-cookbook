# Image Evals for Image Generation and Editing Use Cases

A bakery asks you to replace **FIELD** with **BUTTER** in its logo. The edit gets the word right but changes the background and lettering. Would you ship it?

| Original | Edited image |
| --- | --- |
| ![FIELD & FLOUR bakery logo on a transparent background](../../../images/logo_generation_1.png) | ![BUTTER & FLOUR bakery logo on a black background](../../../images/edit_logo_year_edit_gpt-image-1.5-logo_1769659071403_0.png) |

The original PNG has a transparent background. The edit adds a solid black background. Compare the lettering under the loaf, too. The [original evaluation](https://github.com/openai/openai-cookbook/blob/70ddb44b10ae224e8ae03e4c8a046c41957a7462/examples/multimodal/image_evals.ipynb) gave the edit 5 out of 5 for changing the word and 0 for preserving the rest of the image. The example images and recorded scores below come from that historical GPT Image 1.5 run. The live commands below use newer models.

Use separate checks for the requested change and for everything that should stay the same. This walkthrough applies that idea to four cases. The [Python sample](https://github.com/openai/openai-cookbook/tree/main/examples/evals/imagegen_evals) runs the [Images API](https://developers.openai.com/api/docs/guides/image-generation), sends each candidate to a vision model and computes the final verdict in Python.

## 1. Define what would make an image unusable

Write the requirements before you look at any outputs. For generation, the judge needs the prompt, criteria and candidate. For editing, include the original images too. Put the candidate last so the judge knows which image to grade.

| Case | Hard checks | Minimum for each numeric score |
| --- | --- | --- |
| Mobile checkout | Follow the instructions and render legible, correct labels. | 3 of 5 for layout and recognizable controls. |
| Coffee flyer | Follow the instructions and reproduce the required copy. | 3 of 5 for layout, brand fit and visual quality. |
| Jacket try-on | Compare the edited person with the original and the jacket with its reference. | 3 of 5 for facial similarity, garment fidelity and preservation of body shape. |
| Bakery logo | Check the word replacement and inspect the rest of the logo for unintended changes. | 4 of 5 for edit accuracy, preservation outside the edit and style consistency. |

The [grader](https://github.com/openai/openai-cookbook/blob/main/examples/evals/imagegen_evals/vision_harness/graders.py) requests a structured result with one field per metric and an explanation. Even scores of 5, 2 and 5 would fail the logo check. The average of 4 would hide the failed preservation check. Apply thresholds before you aggregate scores.

## 2. Run the four cases

Start from a checkout of [openai-cookbook](https://github.com/openai/openai-cookbook) with [uv](https://docs.astral.sh/uv/) and Python 3.14. Start with the [offline tests](#test-locally). They use local images and simulated responses. You don't need an API key.

```bash
cd examples/evals/imagegen_evals
uv run --no-env-file --python 3.14 --locked python -m unittest discover -s . -p test_image_evals.py -v
```

Look for `OK`. The tests check that every image gets a grade and that a failed check changes the verdict.

### Score the logo offline

Try the same decision with the recorded scores and a shortened explanation. From this directory, start `uv run --no-env-file --python 3.14 --locked python` and paste the following code.

```python
from vision_harness.graders import rubric_scores

grade = {
    "edit_intent_correctness": 5,
    "non_target_invariance": 0,
    "character_and_style_integrity": 2,
    "reason": "The word changed, but so did the background and lettering.",
}
scores = rubric_scores(grade, "logo_eval", threshold=4)
for score in scores:
    print(score.key, score.value)
```

```text
edit_intent_correctness 5
non_target_invariance 0
character_and_style_integrity 2
verdict FAIL
```

Change just `non_target_invariance` to 5 and rerun the grader. The style score of 2 still blocks the edit. Exit Python before running the shell commands.

### Generate and grade new candidates

For a live run, set `OPENAI_API_KEY` in your shell with access to `gpt-image-2.6-sunburst` and `gpt-6.1-terra`. The commands incur charges for four image outputs, four grades and one transcription. They send the public reference images and generated outputs to the API. Each script creates a local folder under its own `results/` directory. Delete those folders when you finish reviewing the outputs.

```bash
uv run --no-env-file --python 3.14 --locked python generation_harness/run_imagegen_evals.py --live --run-ocr
uv run --no-env-file --python 3.14 --locked python editing_harness/run_imagegen_evals.py --live
```

Expect two graded images from each command. Open each run's `results.json` and compare the image under `artifact_paths` with the scores and explanation. A completed run can contain failed images.

## 3. Investigate a failed check

### Mobile checkout and coffee flyer

| Mobile checkout | Coffee flyer |
| --- | --- |
| ![Checkout screen with Edit Cart and Place Order controls](../../../images/gen_ui_checkout_mockup_gpt-image-1.5-ui_1769656414221_0.png) | ![Sunrise Coffee flyer advertising Winter Latte Week](../../../images/gen_coffee_flyer_generation_gpt-image-1.5_1769657762450_0.png) |

**Checkout.** Find the total and the “Place Order” button. A screen can have every required label and still make the secondary “Edit Cart” action look more important. Use the layout and control scores to distinguish that problem from a spelling error.

The checkout passed both hard checks. The judge gave both layout and controls 5 out of 5.

**Flyer.** The visual judge passed the original flyer, but the transcription returned `20% OFF - Mon-Thu` where the prompt required `20% OFF • Mon–Thu`. The old report kept a passing verdict. Check the pixels yourself to distinguish a transcription mistake from incorrect artwork.

The current [generation script](https://github.com/openai/openai-cookbook/blob/main/examples/evals/imagegen_evals/generation_harness/run_imagegen_evals.py) asks for the hyphenated offer and uses the same list for the prompt and the copy check. With `--run-ocr`, a separate vision call transcribes the text. Python compares the lines, including repeated lines and punctuation. A mismatch now fails the image even when the visual judge likes it.

To reproduce that one difference in Python, count whole lines. Counting preserves duplicates even if the lines arrive in a different order.

```python
from collections import Counter

required = ["20% OFF • Mon–Thu"]
transcribed = ["20% OFF - Mon-Thu"]
missing = sorted((Counter(required) - Counter(transcribed)).elements())
extra = sorted((Counter(transcribed) - Counter(required)).elements())
print("Missing", missing)
print("Extra", extra)
```

```text
Missing ['20% OFF • Mon–Thu']
Extra ['20% OFF - Mon-Thu']
```

### Virtual try-on and logo editing

| Person | Garment | Edited image |
| --- | --- | --- |
| ![Person before the edit](../../../images/base_woman.png) | ![Jacket with notched lapels](../../../images/jacket.png) | ![The same person wearing the jacket](../../../images/edit_vto_jacket_tryon_gpt-image-1.5-vto_1769658750053_0.png) |

**Jacket.** Compare the lapels, button count and pockets with the garment reference. Then check that the person's appearance, pose and background stayed consistent. A close crop can help a human reviewer catch a changed button that disappears at full-frame scale.

The recorded scores were 5 for facial similarity, 4 for outfit fidelity and 4 for body shape preservation. All three cleared the minimum of 3.

**Logo.** Compare the new word with the request, then inspect the wheat icon, remaining lettering and spacing against the source. The [editing script](https://github.com/openai/openai-cookbook/blob/main/examples/evals/imagegen_evals/editing_harness/run_imagegen_evals.py) keeps the case ID `logo_year_edit`. Add `--cases logo_year_edit` to rerun only that case.

## 4. Check the judge before comparing models

Build a small set of known successes and failures. Include the unedited logo as a negative example and a flyer with one wrong character. Have a person label them first. Compare each metric with those labels and investigate disagreements before setting thresholds. If you have an approved reference image, check protected regions against it as well.

Keep the judge, prompts and input images fixed while changing the image model. Run multiple candidates per case with `--num-images` and compare the same cases across runs. Each extra image adds grading cost. Use `summary.json` to find regressions, then inspect the individual images. Four examples alone cannot establish a production pass rate.

## Test locally

From a checkout of this repository, use [uv](https://docs.astral.sh/uv/) with Python 3.14. The OpenAI SDK is the only direct runtime dependency. Tests use the public reference images under `images/` and simulated API replies. They require no key or paid calls. Run the [offline tests](#2-run-the-four-cases) before checking the code style from the example directory.

```bash
uv run --no-env-file --project ../../../ci --locked ruff check --select E4,E7,E9,F,I,B --target-version py314 .
uv run --no-env-file --project ../../../ci --locked ruff format --check .
```

## Run a live evaluation

Set `OPENAI_API_KEY` in the environment of a shell that has access to `gpt-image-2.6-sunburst` and `gpt-6.1-terra`. Keep the key out of your code. Generation and editing both **incur API charges**. Together they request four images, four vision grades and one flyer transcription. The editing command uploads three public reference images. The graders send the outputs and any references to the Responses API with `store=False`. Only use images you have permission to send.

Run these commands in the same directory as the tests. Each creates a new folder under the corresponding harness's `results/` directory. Delete the run folders when you finish. Keep reports and images out of version control.

See [Generate and grade new candidates](#generate-and-grade-new-candidates) for the commands.

Each command prints a summary with `total_examples` equal to 2. Check `verdict_counts`, then open `results.json` and inspect each image at its `artifact_paths` location. Each row describes one image. `results.csv` stores lists and dictionaries as JSON fields. `summary.json` aggregates each metric over the rows that include it. A `FAIL` means the image missed a check. An API error stops the run and may leave images without a report.

## Choose a smaller run

- Pick a case from [generation](generation_harness/README.md) or [editing](editing_harness/README.md) with `--cases`. Omit the flag to run both cases in that harness.
- Use `--model` and `--judge-model` to override the defaults. Change one variable at a time.
- `--num-images` defaults to 1 per case. This sample accepts 1 through 10, subject to model limits. Each additional image adds a grade and, for flyers with `--run-ocr`, a transcription.
- Set `--results-dir` for a different output root. Give `--run-name` a new name with up to 80 letters, digits, underscores or hyphens, starting with a letter or digit.

## Maintenance

This Python sample uses the existing Python evaluation harness. Other SDKs do not yet have equivalent runners here. The sample is a candidate pending a maintainer and next review date. The offline suite and Ruff run on relevant pull requests and weekly. Rerun both live commands when changing models, inputs, prompts or grading rules.
