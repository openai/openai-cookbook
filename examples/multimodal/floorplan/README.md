# Check two desk placements against a floor plan

Use the [vision guide](https://developers.openai.com/api/docs/guides/images-vision) and [Structured Outputs](https://developers.openai.com/api/docs/guides/structured-outputs) to read the study in the [example drawing](../images/apartment_floorplan.png). The [walkthrough](../grounded_spatial_reasoning_layouts.md) explains how to distinguish a reading error from a placement error.

## Run locally

From `examples/multimodal/floorplan`, use Python 3.14 and [uv](https://docs.astral.sh/uv/). The default command installs the pinned packages and scores a fixed proposal without an API key.

```bash
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python evaluate.py
```

Expect `"source": "fixture"` and an empty `violations` list. Coordinates are in feet from the room's northwest corner. A desk at (3, 0) just clears the strip along the west wall. A second desk at (7, 0) touches the first along one edge.

## Run the model

Set `OPENAI_API_KEY` in your environment for a project with access to `gpt-6.3-astra`. The following command makes one paid Responses API request with the prompt, schema and bundled synthetic apartment plan. It checks the image digest before sending it, sets `store=False` and creates no files or remote resources that you need to delete.

```bash
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python evaluate.py --live
```

Look for `"source": "model"` and inspect the layout. Valid placements vary. Exit code 0 means all checks passed. Exit code 1 means at least one check failed. For example, `desk_b_bounds` means the second desk extends outside the labeled room. Exit code 2 indicates a usage, input, configuration, API or parsing error.

This small exercise uses the printed room dimensions. The rules cover the Hall doorway, room bounds and two rectangular desks. They omit other doors, fixtures, seating, accessibility and building codes. A passing result doesn't establish that you can build the layout.

## Run the offline checks

```bash
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python -m unittest discover -s . -p test_evaluate.py -v
uv run --no-env-file --project ../../../.github --locked ruff check --select E4,E7,E9,F,I,B,UP --target-version py314 .
uv run --no-env-file --project ../../../.github --locked ruff format --check .
```

Tests exercise the scoring rules and simulate API responses. They also verify the image used in the request. If the image check fails, restore the bundled drawing before running the example.
