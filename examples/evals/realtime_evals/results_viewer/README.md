# Results Viewer

This directory contains a [Streamlit](https://streamlit.io/) app for exploring
saved realtime eval runs from the crawl, walk, and run harnesses, plus
bootstrap-generated eval folders created under `examples/evals/realtime_evals/`.

The app auto-discovers run directories under:

- `crawl_harness/results/`
- `walk_harness/results/`
- `run_harness/results/`
- `*_realtime_eval/results/` when the folder includes `bootstrap_manifest.json`

## What It Shows

- **Comparison View**: compare summary metrics across one or more saved runs
- **Run Viewer**: inspect a single saved run, including:
  - `results.csv` rows
  - crawl/walk input and output audio artifacts
  - crawl/walk per-example event logs
  - run-harness simulation transcripts, event logs, and turn audio

Note: `run_harness` runs are inspected via the app's **Simulation Viewer**,
which has a different UI and a different artifact set than the crawl/walk
viewer.

## Run locally

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and Make. From `examples/evals/realtime_evals`, install the locked development dependencies, including Streamlit, and start the viewer.

```bash
make install
make streamlit
```

Open the printed loopback URL in your browser and stop the server with Ctrl+C. Leave the server bound to your machine. Only open trusted runs. They can reference local files and contain recordings, transcripts, and model inputs.

## Expected files

The viewer expects each saved run directory to contain:

- `summary.json` for aggregate metrics
- `results.csv` for per-example results

For walk runs, the viewer skips input recordings outside the run directory and `examples/evals/realtime_evals`. Open recordings from the temporary directory in the [walk example](../walk_harness/README.md#generate-one-optional-recording) directly.

For crawl and walk runs, the app can also display the following files.

- The original recording referenced in the walk dataset or `audio/<example_id>/input.wav` for crawl
- `audio/<example_id>/output.wav`
- `events/<example_id>.jsonl`

The app discovers runs recursively, so nested result directories are fine as
long as those files are present.
