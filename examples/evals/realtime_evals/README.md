# Realtime Eval Guide

A support agent answers quickly and sounds confident. Did it check the right order? To find out, replay a call with a known order ID, inspect the tool arguments, and listen to the reply. Each step catches a different kind of failure.

The [Python example](https://github.com/openai/openai-cookbook/tree/main/examples/evals/realtime_evals) includes three ways to test a [voice agent](https://developers.openai.com/api/docs/guides/voice-agents). Start with a recording, change the caller's words, then try a conversation that depends on a tool result. You can run all three from a terminal.

![A checklist, a timer, and a chart represent the checks for a voice evaluation.](../../../images/realtime_eval_page_01_image_01.png)

## Replay your first call

Use Python 3.12 or later and [uv](https://docs.astral.sh/uv/). From the root of your Cookbook checkout, validate the bundled synthetic phone recordings locally. This step requires no API key.

```bash
cd examples/evals/realtime_evals
uv sync --locked --no-dev
uv run --locked --no-dev python shared/scripts/validate_eval_input.py --harness walk
```

The first caller asks for the status of order `A12345`. Before you run the live example, set `OPENAI_API_KEY` in your environment for a project with access to `gpt-realtime-2.1`. The next command sends one recording, the support prompt, and tool definitions to the Realtime API. It incurs charges. The voices are AI-generated. The example has no connection to an order system.

Keep the run directory private. It can contain audio, transcripts, tool arguments, and event logs. Delete it after review. Use only recordings and data you have permission to send and store.

```bash
uv run --locked --no-dev python walk_harness/run_realtime_evals.py --live --max-examples 1
```

Open `results.csv` in the directory the command prints. Read the row for `cs_001` in this order.

1. Check `status`. If it says `failed`, use `failure_stage` to diagnose the run before interpreting the grade.
2. Compare `pred_tool_call` with `get_order_status`. Then check that `pred_tool_call_arg` contains the right `order_id`.
3. If the model calls the right tool with the right argument, expect `grade` to be `1`. A tool call can end this turn without a spoken reply. Use the multi-turn simulation below to test what the agent says after receiving the result.

## Find the first point of failure

In a [Realtime conversation](https://developers.openai.com/api/docs/guides/realtime-conversations), the assistant can respond to audio directly. The client also controls when to send audio, how to detect a turn boundary, and what to do when the model requests a tool. A wrong answer can start at any of those steps.

![A text request and response compared with a voice session that processes audio, turn detection, and conversation state.](../../../images/realtime_eval_page_02_image_01.png)

Keep the expected action and the quality of delivery separate. For an order lookup, check the tool name and ID first. Then listen for a long pause, a clipped reply, or an incorrect spoken number. An accurate transcript can hide a long silence. A transcription error can make a correct call look wrong.

![A transcript alone cannot establish whether the assistant understood the recording.](../../../images/realtime_eval_page_03_image_01.png)

If the expected and predicted IDs disagree, listen to the saved input. Check that it contains the full number and that the client sent the last chunk before committing the turn. Inspect the function call in the event log. Compare its arguments with what you heard. Only change the prompt once you know which part failed.

## Choose what to vary

**Audio quality.** A voice model can read the same line differently on successive calls. Save and reuse a recording when comparing two prompts. To study noise or compression, hold the words and prompt fixed and vary the recording. The bundled phone clips are synthetic. Test on authorized recordings from your target devices before drawing conclusions about real callers.

![A progression from speech generated from text to microphone audio, simulated degradation, and production recordings.](../../../images/realtime_eval_page_04_image_01.png)

**Conversation length.** A single request can test routing. A refund that requires confirmation needs a sequence of turns. Live testing with people can reveal interruptions, overlapping speech, and frustration that a scripted caller misses.

![Interaction types range from a single request through scripted and simulated conversations to calls with people.](../../../images/realtime_eval_page_04_image_02.png)

These choices are independent. For example, start a multi-turn test with clean synthetic speech to isolate a tool workflow. Use one noisy recording to investigate a single missed digit.

![Combining audio fidelity and conversation complexity gives four ways to isolate a failure.](../../../images/realtime_eval_page_05_image_01.png)

| Test | What stays fixed | What you learn |
| --- | --- | --- |
| [Crawl](https://github.com/openai/openai-cookbook/tree/main/examples/evals/realtime_evals/crawl_harness) | A line of text and an expected action | Whether the agent routes a spoken request correctly |
| [Walk](https://github.com/openai/openai-cookbook/tree/main/examples/evals/realtime_evals/walk_harness) | The bytes of the caller's saved recording | Whether a prompt or model change helps on the same input |
| [Run](https://github.com/openai/openai-cookbook/tree/main/examples/evals/realtime_evals/run_harness) | A caller goal, mock tools, and a grading rubric | Whether the agent uses a tool result and completes the task |

![Three test designs pair a scripted request, a recorded turn, or a simulated dialogue with a different goal.](../../../images/realtime_eval_page_05_image_02.png)

## Build a small benchmark

Start with 10 to 50 reviewed cases. Include common requests and uncommon mistakes that would be costly. Give each case a stable ID. For every request record the allowed action, required arguments, and what the agent should do if a detail is missing.

| Caller request | Expected behavior | Check |
| --- | --- | --- |
| “Where is order A12345?” | Look up that order. | Compare the tool name and order ID. |
| “Where is my order?” | Ask for the ID. | Check for no tool call, then listen for the clarification. |
| “Actually, I meant B67890.” | Use the corrected ID. | Inspect the sequence of calls across turns. |

Tag cases by intent, language, and audio conditions. Report the count and pass rate for each group. A high overall score can hide failures on noisy calls. The scores in this illustration show how to group results.

![An illustrative scorecard splits tool-call results by intent, language, and background noise.](../../../images/realtime_eval_page_07_image_01.png)

Keep a small set of reviewed examples unchanged when comparing versions. Save the model IDs, prompt, tools, simulator instructions, test inputs, and grading criteria with each experiment. Repeat close comparisons to see how often the same case changes outcome.

![A stable set of offline examples gives a team a shared benchmark.](../../../images/realtime_eval_page_07_image_02.png)

When you find a production failure, write down what went wrong and the expected action. Reproduce it with fictional details wherever possible. Add the smallest case that still reproduces the problem, confirm the fix against it, and check for regressions elsewhere.

![A feedback loop adds representative failures to the offline set and checks improvements in production.](../../../images/realtime_eval_page_08_image_01.png)

## Match the grader to the question

- **Code** can check a tool name, an order ID, or whether the agent called any tool. Inspect the complete trace for duplicate calls and unexpected arguments. The sample checks the set of tool names and the required arguments. A passing grade alone cannot rule out a duplicate action.
- **A model** can compare the reply against a rubric such as “State the delivery estimate the lookup returned.” Check a sample of passes and failures with a human reviewer before trusting an automated score.
- **A listener** can judge pronunciation, interruptions, and whether the answer is easy to follow. Compare the audio with event timing to separate a pause in speech from a delay in the application.

![Examples of checks that suit deterministic code, a model rubric, or listening and timing analysis.](../../../images/realtime_eval_page_09_image_01.png)

## Run a controlled comparison

Stay in `examples/evals/realtime_evals`. Both commands below make additional paid calls. Each limits the run to one case.

### Change the caller's wording

```bash
uv run --locked --no-dev python crawl_harness/run_realtime_evals.py --live --max-examples 1
```

The caller model reads `user_text` aloud. The client streams that audio to the assistant, commits the turn, and requests a response. The tool checks use the expected values in the CSV. Listen to the generated input before attributing a failed check to the assistant.

![A script becomes speech, the client streams and commits the audio, then it collects and grades the response.](../../../images/realtime_eval_page_10_image_01.png)

### Compare the same recording

Return to the walk command at the start of the guide. Change just one thing, such as an instruction about asking for missing IDs. Pass your edited prompt with `--system-prompt-file` and compare the same case IDs in the two result files.

![A saved recording passes through the same streaming, commit, and response steps on each replay.](../../../images/realtime_eval_page_10_image_02.png)

The single-turn tests use explicit audio commits with automatic turn detection disabled. They use 20 ms chunks by default. Add `--real-time` to pace the uploads. The response timer starts when the client requests a response. For the delay a caller experiences, measure from the end of speech to audible playback in your application. Include turn detection, the network, and the playback buffer.

### Follow a tool result through a conversation

```bash
uv run --locked --no-dev python run_harness/run_realtime_evals.py --live --max-examples 1 --max-turns 3
```

The first simulation uses a different fictional order, `ORD-1001`. Two Realtime sessions play the caller and the assistant. The local mock supplies an order status and delivery estimate. The harness uses `gpt-6.3-astra` to grade the response and the conversation. The simulator can finish early.

![A simulated caller reacts to the assistant's reply until the conversation ends or reaches the turn limit.](../../../images/realtime_eval_page_11_image_01.png)

Compare the spoken reply with the mock result. Check `goal_completion_grade` on the last row and read its rationale. If the agent claims a refund that the tool never issued, add a case with a rejected refund and check what it promises the caller. For a payment or another sensitive action, review the full sequence and enforce authorization in the application.

The [setup and testing instructions](#check-the-data-offline) cover custom datasets, local tests, and the optional results viewer.

## Check the data offline

Use Python 3.12 or later and [uv](https://docs.astral.sh/uv/). Start in this directory (`examples/evals/realtime_evals`). Run `uv sync --locked --no-dev` to install the CLI and validators. The viewer, plots and test tools are in the optional `dev` group.

```bash
uv run --locked --no-dev python main.py
```

This checks the three bundled datasets and all 11 phone recordings without an API key or FFmpeg. To check one dataset, use `uv run --locked --no-dev python shared/scripts/validate_eval_input.py --harness walk`. Substitute `crawl` or `run` to select another runner.

## Replay one recording

Replaying a recording makes a paid Realtime API call. Set `OPENAI_API_KEY` in your environment for a project with access to `gpt-realtime-2.1`. Every runner requires `--live` to send data. Use the bundled fictional cases or data you have permission to send and record. The voices in this example are AI-generated. The support tools have no connection to a real order system.

Keep the generated run directory private. Delete it after you review the recordings, traces, and grades. Leave the original recordings under `walk_harness/data/` in place.

See [Replay your first call](#replay-your-first-call) for the command.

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
