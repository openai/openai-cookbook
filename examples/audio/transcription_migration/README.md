# Compare four transcription workflows

Run one public restaurant reservation through the Audio and Realtime APIs. Compare the final text, detected languages and number of partial updates. Use the [migration walkthrough](../../migrating_from_whisper_to_gpt_transcribe.md) to map an existing Whisper integration to the [transcription guide](https://developers.openai.com/api/docs/guides/transcription).

## Check the example offline

Start at the repository root with [uv](https://docs.astral.sh/uv/) and Python 3.14. The only direct runtime dependency is `openai[realtime]==3.75.0`, which includes WebSocket support. The commands below make no API calls and require no key.

```bash
cd examples/audio/transcription_migration
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python transcribe.py
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python -m unittest discover -s . -p test_transcribe.py -v
uv run --no-env-file --project ../../../.github --locked ruff check --select E4,E7,E9,F,I,B,UP --target-version py314 .
uv run --no-env-file --project ../../../.github --locked ruff format --check .
```

The first command checks the [bundled WAV](../duplex_voice_agent_evaluation/walk_harness/data/audio/conditioned/restaurant_001_clean.wav). The tests simulate the API, including interrupted streams and events for other items. They also check that each Realtime path sends exactly the audio frames in the file.

## Run the paid comparison

Set `OPENAI_API_KEY` in your shell. Your project needs access to `gpt-transcribe` and `gpt-live-transcribe`, and your network must allow secure WebSockets. Keep credentials out of the repository.

The command sends the same 4.65-second public clip four times. It makes two billable file requests and opens two billable Realtime sessions with one turn each. It never opens your microphone. The sample closes its connections, prints JSON to the terminal and writes no transcripts to disk. Only the checked-in clip with the expected SHA-256 digest can pass the input check.

Run from the same directory as the tests.

```bash
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python transcribe.py --live
```

Expect four results named `file`, `streamed_file`, `live` and `committed_turn`. Check for a table for two under Maya on August 7 at 7 p.m. Spelling, punctuation and number formatting can vary. The example counts deltas but prints only the final text for each workflow. A missing language field appears as `null`. An empty list means the model returned no language prediction.

The comparison has a 90-second timeout. If a request fails, the program exits without printing a partial comparison. Earlier requests may still incur charges. Check model permissions, the API key and WebSocket connectivity before retrying.

## Maintenance

This is a Python candidate pending a maintainer and next review date. It exercises server-side WebSockets and file uploads. It does not include browser WebRTC or other SDKs. The offline suite and Ruff run on relevant pull requests and weekly. Rerun the live comparison after SDK, model, fixture or session changes.
