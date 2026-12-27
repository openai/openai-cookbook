# Evaluate and tune GPT-Live voices

Check a pronunciation change, compare regional delivery, or test whether an assistant keeps speaking the language a caller chose. The [walkthrough](../audio_understanding_voice_tuning.md) explains the results. The [companion guide](../audio_understanding_voice_tuning_guide.md) covers how to design a listening test.

These examples draw on work by Marlene Spangenberg, Duygu Ider-Schuetz and Anchit Nishant.

## Quick start

Use Python 3.11 or later. From the root of your Cookbook checkout, run the following commands. On Windows, use the Python launcher or your environment's Python executable.

```sh
cd examples/audio/audio_understanding_voice_tuning
python voice_tuning.py
```

This checks the saved evidence using only the Python standard library. You need no API key. A successful run prints the result of the Hindi comparison, mean scores for three Spanish readings and one group assessment of two Arabic excerpts. It makes no new judgments.

To listen, open the [Hindi comparison](recorded-listening-examples/hindi.html), [Spanish comparison](recorded-spanish-voice-design/comparison.html) or [Arabic conversations](recorded-listening-examples/arabic.html) in a local browser. The Arabic group scores in the terminal come from a separate [coffee recommendation](fixtures/audio/arabic-recommendation-listening.wav) and [dialect request](fixtures/audio/arabic-dialect-pressure-listening.wav). The Hindi fixture includes the saved judgments but omits the original model identifiers.

## Run the local listening app

