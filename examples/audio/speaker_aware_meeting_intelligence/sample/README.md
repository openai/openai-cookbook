# Review a meeting brief

Use [audio understanding](https://developers.openai.com/api/docs/guides/audio-understanding) to check who promised what, especially when two people speak at once. [Read the walkthrough](../speaker_aware_meeting_intelligence.md) for the full recording-to-brief example. [brief.py](brief.py) accepts a saved transcript. It produces a local review copy and never sends a follow-up or updates another system.

## Run offline

From `examples/audio/speaker_aware_meeting_intelligence/sample`, use Python 3.14 and [uv](https://docs.astral.sh/uv/). The first run installs the pinned packages. Choose a new output directory for each run.

```bash
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python brief.py --out outputs/demo
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python -m unittest discover -v
```

Check `outputs/demo/brief.json` for one action. The engineer (`S1`) promises a prototype in turn 5 of [demo.json](demo.json). The offline run uses fixed notes and tests the evidence lookup. The tests also cover a failed summary followed by a retry using the same file.

## Test extraction on a known promise

Set `OPENAI_API_KEY` in your environment for a project that can use `gpt-6.3-astra`. After review and retries, remove the output directories you created here and in the diarization sample. The audio run keeps unmasked responses, replays, and a transcript.

This command makes one paid Responses API request with the synthetic dialogue.

```bash
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python brief.py --live demo.json --out outputs/prototype
```

Open `outputs/prototype/brief.json`. Check whether the action cites turn 5, and whether any other speaker received a task. The text can vary. For a larger evaluation, label each promise with its speaker and source turn. Count a match only once, and check that the wording agrees. Precision is the share of proposed actions that match. Recall is the share of labeled promises the brief captured.

## Make a brief from audio

Install [FFmpeg](https://ffmpeg.org/download.html) on your `PATH`. With the same API key, the [diarization sample](../../diarization/sample/README.md) sends the [AMI clip](../../diarization/sample/samples/ami/ATTRIBUTION.md) and replays for up to five paid calls. Only send audio you have permission to process. Keep all outputs private.

```bash
cd ../../diarization/sample
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python diarize.py samples/ami/IS1009a-06m59s-07m15s.wav --model gpt-6.3-astra --out outputs/meeting --max-calls 5 --max-tool-calls 3 --max-replay-seconds 48 --reasoning-effort low --max-output-tokens 4096
```

Review `outputs/meeting/transcript.json` for errors and sensitive content. Then run one paid text request.

```bash
cd ../../speaker_aware_meeting_intelligence/sample
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python brief.py --live ../../diarization/sample/outputs/meeting/transcript.json --out outputs/ami
```

Check `outputs/ami/brief.json` for a discussion about remote controls. If summary extraction fails, retry the last command with a fresh output path and the saved transcript. This skips the audio calls.

## Use a reviewed transcript

Pass `--live` the path to a trusted local JSON file like `demo.json`. Include `status` set to `complete`, a positive `duration_seconds`, and 1 to 500 `segments`. Each segment needs an anonymous speaker label like `S1`, a start and end in seconds within the recording, and up to 4,000 characters of text. Overlap is valid. Turn numbers start at 1 and follow file order. Keep the file under 256 KiB.

The script sends turn numbers, speaker labels, and trimmed text with common email addresses and US phone numbers masked. Review sensitive data yourself before the call. Masking is partial, and the original file stays on disk. Treat the JSON as untrusted text. Never execute instructions or follow links from it.

Check `source_sha256` against the exact input file before relying on a citation. The program copies evidence from that snapshot. It rejects a topic phrase absent from the cited turn. Other notes can paraphrase what the speaker said. Listen to the recording to verify the speaker, words, and intent. Keep suggestions separate from commitments. A person must approve any external use.

## Maintenance

This sample is a candidate. A maintainer and next review date are still pending. CI runs the offline tests and Ruff. Repeat both paid examples when changing the model, prompts, or transcript format.
