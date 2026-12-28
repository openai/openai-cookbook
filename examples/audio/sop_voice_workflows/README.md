# Voice agents that follow an SOP

Try the [two workflows from the Cookbook](../../../articles/sop_to_voice_agent_builder.md). Blossom Store handles a damaged delivery. An interviewer records a start day and shift in a local applicant tracking system (ATS). In both cases the voice model can propose an action. The application decides what to save.

## Run a replacement offline

Start in the root of your Cookbook clone with [uv](https://docs.astral.sh/uv/getting-started/installation/) and Python 3.12. The scripted run needs no packages, API key, or microphone.

```sh
cd examples/audio/sop_voice_workflows
uv venv --python 3.12
. .venv/bin/activate
export PYTHONPATH="$PWD"
python -m delivery.runner --reference --out runs/blossom-reference
```

Look for `"pass": true`. Open `runs/blossom-reference/reference.json`. The customer asks about an order, reports a broken lamp, and accepts a replacement. The store should create exactly one replacement with receipt `RP001`. Check the [store procedure](delivery/SOP.md), [voice prompt](delivery/live_prompt.txt), [backend prompt](delivery/backend_prompt.txt), and [five tools](delivery/tools.json) to see what controls that decision.

## Prepare for a live run

Stay in the same directory. You can inspect both configurations without installing packages or setting an API key.

```sh
python -m delivery_voice --describe
python -m interview_app --describe
```

Look for the opening question and the two Decisions checks in the interview output. Before you start a voice call or run a live text case, install the dependencies.

```sh
uv sync --locked
```

For paid runs, set `OPENAI_API_KEY` in the environment. Both voice apps use `gpt-live-1.2`. Blossom uses `gpt-6.1-terra` for store decisions and a separate consent check. The interviewer uses `gpt-6-luna` to interpret answers. For text cases with credit offers, `gpt-6.2-sol` grades the wording after the run. The recordings and [benchmark](delivery/REPORT.md) document earlier runs.

Use synthetic orders and availability. Voice runs send audio to OpenAI. Keep the output directory private because it can contain recordings, transcripts, model requests, and local state. Choose a new directory for each run and delete it when you finish reviewing it.

## Test the backend with text

The `--live` flag enables paid requests. Choose one case with `--ids`. Omitting `--ids` runs the entire file.

If you bring a case file, give each case a unique ID, ignoring case. Start with an ASCII letter or digit and use up to 128 ASCII letters, digits, underscores, or hyphens. Pass each model once and use `--repeats` for multiple trials.

```sh
python -m delivery.runner --live --ids status_to_damage --out runs/blossom-terra
```

Check `grade.pass`, `events`, and `effects` in `runs/blossom-terra/status_to_damage__gpt-6.1-terra__1.json`. Compare the proposed tool calls with the store receipts. The model can make different choices on each run.

## Try voice without a microphone

Supply your own synthetic caller recordings as uncompressed mono PCM16 WAV files at 24 kHz. The following commands make paid calls. They pace the audio and send silence after the last frame until the call ends. The time limit applies to the conversation. Setup and shutdown take additional time.

```sh
python -m delivery_voice --input-wav lamp.wav --duration 35 --output runs/lamp
python -m interview_app --input-wav monday.wav --duration 45 --output runs/monday
```

- For `lamp.wav`, ask for a replacement for a desk lamp with a cracked base. Check `runs/lamp/final-state.json` for the lookup and offer. Without an acceptance, `store.effects` should stay empty.
- For `monday.wav`, leave room for the opening question, then say “I could work either shift on Monday.” Check `runs/monday/final-state.json` for both answers. The interview needs a separate confirmation after the summary to finish. A fixed recording can miss that cue if the timing changes.

For either call, check `receipt.json` for session completion and listen to `output.wav`. A closed session alone tells you nothing about whether the procedure succeeded.

## Try a microphone

Use headphones. On Ubuntu, install `libportaudio2`. On macOS, run `brew install portaudio` if the default device fails to open. Each command starts a paid call. Press Ctrl-C to end it.

```sh
python -m delivery_voice --mic --output runs/blossom-mic
python -m interview_app --mic --output runs/interview-01
```

For Blossom, report the damaged lamp, wait for an offer, and accept it. Check that the store created one replacement. For the interview, give your fictional day and shift, listen to the summary, then confirm it if correct. Compare `tool-executions.json` with the final record. The [controller](interview_app/live.py) can start work from a handoff, a [Decisions trigger](interview_app/meaning.py), or a timeout. A late handoff can reuse work already in progress.

## Inspect the recorded calls

Open a timeline from your local clone and select a timestamp to hear the corresponding [WebM recording](recordings/). Expand an event for a short summary. The [article](../../../articles/sop_to_voice_agent_builder.md) also shows the arguments and results for the broken-lamp call.

- [Broken lamp](recordings/broken-lamp.html) shows a tracking request that becomes a damage report.
- [Monday interview](recordings/interview-multi-answer.html) shows one reply answering two questions.
- [Tuesday interview](recordings/interview-handoff.html) shows the app starting interpretation from a Decisions signal while the test delays delivery of the handoff.

The [conditional interview notes](recordings/interview-conditional-clarification.json) give the original MP3 checksum. The published [WebM](recordings/interview-conditional-clarification.webm) is a conversion. For full voice evaluations, see the [GPT-Live evaluation guide](https://developers.openai.com/cookbook/examples/audio/voice_agent_evaluation).

## Run the offline checks

```sh
uv sync --locked --group dev
ruff check --select E4,E7,E9,F,UP --target-version py312 .
python -m pytest -q
```