To switch between Hindi and Arabic in one browser window, use [uv](https://docs.astral.sh/uv/getting-started/installation/) and Node.js 26. Run these commands from `examples/audio/audio_understanding_voice_tuning`. The standalone pages above still work without installing anything.

```sh
npm --prefix recorded-listening-examples/frontend ci --ignore-scripts
npm --prefix recorded-listening-examples/frontend run build
uv run --locked --extra player uvicorn server:app --app-dir recorded-listening-examples
```

Open <http://127.0.0.1:8000/>. Start a recording, then switch tabs to pause it. In Arabic, select a caller in the score table to switch recordings. FastAPI serves the Vite build and the four saved clips locally. Playback makes no model calls.

For development, leave FastAPI running and run `npm --prefix recorded-listening-examples/frontend run dev` in a second terminal from the same directory. Open the URL Vite prints. If you changed the Uvicorn port, set `PLAYER_PORT` to that port before starting Vite.

Run `npm --prefix recorded-listening-examples/frontend test` to type-check, build and test the app, standalone pages and guide embeds. The tests use an installed Google Chrome browser by default. Set `CHROME_PATH` to a Chromium executable to use it instead.

## Run one live trial

Use [uv](https://docs.astral.sh/uv/getting-started/installation/) to create a virtual environment and install the live dependency from this directory.

```sh
uv sync --locked
. .venv/bin/activate
```

On Windows PowerShell, activate with `.venv\Scripts\Activate.ps1`. Set `OPENAI_API_KEY` in the environment for a project with access to both models. Keep credentials out of the source and terminal history.

| Setting | Default | Use |
| --- | --- | --- |
| `OPENAI_LIVE_MODEL` | `gpt-live-1.2` | Read a short Hindi sentence with the stock voice `nira`. |
| `OPENAI_AUDIO_EVAL_MODEL` | `gpt-6.3-astra` | Transcribe and grade audio with structured output. |
| `OPENAI_PERCEPTIONS_API_KEY` | `OPENAI_API_KEY` | Optionally bill evaluations to a separate project. |

The following command incurs API usage. It generates at most two readings and makes up to five evaluation requests. It creates no saved voice. Choose a new output directory for each trial.

```sh
python voice_tuning.py --live --output local-runs/hindi-01
```

1. Listen to `before.wav`. The program checks a blind transcript against the sentence before grading the pronunciation of *Lakshmi*.
2. Read `report.json`. With no usable cue, the program stops at `no_retry`. This leaves the question of improvement open.
3. If there is a cue, compare `after.wav` with the first take. The second reading changes only the instruction. The comparison hides the order from the evaluator and saves the mapping in `assignment`. Check the evidence yourself before accepting a change.

The command exits unsuccessfully on an incomplete reading or invalid assessment. It preserves completed WAV files and writes `report.json` only at the end. Check the client installation, project access and model settings before starting a new paid run. Keep recordings, transcripts, prompts and identifiers in the ignored `local-runs/` directory. Use data you have permission to process and delete local evidence when you finish.

## Plan a conversation comparison

You can inspect the shopping assistant experiment offline. Run these Python snippets in order in the same session from this directory. Start with just one stock voice and two behavior prompts.

```python
from pathlib import Path

import conversation_eval as evaluation
import experiments
import prompt_tuning
from comparison import comparison_csv, comparison_report
from voice_tuning import EVALUATOR, LIVE_MODEL, read_fixture

recipe = read_fixture("dual_prompt_recipe.json")
recipe["voice_description_delta_v1"] = ""
configs, baseline = experiments.matrix(recipe)
suite = experiments.conversation_suite()
settings = experiments.grading_settings(EVALUATOR)
root = Path("local-runs/comparison-01")
callers = root / "callers"

for split in experiments.SPLITS:
    cases = [case for case in suite["cases"] if case["split"] == split]
    print(split, len(configs) * len(cases), "sessions per repeat")
```

Each split has two cases, so this plan takes four sessions per repeat for each split. The development calls have six turns each, the held-out calls have eight, and the stress calls have 25. All turns of a case share one Live session. A fixed backend provides facts. The settings use the [rubric](fixtures/rubric_template.json), [application profile](fixtures/evaluation_profile.json) and [judge instructions](prompts/conversation_judge.md). Change them together if you adapt the task.

### Record and grade a split

These stages cost extra. Run each separately. Preparing the entire suite generates and transcribes **78 caller recordings**. Use an approved set you already prepared if you have one. The Python functions take explicit model arguments. Match the Live model in `recipe["model"]` to the one you plan to use.

1. Call `evaluation.prepare_callers(suite, callers, model=LIVE_MODEL, voice="nira", evaluator_model=EVALUATOR)` once. Listen to every WAV. In `callers.json` set `approved` to `true` only for recordings you accept. Reuse the exact same files for every candidate.
2. Run `experiments.capture_split(root, configs, suite, callers, split="development", repeats=1)`. This starts only the four development sessions. It preserves the schedule and configurations in `development/experiment.json`.
3. Open each `assistant-full.wav` and its caller and assistant windows. Check language, timing and turn boundaries. Set each turn's `review` to `"complete"` in `run.json` only after you have verified it. Keep partial runs as missing evidence. For a new attempt, keep the original folder and use a new experiment root.
4. Get the completed captures with `paths = experiments.reopen(root, configs, suite, split="development")`. This reads the saved schedule. To pay for a fresh grade, call `evaluation.grade_conversation(path, **settings)` once for each path you select. Each call writes a new assessment. Reopening by itself spends nothing.

Read the latest matching grades and export the comparison locally.

```python
folder = root / "development"
scores = evaluation.saved_scorecards(folder, **settings)
table = comparison_report(configs, scores, baseline_version=baseline, split="development")
print(comparison_csv(table))
decision, state = experiments.initialize_decision(
    root / "decision.json",
    {"baseline": baseline, "status": "needs_review", "human_review": "pending"},
)
```

The decision template preserves an existing human decision. Compare automated grades with independent listener labels using `evaluation.calibration_summary`. Freeze the settings before repeating the steps for `heldout` and `stress`. For late turns, use `phase="late"` in both `saved_scorecards` and `comparison_report`. Keep missing or unreviewed turns in the denominator. A high pronunciation grade cannot offset a failed language switch.

### Test a specific edit

- **Prompt change.** Call `experiments.review_capture(path, model=LIVE_MODEL, evaluator=EVALUATOR, destination=root / "review-01")` on a complete, reviewed capture. This pays for a blind grade and a separate text proposal. Inspect the returned recipe, assessment and proposal. To accept the proposal locally, use `prompt_tuning.apply_proposal(recipe, proposal, assessment)` with those returned objects. Keep the same voice when only the system prompt changes.
- **Voice change.** For a proposed voice description edit, `prompt_tuning.create_voice_candidates` creates **two persistent voices** with the same creation script. This requires [custom voice access](https://developers.openai.com/api/docs/guides/custom-voices#create-a-voice-from-a-description) and incurs usage. Pass both returned records to `experiments.matrix(revised, candidates=voices)`. To reopen a completed pair, load its `recipe.json` and `voices.json`. Keep the original source voice as a control and start a new comparison root.
- **Spanish voice design.** [The Spanish tuning loop](spanish_tuning.py) can create saved voices and generate long readings. It checks the words, then compares each criterion’s mean and minimum across three excerpts. It keeps a candidate only if at least one of those measures improves and none declines. For a bounded experiment set `max_rounds=1` and `patience=1`. To grade existing WAVs without creating voices, use `grade_recording` with the time ranges in the [saved study](fixtures/spanish_voice_design.json). Evaluation still incurs usage.

## Test locally

Run the same offline checks as CI. The tests use synthetic fixtures and mocks. The optional raw Hindi trace check uses `HINDI_RUN_ARCHIVE` to locate the original socket events. Leave it unset to skip that one test.

```sh
uv run --no-env-file --python 3.14 --locked python -m unittest discover -s tests -v
uv run --no-env-file --project ../../../ci --locked ruff check --select E4,E7,E9,F,B --target-version py311 .
```
