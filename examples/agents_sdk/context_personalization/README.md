# Travel preferences with the OpenAI Agents SDK

Run a travel concierge across three trips. The traveler keeps a meal preference, overrides a seat for one trip and clears their profile. Read the [walkthrough](../context_personalization.md) for the memory rules and the [running agents guide](https://developers.openai.com/api/docs/guides/agents/running-agents) for the SDK.

## Run locally

From the repository root, use [uv](https://docs.astral.sh/uv/) with Python 3.14. The first run downloads dependencies. The tests use a scripted model and need no API key.

```bash
cd examples/agents_sdk/context_personalization
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python -m unittest discover -s . -p test_concierge.py -v
```

To run [the demo](concierge.py) live, set `OPENAI_API_KEY` in your shell. Running with `--live` sends synthetic travel requests to `gpt-6.1-terra` and incurs API charges for three model runs. The demo makes no bookings and keeps preferences in process memory only.

```bash
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python concierge.py --live
```

Expect these results. The demo exits with an error if a suggestion differs.

```text
Paris {"seat":"window","meal":"vegetarian"}
Rome {"seat":"aisle","meal":"vegetarian"}
Lima {"seat":null,"meal":null}
```

## Check changes

Run the offline tests above and these checks from the example directory.

```bash
uv run --no-env-file --project ../../../.github --locked ruff check --select E4,E7,E9,F,I,B,UP --target-version py314 .
uv run --no-env-file --project ../../../.github --locked ruff format --check .
```

This example covers the Python Agents SDK. There is no TypeScript companion yet. A maintainer still needs to accept ownership. The proposed next review is January 22, 2027, or sooner if the SDK or model changes.
