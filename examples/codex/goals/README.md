# Check a Codex goal against a checkout benchmark

Use [Goal mode](https://developers.openai.com/codex/long-running-work) to
pick the smallest worker count that keeps checkout latency below a threshold
and passes every correctness test. Then check the decision and the measurements
independently. The [walkthrough](../using_goals_in_codex.md) explains the tradeoff.

## Prepare the exercise offline

Use Python 3.14 from a Cookbook checkout. The script and tests use only the
standard library. You don't need a key, a notebook, or a running checkout service.

```bash
cd examples/codex/goals
python3 checkout.py
python3 -m unittest discover -s . -p test_checkout.py -v
```

[checkout.py](checkout.py) prints one `/goal` command with 80 synthetic
request times and the failed test count for each configuration. It doesn't
start Codex. To try the verifier offline, skip to the last step and use the
example numbers below.

## Run the goal in Codex

This step uses your Codex allowance or incurs API charges. Use a signed-in
[Codex CLI](https://developers.openai.com/codex/cli) with `/goal` available.
The command selects the tested model,
`gpt-6.3-astra`. If it's unavailable, omit `-m gpt-6.3-astra` to use your
configured model. No tools or file access are necessary for the calculation.

1. In a second terminal, start `codex --sandbox read-only -m gpt-6.3-astra` in an empty directory.
2. Type `/goal ` and paste the text **after** the printed `/goal ` prefix. Submit once.
3. Wait for the final line of five integers. The first number is the worker count.
   The next four are p95 values for 2, 4, 6, and 8 workers, in that order.
4. Type `/goal` to inspect the goal. Use `/goal clear` when you're done. Clearing
   a goal leaves the conversation history in place.

If you already use a [Codex app-server client](https://developers.openai.com/codex/app-server#manage-a-thread-goal),
you can run the same exercise in a fresh read-only thread with
`gpt-6.3-astra`. Set the objective
without the slash command using `thread/goal/set`, read it with `thread/goal/get`,
and activate it if paused. Check for a started turn before sending the objective
with `turn/start` so you don't submit it twice. Verify the final answer as below
and remove the test goal with `thread/goal/clear`.

## Verify the result

Back in the example directory, run the checker and enter just the five numbers
at its prompt. The checker reads data from standard input. Never run model
output as a shell command.

```bash
python3 checkout.py --check
```

The expected line is `4 120 117 112 101`. The checker prints a row for each
worker count and exits successfully only when all five numbers match.
Try `8 120 117 112 101` to see a failed check. Eight workers are fastest but
fail a correctness test. If Codex gets a different result, inspect the first
mismatched row together. There are no service resources to delete.

## Maintenance

This Python-only exercise is a candidate pending an agreed owner and review
date. CI runs the offline tests and Ruff on relevant pull requests and weekly.
Repeat the live run when Goal mode, model behavior or the benchmark changes.
