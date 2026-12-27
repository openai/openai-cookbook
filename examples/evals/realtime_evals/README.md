# Evaluate a Realtime voice agent

Replay a fictional support call and check whether the assistant requests the right order. The [Realtime Eval Guide](../../Realtime_eval_guide.md) explains how to choose a dataset and interpret the results. See [Voice agents](https://developers.openai.com/api/docs/guides/voice-agents) for the application architecture.

## Check the data offline

Use Python 3.12 or later and [uv](https://docs.astral.sh/uv/). Start in this directory (`examples/evals/realtime_evals`). A fresh `uv sync --locked` installs the CLI and validators. The viewer, plots and test tools are in the optional `dev` group.

```bash
uv sync --locked --no-dev
uv run --locked --no-dev python main.py
```

This checks the three bundled datasets and all 11 phone recordings without an API key or FFmpeg. To check one dataset, use `uv run --locked --no-dev python shared/scripts/validate_eval_input.py --harness walk`. Substitute `crawl` or `run` to select another runner.

## Replay one recording

The following command makes a paid Realtime API call. Set `OPENAI_API_KEY` in your environment for a project with access to `gpt-realtime-2.1`. Every runner requires `--live` to send data. Use the bundled fictional cases or data you have permission to send and record. The voices in this example are AI-generated. The support tools have no connection to a real order system.

Keep the generated run directory private. Delete it after you review the recordings, traces, and grades. Leave the original recordings under `walk_harness/data/` in place.

```bash
uv run --locked --no-dev python walk_harness/run_realtime_evals.py --live --max-examples 1
```

Find the printed directory under `walk_harness/results/`. Inspect the `cs_001` row in `results.csv`. A successful request has `status=ok`. A correct answer calls `get_order_status` with `order_id` set to `A12345` and scores `grade=1`. A model can complete the request and score zero. Review the tool arguments even on a pass.

Validate the newest walk run with the following command. Add `--run-dir` and the printed directory to select a specific run.

```bash
uv run --locked --no-dev python shared/scripts/validate_eval_output.py --harness walk
```

In `summary.json`, all three runners require `chunk_ms` and `sample_rate_hz`. Crawl and walk require `total_examples` and `failed_examples`. Walk also requires `output_sample_rate_hz`. The run harness requires `total_rows` and `failed_simulations`.

Use integers or integer strings for these fields. For example, the validator accepts `24000` and `"24000"`. It rejects missing values, booleans, and floats such as `24000.0` and `24000.5`.

For the run harness, the same integer rule applies to `total_simulations` and each simulation's `chunk_ms`, `sample_rate_hz`, and `max_turns` when present. In `results.csv`, use an integer for `turn_index`. A failure before the first turn uses `0`.

## Choose a test

| Runner | What you send | What to check |
| --- | --- | --- |
| [Crawl](crawl_harness/README.md) | A Realtime caller reads a line of text for each case. A second session receives the resulting speech. | Did the assistant choose the correct tool and arguments? |
| [Walk](walk_harness/README.md) | A saved 8 kHz G.711 μ-law WAV plays once per case. | How does a prompt change affect identical audio? |
| [Run](run_harness/README.md) | Two Realtime sessions simulate a call. The assistant receives mock tool results. A text model grades the dialogue. | Did the agent use the result and resolve the request? |

The caller and assistant default to `gpt-realtime-2.1`. The multi-turn example uses `gpt-6.3-astra` as the judge. Optional transcription helpers in [shared/graders.py](shared/graders.py) use `gpt-transcribe`. They make separate paid requests when you call them.

Start with `--max-examples 1`. Setting it to zero or omitting it selects the whole dataset, including every enabled simulation for the run harness. Use `--data-csv` for a trusted custom dataset. Each ID must be unique and safe to use as a filename. Pass `--results-dir` to change the output root or `--run-name` to choose a new directory name. Reusing an existing run directory fails before any API call.

## Inspect a run

Use only trusted local results in the viewer.

- Open `summary.json` for totals and metrics. Use `results.csv` to find the exact row that failed. Check `failure_stage` and `error_type`. A failed row makes the command exit with a nonzero status. A low grade by itself does not.
- Check `events/` and `audio/` to compare what the model received and returned. A tool-only response can have no output recording. Walk reads its input recording from the dataset. The run harness also writes transcripts under `conversations/`.

### Interpret tool-call scores

In `results.csv`, `tool_call_correctness` checks the tool names and how often each tool ran. Order doesn't matter. If you expect one lookup and the assistant tries twice, this score is zero. The separate `tool_call_arg_correctness` score is one if either lookup has the expected arguments. In that case, `pred_tool_call_arg` shows the arguments from the first matching lookup. If neither lookup matches, it shows the arguments from the first attempt.

For custom datasets, leave the expected arguments blank to accept any valid argument object. Otherwise, supply a JSON object. Each expected key must be present, even if its value is `null`. Extra keys and trailing array items are allowed. Array order matters.

The grader normalizes case and punctuation in text. For example, the order ID `"12-34"` matches the string `"1234"`. When one value is a number, the other must represent the same JSON number. The number `1234` matches `"1234"` and fails against `"12-34"`. Booleans, nulls, objects and arrays keep their JSON types.

## Test and visualize locally

Use Make and uv to install the development group and run the same Ruff, ty, and pytest checks as CI. The Makefile uses `uv run --locked --group dev` for these tools.

```bash
make install
make lint typecheck test
```

To plot a saved run without another API call, pass its directory to `uv run --locked --group dev python plot_eval_results.py --run-dir`. For plots during a new run, replace `--no-dev` with `--group dev` in the replay command. Use `--skip-plots` to skip rendering even when the plotting tools are installed.

Start the [local results viewer](results_viewer/README.md) with `make streamlit`. Open the local URL it prints. Compare scores across runs, then inspect individual conversations. Stop the viewer with Ctrl+C. The viewer reads saved files without calling the models.

Run `uv sync --locked --no-dev` to return to the runtime dependencies when you're done. This removes other packages from the project environment, including the development tools.
