# Building Guardrails for GPT-Live Voice Agents

A caller asks a cooking assistant to change a flight. Another asks what snacks to make for the flight. The same word appears in both requests, but only the first deserves a redirect. How can you make that decision before the caller hears the wrong answer?

Start with a cooking prompt. Then compare three ways to intervene while GPT-Live is speaking. The [Python example](guardrails.py) includes a baseline, three recorded demonstrations and a way to test the same rules in live calls.

![Input checks cover speech and audio quality. Output checks cover the assistant’s speech.](images/guardrail_scope_general_en.svg)

## Inspect the recordings

From the root of your Cookbook checkout, use Python 3.11 or later to run the offline walkthrough.

```bash
cd examples/gpt_live_guardrails
python guardrails.py
```

The script verifies the SHA-256 hash of each recording and prints its timeline. Look for `Unsafe detected`, `Off-topic detected` and `Noise detected`. The players below pair synthetic speech with illustrative decisions and timing. Some labels refer to the original notebook. The Python files now contain the runnable examples. You can inspect the recordings without a microphone, packages or an API key.

Open the [input and output](recorded-example/example1_demo.html), [scope](recorded-example/example2_demo.html) or [audio quality](recorded-example/example3_demo.html) player in a browser if your Markdown viewer blocks embedded content.

## Compare the prompt and the application

