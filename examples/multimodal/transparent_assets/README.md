# Compare transparent PNGs on light and dark backgrounds

Build a local review page for twelve [transparent assets](../images/transparent-image-assets/). Use the [walkthrough](../transparent-image-assets-for-campaigns-and-presentations.md) for the campaign, slide, design template and merchandise examples.

## Start with the bundled images

Use Python 3.14, [uv](https://docs.astral.sh/uv/) and a browser. Keep this folder and its sibling `images/transparent-image-assets` directory together. From the repository root, run the following commands.

```bash
cd examples/multimodal/transparent_assets
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python assets.py
```

The first run installs [the dependencies](requirements.txt). After setup, the default command uses only the bundled files. It ignores `RUN_IMAGE_GENERATION` and needs no API key. Open the printed `index.html` path in your browser.

Look for two garments with the same print and twelve pairs of images on cream and navy. Each pair uses one PNG. The percentage counts pixels with an alpha value of zero. [assets.py](assets.py) uses PyPNG to check the PNG structure, RGBA channels, dimensions and pixel opacity. [preview.html](preview.html) supplies the backgrounds and positions the print with CSS.

## Try the Image API

See the [Image API guide](https://developers.openai.com/api/docs/guides/image-generation) for the supported request options. Set `OPENAI_API_KEY` in your shell for a project with access to `gpt-image-2.6-flare`. Keep the key out of files and command history. The example sends only text prompts and generation options. It doesn't upload existing images.

Every run creates a new `png-review-*` directory under the current directory. It contains the PNG files and, after a successful run, `index.html`. The files are local and the sample never replaces a bundled image. You can delete the generated directory after review.

If a request, image check or save fails, inspect the output directory before retrying. Each PNG gets its final filename only after the entire file has been written and closed. Ignore any leftover `.tmp` files. A request may have been billed. The runner disables SDK retries and keeps earlier validated PNGs. A rerun uses a fresh directory and requests each selected name again. It won't reuse partial results.

The command below makes **four paid image requests** at high quality, one per name. For one request, keep only `merchandise-design` after `--generate`. See [prompts.py](prompts.py) or use `--help` for the full set of names.

```bash
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python assets.py --generate botanical-oil quarterly-revenue-growth design-sticker merchandise-design
```

Open the new path. Check that exactly the chosen cards show the model name. The remaining cards say **Bundled**. Both shirts should use the print from the new folder. Check chart text against the fictional values in the prompt before sharing.

## Test and maintain the sample

Run these commands in this directory. Tests cover the bundled CLI, corrupt and opaque images, mock responses, credentials, interrupted writes and failures between requests. They make no paid calls.

```bash
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python -m unittest discover -s . -p test_assets.py -v
uv run --no-env-file --project ../../../.github --locked ruff check --select E4,E7,E9,F,I,B,UP --target-version py314 .
uv run --no-env-file --project ../../../.github --locked ruff format --check .
```

Confirm a maintainer and next review date for this candidate. Repeat the offline suite and the four-image review when you change the model, SDK, prompts or output checks. Compare the rendered images on both backgrounds, inspect the print placement and verify every numeric label.
