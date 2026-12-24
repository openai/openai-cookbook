# Check visual evidence across five documents

Run the [vision walkthrough](../document_and_multimodal_understanding_tips.md) with the [Responses API](https://developers.openai.com/api/docs/guides/images-vision). Read the values in a form and a chart, transcribe two headings, check a floor plan and a tournament bracket, and verify a handwritten year in a second request.

## Test locally

From a Cookbook checkout, use Python 3.14 and [uv](https://docs.astral.sh/uv/). The first run downloads the pinned packages. The tests mock the API, decode the actual image inputs and check the exact pixels sent. You don't need a key.

```bash
cd examples/multimodal/document_understanding
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python -m unittest discover -v
```

Expect `OK`. [test_documents.py](test_documents.py) also covers incomplete responses, invalid boxes, and cleanup when a request fails.

## Run the live example

Set `OPENAI_API_KEY` in the environment. Use a project with access to `gpt-6.3-astra`, image input, Structured Outputs, file uploads, containers and Code Interpreter. Keep your key out of source control and shell history.

The command makes seven paid Responses requests, including one with a 1 GB Code Interpreter container. [Model and container charges](https://developers.openai.com/api/docs/pricing) apply. The requests use the bundled newspaper, plan, chart and bracket, plus a local crop of the property section. The full application stays on your machine. The sample sets `store=False` and prints the checked fields to the terminal.

The script tries to delete the temporary container and uploaded crop even if extraction fails. It reports cleanup failures separately and exits without printing a result. If cleanup fails or you interrupt the run, check the project for leftover resources. The upload expires after an hour and the container expires after 20 minutes of inactivity. No output files are required.

```bash
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python read_documents.py --live
```

A successful run prints seven JSON objects inside one result. Look for `2005` in both `Property` and `Year`. The bedrooms measure 168 and 96 square feet. The two boxes and chart estimates can vary.

If the checks fail, inspect the indicated source image and the relevant prompt in [read_documents.py](read_documents.py). Keep the reference checks independent of model output. The image digests, crop and reference points in [regions.py](regions.py) apply only to these fixtures. Review new inputs for sensitive information before adapting this code.

The sample awaits a maintainer and a review date. Rerun both checks after changing a model, dependency, input image, or tool configuration.
