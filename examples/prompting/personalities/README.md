# Compare four prompt personalities

Use the [prompt engineering guide](https://developers.openai.com/api/docs/guides/prompt-engineering) to design style instructions. Run the [walkthrough](../prompt_personalities.md) with the same fictional travel question and four styles. [compare.py](compare.py) uses the [OpenAI Python SDK](requirements.txt) and the standard library.

## Preview without API access

Use Python 3.14 and [uv](https://docs.astral.sh/uv/) from a Cookbook checkout. The first run may download packages. These commands make no model requests.

```bash
cd examples/prompting/personalities
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python compare.py
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python -m unittest discover -s . -p test_compare.py -v
```

The preview prints the input, shared instructions and style prompts. The [tests](test_compare.py) use a fake client and check that only the instructions vary across requests.

## Run live

Set `OPENAI_API_KEY` in your shell for a project with access to `gpt-6.3-astra`. Keep the key out of source control. In the same directory, run the following command.

A successful run sends four paid requests to the Responses API with storage disabled via `store=False`. Each uses the same synthetic input and an output budget of 1,024 tokens. The script disables SDK retries. If a request fails or returns incomplete or empty text, the script stops without printing a partial comparison. Earlier requests can still incur charges. The example doesn't create hosted files or require cleanup.

```bash
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python compare.py --live
```

Check the JSON entries for `professional`, `efficient`, `fact-based`, and `exploratory`. Each should name the $75 limit and itemized receipt and acknowledge that payment timing is unknown. Look for the $7 difference in the exploratory answer. Read the text before reusing it. JSON encoding alone does not make it safe to insert into an HTML page.

If a run fails, check model access, the environment variable and network connectivity. If the model runs out of output tokens, inspect the configured limit before retrying. Every new live run can incur charges.

## Maintain the sample

Run the tests above and both Ruff checks when changing the example.

```bash
uv run --no-env-file --project ../../../.github --locked ruff check --select E4,E7,E9,F,I,B,UP --target-version py314 .
uv run --no-env-file --project ../../../.github --locked ruff format --check .
```

The offline tests and lint checks run on relevant pull requests and weekly. Repeat the live comparison after changing the model, SDK or instructions. This Python sample is a candidate pending an owner and review date.
