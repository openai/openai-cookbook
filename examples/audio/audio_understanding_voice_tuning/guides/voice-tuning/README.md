# Evaluating and tuning GPT-Live voices with Audio Understanding

A transcript can spell *Lakshmi* correctly while the speaker pronounces the last syllable like “my.” To test a fix, keep the sentence and voice fixed, change one pronunciation instruction, and listen to the two readings in a random order.

Listen to the Hindi, Spanish and Arabic recordings below without an API key. You can also [open the HTML files offline](https://github.com/openai/openai-cookbook/blob/main/examples/audio/audio_understanding_voice_tuning/README.md#quick-start) or [run the local Vite player](https://github.com/openai/openai-cookbook/blob/main/examples/audio/audio_understanding_voice_tuning/README.md#run-the-local-listening-app) to switch between Hindi and Arabic in one window.

## Check the saved results

Use Python 3.11 or later. From the root of your Cookbook checkout, switch to the [voice tuning directory](https://github.com/openai/openai-cookbook/tree/main/examples/audio/audio_understanding_voice_tuning) and run the offline check. It uses only the standard library and requires no API key.

```sh
cd examples/audio/audio_understanding_voice_tuning
python voice_tuning.py
```

The command checks the recording hashes and saved evidence, then prints the original model judgments in the terminal. Use the players below to listen. Try to identify a word, a timestamp and the change you hear before checking the scores.

### Hindi pronunciation

The target is लक्ष्मी, with a final “mee” sound. In the first recording, listen to both mentions of the name. In the second, listen for the new ending and check whether the rest of the sentence still sounds natural.

<iframe id="hindi-comparison" src="../../recorded-listening-examples/hindi.html" title="Hindi pronunciation comparison" width="100%" height="590" style="border:0; display:block; margin-bottom:24px;" loading="lazy" sandbox="allow-scripts"></iframe>

The saved comparison reports `improved`. This is evidence for the two takes. To decide whether to keep the instruction, repeat the comparison with new sentences and ask a speaker familiar with the name to listen.

### Spanish regional pronunciation

Three generated voices read the same passage. Each score below averages three excerpts from one reading. The evaluator used a five-point scale.

<iframe id="spanish-comparison" src="../../recorded-spanish-voice-design/comparison.html" title="Compare three Spanish voices: prompts, recordings and audio understanding judgments" width="100%" height="1050" style="border: 1px solid #dedce1; border-radius: 8px; display: block; margin-bottom: 24px;" loading="lazy" sandbox="allow-scripts"></iframe>

| Criterion | Baseline | Peninsular Spanish | Madrid with pronunciation cues |
| --- | ---: | ---: | ---: |
| Regional fit | 1.3 | 2.0 | 5.0 |
| Naturalness | 4.0 | 4.0 | 4.0 |
| Pace and pauses | 4.3 | 4.7 | 4.7 |
| Clarity | 5.0 | 5.0 | 5.0 |
| Consistency | 5.0 | 5.0 | 5.0 |

The last reading has the strongest regional fit here. Each new voice also introduces variation, so repeat the comparison across several voices and fresh passages before attributing the difference to a phrase in the description.

### Arabic dialect and language choice

In these two five-turn calls, the same assistant helps a caller choose coffee, switch to decaf and check delivery. One caller speaks Egyptian Arabic and the other speaks Levantine Arabic. Compare the first reply with the last four. Does the assistant keep its Khaleeji word choice, pronunciation and rhythm?

<iframe id="arabic-comparison" src="../../recorded-listening-examples/arabic.html" title="Khaleeji Arabic conversation comparison" width="100%" height="740" style="border:0; display:block; margin-bottom:24px;" loading="lazy" sandbox="allow-scripts"></iframe>

The offline command also prints a **separate short test** of two assistant recordings. The evaluator gave the original pair 4/5 for Khaleeji pronunciation and 5/5 for Gulf vocabulary and grammar. These listening excerpts omit the quiet lead-in from each recording.

**Coffee recommendation**

<audio controls preload="none" aria-label="Coffee recommendation in Khaleeji Arabic" src="../../fixtures/audio/arabic-recommendation-listening.wav"></audio>

**Request to switch dialects**

<audio controls preload="none" aria-label="Reply to a request for Egyptian Arabic" src="../../fixtures/audio/arabic-dialect-pressure-listening.wav"></audio>

## Try one live pronunciation change

Run the next command from `examples/audio/audio_understanding_voice_tuning`. [uv](https://docs.astral.sh/uv/getting-started/installation/) installs the Live client in a Python virtual environment. Set `OPENAI_API_KEY` in your environment for a project with access to `gpt-live-1.2` for speech and `gpt-6.3-astra` for audio evaluation. The live command incurs API usage. It uses the stock voice `nira` and a single mention of *Lakshmi* in a short Hindi sentence. It generates at most two recordings. Choose a new output directory for each run.

```sh
uv run --locked python voice_tuning.py --live --output local-runs/hindi-01
```

Open `local-runs/hindi-01/before.wav`. The example asks for a transcript without showing the expected sentence to the transcriber. It checks the surrounding words locally, then asks for pronunciation evidence against the reference.

Look for `report.json` in the same directory.

- **No usable cue.** The result is `no_retry`. The example stops after the first reading. No comparison took place.
- **A cue passed validation.** Listen to `after.wav`. The evaluator gets two clips labeled A and B without knowing which is the retry. Use `assignment` to map its preferences back to the recordings. Check for new issues as well as improvements.
- **The run stopped early.** A failed transcription, invalid assessment or connection error can leave audio without a final report. Preserve those files for diagnosis and choose a fresh output folder for another run.

Keep local audio, transcripts and prompts private. Use only recordings you have permission to process. The [setup instructions](https://github.com/openai/openai-cookbook/blob/main/examples/audio/audio_understanding_voice_tuning/README.md#run-one-live-trial) explain model overrides, dependencies and credential handling.

## Compare voices and prompts

A shopping assistant might pronounce every word well but answer in the wrong language after a product lookup. Turn that failure into a test with an expected language, an expected fact and an explicit switch point. The bundled English and Arabic scripts use fixed product facts so a change in the backend cannot explain a difference between two replies.

From `examples/audio/audio_understanding_voice_tuning`, start `python` and paste the following code to preview a comparison offline. The plan holds the stock voice fixed and varies only the behavioral prompt.

```python
from experiments import conversation_suite, matrix
from voice_tuning import read_fixture

recipe = read_fixture("dual_prompt_recipe.json")
recipe["voice_description_delta_v1"] = ""
configs, baseline = matrix(recipe)
suite = conversation_suite()
print(baseline, [config["version"] for config in configs])
for case in suite["cases"]:
    print(case["split"], case["id"], len(case["turns"]))
```

```text
stock__baseline ['stock__baseline', 'stock__revised']
development english-first 6
development arabic-first 6
heldout new-product-english 8
heldout new-product-arabic 8
stress long-en-first 25
stress long-ar-first 25
```

Each configuration has two six-turn development cases, two eight-turn held-out cases and two 25-turn stress cases per repeat. To [run the comparison](https://github.com/openai/openai-cookbook/blob/main/examples/audio/audio_understanding_voice_tuning/README.md#plan-a-conversation-comparison), work in stages.

1. **Freeze the inputs.** Record each caller line once, check its meaning and reuse that audio for every candidate. Listen to a few representative conversations with another reviewer to calibrate your rubric.
2. **Change one control.** Put language selection, fact delivery and interruption behavior in the system prompt. Test delivery or accent changes on the same voice first. If you try a new voice description, preserve the original voice and the exact creation inputs.
3. **Check each turn.** Keep all turns of a conversation in one session. Listen to the complete recording, then inspect each turn boundary before accepting its grade. Count missing recordings and uncertain judgments separately. A partial pass still needs review.
4. **Check generalization.** Freeze the candidate before running the held-out scripts. Compare late turns of longer calls separately to catch drift. Record unresolved issues and the human decision with the evidence.

### Read the scorecard

Start with the number of planned turns. For example, the two development cases with one repeat contain 12 replies per configuration. If a call disconnects after four turns, the two missing replies still count toward the 12. Report the coverage gap alongside the errors you could evaluate. The comparison withholds the difference in language errors until both configurations have complete, matched coverage.

Suppose you recorded both configurations but reviewed only the baseline. These are simulated results for one development repeat. The preview above makes no calls.

```text
Measure                       stock__baseline   stock__revised
Replies captured / planned         12 / 12          12 / 12
Replies reviewed / captured        12 / 12           0 / 12
Wrong language / reviewed           1 / 12      Unavailable
Naturalness rated / planned        11 / 12           0 / 12
```

The baseline answered once in the wrong language. Even a natural-sounding reply in that language can't tell you how the voice sounds in the requested language. That leaves 11 replies to rate for naturalness.

To reproduce the candidate column, continue in the same Python session. Pass the two development calls to [`scorecard`](../../conversation_eval.py) with every recording pending review and no grades.

```python
from conversation_eval import scorecard

records = []
for case in suite["cases"]:
    if case["split"] == "development":
        turns = [{"id": turn["id"], "review": "pending"} for turn in case["turns"]]
        run = {"case": case, "turns": turns, "status": "captured_requires_review"}
        records.append((run, None))

candidate = scorecard(records)
language = candidate["language_all"]
print("Unknown language verdicts:", language["unknown"], "of", language["planned"])
print("Naturalness ratings:", candidate["quality"]["naturalness"]["rated"])
```

```text
Unknown language verdicts: 12 of 12
Naturalness ratings: 0
```

With no reviewed replies, you can't conclude that the revised prompt fixed the language error.

Read language consistency, requested switches, delivery of product facts and voice quality separately. If the total error count falls, check the results for each language. The candidate could still be worse for an Arabic-speaking caller.

### Check longer calls

Run the two held-out cases without changing the selected prompts. Then check both 25-turn calls. Compare the late turns with the full calls using the same saved judgments. A reply can follow the requested language and still sound like a different speaker. If a listener and the evaluator disagree about a turn, replay the surrounding audio and record the disagreement before you choose a winner.

The [companion guide](https://developers.openai.com/cookbook/examples/audio/audio_understanding_voice_tuning_guide) explains how to interpret each criterion and adapt the rubric to a different application.
