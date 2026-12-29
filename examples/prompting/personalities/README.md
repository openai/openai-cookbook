# Shape an agent's personality with instructions

How would you explain a reimbursement limit to a colleague? You could open with a courteous sentence, give a three-line answer, separate known facts from missing information, or walk through the calculation. The amount the colleague can claim should stay the same.

This exercise uses the [Responses API](https://developers.openai.com/api/docs/guides/prompt-engineering) to compare four ways of writing the same answer. You'll change one part of `instructions` while keeping the model, input, and factual constraints fixed.

## Start with one question

The [Python example](https://github.com/openai/openai-cookbook/blob/main/examples/prompting/personalities/compare.py) uses this fictional policy and question.

> Our fictional travel policy says meals are reimbursed up to $75 per day and require itemized receipts. My only meal today cost $82. How much can I claim, what should I submit, and when will I be paid?

Before running the model, write down what every answer needs to get right. The maximum claim is $75. The employee needs an itemized receipt. The policy gives no payment date. A confident promise to pay on Friday would be a mistake in every style.

## Separate facts from style

The shared instructions tell the model to use the supplied facts, name the amount and required document, and say when information is missing. Add one style instruction per request.

| Personality | Instruction to try | What to look for |
| --- | --- | --- |
| Professional | Write a courteous workplace reply in one short paragraph. | A complete reply you could send to a colleague. |
| Efficient | Give three short lines, starting with the amount. | The reader can find the answer quickly. |
| Fact-based | Separate evidence from gaps under Known and Unknown. | The payment date is clearly marked as unknown. |
| Exploratory | Show the calculation and suggest a question for finance. | The $7 difference is explained and the follow-up is useful. |

The [script](https://github.com/openai/openai-cookbook/blob/main/examples/prompting/personalities/compare.py) sends each request independently. The previous answer never becomes input to the next one. The example needs no web search because all four answers draw on the same fictional policy.

```python
response = client.responses.create(
    model=MODEL,
    instructions=f"{COMMON}\n{style}",
    input=QUESTION,
    reasoning={"effort": "low"},
    max_output_tokens=1024,
    store=False,
)
```

In this excerpt, `client` is the OpenAI client and `style` is one entry from the script's `STYLES` dictionary. The script checks for a completed response with text before it prints the comparison.

## Run the comparison

### Preview without API access

Use Python 3.14 and [uv](https://docs.astral.sh/uv/) to preview the question and prompts without an API key. Run the [personality comparison](https://github.com/openai/openai-cookbook/tree/main/examples/prompting/personalities) from the root of a Cookbook checkout. The first run may download packages. The script uses the OpenAI Python SDK and the standard library.

```bash
cd examples/prompting/personalities
uv run --no-env-file --python 3.14 --locked python compare.py
```

The preview prints the input, shared instructions and style prompts. To check that only the instructions vary across requests, run the [offline tests](https://github.com/openai/openai-cookbook/blob/main/examples/prompting/personalities/test_compare.py) from the same directory. They use a fake client.

```bash
uv run --no-env-file --python 3.14 --locked python -m unittest discover -s . -p test_compare.py -v
```

### Run live

To get the four answers, set `OPENAI_API_KEY` in your shell and run the following command from the same directory. It makes four billable requests on a successful run and needs access to `gpt-6.3-astra`. Keep the key out of source control.

```bash
uv run --no-env-file --python 3.14 --locked python compare.py --live
```

The output is a JSON object keyed by style. Compare the answers as plain text. Check the entries for `professional`, `efficient`, `fact-based`, and `exploratory`. JSON encoding alone does not make the text safe to insert into an HTML page.

Each request uses the same synthetic input, a budget of 1,024 output tokens and `store=False`. The script disables SDK retries. If a request fails or returns incomplete or empty text, the script stops without printing a partial comparison. Earlier requests can still incur charges. The example doesn't create hosted files or require cleanup.

If a run fails, check model access, the environment variable and network connectivity. If the model runs out of output tokens, inspect the configured limit before retrying. Every new live run can incur charges.

## Decide which style helps

Check the three facts first. Then compare the forms. These four illustrative replies use the same question. The preview prints the prompts only.

**Professional**

```text
You can claim $75 for today’s meal. Please submit the itemized receipt.
The policy doesn’t say when you’ll be paid.
```

**Efficient**

```text
$75 is reimbursable.
Submit the itemized receipt.
Payment timing isn't specified.
```

**Fact-based**

```text
Known
The $75 daily limit applies to your $82 meal.
You can claim $75 with an itemized receipt.

Unknown
The policy gives no payment date.
```

**Exploratory**

```text
Your only meal today cost $82. The daily limit is $75, so you can
claim $75 and cover the remaining $82 − $75 = $7 yourself.
Submit your itemized receipt. The policy gives no payment date.

You could ask Finance, “When will I be paid if I submit my receipt today?”
```

For an exploratory answer, the calculation `$82 − $75 = $7` helps explain why the employee can't claim the full amount. For a manager replying to an email, the professional paragraph may be a better fit.

One run illustrates the differences. To evaluate a style for your application, repeat the comparison with typical questions, missing details, and explicit user requests for a particular tone. Track factual errors separately from style preferences. If a user asks for a particular kind of document, let the intended audience guide how that document sounds.

The [original notebook](https://github.com/openai/openai-cookbook/blob/3e4ad91342e3c558d0156b7102ef1695cc6bfc82/examples/gpt-5/prompt_personalities.ipynb) preserves the longer prompts and the examples that use web search.

## Maintain the sample

Run the tests above and both Ruff checks from `examples/prompting/personalities` when changing the example.

```bash
uv run --no-env-file --project ../../../ci --locked ruff check --select E4,E7,E9,F,I,B,UP --target-version py314 .
uv run --no-env-file --project ../../../ci --locked ruff format --check .
```

The offline tests and lint checks run on relevant pull requests and weekly. Repeat the live comparison after changing the model, SDK or instructions. This Python sample is a candidate pending an owner and review date.
