# Evaluating & Tuning GPT-Live Conversations with Audio Understanding

Use audio understanding to evaluate recorded conversations, improve GPT-Live system instructions and prompt-to-voice descriptions, and compare each candidate with a baseline.

| Start here | What it contains |
| --- | --- |
| [Read the guide](../audio_understanding_voice_tuning_guide.md) | Narrative guide: the method, rubric design, recorded listening evidence, tradeoffs and interpretation. |
| [Run the notebook](../audio_understanding_voice_tuning.ipynb) | Executable tutorial: setup, editable settings, numbered code steps, saved outputs and comparison tables. |

## Quick start

### 1. Create the environment

Use Python 3.12. From `examples/audio/audio_understanding_voice_tuning`:

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-offline.txt
```

### 2. Open the notebook

From the same terminal, with `.venv` still active, install and start JupyterLab:

```bash
python -m pip install jupyterlab
python -m jupyter lab --ServerApp.root_dir=.. ../audio_understanding_voice_tuning.ipynb
```

JupyterLab opens in your browser. Use its Python kernel, then choose **Run → Run All Cells**. If you already use VS Code, open the notebook there and select the `.venv` Python environment as its kernel.

Keep `audio_understanding_voice_tuning.ipynb` next to the `audio_understanding_voice_tuning/` folder in `examples/audio/`. The notebook loads its Python helpers, recordings, and prompts from that folder.

### 3. Run offline first

Leave all `RUN_*` flags set to `False` and run the notebook from top to bottom. No API key is needed. You can play the saved recordings, inspect the prompts and preview unrun comparison tables.

To execute the offline notebook in a fresh kernel with networking disabled:

```bash
python validate_notebook.py
```

This writes `audio_understanding_voice_tuning.executed.ipynb` beside the source. It does not run new voice generation or grading.

## Configure a live run

For live conversation replay or speech generation, add the WebSocket client to the same environment before starting the kernel. The full install includes the offline dependencies.

```bash
python -m pip install -r requirements.txt
```

Set credentials in the environment that launches Jupyter or VS Code. Keys are read from the environment and are not printed.

| Variable | Purpose |
| --- | --- |
| `OPENAI_API_KEY` | Voice creation and GPT-Live speech generation in your selected project. |
| `OPENAI_LIVE_MODEL` | Optional override for the notebook’s shared `live_model` setting; defaults to `gpt-live-1.1` for new runs. |
| `OPENAI_AUDIO_EVAL_MODEL` | Evaluation model supporting WAV input and strict JSON-schema output. |
| `OPENAI_PERCEPTIONS_API_KEY` | Optional separate project key for evaluation. Otherwise the main key is used. |

Speech generation requires GPT-Live access. Creating a saved voice requires prompt-to-voice access. Speech generation and evaluation incur API usage. [Prompt-to-voice documentation](https://developers.openai.com/api/docs/guides/custom-voices#create-a-voice-from-a-description) · [GPT-Live documentation](https://developers.openai.com/api/docs/guides/voice-websockets?api=live)

The model setting applies to new runs. Saved recordings and results retain their original model information. To tune from an existing capture, select its original model or record a new baseline with the selected model.

## Choose a workflow

Each workflow has a settings cell before its execution cell. Enable one stage at a time.

| Goal | Notebook section | Settings |
| --- | --- | --- |
| Review the saved examples | Run all cells offline | Leave every `RUN_*` flag off. |
| Compare short conversations | Steps 1–5 | `RUN_PREPARE_CALLERS`, then `RUN_CONVERSATIONS`, then `RUN_CONVERSATION_GRADING`. |
| Tune both prompts from audio evidence | Step 6 | `RUN_DUAL_PROMPT_REVIEW`, then `APPLY_AUDIO_PROPOSAL` after inspecting the proposal. |
| Create the D0/D1 voice pair | Step 6 | `RUN_CREATE_DUAL_VOICES`. |
| Compare voices × prompts | Steps 7–9 | Select development, held-out or long stress runs separately. |
| Validate frozen candidates | Step 8 | `RUN_MATRIX_HELDOUT` and/or `RUN_LONG_STRESS`. `RUN_HELDOUT` applies only to the initial screening pair. |
| Improve a Spanish voice | Improve a Spanish voice automatically | `RUN_SPANISH_TUNING`; optionally `RUN_SPANISH_REGRADE` for the saved excerpts. |
| Try the pronunciation recipe | Correct pronunciation | `RUN_PRONUNCIATION`. |

### Conversation run order

1. **Prepare callers once.** Generate the scripted WAVs or supply human recordings in the documented layout.
2. **Approve the inputs.** Listen to each recording and set its `approved` field in `callers.json` only when it expresses the intended test.
3. **Capture conversations.** Reuse the same caller audio, backend fixtures and repeat count for all candidates.
4. **Review capture integrity.** Listen to full tracks and neighboring windows. Mark a turn's `review` as `complete` in `run.json` only when its window is complete and correctly attributed. Keep poor answers and language failures. A full silent response window is saved as `no_response_requires_review`; it is not a successful answer. Truncated speech or unfinished delegation still stops capture.
5. **Grade and compare.** Enable grading, inspect the cited evidence and run the comparison-table cells. Pending or incomplete evidence remains unknown.

The short baseline comparison plans eight six-turn sessions by default. It uses a fixed voice and the same `live_model` for baseline and candidate. The backend is a sequential scripted fixture, so this tests spoken handling of results rather than production routing, interruptions or tool correctness. Live API paths need validation in the selected project before treating the harness as a measured benchmark. Audio grading uses a 600-second HTTP timeout by default; `assess` and `grade_conversation` expose a `request_timeout` parameter to adjust it.

### Recover from a disconnected conversation

A dropped connection leaves its capture marked `incomplete`. Keep that folder and its event log. Restart the entire conversation in a fresh session; do not continue from the last turn or mark the partial capture as reviewed.

To retry just that conversation, run this in the notebook after setup. Replace `failed_folder` with the failed capture's path. Use the original caller folder: `caller_folder` for the short comparison, or `matrix_callers` for the voice × prompt matrix.

```python
from datetime import datetime, timezone
from conversation_eval import load_callers, replay_conversation

