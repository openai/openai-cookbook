# Evaluate generated images and edits

Use the [image generation guide](https://developers.openai.com/api/docs/guides/image-generation) to make an image. Use this sample to check whether each output meets the prompt, see which requirement failed and compare runs. The [walkthrough](../../multimodal/image_evals.md) explains the four rubrics.

## Test locally

From a checkout of this repository, use [uv](https://docs.astral.sh/uv/) with Python 3.14. The OpenAI SDK is the only direct runtime dependency. Tests use the public reference images under `images/` and simulated API replies. They require no key or paid calls.

```bash
cd examples/evals/imagegen_evals
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python -m unittest discover -s . -p test_image_evals.py -v
uv run --no-env-file --project ../../../.github --locked ruff check --select E4,E7,E9,F,I,B --target-version py314 .
uv run --no-env-file --project ../../../.github --locked ruff format --check .
```

## Run a live evaluation

Set `OPENAI_API_KEY` in the environment of a shell that has access to `gpt-image-2.6-sunburst` and `gpt-6.1-terra`. Keep the key out of your code. Both commands below **incur API charges**. Together they request four images, four vision grades and one flyer transcription. The editing command uploads three public reference images. The graders send the outputs and any references to the Responses API with `store=False`. Only use images you have permission to send.

Run these commands in the same directory as the tests. Each creates a new folder under the corresponding harness's `results/` directory. Delete the run folders when you finish. Keep reports and images out of version control.

```bash
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python generation_harness/run_imagegen_evals.py --live --run-ocr
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python editing_harness/run_imagegen_evals.py --live
```

Each command prints a summary with `total_examples` equal to 2. Check `verdict_counts`, then open `results.json` and inspect each image at its `artifact_paths` location. Each row describes one image. `results.csv` stores lists and dictionaries as JSON fields. `summary.json` aggregates each metric over the rows that include it. A `FAIL` means the image missed a check. An API error stops the run and may leave images without a report.

## Choose a smaller run

- Pick a case from [generation](generation_harness/README.md) or [editing](editing_harness/README.md) with `--cases`. Omit the flag to run both cases in that harness.
- Use `--model` and `--judge-model` to override the defaults. Change one variable at a time.
- `--num-images` defaults to 1 per case. This sample accepts 1 through 10, subject to model limits. Each additional image adds a grade and, for flyers with `--run-ocr`, a transcription.
- Set `--results-dir` for a different output root. Give `--run-name` a new name with up to 80 letters, digits, underscores or hyphens, starting with a letter or digit.

## Maintenance

This Python sample uses the existing Python evaluation harness. Other SDKs do not yet have equivalent runners here. The sample is a candidate pending a maintainer and next review date. The offline suite and Ruff run on relevant pull requests and weekly. Rerun both live commands when changing models, inputs, prompts or grading rules.
