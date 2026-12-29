# Migrate from Whisper to GPT-Transcribe and GPT-Live-Transcribe

Start with two questions. Do you have the entire recording? When does your application need the first words?

A meeting recorder can upload a finished file and still display text as it arrives. A captioning app needs to send audio while someone is speaking. The [Python example](https://github.com/openai/openai-cookbook/tree/main/examples/audio/transcription_migration) compares both approaches on the same short recording.

## Choose a migration path

| Your application needs | Model | How to receive the transcript |
| --- | --- | --- |
| A transcript of an uploaded recording | `gpt-transcribe` | Read `text` from the JSON response. |
| Incremental text for a finished recording | `gpt-transcribe` | Upload the file with `stream=True` and wait for `transcript.text.done`. |
| Captions as audio arrives | `gpt-live-transcribe` | Send audio over Realtime and commit the turn to get the final transcript. |
| Transcription that begins after you commit a turn | `gpt-transcribe` | Use a Realtime WebSocket and commit each turn explicitly. |

OpenAI has [scheduled the shutdown of `whisper-1`](https://developers.openai.com/api/docs/deprecations#2026-08-26-transcription-models) for February 26, 2027. Check whether your application depends on word timestamps, subtitle formats, speaker labels or translation before you switch. The four paths here return transcript text. See the [specialized workflows](https://developers.openai.com/api/docs/guides/transcription#existing-integrations-with-deprecated-models) if you need other outputs.

## Run the same clip four ways

Use Python 3.14 and [uv](https://docs.astral.sh/uv/) from a checkout of [openai-cookbook](https://github.com/openai/openai-cookbook). Check the bundled WAV file first. This verifies its contents and audio format without sending it to OpenAI.

```bash
cd examples/audio/transcription_migration
uv run --no-env-file --python 3.14 --locked python transcribe.py
```

```text
Public WAV verified. Use --live for four paid transcriptions.
```

The [offline tests](#check-the-example-offline) also replay the file and Realtime events. Run the remaining commands from this directory.

For the live comparison, set `OPENAI_API_KEY` in your shell with access to both models. The following command incurs charges for two file transcriptions and two Realtime turns. It uses a public recording from the repository. It needs no microphone, closes both sessions and prints the results without saving them.

```bash
uv run --no-env-file --python 3.14 --locked python transcribe.py --live
```

Look for the same details in each result. The caller wants a table for **two**, under **Maya**, on **August 7** at **7 p.m.** The sample counts partial updates in `deltas`. The count can change between runs. Differences like “7” and “seven” preserve the booking details.

## Migrate file uploads

Keep `POST /v1/audio/transcriptions`. In [`transcribe_file`](https://github.com/openai/openai-cookbook/blob/main/examples/audio/transcription_migration/transcribe.py), the same SDK call handles both file modes.

1. Replace the old model ID with `gpt-transcribe` and request JSON.
2. Replace the old single `language` hint with `languages`, such as `["en", "fr"]` for a bilingual conversation. Send only one of these fields. The sample uses `["en"]`.
3. Use `prompt` for context and `keywords` for likely terms. The sample supplies the restaurant setting and the name Maya. Try representative recordings without those terms to check for false insertions.
4. For streamed output, use `transcript.text.delta` to preview text. Replace that preview with the text in `transcript.text.done`. A disconnected stream with only partial text has no final result.

### Compare the file requests

If your Whisper request used `language="en"`, keep the WAV file and move that hint into the `languages` array. These excerpts from the paid example use an asynchronous client. The sample reads the WAV bytes once and reuses them for both file requests.

```python
FILE_MODEL = "gpt-transcribe"
LIVE_MODEL = "gpt-live-transcribe"
HINTS = {
    "prompt": "A customer making a restaurant reservation.",
    "keywords": ["Maya"],
    "languages": ["en"],
}
```

With `stream=False`, read the text directly. With `stream=True`, count partial updates and use the final event for the saved transcript.

```python
async def transcribe_file(client, wav, *, stream):
    response = await client.audio.transcriptions.create(
        model=FILE_MODEL,
        file=("reservation.wav", wav, "audio/wav"),
        response_format="json",
        stream=stream,
        **HINTS,
    )
    if not stream:
        return result(response.text, response)

    deltas = 0
    async with response:
        async for event in response:
            if event.type == "transcript.text.delta":
                deltas += 1
            elif event.type == "transcript.text.done":
                return result(event.text, event, deltas)
            elif event.type == "error":
                raise RuntimeError("File transcription failed.")
    raise RuntimeError("File stream ended before the final transcript.")
```

In the [streaming test](https://github.com/openai/openai-cookbook/blob/main/examples/audio/transcription_migration/test_transcribe.py), the only delta says `draft` and the final event says `final`. The sample returns this result.

```json
{"text": "final", "languages": [], "deltas": 1}
```

The response field `languages` contains model predictions. An empty array is valid even when the transcript contains speech. Read the [file transcription guide](https://developers.openai.com/api/docs/guides/speech-to-text) for supported files and request options.

For example, a French file response can contain these fields.

```json
{
  "text": "Bonjour, pouvez-vous m'entendre ?",
  "languages": [{"code": "fr"}]
}
```

The sample's `result` helper extracts each language code, so this response gives `["fr"]`. It leaves an empty list empty and reports `null` when the field is absent.

## Migrate live audio

For a live captioning integration using `gpt-realtime-whisper`, select `gpt-live-transcribe` in the transcription session. The example opens a fresh server-side WebSocket for each comparison with `intent=transcription`. Keep the API key on the server.

- **Configure the session.** Set `type` to `transcription`, specify 24 kHz mono PCM16 and set `turn_detection` to `null`. For both models, remove the singular `language` hint and set `languages` to `["en"]` in the input transcription settings for this clip. Wait for `session.updated` before sending audio. The sample uses `delay="low"` only for the live model.
- **Send the audio.** Strip the WAV container and send base64-encoded audio frames through `input_audio_buffer.append`. The live path paces the recording in chunks of up to 100 ms. For the committed-turn path, send the same frames without pacing. Both paths call `input_audio_buffer.commit` once.
- **Reconcile events.** The live model can send partial text before the server acknowledges the commit. Track partials by `item_id` and use the final transcript for the committed item. The live model omits detected languages, which the example displays as `null`.

### Compare the Realtime sessions

Here is the transcription part of a legacy captioning session.

```json
{"model": "gpt-realtime-whisper", "language": "en"}
```

The example shares one session configuration between the two new models. Pass `LIVE_MODEL` for captions or `FILE_MODEL` to transcribe a committed turn. Both paths use `RATE = 24_000`. The `pcm` argument contains the frames from the WAV file without the header.

```python
async def transcribe_turn(client, pcm, *, model):
    live = model == LIVE_MODEL
    transcription = {"model": model, **HINTS}
    if live:
        transcription["delay"] = "low"
    session = {
        "type": "transcription",
        "audio": {
            "input": {
                "format": {"type": "audio/pcm", "rate": RATE},
                "turn_detection": None,
                "transcription": transcription,
            }
        },
    }

    async with client.realtime.connect(
        extra_query={"intent": "transcription"}
    ) as connection:
        await connection.session.update(session=session)
        while True:
            event = await receive_event(connection)
            if event.type == "session.updated":
                if event.session.audio.input.transcription.model != model:
                    raise RuntimeError("Unexpected transcription model.")
                break
        async with asyncio.TaskGroup() as tasks:
            tasks.create_task(send_turn(connection, pcm, paced=live))
            final = tasks.create_task(receive_turn(connection))
        return final.result()
```

### Match a final transcript to the right turn

The receiver keeps a count for each item, even before the commit acknowledgment arrives. Here is the receiver from `transcribe.py`.

```python
async def receive_turn(connection):
    # A live delta can arrive before the server acknowledges the commit.
    deltas = {}
    committed_id = None
    while True:
        event = await receive_event(connection)
        if event.type == "input_audio_buffer.committed":
            committed_id = event.item_id
        elif event.type == "conversation.item.input_audio_transcription.delta":
            deltas[event.item_id] = deltas.get(event.item_id, 0) + 1
        elif event.type == "conversation.item.input_audio_transcription.completed":
            if committed_id and event.item_id == committed_id:
                return result(event.transcript, event, deltas.get(committed_id, 0))
```

This sequence comes from the offline test for interleaved events. Each row shows the end of the event name.

| Event | Item ID | What to do |
| --- | --- | --- |
| `delta` | `other` | Count one update for a different item. |
| `delta` | `turn` | Keep the first update for this item. |
| `committed` | `turn` | Record the item ID to wait for. |
| `completed` | `other` | Ignore this transcript for the current turn. |
| `delta` | `turn` | Count the second update. |
| `completed` | `turn` | Return the final text and a count of two. |

The sample uses one turn per connection. For multiple turns, keep a record for each committed item because final events can arrive out of order. See [Realtime transcription](https://developers.openai.com/api/docs/guides/realtime-transcription) for microphone input and turn boundaries.

## Check before switching production traffic

Compare old and new results against human transcripts on recordings you have permission to process. Track names, dates and quantities separately from overall word error rate. For captions, measure time to first text, time from commit to final text and how often partial text changes. Test silence, interrupted connections and delayed completions. A short English clip verifies integration behavior but cannot establish accuracy for your users.

## Check the example offline

Start in `examples/audio/transcription_migration` with [uv](https://docs.astral.sh/uv/) and Python 3.14. The only direct runtime dependency is `openai[realtime]`, which includes WebSocket support. The `--locked` commands use the version in [uv.lock](./uv.lock). The commands below make no API calls and require no key.

```bash
uv run --no-env-file --python 3.14 --locked python -m unittest discover -s . -p test_transcribe.py -v
uv run --no-env-file --project ../../../ci --locked ruff check --select E4,E7,E9,F,I,B,UP --target-version py314 .
uv run --no-env-file --project ../../../ci --locked ruff format --check .
```

The [clip check](#run-the-same-clip-four-ways) verifies the [bundled WAV](../duplex_voice_agent_evaluation/walk_harness/data/audio/conditioned/restaurant_001_clean.wav). The tests simulate the API, including interrupted streams and events for other items. They also check that each Realtime path sends exactly the audio frames in the file.

## Run the paid comparison

Set `OPENAI_API_KEY` in your shell. Your project needs access to `gpt-transcribe` and `gpt-live-transcribe`, and your network must allow secure WebSockets. Keep credentials out of the repository.

The command sends the same 4.65-second public clip four times. It makes two billable file requests and opens two billable Realtime sessions with one turn each. It never opens your microphone. The sample closes its connections, prints JSON to the terminal and writes no transcripts to disk. Only the checked-in clip with the expected SHA-256 digest can pass the input check.

Use the same directory as the tests.

See [Run the same clip four ways](#run-the-same-clip-four-ways) for the command.

Expect four results named `file`, `streamed_file`, `live` and `committed_turn`. Check for a table for two under Maya on August 7 at 7 p.m. Spelling, punctuation and number formatting can vary. The example counts deltas but prints only the final text for each workflow. A missing language field appears as `null`. An empty list means the model returned no language prediction.

The comparison has a 90-second timeout. If a request fails, the program exits without printing a partial comparison. Earlier requests may still incur charges. Check model permissions, the API key and WebSocket connectivity before retrying.

## Maintenance

This Python example exercises server-side WebSockets and file uploads. It does not include browser WebRTC or other SDKs. The offline suite and Ruff run on relevant pull requests and weekly. Rerun the live comparison after SDK, model, fixture or session changes.