failed_folder = example_dir / "local-runs/.../config-0/...-repeat-0"
caller_inputs = caller_folder  # Use matrix_callers for a matrix capture.
failed_run = json.loads((failed_folder / "run.json").read_text())
assert failed_run["status"] == "incomplete", "Select an incomplete capture."
experiment = json.loads((failed_folder.parent.parent / "experiment.json").read_text())
callers = load_callers(experiment["suite"], caller_inputs)
retry_folder = example_dir / "local-runs" / (
    "conversation-retry-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
)
replay_conversation(failed_run["config"], failed_run["case"], callers, retry_folder)
retry_run = json.loads((retry_folder / "run.json").read_text())
print(retry_run["status"], retry_folder)
```

This reuses the saved voice, model, instructions, caller recordings and backend facts. If the retry reaches `captured_requires_review`, review and grade it separately using the same rubric. The original experiment's scorecard still shows its failed attempt as unknown; a successful retry does not replace it automatically. If the connection drops again, keep both attempts and inspect their event logs before retrying further.

## Improve a Spanish voice automatically

The saved Spanish example replays the article's three recordings, descriptions and original scores without API calls. The live workflow starts from the general Spanish description, records a baseline, grades three 25-second excerpts, proposes a description edit from the audio evidence, then creates and evaluates a new voice. Later prompts are generated from those findings; they are not copied from the article's improved candidates.

1. Configure the API variables above, then enable `RUN_SPANISH_TUNING` in the notebook. For an existing saved voice in your project, also set `SPANISH_BASELINE_VOICE_ID` and its exact `SPANISH_BASELINE_DESCRIPTION`. Otherwise both remain `None` and the loop creates the baseline.
2. Set the targets and round limit before running. Defaults require regional fit 5/5 and other criteria at least 4/5 in all three excerpts, with at most five revisions and a stop after two attempts without improvement. Unknown evidence, unsupported edits and failed API calls stop for review.
3. Inspect every candidate, prompt change, score and timestamp. The loop retains a candidate only when at least one criterion improves without lowering another criterion's average or minimum excerpt score. The next edit starts from the best retained description.
4. Set `EXISTING_SPANISH_RUN` to the saved folder and leave live tuning off to reopen results without API calls. A fresh run always writes a new `local-runs/spanish-tuning-*` folder. Partial runs preserve their files and failure status; they are not automatically resumed.

A maximum default run creates six voices and full recordings, checks six transcripts, grades eighteen excerpts and requests five proposals. The fixed passage, script hint, session instructions, judge, targets and model settings are saved with the run. New generations need not reproduce the article's ratings or improvement sequence. The retained voice still needs human review and fresh passages.

The long-passage coverage check saves the blind transcript and differences. It allows at most 2% word errors, no missing or replaced span longer than two words, and requires the final ten words to match. This tolerates small transcription differences without treating the transcript as a pronunciation assessment.

`RUN_SPANISH_REGRADE` is independent: it re-evaluates the three archived recordings at their original excerpt offsets and saves the new judgments separately. It does not create or tune voices.

## Read and edit the prompts

Long instructions live in Markdown files with headings and bullets. The notebook loads their exact text and provides expandable previews.

| File | What to edit |
| --- | --- |
| [Conversation judge](prompts/conversation_judge.md) | Listening task, labels, applicability and evidence rules. |
| [Voice-design judge](prompts/voice_design_judge.md) | How to assess a voice against the supplied brief. |
| [Voice-description proposals](prompts/voice_description_proposal.md) | Evidence-backed before/after edits for the Spanish improvement loop. |
| [Pronunciation judge](prompts/pronunciation_judge.md) | Per-occurrence assessment for the Hindi worked example. |
| [Pronunciation comparison](prompts/pronunciation_comparison.md) | Blind preference and aggregation rules for that example. |
| [Reusable rubric template](fixtures/rubric_template.json) | Shared criteria, labels and acceptance settings. |
| [Application profile](fixtures/evaluation_profile.json) | Task policy and optional regional targets for the worked shopping example. |
| [Voice and system-prompt recipe](fixtures/dual_prompt_recipe.json) | D0/D1 descriptions, S0/S1 instructions and the separate bilingual creation hint. |

The [mini-guide](../audio_understanding_voice_tuning_guide.md#voice-selection-and-session-instructions) explains which information belongs in each prompt. Delivery can respond to both controls. Preserve the original voice description in runtime instructions and test the actual combination.

## Tune both prompts

1. Set `DUAL_REVIEW_CAPTURE` to a complete, independently reviewed run from this harness.
2. Enable `RUN_DUAL_PROMPT_REVIEW` for a blind audio assessment followed by a separate proposal. Only timestamped Partial pass or Fail findings can support an edit.
3. Inspect the proposal. Enable `APPLY_AUDIO_PROPOSAL` to build the candidate recipe. The source voice and exact baseline prompt remain recorded.
4. For a system-only change, reuse the saved voice. For a voice-description change, `RUN_CREATE_DUAL_VOICES` creates D0/D1 with one fixed bilingual `script_hint` and saves the exact requests and returned IDs.
5. Compare D0/D1 under S0/S1, with stock controls and the source baseline where applicable. A new voice draw compares complete configurations and cannot establish a hint-only causal effect.

The supplied D1 and S1 are untested starting hypotheses. The default offline run shows their text without creating voices. Keep the caller suite and rubric fixed during a comparison, then freeze the candidate for held-out and stress validation.

## Saved-voice settings

You can create the pair in the notebook or supply existing saved voices through the environment.

| Voice | ID | Exact creation description | Separate creation hint |
| --- | --- | --- | --- |
| Focused conversation example | `GPT_LIVE_VOICE_ID` | `GPT_LIVE_VOICE_DESCRIPTION` | `GPT_LIVE_VOICE_SCRIPT_HINT` |
| Matrix baseline D0 | `GPT_LIVE_CUSTOM_VOICE_ID` | `GPT_LIVE_VOICE_DESCRIPTION` | `GPT_LIVE_VOICE_SCRIPT_HINT` |
| Matrix candidate D1 | `GPT_LIVE_TUNED_VOICE_ID` | `GPT_LIVE_TUNED_VOICE_DESCRIPTION` | `GPT_LIVE_TUNED_VOICE_SCRIPT_HINT` |

For a known omitted hint, set `GPT_LIVE_VOICE_SCRIPT_HINT_STATUS` or `GPT_LIVE_TUNED_VOICE_SCRIPT_HINT_STATUS` to `not_used`. Unknown history stays explicit. `GPT_LIVE_STOCK_VOICE` defaults to `marin`. Add further saved candidates to `matrix_voices`.

## Run the matrix and long-call stress test

The matrix reuses two six-turn development calls, two eight-turn held-out calls and two 25-turn stress calls. The last five stress turns are also reported separately using the same recordings and original context. They are not additional trials.

1. Use `RUN_PREPARE_MATRIX_CALLERS` once and approve the generated inputs in `matrix-callers-v1/callers.json`. Preparation covers 78 scripted inputs.
2. Run development in step 7, select and freeze candidates, then enable held-out or stress validation in step 8. Review all capture windows before using the grades.
3. Reopen the saved root with `EXISTING_MATRIX_ROOT` and enable `RUN_MATRIX_GRADING` when ready.
4. Run the final table cell. It exports per-split and late-turn comparisons as JSON and CSV. The evaluator must support the complete long-call audio and request size.

| Stage | Flag | Default plan: six configurations × two repeats |
| --- | --- | --- |
| Development | `RUN_MATRIX_DEVELOPMENT` | 24 sessions / 144 response turns. |
| Held-out | `RUN_MATRIX_HELDOUT` | 24 sessions / 192 response turns. |
| Long stress | `RUN_LONG_STRESS` | 24 sessions / 600 response turns. |

All flags default to `False`. Retaining an extra source voice increases these counts, which the notebook calculates before capture. Caller generation and grading add usage. Without reviewed grades, the tables are unrun templates.

## Reopen saved work

| Setting | Saved artifact to select |
| --- | --- |
| `EXISTING_EXPERIMENT` | A short-conversation experiment folder. |
| `EXISTING_MATRIX_ROOT` | A matrix root containing the saved split experiments. |
| `REOPEN_DUAL_VOICES` | A completed creation folder with `recipe.json` and `voices.json`. |

Recordings, prompts, voice IDs, creation inputs, schedules, events, assessments and decisions are saved under ignored `local-runs/` folders. Saved scorecards load only matching evaluator, rubric, profile, schema and instruction settings.

## Reuse the rubric

The shared rubric uses Full pass / Partial pass / Fail anchors. Insufficient evidence and Not applicable remain separate. Replace the evaluator profile and supply matching prompts, caller audio and expected outcomes for your application. Changing the profile does not change the assistant's behavior.

Leave `regional_targets` empty to disable regional checks, or select `wording`, `pronunciation` and/or `variety` under the relevant response-language code. Scorecard rows are derived from the cases.

The current judge is `conversation-rubric-v3-general`. Earlier grades need regrading under this version. Historical listening assessments retain their original labels and scores. No new results are inferred from them.

## Run the tests

From this folder, run the local tests without an API key. They use mock connections. An archive replay test can skip if its optional recordings are unavailable.

```bash
python -m unittest discover -s tests
```

The examples draw on work by Marlene Spangenberg, Duygu Ider-Schuetz and Anchit Nishant.

- [Three-candidate Spanish example](fixtures/spanish_voice_design.json)
- [Hindi pronunciation example](fixtures/hindi_lakshmi_recorded.json)
- Five-turn Khaleeji Arabic calls from the article (MP3): [Egyptian caller](fixtures/audio/khaleeji-egyptian-caller.mp3) and [Levantine caller](fixtures/audio/khaleeji-levantine-caller.mp3)

The article counts how many of the five replies in each call met the dialect and pronunciation criteria. The [earlier Arabic listening study](fixtures/arabic_assistant_pair.json) rates two different clips on a five-point scale.
