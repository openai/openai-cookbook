# Image Evals for Image Generation and Editing Use Cases

A bakery asks you to replace **FIELD** with **BUTTER** in its logo. The edit gets the word right but also changes the wheat icon. Would you ship it?

Use separate checks for the requested change and for everything that should stay the same. This walkthrough applies that idea to four cases. The [Python sample](https://github.com/openai/openai-cookbook/tree/main/examples/evals/imagegen_evals) runs the [Images API](https://developers.openai.com/api/docs/guides/image-generation), sends each candidate to a vision model and computes the final verdict in Python.

## 1. Define what would make an image unusable

Write the requirements before you look at any outputs. For generation, the judge needs the prompt, criteria and candidate. For editing, include the original images too. Put the candidate last so the judge knows which image to grade.

| Case | Hard checks | Minimum for each numeric score |
| --- | --- | --- |
| Mobile checkout | Follow the instructions and render legible, correct labels. | 3 of 5 for layout and recognizable controls. |
| Coffee flyer | Follow the instructions and reproduce the required copy. | 3 of 5 for layout, brand fit and visual quality. |
| Jacket try-on | Compare the edited person with the original and the jacket with its reference. | 3 of 5 for facial similarity, garment fidelity and preservation of body shape. |
| Bakery logo | Check the word replacement and inspect the rest of the logo for unintended changes. | 4 of 5 for edit accuracy, preservation outside the edit and style consistency. |

The [grader](https://github.com/openai/openai-cookbook/blob/main/examples/evals/imagegen_evals/vision_harness/graders.py) requests a structured result with one field per metric and an explanation. A logo scoring 5 for the new word, 2 for preservation and 5 for style fails. Its average of 4 hides the damaged icon. Apply thresholds before you aggregate scores.

## 2. Run the four cases

Start from a checkout of [openai-cookbook](https://github.com/openai/openai-cookbook) with [uv](https://docs.astral.sh/uv/) and Python 3.14. The [README](https://github.com/openai/openai-cookbook/blob/main/examples/evals/imagegen_evals/README.md) includes offline tests you can run without a key.

For a live run, set `OPENAI_API_KEY` in your shell with access to `gpt-image-2.6-sunburst` and `gpt-6.1-terra`. The commands incur charges for four image outputs, four grades and one transcription. They send the public reference images and generated outputs to the API. Each script creates a local folder under its own `results/` directory. Delete those folders when you finish reviewing the outputs.

```bash
cd examples/evals/imagegen_evals
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python generation_harness/run_imagegen_evals.py --live --run-ocr
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python editing_harness/run_imagegen_evals.py --live
```

Expect two graded images from each command. Open each run's `results.json` and compare the image under `artifact_paths` with the scores and explanation. A completed run can contain failed images.

## 3. Investigate a failed check

**Checkout.** Find the total and the “Place Order” button. A screen can have every required label and still make the secondary “Edit Cart” action look more important. Use the layout and control scores to distinguish that problem from a spelling error.

**Flyer.** Look for `20% OFF - Mon-Thu`. The [generation script](https://github.com/openai/openai-cookbook/blob/main/examples/evals/imagegen_evals/generation_harness/run_imagegen_evals.py) uses the same list for the prompt and the copy check. With `--run-ocr`, a separate vision call transcribes the text. Python compares the lines, including repeated lines and punctuation. A mismatch fails the image even when the visual judge likes it. Check the pixels yourself to distinguish a transcription mistake from incorrect artwork.

**Jacket.** Compare the lapels, button count and pockets with the garment reference. Then check that the person's appearance, pose and background stayed consistent. A close crop can help a human reviewer catch a changed button that disappears at full-frame scale.

**Logo.** Compare the new word with the request, then inspect the wheat icon, remaining lettering and spacing against the source. The [editing script](https://github.com/openai/openai-cookbook/blob/main/examples/evals/imagegen_evals/editing_harness/run_imagegen_evals.py) keeps the case ID `logo_year_edit`. Add `--cases logo_year_edit` to rerun only that case.

## 4. Check the judge before comparing models

Build a small set of known successes and failures. Include the unedited logo as a negative example and a flyer with one wrong character. Have a person label them first. Compare each metric with those labels and investigate disagreements before setting thresholds. If you have an approved reference image, check protected regions against it as well.

Keep the judge, prompts and input images fixed while changing the image model. Run multiple candidates per case with `--num-images` and compare the same cases across runs. Each extra image adds grading cost. Use `summary.json` to find regressions, then inspect the individual images. Four examples alone cannot establish a production pass rate.
