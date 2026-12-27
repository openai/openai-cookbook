# Test a conversation with mock tools

The [simulation index](data/simulations.csv) links to one JSON file per scenario. In the [first case](data/sim_cs_order_status.json), the caller asks about order `ORD-1001`. The assistant can call `get_order_status`. A local mock returns an order status and delivery estimate. No orders change.

Follow the [offline setup](../README.md#check-the-data-offline). Run the input check from `examples/evals/realtime_evals`.

```bash
uv run --locked --no-dev python shared/scripts/validate_eval_input.py --harness run
```

Set `OPENAI_API_KEY` in your environment. This paid example uses two `gpt-realtime-2.1` sessions for AI-generated speech and `gpt-6.3-astra` for text grading. Use fictional or authorized scenarios. The models receive the prompts, dialogue, and relevant tool data. Limit both the number of cases and the number of turns.

Keep audio, transcripts, and traces private. Delete the generated run directory after you finish.

```bash
uv run --locked --no-dev python run_harness/run_realtime_evals.py --live --max-examples 1 --max-turns 3
uv run --locked --no-dev python shared/scripts/validate_eval_output.py --harness run
```

## Check the outcome

The scorecard counts each simulation once. If any turn fails to run or to receive a grade, the simulation counts as failed. The turn chart counts each row separately. Check the grades to see whether the caller achieved the goal.

1. Open the printed directory under `run_harness/results/`. Check each row's `status` in `results.csv` before interpreting its scores.
2. Compare the order ID in the first tool request with the scenario. Check the assistant's answer against the mock output. A caller can finish before the turn limit. A positive CSV `max_turns_override` replaces the scenario limit. The `--max-turns` flag can only lower the resulting limit.
3. Read the turn grades and rationales. If a turn fails, the runner keeps earlier turns and their grades, marks the failed turn, and skips conversation grading. For a completed first scenario, the last row also has `goal_completion_grade` and `goal_completion_rationale`. These reflect the judge's assessment. Human review can catch problems that the rubric misses.
4. Open `summary.json` for aggregate scores. See `simulation_settings` for each completed simulation's models, turn cap, and audio settings. When settings vary, the top-level fields retain the defaults for those settings.

## Adapt a simulation

Copy the CSV and scenario files into your own folder. Use matching, unique `simulation_id` values. Paths to simulation files are relative to the CSV. Relative prompt and tool paths inside the JSON start at `examples/evals/realtime_evals`. Use trusted local files. The caller and assistant use 24 kHz mono PCM16.

Give each grader a unique `id` across `graders.turn_level` and `graders.trace_level` in the same simulation. The final row can hold both turn and trace grades. Reuse an ID across simulations only when you want the scores to share a column in `results.csv` and a mean in `summary.json`.

Tell the simulated caller to reply with `END_CALL` alone once the goal is complete. The runner treats a sentence containing the marker as another turn, which can incur additional charges.

Pass `--data-csv` with the new index. Use `--assistant-model`, `--simulator-model`, and `--judge-model` to select compatible models. A grader can specify its own model. The assistant accepts `--assistant-system-prompt-file` and `--assistant-tools-file` overrides. Keep the simulator, mocks, and rubric fixed when comparing two prompts. A turn can trigger up to four follow-up responses after mock tool calls.
