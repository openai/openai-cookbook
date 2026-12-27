# Evaluate and tune GPT-Live voices

Check a pronunciation change, compare regional delivery, or test whether an assistant keeps speaking the language a caller chose. The [walkthrough](../audio_understanding_voice_tuning.md) explains the results. The [companion guide](../audio_understanding_voice_tuning_guide.md) covers how to design a listening test.

These examples draw on work by Marlene Spangenberg, Duygu Ider-Schuetz and Anchit Nishant.

## Quick start

To listen to the saved recordings, open one of these files in your browser from a local copy of `examples/audio/audio_understanding_voice_tuning`. Keep the directory intact so the pages can load `fixtures/audio/`. You can listen offline without installing anything or setting an API key.

- [Hindi pronunciation](recorded-listening-examples/hindi.html) — `recorded-listening-examples/hindi.html`
- [Spanish regional pronunciation](recorded-spanish-voice-design/comparison.html) — `recorded-spanish-voice-design/comparison.html`
- [Arabic conversations](recorded-listening-examples/arabic.html) — `recorded-listening-examples/arabic.html`

You can also [switch between Hindi and Arabic in one window](#run-the-local-listening-app) with Vite. The browser plays the bundled recordings. Python runs separately in a terminal to [check saved results](#check-the-saved-results) or [run a paid trial](#run-one-live-trial). New trials save files locally and leave the player unchanged.

## Run the local listening app

Use Node.js 26 with npm. The player needs no Python, uv or API key. From the root of your Cookbook checkout, run the following commands.

```sh
cd examples/audio/audio_understanding_voice_tuning/recorded-listening-examples/frontend
npm ci --ignore-scripts
npm run dev
```

1. Open the **Local** URL Vite prints, usually <http://127.0.0.1:5173/>.
2. On **Hindi**, play **First reading**. Select **With pronunciation cue**. The first clip should pause. Press play to hear the second reading.
3. Select **Arabic**. Click **Egyptian caller** or **Levantine caller** in the score table. The selected column and recording should change together.
4. Press Ctrl+C in the terminal to stop Vite. You can [run the browser tests](#test-locally) from the same directory.

## Check the saved results

Open a terminal at the root of your Cookbook checkout. Use Python 3.11 or later. If your Python command is `python3` or `py`, use it in place of `python`.

```sh
cd examples/audio/audio_understanding_voice_tuning
python voice_tuning.py
```

The script uses only the Python standard library. It checks the recordings against the saved evidence and prints the original judgments without making API calls. Look for `Hindi | improved | 2 verified recordings` and mean scores for three Spanish readings. The Hindi fixture omits the original model identifiers.

The terminal shows one set of Arabic scores for a [coffee recommendation](fixtures/audio/arabic-recommendation-listening.wav) and a [dialect request](fixtures/audio/arabic-dialect-pressure-listening.wav). The Arabic player compares two separate five-turn calls.

## Run one live trial

This optional Hindi trial **incurs API charges**. Run it from `examples/audio/audio_understanding_voice_tuning`. Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and set `OPENAI_API_KEY` in your environment for a project with access to both models. Keep credentials out of the source and terminal history. The `uv run` command installs the locked dependencies automatically.

| Setting | Default | Use |
| --- | --- | --- |
| `OPENAI_LIVE_MODEL` | `gpt-live-1.2` | Read a short Hindi sentence with the stock voice `nira`. |
| `OPENAI_AUDIO_EVAL_MODEL` | `gpt-6.3-astra` | Transcribe and grade audio with structured output. |
| `OPENAI_PERCEPTIONS_API_KEY` | `OPENAI_API_KEY` | Optionally bill evaluations to a separate project. |

Choose a new output directory for each trial. This command generates at most two readings and makes up to five evaluation requests. It creates no saved voice.

```sh
uv run --locked python voice_tuning.py --live --output local-runs/hindi-01
```

1. Open `local-runs/hindi-01/` and listen to `before.wav`. The program checks a blind transcript against the sentence before grading the pronunciation of *Lakshmi*.
2. Read `report.json`. With no usable cue, the program stops at `no_retry`. This leaves the question of improvement open.
3. If there is a cue, compare `after.wav` with the first take. The second reading changes only the instruction. The comparison hides the order from the evaluator and saves the mapping in `assignment`. Check the evidence yourself before accepting a change.

The command exits unsuccessfully on an incomplete reading or invalid assessment. It preserves completed WAV files and writes `report.json` only at the end. Check the client installation, project access and model settings before starting a new paid run. Keep recordings, transcripts, prompts and identifiers in the ignored `local-runs/` directory. Use data you have permission to process and delete local evidence when you finish.

## Plan a conversation comparison

From `examples/audio/audio_understanding_voice_tuning`, start a Python session with `python` and paste the snippet below. It plans two behavior prompts with the same stock voice offline. It creates no recordings.

If you plan to record calls, set up uv and your API key as described in [Run one live trial](#run-one-live-trial), then start the session with `uv run --locked python` instead. You can skip the Hindi trial. Keep the session open for the following steps.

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
4. Get the completed captures with `paths = experiments.reopen(root, configs, suite, split="development")`. This reads the saved schedule. To pay for a fresh grade, select a reviewed capture from `paths` (for example, `path = paths[0]` if the first capture is ready) and call `evaluation.grade_conversation(path, **settings)`. Each call writes a new assessment. Reopening by itself spends nothing.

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

The browser and Python checks run independently. Neither requires an API key.

### Browser tests

From the [frontend directory](#run-the-local-listening-app), run the following commands with Node.js 26 and Google Chrome installed. To use Chromium instead, set `CHROME_PATH` to its executable. You can skip `npm ci` if you already installed the dependencies.

```sh
npm ci --ignore-scripts
npm test
```

The tests type-check the frontend, build it and start their own Vite servers. They check playback, switching, keyboard controls and the guide embeds. They also open the standalone files offline with and without JavaScript.

To try the static build yourself, run `npm run preview` after `npm test` or `npm run build`. Open the URL Vite prints, repeat the [listening steps](#run-the-local-listening-app) and press Ctrl+C to stop the preview.

### Python tests

From `examples/audio/audio_understanding_voice_tuning`, run the checks with [uv](https://docs.astral.sh/uv/getting-started/installation/). The tests use saved recordings and mocks. Leave `HINDI_RUN_ARCHIVE` unset to skip the optional test that replays the original socket events.

```sh
uv run --no-env-file --python 3.14 --isolated --locked python -m unittest discover -s tests -v
uv run --no-env-file --project ../../../ci --locked ruff check --select E4,E7,E9,F,B --target-version py311 .
```
