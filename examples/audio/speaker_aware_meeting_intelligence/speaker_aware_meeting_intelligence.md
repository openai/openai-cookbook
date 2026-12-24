# Trace meeting notes back to the speaker

A customer asks for better handoff notes. A few seconds later, an engineer offers to send a prototype. If a summary assigns that promise to the customer, a perfectly plausible action item goes to the wrong person.

Use [audio understanding](https://developers.openai.com/api/docs/guides/audio-understanding) to save a speaker-labeled transcript. Then use [Structured Outputs](https://developers.openai.com/api/docs/guides/structured-outputs) to produce a short brief. Each note cites one turn in the saved transcript. You can replay that turn before assigning any work.

## Check a promise offline

Start in an OpenAI Cookbook checkout with Python 3.14 and [uv](https://docs.astral.sh/uv/). The first run installs the dependencies. This example uses a synthetic conversation and fixed notes, so you can inspect the evidence without an API key.

```bash
cd examples/audio/speaker_aware_meeting_intelligence/sample
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python brief.py --out outputs/demo
```

Open `outputs/demo/brief.json`. Look for the action on turn 5. Speaker `S1` says “I will send a prototype” at 55.1 seconds. Speaker `S2` asks for a feature in the previous turn. A request and a promise can sound similar in a summary. Only the promise belongs on the action list.

## Look up evidence by turn number

In [brief.py](https://github.com/openai/openai-cookbook/blob/main/examples/audio/speaker_aware_meeting_intelligence/sample/brief.py), the model supplies a category, a short note, and a turn number. The code checks that number before indexing the transcript. Turn 0 would otherwise select the last speaker in Python.

```python
if not 1 <= note.turn <= len(segments):
    raise ValueError("Missing evidence.")
evidence = segments[note.turn - 1]
text = note.text.strip()
masked = mask_contacts(text)
if note.kind == "topic" and (masked != text or text not in evidence.text):
    raise ValueError("The topic must appear in the cited turn.")
```

The evidence includes the speaker label, start and end times, and the full turn after whitespace trimming and basic contact masking. The topic must appear verbatim in its cited turn. Other notes can paraphrase the dialogue. The model can choose the wrong turn or misinterpret it. Check the claim against both the text and the recording. A label such as `S1` only distinguishes voices within the transcript.

## Try a recording

Install [FFmpeg](https://ffmpeg.org/download.html) on your `PATH` and set `OPENAI_API_KEY` in your environment. Use a project with access to `gpt-6.3-astra`. Start from the same sample directory. Use fresh output directories for each run.

This step sends a [16-second AMI Meeting Corpus clip](https://github.com/openai/openai-cookbook/blob/main/examples/audio/diarization/sample/samples/ami/ATTRIBUTION.md) and short replays to the Responses API. It can make up to five paid requests. Only use recordings you have permission to process. Keep the audio, response traces, transcripts, and notes private. The audio step runs before any text masking. After review and retries, remove the output directories you created in both samples. Deleting the brief alone leaves the unmasked transcript, replays, and response traces on disk.

```bash
cd ../../diarization/sample
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python diarize.py samples/ami/IS1009a-06m59s-07m15s.wav --model gpt-6.3-astra --out outputs/meeting --max-calls 5 --max-tool-calls 3 --max-replay-seconds 48 --reasoning-effort low --max-output-tokens 4096
```

Check `outputs/meeting/transcript.json` for a completed run and a discussion about remote controls. Listen for overlapping speech. Compare the transcript with the recording and remove sensitive details before sending the text. The example masks common email and US phone patterns. It can miss other contact details and names.

The next command makes one paid text request. It sends only the numbered turns, anonymous speaker labels, and masked text from the saved transcript.

```bash
cd ../../speaker_aware_meeting_intelligence/sample
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python brief.py --live ../../diarization/sample/outputs/meeting/transcript.json --out outputs/ami
```

Open `outputs/ami/brief.json`. Check whether the topic matches the conversation. The speakers discuss their experience with remote controls. Nobody commits to delivering anything. Treat a proposed next step as a suggestion, and challenge any claimed commitment.

## Retry just the brief

If the summary fails, stay in the meeting sample directory. Rerun only `brief.py` with the same transcript and a new `--out` directory. You can close the terminal between steps. The script reads the saved JSON and has no audio upload path.

Every brief has `status` set to `review_required`. Before passing a note to a colleague, check the source file hash, the speaker, the timestamp, and whether the words support the claim. The [sample README](https://github.com/openai/openai-cookbook/blob/main/examples/audio/speaker_aware_meeting_intelligence/sample/README.md) covers the input format and how to evaluate actions and missed promises.
