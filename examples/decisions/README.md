# Decisions API examples

Use the [Decisions API](https://developers.openai.com/api/docs/guides/decisions)
to [route a support message](#route-customer-support-messages-with-the-decisions-api) or
[review product and campaign images](product_content_review/README.md).

## Route customer-support messages with the Decisions API

Given a message like “How long should my new card take to arrive?”, choose one
of four support queues. The Python example sends a single `choice` question to
`gpt-6-luna`, checks the answer, and recommends a queue. Your application
decides whether to assign the ticket.

| Customer message | Intended queue |
| --- | --- |
| I was charged a fee for a card payment. Why? | `card_payment_fees` |
| Tell me how to reset the passcode. | `account_access` |
| Can I cancel the transfer I just made? | `transfer_cancellation` |
| How long should my new card take to arrive? | `card_delivery` |

![Customer messages pass through Decisions to four support queues, with human review when no usable answer is available.](images/decisions-customer-support-use-case.png)

### Preview a request offline

Run these commands from the repository root with Python 3.10 or later.
The Python runner uses only the standard library. You can preview requests
without an API key. The optional shell launcher and the full test suite
require Bash and `python3` on your `PATH`.

```bash
python3 examples/decisions/run_customer_request_routing.py --message "My new card is late."
```

Inspect the JSON body for `POST /v1/decisions`. In [routing.py](routing.py),
`build_request` keeps the customer message in `input` and puts routing rules
in `questions`. The question named `route` describes which queue owns each
kind of request. For example, a forgotten app passcode belongs to
`account_access`, but a blocked card PIN falls outside that definition.
Dataset labels and example IDs stay local.

Remove `--message` to preview the ten [bundled messages](customer_requests.json).

```bash
python3 examples/decisions/run_customer_request_routing.py --preview
```

**Both launchers now preview by default**, even with a key configured.
If you previously ran this example without flags, add `--live` to request
predictions. Previews print the input, and command arguments can appear in
shell history. Use public or synthetic messages.

### Run the demo

A live run needs a project key with access to the Decisions API. Set
`OPENAI_API_KEY` in your environment or use the [Bash launcher](run_demo.sh)
to enter it at a hidden terminal prompt. Keep keys out of commands and files.

With `--live`, each message triggers one [billable request](https://developers.openai.com/api/docs/guides/decisions#pricing-and-availability).
The first command sends one synthetic message. The second sends all ten public
examples. The demo prints recommendations to the terminal. It creates no tickets or
result files to clean up.

```bash
bash examples/decisions/run_demo.sh --live --message "My new card is late."
```

```bash
python3 examples/decisions/run_customer_request_routing.py --live
```

The Python command reads the key from the environment. You can also use
`bash examples/decisions/run_demo.sh --live` to run all ten with the prompt.

### Read the result

For each message the [runner](run_customer_request_routing.py) prints the
example number and a single JSON summary. The last progress line for a
complete batch is `Example 10/10`. This is an illustrative single-message result.

```json
{"id": "custom", "route": "card_delivery", "confidence": 0.92, "latency_ms": 180.0}
```

The [API response](https://developers.openai.com/api/reference/resources/decisions/methods/create)
includes an `answers` array. A choice answer has a selected `choice`, a list of
per-choice probabilities and a separate `confidence` value. For example, you
can try the parser offline from `examples/decisions/` with this abbreviated answer.

```python
from routing import parse_prediction

response = {
    "answers": [
        {"type": "choice", "name": "route", "choice": "card_delivery", "confidence": 0.92}
    ]
}
route, confidence = parse_prediction(response)
print(route or "human_review", confidence)
```

The parser requires one choice for the expected question, an allowed queue
and a numeric confidence between 0 and 1, inclusive. A refusal can arrive with HTTP 200.
A refusal or an unusable answer produces `human_review` with null confidence.

The demo rejects redirects and sets a 30-second socket timeout. It stops at
the first request or JSON error without retrying. Check which rows completed
before starting again. A timed-out request may already have incurred a charge.
Latency includes connection setup and network time.

### Adapt the routes

Change `QUESTION` in [routing.py](routing.py) to reflect your queues. Both the
request builder and the parser use those choices. Use `choice` for categories,
`predicate` for a condition, or `score` for ordered ratings. For custom JSON
records, see [Structured Outputs](https://developers.openai.com/api/docs/guides/structured-outputs).

The four queues assume an in-scope message. Add an `other` choice or a
separate scope check before routing broader traffic. Test representative
labeled messages before using confidence thresholds. These ten examples
demonstrate the workflow and cannot establish production accuracy.

### Test and maintain the example

From the repository root, run the offline tests with Bash and `python3`
on your `PATH`. They cover previews, request construction, response
validation, redirects and partial batches.
For one additional paid test, set `RUN_LIVE_ROUTING=1` and `OPENAI_API_KEY`
before running the suite.

```bash
python3 -m unittest discover -s examples/decisions -p test_customer_request_routing.py
```

[CI](../../.github/scripts/test_examples.sh) runs the offline tests, checks Bash
syntax and uses Ruff to check Python style and formatting. This Python-only
[candidate](../../.github/sample-catalog.json) needs a maintainer and review
date before promotion. Recheck the request and response examples when the
Decisions model or answer schema changes.

### Data and attribution

The ten messages come from [BANKING77](https://github.com/PolyAI-LDN/task-specific-datasets/tree/57ec275d8078af65b7731c2a98be812d844a6d6b/banking_data),
published by PolyAI under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)
(Casanueva et al., 2020, [paper](https://arxiv.org/abs/2003.04807)).
[customer_requests.json](customer_requests.json) preserves the original
wording, labels, authors, pinned source and checksum. No download is needed.

See the [notebook](https://github.com/openai/openai-cookbook/blob/10b4e6c0a2674f153b3f31d9d1543a74467d8cc1/examples/decisions/customer_request_routing.ipynb)
by neusebius for the original walkthrough.
