# Evaluate and tune GPT-Live voices

Check a pronunciation change, compare regional delivery, or test whether an assistant keeps speaking the language a caller chose. The [walkthrough](../audio_understanding_voice_tuning.md) explains the results. The [companion guide](../audio_understanding_voice_tuning_guide.md) covers how to design a listening test.

These examples draw on work by Marlene Spangenberg, Duygu Ider-Schuetz and Anchit Nishant.

## Quick start

**Listen offline.** Open one of these files in your browser from a local copy of `examples/audio/audio_understanding_voice_tuning`. Keep the directory intact so the pages can load `fixtures/audio/`. You can listen without Python, Node.js, a server or an API key.

- [Hindi pronunciation](recorded-listening-examples/hindi.html) — `recorded-listening-examples/hindi.html`
- [Spanish regional pronunciation](recorded-spanish-voice-design/comparison.html) — `recorded-spanish-voice-design/comparison.html`
- [Arabic conversations](recorded-listening-examples/arabic.html) — `recorded-listening-examples/arabic.html`

**Check the saved results.** With Python 3.11 or later, run the following commands from the root of your Cookbook checkout. On Windows, use the Python launcher or your environment's Python executable.

```sh
cd examples/audio/audio_understanding_voice_tuning
python voice_tuning.py
```

The command uses only the Python standard library to verify the saved evidence and print the original judgments. It makes no API calls. It reports `improved` for the two Hindi readings and mean scores for each of the three Spanish readings. The Hindi fixture omits the original model identifiers.

The terminal shows one set of Arabic scores for a [coffee recommendation](fixtures/audio/arabic-recommendation-listening.wav) and a [dialect request](fixtures/audio/arabic-dialect-pressure-listening.wav). The Arabic player compares two separate five-turn calls.

## Run the local listening app

To switch between Hindi and Arabic in one window, install [uv](https://docs.astral.sh/uv/getting-started/installation/) and Node.js 26 with npm. From `examples/audio/audio_understanding_voice_tuning`, build the frontend with Vite and start FastAPI. The app serves the four saved clips locally and makes no model calls.

```sh
npm --prefix recorded-listening-examples/frontend ci --ignore-scripts
npm --prefix recorded-listening-examples/frontend run build
uv run --locked --extra player uvicorn server:app --app-dir recorded-listening-examples
```

1. Open <http://127.0.0.1:8000/> and play **First reading**. Select **With pronunciation cue** to pause the first clip, then press play to hear the second.
2. Select **Arabic** at the top of the page. Choose **Egyptian caller** or **Levantine caller** in the score table to switch recordings.

For development, leave FastAPI running. Open a second terminal in the same directory and run the following command.

```sh
npm --prefix recorded-listening-examples/frontend run dev
```

Open the URL Vite prints. Vite forwards audio requests to FastAPI on port 8000. If you start Uvicorn with a different `--port`, set `PLAYER_PORT` to the same number before starting Vite. Rebuild the frontend to see your edits at the FastAPI URL.

Press Ctrl+C in each server terminal when you finish.

## Run one live trial

You can run this trial independently of the listening app. From `examples/audio/audio_understanding_voice_tuning`, use [uv](https://docs.astral.sh/uv/getting-started/installation/) to install the Live client in a virtual environment.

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

Preview the shopping assistant experiment offline in a Python session from the example directory. This snippet plans two behavior prompts with the same stock voice. It creates no recordings. If you plan to record calls, complete the [live trial setup](#run-one-live-trial) before starting the Python session. You can skip the Hindi trial.

```python
from pathlib import Path

import conversation_eval as evaluation
import experiments
import prompt_tuning
from comparison import comparison_csv, comparison_report
from voice_tuning import EVALUATOR, LIVE_MODEL, read_fixture

recipe = read_fixture("dual_prompt_recipe.json")
recipe["model"] = LIVE_MODEL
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

These stages cost extra. Run each separately. Preparing the entire suite generates and transcribes **78 caller recordings**. Use an approved set you already prepared if you have one. The conversation functions take model names as arguments. To override either default, assign `LIVE_MODEL` or `EVALUATOR` after the imports and before building the recipe and grading settings.

1. Call `evaluation.prepare_callers(suite, callers, model=LIVE_MODEL, voice="nira", evaluator_model=EVALUATOR)` once. Listen to every WAV. In `local-runs/comparison-01/callers/callers.json`, set `approved` to `true` only for recordings you accept. Reuse the exact same files for every candidate.
2. Run `experiments.capture_split(root, configs, suite, callers, split="development", repeats=1)`. This starts only the four development sessions. It saves the schedule and configurations in `local-runs/comparison-01/development/experiment.json`.
3. Open each `assistant-full.wav` and its caller and assistant windows. Check language, timing and turn boundaries. Set each turn's `review` to `"complete"` in `run.json` only after you have verified it. Keep partial runs as missing evidence. For a new attempt, keep the original folder and use a new experiment root.
4. Get the completed captures with `paths = experiments.reopen(root, configs, suite, split="development")`. This reads the saved schedule. To pay for a fresh grade, call `evaluation.grade_conversation(path, **settings)` once for each path you select. Each call writes a new assessment. Reopening by itself spends nothing.

Once the schedule exists, run this snippet in the same Python session to read the latest matching grades, print the comparison as CSV and initialize the decision file.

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

- **Prompt change.** Choose a complete, reviewed capture from `paths` and assign it to `path`. Run `recipe, assessment, proposal = experiments.review_capture(path, model=LIVE_MODEL, evaluator=EVALUATOR, destination=root / "review-01")`. This pays for a blind grade and a separate text proposal. Inspect the returned recipe, assessment and proposal. To accept the proposal locally, run `revised = prompt_tuning.apply_proposal(recipe, proposal, assessment)`. Keep the same voice when only the system prompt changes.
- **Voice change.** If the accepted proposal changes the voice description, `voices = prompt_tuning.create_voice_candidates(revised, root / "voices-01")` creates **two persistent voices** with the same creation script. This requires [custom voice access](https://developers.openai.com/api/docs/guides/custom-voices#create-a-voice-from-a-description) and incurs usage. Pass both returned records to `experiments.matrix(revised, candidates=voices)`. To reopen a completed pair, load its `recipe.json` and `voices.json`. Keep the original source voice as a control and start a new comparison root.
- **Spanish voice design.** [The Spanish tuning loop](spanish_tuning.py) can create saved voices and generate long readings. It checks the words, then compares each criterion’s mean and minimum across three excerpts. It keeps a candidate only if at least one of those measures improves and none declines. For a bounded experiment set `max_rounds=1` and `patience=1`. To grade existing WAVs without creating voices, use `grade_recording` with the time ranges in the [saved study](fixtures/spanish_voice_design.json). Evaluation still incurs usage.

## Test locally

Run these checks from `examples/audio/audio_understanding_voice_tuning`. After [installing the frontend dependencies](#run-the-local-listening-app), run the following command to type-check and build the app, then test it alongside the standalone pages and guide embeds. The tests start their own local server and use an installed Google Chrome browser. Set `CHROME_PATH` to a Chromium executable to use it instead.

```sh
npm --prefix recorded-listening-examples/frontend test
```

Run the Python checks separately with uv. The tests use synthetic fixtures and mocks. The optional raw Hindi trace check uses `HINDI_RUN_ARCHIVE` to locate the original socket events. Leave it unset to skip that one test.

```sh
uv run --no-env-file --python 3.14 --isolated --locked python -m unittest discover -s tests -v
uv run --no-env-file --project ../../../ci --locked ruff check --select E4,E7,E9,F,B --target-version py311 .
```