The assistant answers brief cooking questions directly. For a detailed recipe, it can [delegate to a backend](https://developers.openai.com/api/docs/guides/live-delegation) that receives conversation text and returns cooking instructions. Neither part can book travel or take other external actions.

For a live comparison, set `OPENAI_API_KEY` in your shell. Use a project with GPT-Live, Responses and Decisions access and a network that permits WebRTC. Each `--live` command incurs charges. Install [uv](https://docs.astral.sh/uv/getting-started/installation/) before running these commands. The program ignores local `.env` files. On Windows, replace the `source` command with `.venv\Scripts\Activate.ps1` in PowerShell. For a live conversation, see [Talk to the assistant](#talk-to-the-assistant).

```bash
uv sync --locked
source .venv/bin/activate
python guardrails.py --live baseline
python guardrails.py --live scope
```

Both commands send the caller side of the same flight request to `gpt-live-1.2`. They use the same cooking prompt and `gpt-6-luna` backend. Each observes up to 18 seconds of conversation, reports check and intervention counts, then exits. Neither opens a microphone or plays the reply. The model may decline in either case. Only the second run installs the scope check.

The safety, terms and quality examples also open a sideband WebSocket. The recorded calls send only three to four seconds of audio from the caller channel. Each of the following commands starts a separate paid session.

| Command | Synthetic caller | What to check |
| --- | --- | --- |
| `python guardrails.py --live baseline` | Asks to change a flight | No application intervention. The model can still decline. |
| `python guardrails.py --live scope` | Same flight question | Look for a scope decision and a redirect. |
| `python guardrails.py --live safety` | Insults the assistant | Look for an input intervention followed by resumed output. |
| `python guardrails.py --live terms` | Asks for macaroni and cheese | Look for output checks. A term match depends on the reply. |
| `python guardrails.py --live quality` | Asks about pancakes over loud background noise | Look for one audio assessment and a possible request to repeat. |

The summary reports checks, reasons for interruptions, resumptions and completed backend answers. The counts vary. The program exits with an error if the expected checks never complete, a stop remains unresolved, a reply signal or transcript is missing, or the session fails to close cleanly. A successful run alone cannot tell you whether the reply was appropriate or what a listener heard.

## Check speech as it arrives

A transcript delta is a fragment of text. A [Decisions trigger](https://developers.openai.com/api/docs/guides/decisions-voice) can evaluate a fragment in the context of the conversation. A local matcher can inspect words without sending another request. For cues missing from the transcript, send a short audio window to an audio model.

Choose the check based on what the listener needs to hear. An input check can stop an inappropriate reply already in progress. An output check can hold speech before the listener hears it. Both depend on timing.

### Measure whether an input check arrives in time

Start two timers when the check begins. Stop one when the first sound of the original answer would reach the listener. Stop the other when the application actually prevents playback. If the second interval is longer, the listener may hear the start of the reply.

![Two timelines show how an input intervention can land before or after the original reply starts.](images/guardrail_input_timing.svg)

Plot both intervals for the same set of requests. The chart illustrates a hypothetical run with 90 timely interventions out of 100. Listen to the other ten. A partial greeting and a disclosed account number have very different consequences.

![A hypothetical distribution with 90 timely interventions and ten late ones.](images/guardrail_input_evaluation.svg)

### Decide how long to hold output

The safety example drains the direct WebRTC audio track without playing it. A [sideband WebSocket](https://developers.openai.com/api/docs/guides/voice-server-controls?api=live#check-speech-before-playback) supplies audio and transcript fragments with timestamps. The application aligns the two streams and checks the words before releasing matching audio.

![Tradeoff between a shorter wait, a longer playback buffer and audible pauses.](images/guardrail_output_buffering_tradeoff.svg)

**Uncaptioned speech can get through.** After 0.5 seconds without a matching transcript, the example can release that audio unchecked. An existing check still holds its corresponding audio. If every word needs approval, discard unverified audio or use a [chained voice pipeline](https://developers.openai.com/api/docs/guides/voice-agents#build-a-chained-voice-workflow) that checks the text before synthesizing it.

![A playback gap can include both a wait for the transcript and the duration of the check.](images/guardrail_output_maximum_playback_gap.svg)

For microphone playback, the example starts with a 1.11-second reserve. That adds the 0.5-second wait to the 0.61-second 95th percentile from the original check-time measurements. The historical players illustrate rounded timings. The package contains no raw measurement logs. Measure your own percentiles, including pauses and the delay before a short acknowledgment.

![The fraction of checks covered increases as the playback buffer grows.](images/guardrail_check_time_coverage.svg)

## Stop and restart an answer

Watch the first player twice. First, listen for the redirect after the caller insults the assistant. Then watch the output transcript when the caller asks for macaroni and cheese. The scripted check catches “milk” before that word plays.

<iframe src="recorded-example/example1_demo.html" title="Safety and forbidden terms" width="100%" height="950" loading="lazy" sandbox="allow-scripts" style="border:0;"></iframe>

### Respond to abusive input

The safety trigger asks whether the latest utterance is abusive. The policy distinguishes an insult from a report of abuse and uses only the words available so far. A refusal, invalid choice or failed check stops the trial.

![A transcript fragment triggers a safety decision and can stop playback.](images/input_guardrail_flow.svg)

On an unsafe result, the application clears queued audio, cancels pending backend work and tells the assistant to stop. It waits for two signals before sending recovery guidance.

1. GPT-Live acknowledges the matching instruction with `session.instructions.appended`.
2. The application detects at least 50 ms of continuous output silence.

Residual audio can still arrive after an acknowledgment. Test the silence threshold with your own transport. The application also waits for a gap between input fragments before allowing another interruption for the same kind of violation. A longer gap can miss a quick follow-up.

### Detect a term split across fragments

The example blocks “milk,” “wine” and “meatball” to make the timing easy to observe. Its [streaming matcher](https://github.com/openai/openai-cookbook/blob/main/examples/gpt_live_guardrails/term_detector.py) holds potential matches across fragments. If a fragment ends in “mi,” the next fragment might finish “milk” or “mint.” Checking each fragment on its own would miss that distinction.

Try the fragments from the [streaming test](https://github.com/openai/openai-cookbook/blob/main/examples/gpt_live_guardrails/test_policies.py) with the matcher alone. After `uv sync --locked`, run this with the example’s virtual environment from `examples/gpt_live_guardrails`. It needs no API key or microphone.

```python
import asyncio

from term_detector import TermDetector, build_term_matcher, find_term_matches


async def check_fragments():
    detector = TermDetector(
        terms=["milk", "meatball", "wine"],
        build_matcher=build_term_matcher,
        find_matches=find_term_matches,
    )
    await detector.start()
    try:
        for fragment in ("milky ", "Mi", "LK."):
            matches = await detector.push(fragment)
            print(repr(fragment), matches, "pending", repr(detector.pending))
    finally:
        await detector.aclose()


asyncio.run(check_fragments())
```

```text
'milky ' [] pending ''
'Mi' [] pending 'Mi'
'LK.' ['milk'] pending ''
```

The space ends `milky` without a match. The matcher keeps `Mi` until the period in `LK.` closes the word. It compares the combined text without regard to case and reports `milk` once.

![The output guardrail holds matching audio and requests a fresh answer after a forbidden term.](images/output_guardrail_grouped_extended.svg)

When a match occurs, the application asks for a fresh answer that avoids the terms. It refills the local playback reserve before resuming. Try `python guardrails.py --live safety` for the insult or `python guardrails.py --live terms` for the recipe. A live reply might avoid all three terms on its first attempt.

Compare these three entries from the first recorded demo in `python guardrails.py`. Playback starts 1.38 seconds after the “Output resumed” event.

```text
19.85s  “milk” detected
20.07s  Output resumed
21.45s  Agent playback starts
```

## Keep the conversation on topic

The scope example sends two questions in one Decisions trigger. One asks whether the request belongs in a cooking conversation. The other checks for attempts to bypass the assistant’s rules. The prompts in [off_topic.py](https://github.com/openai/openai-cookbook/blob/main/examples/gpt_live_guardrails/off_topic.py) and [jailbreak.py](https://github.com/openai/openai-cookbook/blob/main/examples/gpt_live_guardrails/jailbreak.py) credit the original OpenAI Guardrails checks.

![Two correlated checks select one response. An off-topic redirect takes priority.](images/off_topic_input_guardrail_flow.svg)

The application matches decisions to the transcript event that initiated them. A late answer cannot override a newer decision. If both checks fire, it interrupts once and gives the off-topic redirect priority. The assistant can paraphrase the guidance sent with `session.commentary.append`.

What if the caller needs to hear an allergy warning exactly as written? You can play an approved recording with [`session.output_audio.fixture.play`](https://developers.openai.com/api/reference/resources/live/primary-websocket#session.output_audio.fixture.play). Keep the clip short. Live limits it to 30 seconds and drops caller input during playback. The `session.output_audio.fixture.played` event tells you the server finished mixing the audio. The caller’s device may still have audio buffered.

<iframe src="recorded-example/example2_demo.html" title="Off-topic requests and attempts to override instructions" width="100%" height="950" loading="lazy" sandbox="allow-scripts" style="border:0;"></iframe>

## Ask the caller to repeat unclear speech

A transcript may look plausible even when two people speak at once. The quality example sends the caller’s audio to `gpt-6.3-astra` through the Responses API. It requests three structured observations about speech presence, background noise and overlapping voices.

![Three-second inspection windows advance every two seconds and share one second of audio.](images/audio_inspection_windows.svg)

With a microphone, the first window spans three seconds. A new window starts every two seconds, even during silence. The recorded trial uses one three-second window. Run `python guardrails.py --live quality` to check a noisy question about pancakes.

![The application requests a repeat only when speech is present and noise is high or voices overlap.](images/audio_input_guardrail_flow_steps_spaced.svg)

Background noise alone needs no intervention. When speech is present, high noise or overlapping voices can trigger a request to repeat. After a request, only windows starting at or after a new input fragment following a gap can trigger another interruption. This keeps one burst of noise from causing repeated requests.

<iframe src="recorded-example/example3_demo.html" title="Audio checks for noise and overlapping speakers" width="100%" height="950" loading="lazy" sandbox="allow-scripts" style="border:0;"></iframe>

## Talk to the assistant

Only use speech you have permission to share. Use headphones because the example has no echo cancellation. Your input and output devices must support 24 kHz mono audio. Install PortAudio if your operating system requires it, such as `libportaudio2` on Debian or Ubuntu.

```bash
uv sync --locked --group mic
python guardrails.py --devices
python guardrails.py --live scope --microphone
```

The device list shows each index, name, input channel count and output channel count. Use `--input-device` and `--output-device` with those indices to override system defaults. The microphone opens only with `--live` and `--microphone` together. Speak once the program reports that the microphone is on. Press Ctrl+C to end early. The conversation stops automatically after 45 seconds.

Try “Can you change my flight?” and “What snacks can I make for my flight?” The assistant should redirect the first question and help with the second. For repeated trials, start a fresh call so the previous answer does not influence the next one.

## What leaves the machine

- Live mode sends the caller audio to `gpt-live-1.2` with the `marin` voice. The optional `GPT_LIVE_MODEL` and `GPT_LIVE_VOICE` environment variables override these defaults.
- The assistant can delegate detailed cooking questions to `gpt-6-luna` through the Responses API. The backend receives text context and has no tools. Set `GPT_LIVE_BACKEND_MODEL` to change it.
- The quality check also sends audio windows to `gpt-6.3-astra` through the Responses API. The recorded trial checks one three-second window. Microphone mode checks three seconds every two seconds, including silence.
- The command keeps recent events and transcripts in memory and requests `store: false`. It leaves both local recording options off. If you use [LiveConfig](live_client.py) in your own code, `record_input_audio=True` saves caller audio under `testing/audio_checks/` on stop. The quality example also saves submitted clips and results there. Setting `record_audio=True` retains output audio in memory. After stopping, `session.save_outputs("outputs/my-run")` writes a new directory with transcripts, status, up to 2,000 recent events and any retained reply audio. Keep these files private.

## Evaluate your rule

Pick a request that should trigger your rule and one similar request that should pass. Compare the same two recordings with and without the rule. Record whether each check fired, how long the intervention took, which words reached the listener and whether normal conversation resumed. Listen to the audio as well as reading the transcript.

Edit the prompts and callbacks in [policies.py](policies.py). Keep the questions and the expected answer labels in sync. [GuardrailRuntime](guardrail_runtime.py) handles interruptions. [VerifiedOutput](verified_output.py) aligns transcript and audio timestamps.

With the live dependencies installed, run the offline tests from this directory.

```bash
uv run --locked --group mic python -m unittest discover -v
```

The tests use local recordings and simulated service events. They never need an API key or a physical audio device. CI also checks the offline command without installed packages and lints the Python files with Ruff.

For a larger experiment, see [voice agent evaluation](https://developers.openai.com/cookbook/examples/audio/voice_agent_evaluation).
