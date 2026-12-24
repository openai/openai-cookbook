# Measure cost and quality on the same support tickets

An agent can use fewer tokens and still pick the wrong return policy. How do you tell which change caused the problem?

Start with ten fictional tickets. Change the size of a tool result first. Then change the model for a subset of orders. Compare the same requests, including a duplicate charge and two account recovery cases, before accepting any savings.

## Replay one measured experiment

Use Python 3.14 and [uv](https://docs.astral.sh/uv/). From an [OpenAI Cookbook checkout](https://github.com/openai/openai-cookbook), run these commands without an API key. The first run installs two direct dependencies.

```bash
cd examples/agent_optimization
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python compare.py --out outputs/replay
```

[compare.py](https://github.com/openai/openai-cookbook/blob/main/examples/agent_optimization/compare.py) reads a [recorded run](https://github.com/openai/openai-cookbook/blob/main/examples/agent_optimization/measurements.jsonl) from December 23, 2026. Compare the three configurations in `outputs/replay/summary.json`.

| Configuration | Replies passing both checks | Input tokens | Output tokens | Estimated cost | Median latency |
| --- | ---: | ---: | ---: | ---: | ---: |
| Full | 10/10 | 7,570 | 790 | 9.22¢ | 4.24 s |
| Compact | 9/10 | 7,330 | 793 | 9.04¢ | 3.94 s |
| Routed | 8/10 | 7,330 | 921 | 4.53¢ | 2.94 s |

The estimates cover ten replies per configuration. They exclude the grader. Each reply takes one request for a tool call and one to draft the response. Latency covers both calls, including the local lookup. With ten tickets, the nearest-rank 95th percentile is just the slowest ticket. Set latency targets with a larger sample.

## Keep the answer key out of the request

Use [tickets.json](https://github.com/openai/openai-cookbook/blob/main/examples/agent_optimization/tickets.json) for inputs. Each message already has a record bound to the shopper. The model can call one read-only function with no arguments. A shopper cannot select another record by putting an order ID in the message. The local fixture stands in for authentication and authorization.

[The tool loop](https://github.com/openai/openai-cookbook/blob/main/examples/agent_optimization/live_api.py) checks for one call, passes the model's output items forward with the matching function result, and asks for a structured draft. The agent proposes an action and writes a reply. No action runs. The application uses the [answer key](https://github.com/openai/openai-cookbook/blob/main/examples/agent_optimization/expected.json) only to check coverage and score the proposed actions.

Each reply needs to pass two checks. The proposed action must match the expected action. A separate model call must accept the explanation and next step against the evidence. The grader sees the policy, record, message and anonymous drafts for that ticket. It never sees the routing label, model name, cost or answer key. The same model family writes and grades answers, so read the failures yourself and calibrate the grader against human judgments.

## Change one input at a time

1. **Full record.** Start with `gpt-6.3-astra` and a record that includes the item name, SKU, and tracking history.
2. **Compact record.** Keep the model, policy and output format fixed. Remove those three fields. Preserve delivery age, payment status, order value, and the other evidence needed to apply the policy. Unverified tickets expose only the verification flag.
3. **Routed model.** Try `gpt-6-luna` on five compact records. [The routing rule](https://github.com/openai/openai-cookbook/blob/main/examples/agent_optimization/support.py) uses verified orders at or below $1,000 with a single payment, either in transit or returnable within 30 days. Reuse the measured compact answer on every other ticket.

In this run, routing cut estimated cost by about half compared with full records. **Hold the change.** On ticket `T-003`, the shopper wanted to return running shoes delivered eight days ago. The smaller model proposed a late return review. The store's 30-day policy allows a standard return case. The compact record still contains the delivery age, so check the routing choice before adding fields back.

On `T-002`, the routed model chose the expected action and the grader still rejected the response. You need both checks to catch this kind of failure. The snapshot stores verdicts only. Run the experiment live to inspect fresh explanations. Outcomes vary.

The first two configurations require 20 drafts in total. The route adds five. Count each draft once when estimating experiment cost. [evaluation.py](https://github.com/openai/openai-cookbook/blob/main/examples/agent_optimization/evaluation.py) sums the actual 50 drafting requests and reports the ten grading requests separately. The recorded experiment cost an estimated 18.32¢ for drafts and 9.43¢ for grading.

## Account for cache writes

For each request, subtract cache reads and writes from total input before pricing ordinary input. The example uses standard short-context rates and the default 30-minute write lifetime. The recorded run had no cache reads or writes. A write has its own price. Charging the same tokens as ordinary input as well would overstate cost.

```python
ordinary = usage.inputs - usage.cached - usage.written
```

The calculator uses integer nanodollars and counts reasoning tokens within output. It rejects missing usage and inconsistent cache totals. [Prompt caching](https://developers.openai.com/api/docs/guides/prompt-caching) depends on actual prefix reuse. Short requests can have zero hits. Compare the measured fields before changing the prompt.

## Run both models live

Set `OPENAI_API_KEY` for a project with access to both models. Confirm the [prices](https://developers.openai.com/api/docs/pricing) in `RATES` before you start. Estimates exclude regional adjustments and account-specific discounts. Use a fresh output directory.

A complete run makes **60 paid requests**. It sends the fictional messages, policy, support records and draft replies to OpenAI. Requests use `store=False`. The script disables automatic retries. A failed run can incur charges and leave partial files. Keep local results private and remove the output directory after review. Retrying the whole experiment repeats the paid work.

```bash
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python compare.py --live --out outputs/live
```

Open `outputs/live/summary.json`. Pick a ticket from `failed_tickets`, look up its label in `reviews.jsonl`, and compare the draft in `qa.jsonl` with the evidence. If every reply passed, inspect a sensitive case like `T-005` anyway. Confirm the reply asks for verification without claiming that the account has changed.

The example runs the grader synchronously so you can inspect the comparison immediately. It also writes the same grading tasks in [Batch](https://developers.openai.com/api/docs/guides/batch) format without uploading them. To defer grading in your own application, replace the synchronous grading call with a Batch submission and match the returned results by `custom_id`. This script has already paid for grading. Submitting its exported tasks would incur another charge.

See the [README and tests](https://github.com/openai/openai-cookbook/blob/main/examples/agent_optimization/README.md) for local checks. Repeat the comparison with representative cases and a held-out set before changing a production route.
