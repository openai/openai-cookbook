# Audio understanding diarization sample

Send a recording to an audio understanding model, save its first transcript, and let
it review uncertain passages with audio tools. The output contains words,
anonymous speaker labels, and timestamps. Longer recordings run in consecutive
windows, carrying voice examples forward to help preserve speaker labels.

This sample adapts the audio handling, prompts, speaker examples, and acoustic
checks from an executed AMI diarization harness. The API loop is a small Python
application using function calls. See [PROVENANCE.md](PROVENANCE.md) for the
changes and [VALIDATION.md](VALIDATION.md) for the original benchmark checks.

Start with [diarize.py](diarize.py) for the review loop and [audio_tools.py](audio_tools.py) for the tool definitions. [evaluate.py](evaluate.py) scores the draft and final transcripts against a reference. To try the evaluator without API access, [run the offline demo](#run-offline-first).

## Run offline first

Start in `examples/audio/diarization/sample` with Python 3.14 and [uv](https://docs.astral.sh/uv/). The offline evaluator uses synthetic fixtures and needs no API credentials. The first run installs the dependencies.

```bash
uv run --no-env-file --python 3.14 --with-requirements requirements.txt --with-requirements requirements-eval.txt python evaluate.py --reference examples/reference.json --prediction examples/final.json --draft examples/draft.json --out outputs/evaluation-demo
```

Open `outputs/evaluation-demo/report.html`. Expect a draft word error rate of 28.57% and an exact diarization error rate of 60%. The final fixture matches the reference. Choose a fresh `--out` directory each time.

## Try the bundled AMI worked example

Install [FFmpeg](https://ffmpeg.org/download.html) on your PATH. Set `OPENAI_API_KEY` in the environment. The default model is `gpt-6.3-astra`. Use `OPENAI_AUDIO_MODEL` or `--model` only for another model that supports [audio input](https://developers.openai.com/api/docs/guides/audio-understanding) and function calling on the Responses API.

The first command sends the [16-second AMI recording](samples/ami/README.md) and replays to the API. It makes up to five paid calls. The second command scores the draft and final transcript locally. Only send audio you have permission to share. Keep recordings, traces, reports and transcripts private.

When you finish reviewing the results, delete the output directories you created. The commands below save local audio, transcripts, traces and scores in `outputs/ami-worked-example` and `outputs/ami-worked-example-review`.

```bash
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python diarize.py samples/ami/IS1009a-06m59s-07m15s.wav --out outputs/ami-worked-example --max-calls 5 --max-tool-calls 3 --max-replay-seconds 48 --reasoning-effort low --max-output-tokens 4096
uv run --no-env-file --python 3.14 --with-requirements requirements.txt --with-requirements requirements-eval.txt python evaluate.py --run outputs/ami-worked-example --reference samples/ami/IS1009a-06m59s-07m15s.reference.json --audio samples/ami/IS1009a-06m59s-07m15s.wav --out outputs/ami-worked-example-review
```

Open `outputs/ami-worked-example-review/report.html` to compare the reference,
draft, and final transcript, with WER and both DER scores. Inference uses your
API project; evaluation runs locally. Reference files are used only by the evaluator.

For the longer context used in the cookbook, run
`samples/ami/IS1009a-02m59s-10m59s.wav` and its matching reference instead.
The worked-example passage begins at 240 seconds in that file. Running the
16-second clip alone omits the earlier speaker context, so its predictions can differ.

## Run your recording

For the remaining commands, create a Python 3.12 environment with `uv venv --python 3.12`, activate it with `source .venv/bin/activate`, and install the base dependencies with `uv pip install -r requirements.txt`. The `diarize.py` commands send the specified recording to the API and incur charges. Use trusted local files. The sample reads settings from your environment, without loading `.env` files.

Start with 15–60 seconds of speech. WAV, MP3, M4A, and FLAC inputs are normalized
to mono, 16 kHz PCM WAV before sending audio to the API.

```bash
python diarize.py recording.wav --out outputs/my-recording
```

The first request creates a draft without tools. The model then chooses a span
to replay. The app returns the actual WAV bytes, and the model can revise its
transcript or request another check. A completed run requires at least one
replay of the current audio window.

Choose a new output directory for each run; existing results are not overwritten.

## Add acoustic tools

```bash
uv pip install -r requirements-tools.txt
python diarize.py recording.wav \
  --tools replay,vad,speakers,align \
  --out outputs/with-tools
```

| Tool | What the model receives |
| --- | --- |
| `replay_audio` | A selected audio clip, source timestamps, gain, speed, and a hash. |
| `detect_speech` | Silero VAD speech intervals and detector scores. |
| `compare_speakers` | ECAPA similarities to prior voice examples or isolated turns in the current candidate. |
| `align_words` | Bounded wav2vec2 CTC timing suggestions for the supplied English text. |

The model decides which optional tools to call and whether to accept their
suggestions. The app never automatically replaces its final transcript with
an acoustic tool's output. Alignment preserves words and speaker labels; it
cannot repair missing words or resolve overlapping voices. Speaker similarities
are not identity probabilities, and voice examples can carry a wrong label.

These optional tools run on CPU. The pinned PyTorch build on Apple silicon requires macOS 14 or later. The first speaker-comparison or alignment call downloads
public model weights; allow several minutes and roughly 1 GB for the weights,
in addition to the installed dependencies.
The cache is `.cache/` beside the source files. Set `AUDIO_TOOL_CACHE` to use
another directory. Dependencies and model weights retain their own licenses.
The optional dependency pins keep the TorchAudio forced-alignment API available.

## Inspect the result

```text
outputs/my-recording/
  transcript.json           Combined transcript; timestamps refer to the recording
  run.json                  Model, audio hash, configuration, and limits
  window-000/
    input.json              Window offset and speaker-example ranges
    draft.json              First transcript, before tool use
    final.json              Final model transcript, when the window completed
    last-valid.json         Most recent usable candidate
    trace.jsonl             Model calls, usage, tool arguments, and results
    responses/              API responses, including incomplete responses
    replays/                Audio clips saved by the replay tool
```

A run can stop after saving a clip. To check which clips the model received,
match their SHA-256 hashes to `replay_hashes_delivered` in `trace.jsonl`.

Check `transcript.json.status` before using the result. `complete` means all
windows finished; `partial` retains usable drafts or earlier windows after a
failure; `failed` means no usable window was saved. A handled failure also writes
`error.json` in that window. Completion and schema validation do not establish transcript
accuracy. Compare the draft, replay clips, and final output, and evaluate
speaker attribution, words, and timing separately on your own recordings.

Within each window's files, times start at zero. The combined transcript adds
the window offset. Simultaneous speech remains overlapping. Speaker IDs belong
to this recording, and continuity across windows is a model prediction.

## Evaluate against ground truth

The evaluator runs **after inference** and makes no model calls. Supply a human
reference for the same audio span, with timestamps starting at the same zero.

~~~bash
uv pip install -r requirements-eval.txt
python evaluate.py --run outputs/my-recording \
  --reference reference.json --audio recording.wav \
  --out outputs/my-evaluation
~~~

Open **outputs/my-evaluation/report.html** in a browser. It contains reference,
draft, and final transcripts side by side, speaker timelines, word differences,
audio playback, and WER/DER scores. Selecting a time range changes the view, not
the scores. **metrics.json** retains the counts, settings, mappings, and input
hashes. Audio is optional; when supplied, the report folder includes a WAV copy.

The reference JSON needs **duration_seconds** and a **segments** list. Every
segment has speaker, start, end, and text, as in
[examples/reference.json](examples/reference.json). The duration defines the
full scoring span, including annotated silence. If your corpus has separate
diarization boundaries, supply **diarization_segments** with speaker, start,
and end; DER uses those intervals, while WER uses the text-bearing segments.

- **WER:** word substitutions, deletions, and insertions divided by reference
  words, using [JiWER](https://jitsi.github.io/jiwer/). The sample ignores case
  and punctuation but retains fillers, repetitions, and number spellings.
  It orders segments by start time and ignores speaker labels. Overlap ordering
  and spellings such as “anyone” versus “any one” can affect this score.
- **DER:** missed speech, false alarms, and speaker confusion divided by
  reference speaker time, using
  [pyannote.metrics](https://pyannote.github.io/pyannote-metrics/reference.html).
  Every run computes **exact DER** with zero collar and **DER ±250 ms**,
  excluding 250 ms on each side of reference boundaries from both annotations.
  Both include overlap by default. Each grader uses its own scored speaker time
  and optimal label mapping, independently for draft and final.

No extra flag is needed to get both scores. The report and metrics.json include
**der_exact** and **der_250ms**, each with its error components, denominator, and
speaker mapping. Transcript colors use the exact DER mapping. For compatibility,
the original der field still follows --collar (zero by default); changing that
option does not replace either standard grader. Use **--skip-overlap** to exclude
overlapping reference speech from both graders. The report records the settings.
Rates can exceed 100%; a zero denominator
produces an unavailable rate. Incomplete runs are rejected unless you pass
**--allow-partial**, which scores against the entire reference and marks the
result as partial. Ground truth never enters the inference tool loop.

For another harness, use **--prediction final.json --draft draft.json** in place
of --run. Both files must use recording-relative timestamps. No API key is
needed for evaluation.

### Prepare an AMI reference

Install `requirements-eval.txt` first. Each XML member the converter reads can be at most 16 MiB.

To prepare additional excerpts, obtain the [AMI manual annotations](https://groups.inf.ed.ac.uk/ami/corpus/)
and the matching [word-only RTTM and UEM files](https://github.com/pyannote/AMI-diarization-setup).
Keep the full source archives outside the sample package and follow their data terms.

~~~bash
python prepare_ami.py --annotations /path/to/annotations.zip \
  --rttm /path/to/IS1009a.rttm --uem /path/to/IS1009a.uem \
  --meeting IS1009a --start 419 --end 435 \
  --out outputs/ami-reference.json
~~~

Create the matching 16-second audio crop for inference and evaluation:

~~~bash
ffmpeg -i IS1009a.Array1-01.wav -ss 419 -t 16 -ac 1 -ar 16000 excerpt.wav
python diarize.py excerpt.wav --out outputs/ami-run
python evaluate.py --run outputs/ami-run \
  --reference outputs/ami-reference.json --audio excerpt.wav \
  --out outputs/ami-review
~~~

The converter
retains human words in their annotated utterances, uses the supplied RTTM for
DER, and verifies that the complete crop lies inside the UEM evaluation region.
Words crossing the crop boundary are retained in full; cuts at pauses are easier
to assess. Source hashes and excluded untimed-word counts are recorded.
The bundled AMI clips already have matching references; use this converter for
other spans. The JSON fixtures under `examples/` remain synthetic.
See [VALIDATION.md](VALIDATION.md) for the saved AMI check.

## Set limits and adapt the harness

```bash
python diarize.py recording.wav --out outputs/bounded-run \
  --window-seconds 60 --max-calls 8 --max-tool-calls 8 \
  --max-replay-seconds 180 --max-seconds 300
```

Limits apply **per window**. Defaults are 240-second windows, 16 model calls,
24 tool attempts, 1,440 seconds of replayed source audio, 900 seconds elapsed,
and 12,000 output tokens per model call. Time limits are checked between steps;
a local model download or tool operation can run past the deadline. API requests
have timeouts and no automatic retries. This is recorded-file processing, not a
live microphone stream, and these defaults are application choices rather than
API limits.

The complete conversation is carried forward within each window, including
reasoning items and tool-call IDs. This keeps the example easy to inspect but
resends earlier context. More windows, replays, and model calls add API usage.

- Change `PROMPT` and `REVIEW` in `diarize.py` for your transcription requirements.
- Reuse `run_recording(client, audio, out, options)` in your service, or replace
  `AudioTools.execute()` with your tool dispatcher.
- Keep audio bytes attached to replay results and preserve source-time offsets.
- Supply your own acoustic implementations in `acoustic_tools.py` if needed.
  The included aligner is English-only. An automatic speaker-reconciliation
  pass is not included; the model uses examples and speaker comparisons.

See OpenAI's [function-calling guide](https://developers.openai.com/api/docs/guides/function-calling)
and [reasoning-state guidance](https://developers.openai.com/api/docs/guides/reasoning)
for the tool loop and conversation history.

## Run the tests

Run these commands from `examples/audio/diarization/sample` in a Cookbook checkout with FFmpeg and uv installed. The tests run offline after dependency installation.

```bash
uv run --no-env-file --python 3.14 --with-requirements requirements.txt --with-requirements requirements-eval.txt python -m unittest discover -v
uv run --no-env-file --project ../../../../.github --locked ruff check --select E4,E7,E9,F,I --target-version py312 .
uv run --no-env-file --project ../../../../.github --locked ruff format --check .
```

The tests use synthetic transcripts, a bundled AMI recording and scripted responses. They make no API calls.
Keep credentials and generated transcripts out of version control. The output
folder can contain clips and transcripts from your recording.

This sample is a maintenance candidate. A maintainer and review date are pending.
