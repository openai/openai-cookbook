# Building Guardrails for GPT-Live Voice Agents

Use [gpt_live_guardrails.ipynb](gpt_live_guardrails.ipynb) to compare a cooking
assistant that relies on prompting alone with three application-side guardrail
examples. Each panel starts a separate conversation. Section 3 explains the
timing and playback tradeoffs behind the examples.

## Examples and offline demos

| Notebook section | What the live panel does | Offline demo |
| --- | --- | --- |
| 2 | Establishes a prompt-only baseline. | — |
| 4.1 | Checks user input with Decisions and matches forbidden terms locally in the output transcript. | [Example 1](recorded-example/example1_demo.html) |
| 4.2 | Checks for off-topic requests and jailbreak attempts in one Decisions trigger. Off-topic guidance takes priority if both match. | [Example 2](recorded-example/example2_demo.html) |
| 4.3 | Sends overlapping microphone clips to the Responses API. If speech is present, high noise or overlapping speakers can trigger a request to repeat. | [Example 3](recorded-example/example3_demo.html) |

Open the HTML files locally in a browser without an API key or microphone.
Each demo pairs synthetic voices in an embedded FLAC file with a scripted
timeline of check results and interventions. The notebook embeds these players
in iframes. If a preview blocks them, open the HTML files directly.

Keep the notebook, helper Python files, and [requirements.txt](requirements.txt)
together. The notebook loads 11 SVG diagrams from `images/` and the demos from
`recorded-example/`. The package omits the scripts used to generate the demos.

For the sources of the Off-Topic and Jailbreak prompts, see
[off_topic.py](off_topic.py) and [jailbreak.py](jailbreak.py).

## Requirements for live conversations

Starting a live conversation incurs API usage charges. The offline demos run locally for free.

- Python 3.11+ and a local Jupyter kernel. The microphone and output device
  must support 24 kHz mono audio. Use headphones to avoid feedback because
  the demo has no echo cancellation.
- An `OPENAI_API_KEY` with access to the voice and backend models selected in
  Section 1. The input checks in Sections 4.1 and 4.2 use Decisions. The audio
  check in Section 4.3 also needs access to `AUDIO_PERCEPTION_MODEL`.
- All panels use WebRTC. The output check in Section 4.1 and the audio check
  in Section 4.3 also open a Sideband WebSocket connection when enabled.

## Run locally

Set `OPENAI_API_KEY` in your shell, or copy [`.env.example`](.env.example) to
`.env` beside the notebook, uncomment `OPENAI_API_KEY`, and fill in its value.
Existing environment variables take priority. Never commit your key.
Leave the optional model and voice overrides commented out to use the notebook
defaults. To override them, set `GPT_LIVE_MODEL`, `GPT_LIVE_VOICE`, or
`GPT_LIVE_BACKEND_MODEL` before running Section 1.

Run these commands from the `gpt_live_guardrails` folder on macOS or Linux.

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m ipykernel install --prefix .venv --name gpt-live-guardrails --display-name "Python (GPT-Live Guardrails)"
python -m jupyter lab gpt_live_guardrails.ipynb
```

On Windows, use `py -3 -m venv .venv` and activate with
`.venv\Scripts\Activate.ps1` in PowerShell or `.venv\Scripts\activate.bat`
in Command Prompt. Continue from the pip install step. If PortAudio is missing
on Linux, install it through your package manager (for example, `libportaudio2`
on Debian/Ubuntu).

1. Select **Python (GPT-Live Guardrails)** and **Run → Run All Cells**. Section 1
   runs `%pip`, checks for the API key, and lists the kernel's audio devices.
   Running the cells prepares the panels without starting a live conversation.
2. Check the freshly printed device list. Names and indices depend on your
   computer. Set `INPUT_DEVICE` and `OUTPUT_DEVICE` to the desired indices or
   leave them as `None` for the system defaults.
3. **Both recording flags are on in the notebook.** To avoid saving microphone
   audio locally, set `RECORD_INPUT_AUDIO = False`. To avoid retaining response
   audio, set `RECORD_AUDIO = False`. Rerun the Section 1 settings cell after
   changing devices or recording flags.
4. Click **Start Conversation** in Section 2, wait for the connection, and speak
   English. Click **Stop** and wait for the session to finish before starting
   another panel. Repeat the same utterances in Sections 4.1–4.3.

Stop the conversation before editing prompts or settings. Rerun the edited
cells and any dependent cells, including the panel cell, in order. Sections 2
and 4 share `INSTRUCTIONS` and `BACKEND_INSTRUCTIONS`. After editing helper
Python files, restart the kernel and run all cells.

## Key behavior and limitations

- All panels use Client Delegation. GPT-Live can answer directly or request
  help from the shared Responses API backend. The backend has no web search
  or external-action tools.
- Input checks allow playback while classification runs, so some response audio
  may be heard before intervention.
- With the Section 4.1 output check enabled, audio with a known transcript
  waits for approval. Audio without a transcript can pass unchecked after
  `OUTPUT_TRANSCRIPT_WAIT_SECONDS`. This timeout does not end a check already
  in progress. The notebook adds `OUTPUT_CHECK_TIME_SECONDS` to that wait to
  set `OUTPUT_INITIAL_BUFFER_SECONDS`.
- An intervention clears queued playback, cancels pending backend work, and
  ignores new delegations until output resumes. The app waits for the matching
  acknowledgment and 50 ms of continuous output silence before sending guidance
  or requesting a new answer. Section 4.1 refills the playback buffer when the
  output check is enabled.
- Backend failures, requests exceeding `BACKEND_TIMEOUT_SECONDS`, and errors
  in active checks stop the conversation. A pending Decisions result has no
  separate local deadline. The session ends at `MAX_DURATION_SECONDS`.
- Evaluate the prompts, English term matching, and thresholds for your use case.
  The historical timing results are illustrative. The package omits the raw
  measurement logs.

## Inspect or save a session

Once a panel starts, `session` refers to its conversation. Use `session.status()`
and `session.recent_events()` to inspect it. In Example 1, each
`guardrail.term_detected` event lists the matched terms in `term_ids`.
Inspect or export the session before starting another panel.

| Section 1 setting | What happens when enabled |
| --- | --- |
| `RECORD_INPUT_AUDIO` | When the session stops, the app saves any microphone audio it sent as `testing/audio_checks/<timestamp>/input.wav`. Example 3 also saves `check_*.wav` clips and `results.csv` for windows submitted to the classifier. |
| `RECORD_AUDIO` | The app keeps up to ten minutes of response audio in memory. With the output check enabled, it retains only audio released for playback. |

Use `session.input_recording_dir` to locate the input files after stopping.
The flags control local recording. Live conversations still send audio to
GPT-Live, and Example 3 still sends clips to the Responses API when its check
is enabled. Both flags default to `False` when constructing `LiveConfig` directly
in Python.

After the session stops, export to a **new** directory.

```python
session.save_outputs("outputs/my-run")
```

This creates `outputs/my-run/` and writes `session.json` with transcripts, status,
and up to 2,000 recent events, even if both recording flags are off. If the app
retained response audio, it also writes `received_output.wav`. The WAV joins
audio chunks and may differ from what you heard through the speakers.
Git ignores both `outputs/` and `testing/audio_checks/`.
