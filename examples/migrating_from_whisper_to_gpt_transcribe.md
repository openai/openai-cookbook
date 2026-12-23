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

Use Python 3.14 and [uv](https://docs.astral.sh/uv/) from a checkout of [openai-cookbook](https://github.com/openai/openai-cookbook). The [README](https://github.com/openai/openai-cookbook/blob/main/examples/audio/transcription_migration/README.md) includes a free offline check.

For the live comparison, set `OPENAI_API_KEY` in your shell with access to both models. The following command incurs charges for two file transcriptions and two Realtime turns. It uses a public recording from the repository. It needs no microphone, closes both sessions and prints the results without saving them.

```bash
cd examples/audio/transcription_migration
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python transcribe.py --live
```

Look for the same details in each result. The caller wants a table for **two**, under **Maya**, on **August 7** at **7 p.m.** The sample counts partial updates in `deltas`. The count can change between runs. Differences like “7” and “seven” preserve the booking details.

## Migrate file uploads

Keep `POST /v1/audio/transcriptions`. In [`transcribe_file`](https://github.com/openai/openai-cookbook/blob/main/examples/audio/transcription_migration/transcribe.py), the same SDK call handles both file modes.

1. Replace the old model ID with `gpt-transcribe` and request JSON.
2. Replace the old single `language` hint with `languages`, such as `["en", "fr"]` for a bilingual conversation. Send only one of these fields. The sample uses `["en"]`.
3. Use `prompt` for context and `keywords` for likely terms. The sample supplies the restaurant setting and the name Maya. Try representative recordings without those terms to check for false insertions.
4. For streamed output, use `transcript.text.delta` to preview text. Replace that preview with the text in `transcript.text.done`. A disconnected stream with only partial text has no final result.

The response field `languages` contains model predictions. An empty array is valid even when the transcript contains speech. Read the [file transcription guide](https://developers.openai.com/api/docs/guides/speech-to-text) for supported files and request options.

## Migrate live audio

For a live captioning integration using `gpt-realtime-whisper`, select `gpt-live-transcribe` in the transcription session. The example opens a fresh server-side WebSocket for each comparison with `intent=transcription`. Keep the API key on the server.

- **Configure the session.** Set `type` to `transcription`, specify 24 kHz mono PCM16 and set `turn_detection` to `null`. For both models, remove the singular `language` hint and set `session.audio.input.transcription.languages` to `["en"]` for this clip. Wait for `session.updated` before sending audio. The sample uses `delay="low"` only for the live model.
- **Send the audio.** Strip the WAV container and send base64-encoded audio frames through `input_audio_buffer.append`. The live path paces the recording in chunks of up to 100 ms. For the committed-turn path, send the same frames without pacing. Both paths call `input_audio_buffer.commit` once.
- **Reconcile events.** The live model can emit `conversation.item.input_audio_transcription.delta` before the server acknowledges the commit. Track partials by `item_id` and use the `conversation.item.input_audio_transcription.completed` event matching the committed item. The live model omits detected languages, which the example displays as `null`.

The sample uses one turn per connection. For multiple turns, keep a record for each committed item because final events can arrive out of order. See [Realtime transcription](https://developers.openai.com/api/docs/guides/realtime-transcription) for microphone input and turn boundaries.

## Check before switching production traffic

Compare old and new results against human transcripts on recordings you have permission to process. Track names, dates and quantities separately from overall word error rate. For captions, measure time to first text, time from commit to final text and how often partial text changes. Test silence, interrupted connections and delayed completions. A short English clip verifies integration behavior but cannot establish accuracy for your users.
