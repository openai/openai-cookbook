# Compare two ways to manage session memory

Run the same router support conversation twice with the Python Agents SDK. Trimming drops an older error code. Summarizing keeps the code while letting a newer message correct the light color.

Read the [walkthrough](../session_memory.md) or open [the Python example](session_memory.py). The [running agents guide](https://developers.openai.com/api/docs/guides/agents/running-agents) explains how sessions fit into the agent loop.

## Run without an API key

From the repository root, use [uv](https://docs.astral.sh/uv/) with Python 3.14. The first run downloads the dependencies in [requirements.txt](requirements.txt). The tests use the SDK runner, in-memory SQLite and scripted model replies.

```bash
cd examples/agents_sdk/session_memory
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python -m unittest discover -s . -p test_session_memory.py -v
```

## Compare live responses

Set `OPENAI_API_KEY` in your shell. The command below sends synthetic support messages to `gpt-6.1-terra` and incurs API charges. Trimming takes one model call. Summarizing takes two. Both in-memory sessions close when the demo finishes.

```bash
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python session_memory.py --live
```

The demo checks the following results and exits with an error if a value differs.

```text
trim {"error_code":null,"light":"amber","restarted":true}
summarize {"error_code":"E42","light":"amber","restarted":true}
```

## Check changes

Run the offline tests above and the following checks from the example directory.

```bash
uv run --no-env-file --project ../../../.github --locked ruff check --select E4,E7,E9,F,I,B,UP --target-version py314 .
uv run --no-env-file --project ../../../.github --locked ruff format --check .
```

This example covers Python only. There is no TypeScript companion yet. A maintainer still needs to accept ownership. The proposed next review is January 22, 2027, or sooner if the SDK or model changes.
