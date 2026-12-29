# Trace meeting notes back to the speaker

A customer asks for better handoff notes. A few seconds later, an engineer offers to send a prototype. If a summary assigns that promise to the customer, a perfectly plausible action item goes to the wrong person.

Use [audio understanding](https://developers.openai.com/api/docs/guides/audio-understanding) to save a speaker-labeled transcript. Then use [Structured Outputs](https://developers.openai.com/api/docs/guides/structured-outputs) to produce a short brief. Each note cites one turn in the saved transcript. You can replay that turn before assigning any work.

## Check a promise offline

Start in an OpenAI Cookbook checkout with Python 3.14 and [uv](https://docs.astral.sh/uv/). The first run installs the dependencies. This example uses a synthetic conversation and fixed notes, so you can inspect the evidence without an API key.

```bash
cd examples/audio/speaker_aware_meeting_intelligence/sample
uv run --no-env-file --python 3.14 --locked python brief.py --out outputs/demo
```

Open `outputs/demo/brief.json`. Look for the action on turn 5. Speaker `S1` says “I will send a prototype” at 55.1 seconds. Speaker `S2` asks for a feature in the previous turn. A request and a promise can sound similar in a summary. Only the promise belongs on the action list.

From the sample directory, run `uv run --no-env-file --python 3.14 --locked python`. Read the same [synthetic transcript](https://github.com/openai/openai-cookbook/blob/main/examples/audio/speaker_aware_meeting_intelligence/sample/demo.json) as the script and number the turns from 1.

```python
from brief import DEMO, read_transcript

segments, digest = read_transcript(DEMO)
for turn, segment in enumerate(segments, 1):
    if turn in (4, 5):
        print(turn, segment.speaker, segment.start, segment.end)
        print(segment.text)
```

```text
4 S2 38.2 55.0
Exactly. We also need risks called out, especially compliance-sensitive promises, and we need to push action items into our CRM.
5 S1 55.1 70.3
I will send a prototype that includes speaker-aware transcripts, action items with evidence, and a redaction pass before CRM sync.
```

Now read the saved brief in the same session. Check that it came from this transcript before using a turn number to look up a speaker.

```python
import json
from pathlib import Path

report = json.loads(Path("outputs/demo/brief.json").read_text())
assert report["source_sha256"] == digest
action = next(note for note in report["notes"] if note["kind"] == "action")
source = action["evidence"]
print(report["status"])
print(action["text"])
print("Turn", action["turn"], source["speaker"], source["start"], source["end"])
```

```text
review_required
Send a prototype for the support handoff.
Turn 5 S1 55.1 70.3
```

## Look up evidence by turn number

In [brief.py](https://github.com/openai/openai-cookbook/blob/main/examples/audio/speaker_aware_meeting_intelligence/sample/brief.py), the model supplies a category, a short note, and a turn number. The code checks that number before indexing the transcript. Turn 0 would otherwise select the last speaker in Python.

The guard in `cite()` also rejects empty notes.

```python
if not 1 <= note.turn <= len(segments) or not note.text.strip():
    raise ValueError("Missing evidence or note text.")
evidence = segments[note.turn - 1]
text = note.text.strip()
masked = mask_contacts(text)
if note.kind == "topic" and (masked != text or text not in evidence.text):
    raise ValueError("The topic must appear in the cited turn.")
```

The evidence includes the speaker label, start and end times, and the full turn after whitespace trimming and basic contact masking. The topic must appear verbatim in its cited turn. Other notes can paraphrase the dialogue. The model can choose the wrong turn or misinterpret it. Check the claim against both the text and the recording. A label such as `S1` only distinguishes voices within the transcript.

Try a citation that’s in range but wrong. Change only the action’s turn in a fresh copy of the demo notes.

```python
from brief import cite, demo_brief

draft = demo_brief()
promise = next(note for note in draft.notes if note.kind == "action")
promise.turn = 4
wrong = next(row for row in cite(draft, segments) if row["kind"] == "action")
print(wrong["evidence"]["speaker"], wrong["text"])
```

```text
S2 Send a prototype for the support handoff.
```

Turn 4 mentions the CRM, but S2 never offers to send the prototype. The check accepts the turn number. A reviewer still needs to catch the attribution error. Exit Python to try the audio example.

## Try a recording

Install [FFmpeg](https://ffmpeg.org/download.html) on your `PATH` and set `OPENAI_API_KEY` in your environment. Use a project with access to `gpt-6.3-astra`. Start from the same sample directory. Use fresh output directories for each run.

This step sends a [16-second AMI Meeting Corpus clip](https://github.com/openai/openai-cookbook/blob/main/examples/audio/diarization/sample/samples/ami/ATTRIBUTION.md) and short replays to the Responses API. It can make up to five paid requests. Only use recordings you have permission to process. Keep the audio, response traces, transcripts, and notes private. The audio step runs before any text masking. After review and retries, remove the output directories you created in both samples. Deleting the brief alone leaves the unmasked transcript, replays, and response traces on disk.

```bash
cd ../../diarization/sample
uv run --no-env-file --python 3.14 --locked python diarize.py samples/ami/IS1009a-06m59s-07m15s.wav --model gpt-6.3-astra --out outputs/meeting --max-calls 5 --max-tool-calls 3 --max-replay-seconds 48 --reasoning-effort low --max-output-tokens 4096
```

Check `outputs/meeting/transcript.json` for a completed run and a discussion about remote controls. Listen for overlapping speech. Compare the transcript with the recording and remove sensitive details before sending the text. The example masks common email and US phone patterns. It can miss other contact details and names.

In [`extract()`](https://github.com/openai/openai-cookbook/blob/main/examples/audio/speaker_aware_meeting_intelligence/sample/brief.py), the model receives only the numbered dialogue. The application keeps the timestamps so it can look them up when the brief comes back.

```python
def extract(segments: list[Segment]) -> Brief:
    turns = [
        {"turn": i, "speaker": row.speaker, "text": row.text}
        for i, row in enumerate(segments, 1)
    ]
    with OpenAI(timeout=90, max_retries=0) as client:
        response = client.responses.parse(
            model=MODEL,
            instructions=INSTRUCTIONS,
            input=json.dumps(turns, ensure_ascii=False),
            text_format=Brief,
            reasoning={"effort": "low"},
            max_output_tokens=3072,
            store=False,
        )
    if response.status != "completed" or response.output_parsed is None:
        raise ValueError("No complete brief.")
    return response.output_parsed
```

The next command makes one paid text request. It sends only the numbered turns, anonymous speaker labels, and masked text from the saved transcript.

```bash
cd ../../speaker_aware_meeting_intelligence/sample
uv run --no-env-file --python 3.14 --locked python brief.py --live ../../diarization/sample/outputs/meeting/transcript.json --out outputs/ami
```

Open `outputs/ami/brief.json`. Check whether the topic matches the conversation. The speakers discuss their experience with remote controls. Nobody commits to delivering anything. Treat a proposed next step as a suggestion, and challenge any claimed commitment.

## Retry just the brief

If the summary fails, stay in the meeting sample directory. Rerun only `brief.py` with the same transcript and a new `--out` directory. You can close the terminal between steps. The script reads the saved JSON and has no audio upload path.

Every brief has `status` set to `review_required`. Before passing a note to a colleague, check the source file hash, the speaker, the timestamp, and whether the words support the claim. The [sample README](https://github.com/openai/openai-cookbook/blob/main/examples/audio/speaker_aware_meeting_intelligence/sample/README.md) covers the input format and how to evaluate actions and missed promises.
