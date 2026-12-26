# Test one scripted caller turn

Use this test when you want to vary a caller's words quickly. A Realtime caller reads a line from [the CSV](data/customer_service_synthetic.csv). The assistant hears the generated speech and chooses a tool or replies. Both sessions use `gpt-realtime-2.1` by default.

Run the [setup](../README.md#check-the-data-offline) and stay in `examples/evals/realtime_evals`. Check the inputs locally first.

```bash
uv run --locked --no-dev python shared/scripts/validate_eval_input.py --harness crawl
```

Set `OPENAI_API_KEY` in your environment for the following paid test. Both voices are AI-generated. Use only synthetic or authorized data. The test sends the caller script, generated speech, system prompt, and tool definitions to the API.

Keep recordings, traces, and grades private. Delete the run directory after review.

```bash
uv run --locked --no-dev python crawl_harness/run_realtime_evals.py --live --max-examples 1
```

Look in `crawl_harness/results/` for the new run. Compare `audio/cs_001/input.wav` with the original wording. The first row of `results.csv` should show `get_order_status` and order `A12345`. Review any mismatch against the recording.

## Change one variable

- Pass `--data-csv` with a CSV containing `example_id`, `user_text`, `gt_tool_call`, and `gt_tool_call_arg`. Use a unique ID. Put the required arguments in a JSON object. Leave both tool fields blank to expect no call.
- Change the assistant with `--model`, `--system-prompt-file`, or `--tools-file`. Use `--caller-model` for a different compatible Realtime caller. The legacy `--tts-model` option is an alias for this Realtime model.
- The client sends mono PCM16 at 24 kHz in 20 ms chunks by default, then explicitly commits the turn. Add `--real-time` to pace the upload. To keep the input audio identical across runs, use [walk](../walk_harness/README.md).
