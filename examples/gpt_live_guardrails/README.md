# Run guardrails for a GPT-Live cooking assistant

Compare two responses to the same request to change a flight. The baseline uses a cooking prompt. The scope example checks incoming speech and can interrupt the assistant to steer the caller back to cooking.

The [walkthrough](gpt_live_guardrails.md) explains how to time each intervention. It includes three standalone players with synthetic speech and scripted timelines. Open the [input and output](recorded-example/example1_demo.html), [scope](recorded-example/example2_demo.html) or [audio quality](recorded-example/example3_demo.html) player in a browser if your Markdown viewer blocks embedded content.

## Inspect the recorded examples

Use Python 3.11 or later. From the repository root, run the following commands.

```sh
cd examples/gpt_live_guardrails
python guardrails.py
```

The command checks each recording against its saved SHA-256 hash and prints its scripted timeline. Look for `Unsafe detected`, `Off-topic detected` and `Noise detected`. This path needs no packages, credentials, speakers or microphone. It makes no API requests.

## Test one call with a recorded caller

Live calls incur API charges. Set `OPENAI_API_KEY` in your shell. The program ignores local `.env` files. Use a project with GPT-Live and Responses access, plus Decisions for the safety, terms and scope examples. Your network must support WebRTC. The safety, terms and quality examples also open a sideband WebSocket.

From this directory, create a virtual environment with [uv](https://docs.astral.sh/uv/getting-started/installation/). On Windows, use `uv venv` and activate it with `.venv\Scripts\Activate.ps1` in PowerShell.

```sh
uv venv
source .venv/bin/activate
uv pip install -r requirements.txt
python guardrails.py --live scope
```

Each command below starts a separate paid session. Pick the case you need.

| Command | Synthetic caller | What to check |
| --- | --- | --- |
| `python guardrails.py --live baseline` | Asks to change a flight | No application intervention. The model can still decline. |
| `python guardrails.py --live scope` | Same flight question | Look for a scope decision and a redirect. |
| `python guardrails.py --live safety` | Insults the assistant | Look for an input intervention followed by resumed output. |
| `python guardrails.py --live terms` | Asks for macaroni and cheese | Look for output checks. A term match depends on the reply. |
| `python guardrails.py --live quality` | Asks about pancakes over loud background noise | Look for one audio assessment and a possible request to repeat. |

The program sends three to four seconds from the caller channel only. It observes up to 18 seconds of conversation after startup. It plays nothing locally and writes no audio or transcript. The summary reports checks, reasons for interruptions, resumptions and completed backend answers. The counts vary. The program exits with an error if the expected checks never complete, a stop remains unresolved, a reply signal or transcript is missing, or the session fails to close cleanly. A successful run alone cannot tell you whether the reply was appropriate or what a listener heard.

## Talk to the assistant

Only use speech you have permission to share. Use headphones because the example has no echo cancellation. Your input and output devices must support 24 kHz mono audio. Install PortAudio if your operating system requires it, such as `libportaudio2` on Debian or Ubuntu.

```sh
uv pip install -r requirements-mic.txt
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

## Change a rule and test it

Edit the prompts and callbacks in [policies.py](policies.py). Keep the questions and the expected answer labels in sync. [GuardrailRuntime](guardrail_runtime.py) handles interruptions. [VerifiedOutput](verified_output.py) aligns transcript and audio timestamps.

If an output transcript is still missing after 0.5 seconds, that audio can play **unchecked**. A check already in progress continues to hold its audio. Input checks also run while playback continues. Use a stricter release policy when partial playback would be unacceptable.

With the live dependencies installed, run the offline tests from this directory.

```sh
python -m unittest discover -v
```

The tests use local recordings and simulated service events. They never need an API key or a physical audio device. CI also checks the offline command without installed packages and lints the Python files with Ruff.
