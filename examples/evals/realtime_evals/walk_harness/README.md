# Compare responses to a saved call

Replay a fixed recording to isolate a change to the model, tools, or prompt. The [bundled dataset](data/customer_service_synthetic.csv) includes AI-generated calls in 8 kHz mono G.711 μ-law WAV format. You can replay them without FFmpeg.

Complete the [offline setup](../README.md#check-the-data-offline) and run these commands in `examples/evals/realtime_evals`. Set `OPENAI_API_KEY` in your environment. The first command sends one recording, the system prompt, and tool definitions to `gpt-realtime-2.1` and incurs charges. The second checks saved results locally.

Keep the generated results private and delete the run directory after review. Leave the bundled phone recordings in place.

```bash
uv run --locked --no-dev python walk_harness/run_realtime_evals.py --live --max-examples 1
uv run --locked --no-dev python shared/scripts/validate_eval_output.py --harness walk
```

Inspect the printed run directory under `walk_harness/results/`. For `cs_001`, compare `pred_tool_call` and `pred_tool_call_arg` with `get_order_status` and order `A12345`. Replaying the same bytes keeps the input fixed. The model's response can vary. Listen to the original file and check the event log before changing the prompt.

## Supply your own recording

Add `audio_path` to the [crawl columns](../crawl_harness/README.md#change-one-variable). Keep the `user_text` column. You can leave the transcript blank when you supply a recording. Crawl and audio generation need text to synthesize speech. Relative paths start at the CSV's parent directory. Use `--data-csv` to choose the manifest. Validate it first with `shared/scripts/validate_eval_input.py --harness walk --data-path` followed by its path. Use only recordings and paths you have permission to send and store.

## Generate one optional recording

This example needs [FFmpeg](https://ffmpeg.org/) on your PATH. It reads the first fictional order from the bundled CSV. The generator makes a paid Realtime request for AI speech. The final command makes another paid request to test the assistant. The two calls use `gpt-realtime-2.1` by default.

```bash
work=$(mktemp -d)
head -n 2 crawl_harness/data/customer_service_synthetic.csv > "$work/caller.csv"
uv run --locked --no-dev python walk_harness/generate_audio.py --live \
  --source-csv "$work/caller.csv" --output-dir "$work/audio" --output-csv "$work/replay.csv"
uv run --locked --no-dev python shared/scripts/validate_eval_input.py --harness walk --data-path "$work/replay.csv"
uv run --locked --no-dev python walk_harness/run_realtime_evals.py --live \
  --data-csv "$work/replay.csv" --max-examples 1
```

Listen to `$work/audio/cs_001.wav` and check the saved result. Keep files private and delete the temporary directory and the generated results after review.

The generator creates missing directories and writes each audio path relative to the manifest's directory. The example above stores `audio/cs_001.wav`. To keep manifests in a separate folder, use `--output-csv "$work/manifests/replay.csv"` and pass that path to the validator and replay commands. The first entry becomes `../audio/cs_001.wav`.

Use fresh output paths. If the manifest or any recording already exists, the generator stops before making a paid request. Use `--overwrite` to replace the manifest and regenerate recordings for all input rows. The generator rejects symlinks to individual CSV or WAV files even with `--overwrite`.
