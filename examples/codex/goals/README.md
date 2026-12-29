# Using Goals in Codex

Suppose checkout is slow. You ask Codex to speed it up, and it finds a configuration with the lowest latency. There's a catch. That configuration fails a correctness test.

A goal lets you tell Codex what has to be true before it can call the work done. In this walkthrough, you'll give Codex a checkout benchmark, ask it to choose a configuration, and verify its answer with a small Python script.

## Quickstart

Use [Goal mode in the Codex CLI](https://developers.openai.com/codex/cli/slash-commands) when the next step depends on what Codex discovers. For a single request, such as explaining a failed test, a normal prompt is usually enough.

Start with an outcome, a way to check it, and a constraint.

```text
/goal Reduce p95 latency below 120 ms on the checkout benchmark while keeping the correctness test suite green. Report the before and after measurements and the test results.
```

If the benchmark is unavailable, ask Codex to name the missing input and say which parts of the result remain unverified. If you don't yet know what to measure, use `/plan` to work through the options first.

![A checkout performance goal names a latency target, the benchmark, the correctness tests, and what to report if verification is blocked.](completion-conditions.png)

## Run a goal you can verify

The [exercise](https://github.com/openai/openai-cookbook/tree/main/examples/codex/goals) uses fixed, synthetic results for four checkout configurations. Your task is to find the **smallest worker count** with p95 latency strictly below 120 ms and no failed correctness tests. The script supplies the measurements. You don't need to run a service or share a real customer workload.

### Prepare the exercise offline

You need a Cookbook checkout and Python 3.14. The script and tests use only the standard library. This step requires no key or notebook.

#### Generate the goal

From the repository root, run [checkout.py](https://github.com/openai/openai-cookbook/blob/main/examples/codex/goals/checkout.py). It prints a single `/goal` command with 80 synthetic request times and each configuration's failed test count. It doesn't start Codex.

```bash
cd examples/codex/goals
python3 checkout.py
```

Each row contains 20 request times. The goal specifies the nearest-rank definition of p95 so Codex and the checker use the same calculation. Sort the values from smallest to largest and take the value at position 19, counting from one. A different percentile convention can change a close decision.

Run the offline tests from the same directory. To try the verifier without using Codex, skip to [Check the evidence](#check-the-evidence) and use the expected answer below.

```bash
python3 -m unittest discover -s . -p test_checkout.py -v
```

### Ask Codex to choose

This step uses your Codex allowance or incurs API charges. Use a signed-in [Codex CLI](https://learn.chatgpt.com/docs/codex/cli) with [Goal mode](https://developers.openai.com/codex/long-running-work) available. The calculation requires no tools or file access.

#### Run the goal in Codex

In a second terminal, start Codex in an empty directory with `codex --sandbox read-only -m gpt-6.3-astra`. If the model is unavailable, omit `-m gpt-6.3-astra` to use your configured model. Enter `/goal` followed by a space and the objective printed by the script. Include the measurements and use the `/goal` prefix only once.

The goal asks for the recommended worker count followed by the four p95 measurements for 2, 4, 6, and 8 workers, in that order. Asking for the measurements lets you tell a calculation error from a decision that ignores a constraint.

Type `/goal` to inspect the goal. When you're done, use `/goal clear` to remove the goal and keep the conversation history.

#### Use the app server

If you already use a [Codex app-server client](https://learn.chatgpt.com/docs/app-server#manage-a-thread-goal),
you can run the same exercise in a fresh read-only thread with
`gpt-6.3-astra`. Set the objective
without the slash command using `thread/goal/set`, read it with `thread/goal/get`,
and activate it if paused. Check for a started turn before sending the objective
with `turn/start` so you don't submit it twice. Verify the final answer as below
and remove the test goal with `thread/goal/clear`.

### Check the evidence

The checker reads data from standard input. Never run model output as a shell command.

#### Verify the result

Return to the Python example directory and start the verifier. At its prompt, enter the five numbers from Codex's final line.

```bash
python3 checkout.py --check
```

The verifier calculates every percentile from the original measurements. It prints a row for each worker count and exits successfully only when all five numbers match. For this fixture the expected answer is `4 120 117 112 101`.

| Workers | p95 | Failed tests | Decision |
| --- | --- | --- | --- |
| 2 | 120 ms | 0 | Exactly at the limit. The goal requires less than 120 ms. |
| 4 | 117 ms | 0 | Smallest configuration that passes both checks. |
| 6 | 112 ms | 0 | Qualifies, but needs more workers. |
| 8 | 101 ms | 1 | Fastest, but fails a correctness test. |

Try entering `8 120 117 112 101`. Even with all four measurements correct, the checker rejects the recommendation. If the original answer fails, ask Codex to revisit the first mismatch in the same thread. Keep the original measurements and acceptance rule fixed.

There are no service resources to delete. This exercise verifies a decision on synthetic data. For a real performance change, compare the same workload before and after, keep the test suite fixed, and repeat the measurements under representative load.

## Steer a longer task

In the interactive CLI, the goal belongs to the current thread. You can add evidence, point out a failing test, or clarify a constraint as Codex works. Keep durable repository instructions in `AGENTS.md` and use the goal for the outcome of this task.

| CLI command | When to use it |
| --- | --- |
| `/goal` | Inspect the current objective and status. |
| `/goal pause` | Pause work toward the goal while you investigate. |
| `/goal edit` | Revise a requirement, such as a newly agreed latency limit. |
| `/goal resume` | Continue a paused goal with the latest context. |
| `/goal clear` | Remove the goal when you're finished. This doesn't undo changes. |

Keep the goal within 4,000 characters. For a larger task, point to a file that contains the test matrix and acceptance criteria. If work stops at a usage limit, check the evidence collected so far before deciding whether to continue.

The controls depend on where you use Codex. In the desktop app on supported models, `/goal` can start Persistent mode, which has different controls. See [Long-running work](https://developers.openai.com/codex/long-running-work) for the behavior on each surface.

## Apply the same approach to research

A research task can end with a useful result even when some evidence is missing. For example, the original walkthrough explored Buehler and colleagues' *Deep Hedging*. Rebuilding a pricing calculation and reproducing a training run require different inputs. A similar-looking plot alone can't tell you whether the original run was reproduced.

```text
/goal Using the supplied paper and local materials, list the main claims and the evidence for each. Reproduce what you can within the agreed compute budget. Label each result as reproduced, approximate, contradicted, or blocked. For every gap, identify the missing input or mismatch. Return a table with links to the supporting artifacts.
```

![The Deep Hedging example separates model mechanics, visible outputs, missing training inputs, and numerical checks before assessing each claim.](research-evidence.png)

For example, if you can rebuild a hedge and compare prices but lack the original seeds and checkpoints, report the price comparison and mark exact training replay as blocked. That gives the next researcher a concrete starting point.

The [original notebook](https://github.com/openai/openai-cookbook/blob/3e4ad91342e3c558d0156b7102ef1695cc6bfc82/examples/codex/using_goals_in_codex.ipynb) preserves the full case study and diagrams.

## Maintenance

This Python-only exercise is a candidate pending an agreed owner and review
date. CI runs the offline tests and Ruff on relevant pull requests and weekly.
Repeat the live run when Goal mode, model behavior or the benchmark changes.
