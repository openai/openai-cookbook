# Evaluate a floor plan with vision and Structured Outputs

A model can produce a convincing office layout with a desk that crosses a wall. It can also place every desk inside a room and still choose the wrong room. To tell these errors apart, ask the model for coordinates and check the answer against the drawing.

This example uses [vision inputs](https://developers.openai.com/api/docs/guides/images-vision) to read a study in a synthetic apartment plan. You'll check a fixed proposal, then try a live one. The office case study below shows how these checks changed a larger experiment.

## Define the task

![Apartment drawing with a Study east of the Hall and north of Bedroom 2](../images/apartment_floorplan.png)

Find the room labeled **Study**. Use its printed dimensions because the illustration isn't to scale. The study is 12 feet wide and 8 feet deep. Along its west wall, a door connects it to the Hall. The drawing supplies those facts. For this exercise, add three rules.

1. Place two desks, each 4 feet wide and 2 feet deep, with the long edge running east to west.
2. Leave a 3-foot strip clear along the entire wall with the Hall door.
3. Keep both desks inside the room. Their edges may touch, but their interiors can't overlap.

Measure each desk's northwest corner in whole feet from the study's northwest corner. The x coordinate increases eastward and y increases southward. This simplified geometry ignores the door to Bedroom 2 and other circulation requirements.

## Check a known answer first

From the root of a Cookbook checkout with Python 3.14 and [uv](https://docs.astral.sh/uv/), run the [Python example](https://github.com/openai/openai-cookbook/blob/main/examples/multimodal/floorplan/evaluate.py). It uses a fixed proposal by default and needs no API key.

```bash
cd examples/multimodal/floorplan
uv run --no-env-file --python 3.14 --locked python evaluate.py
```

The first desk starts at (3, 0) and ends at x = 7. The second starts at (7, 0) and ends at x = 11. They touch and both clear the door strip, so `violations` is empty.

Try changing the second desk's position in the fixture. Each of these changes tests a different rule.

| Second corner | Expected result | Reason |
| --- | --- | --- |
| (6, 0) | `overlap` | Both desks occupy the strip from x = 6 to x = 7. |
| (9, 0) | `desk_b_bounds` | The desk extends a foot beyond the east wall. |
| (2, 4) | `desk_b_clearance` | The desk intrudes into the reserved strip. |
| (3, 2) | Pass | The desks share an edge along y = 2. |

The [tests](https://github.com/openai/openai-cookbook/blob/main/examples/multimodal/floorplan/test_evaluate.py) include a proposal that misreads the room as larger than it is. Always check placement against the reference dimensions. Using the proposed width to score the proposal would let the model make space for an extra desk by moving a wall.

## Ask the model for a layout

The script uses [Structured Outputs](https://developers.openai.com/api/docs/guides/structured-outputs) to request the dimensions, the wall with the Hall door, and two desk corners. It gives the model the drawing and the placement rules. It withholds the reference measurements and example solution.

Set `OPENAI_API_KEY` in your environment for a project with access to `gpt-6.3-astra`. The next command sends the bundled drawing, prompt and schema in one paid Responses API request. It requires no file upload step or cleanup.

```bash
uv run --no-env-file --python 3.14 --locked python evaluate.py --live
```

Check that `source` is `model`. A valid response can use different coordinates from the fixture. If you get `dimensions` or `hall_door`, investigate how the model read the drawing. If you get a bounds, clearance, or overlap error, inspect the two rectangles. The [model evaluation section](#run-the-model) explains the exit codes and offline checks.

## What changed in the office experiment

The [original GPT-5.5 case study](https://github.com/openai/openai-cookbook/blob/3e4ad91342e3c558d0156b7102ef1695cc6bfc82/examples/multimodal/grounded_spatial_reasoning_layouts.ipynb) used larger office plans. The results below came from that experiment. The runnable example above illustrates one part of the evaluation on a different drawing.

![Empty office plan next to the furnished reference used for scoring](../images/grounded_spatial_figure_1_empty_vs_reference.png)

The model received an empty plan, a planning brief, and a catalog of furniture dimensions. The furnished reference stayed out of the prompt. The model wrote a layout specification with zones, placements, assumptions, dimensions in inches, and rotations in 90-degree steps. Promptfoo evaluated the saved specification. A render helped reviewers see why a check failed.

![Failed validity check with grounding score 0.775 and reference similarity 0.3962](../images/grounded_spatial_failed_run_viewer.png)

The team tracked three signals separately.

| Signal | Question | How the experiment used it |
| --- | --- | --- |
| Physical validity | Do objects fit their zones without crossing walls or each other? | A geometry violation failed the candidate. |
| Grounding | Do room assignments match the drawing and brief? | Coverage checks and a model judgment helped diagnose missing or misidentified spaces. |
| Reference similarity | How close is this proposal to the human example? | With a reference available, the team compared plans while allowing valid alternatives. |

### Run 1 exposed a scoring problem

![Run 1 showing the empty, furnished, and rendered plans](../images/grounded_spatial_run_1_valid_layout.png)

The layout passed the geometry checks but scored just `0.0644` on furniture-mask intersection over union. Moving a desk to another valid position can eliminate most of the pixel overlap with a reference. The team moved comparisons to the structured plan.

### Run 2 exposed a room assignment error

![Run 2 showing a plausible layout with different room assignments](../images/grounded_spatial_run_2_wrong_decomposition.png)

Reception landed in the wrong area, and the plan lost the private offices in the south. The team split the request into two calls. First identify the rooms from the image. Then place the furniture using those room assignments and an explicit brief.

### Run 8 put 38 workstations in the plan

![Run 8 with workstations filling too many spaces](../images/grounded_spatial_run_8_overfilled_layout.png)

A rule for workstations applied to too many rooms. The team tied the requirements to specific spaces and left other placement decisions open. A detailed brief helps only if the evaluator can tell which room each rule applies to.

### Run 15 separated interpretation from repair

![Run 15 showing the repaired layout and its trace](../images/grounded_spatial_run_15_trace_viewer.png)

A model revision addressed a zone boundary problem. Code then tried rotations and moved desks and storage to clear collisions. The plan passed the physical checks even though some room assignments still differed from the reference.

When you expand the small example, add reference drawings with different door positions and room sizes. Track reading errors separately from collisions, and keep failed proposals so you can compare changes to the prompt or scorer on the same inputs.

## Run locally

Run the [fixture check](#check-a-known-answer-first) with Python 3.14 and uv. It installs the pinned packages and scores a fixed proposal without an API key.

Expect `"source": "fixture"` and an empty `violations` list. Coordinates are in feet from the room's northwest corner. A desk at (3, 0) just clears the strip along the west wall. A second desk at (7, 0) touches the first along one edge.

## Run the model

Set `OPENAI_API_KEY` in your environment for a project with access to `gpt-6.3-astra`. The live example makes one paid Responses API request with the prompt, schema and bundled synthetic apartment plan. It checks the image digest before sending it, sets `store=False` and creates no files or remote resources that you need to delete.

See [Ask the model for a layout](#ask-the-model-for-a-layout) for the command.

Look for `"source": "model"` and inspect the layout. Valid placements vary. Exit code 0 means all checks passed. Exit code 1 means at least one check failed. For example, `desk_b_bounds` means the second desk extends outside the labeled room. Exit code 2 indicates a usage, input, configuration, API or parsing error.

This small exercise uses the printed room dimensions. The rules cover the Hall doorway, room bounds and two rectangular desks. They omit other doors, fixtures, seating, accessibility and building codes. A passing result doesn't establish that you can build the layout.

## Run the offline checks

```bash
uv run --no-env-file --python 3.14 --locked python -m unittest discover -s . -p test_evaluate.py -v
uv run --no-env-file --project ../../../ci --locked ruff check --select E4,E7,E9,F,I,B,UP --target-version py314 .
uv run --no-env-file --project ../../../ci --locked ruff format --check .
```

Tests exercise the scoring rules and simulate API responses. They also verify the image used in the request. If the image check fails, restore the bundled drawing before running the example.
