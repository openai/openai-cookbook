# Render and parse a Harmony tool call

Trace a weather question from the user prompt through a tool call to the final answer. Use this example when building a token-level interface for [gpt-oss](https://openai.com/open-models/). The [Harmony guide](https://developers.openai.com/cookbook/articles/openai-harmony) explains the message format.

[weather.py](weather.py) uses the official [Harmony renderer](https://github.com/openai/harmony/tree/v0.0.8) with fixed messages. The weather and both assistant replies are examples. The script runs no model, contacts no weather service and needs no API key or GPU.

## Run the example

Use [uv](https://docs.astral.sh/uv/getting-started/installation/) and Python 3.11 through 3.14. From a Cookbook checkout, run these commands in a shell. In PowerShell, activate with `.venv\Scripts\Activate.ps1` instead of the `source` command.

```sh
cd examples/harmony_response_format
uv venv
source .venv/bin/activate
uv pip install -r requirements.txt
python weather.py
```

The first run downloads the [o200k vocabulary](https://openaipublic.blob.core.windows.net/encodings/o200k_base.tiktoken) and checks its hash. Harmony caches the file for later runs. Only the vocabulary is fetched during this step. Each conversation stays local.

The script prints the final reply after both parsers agree.

```text
The temperature in Tokyo is 20 degrees Celsius.
```

## Follow the token boundary

1. `weather_prompt` defines the weather function and asks for the temperature in Tokyo.
2. `completion_tokens` renders the prompt with the assistant prefix. It renders the same conversation with a known reply and removes the prompt tokens. In a serving loop, use the new tokens from your model here.
3. `parse_completion` checks a complete action, first as a batch and then one token at a time. This example expects exactly one message per action. The function call ends with `<|call|>`.
4. `run_example` checks the exact call before appending a fixed tool result addressed to the assistant. The second completion ends with `<|return|>` and contains the answer.

A real generation can include reasoning or a preamble before an action. Keep those messages separate from the final answer. Validate a requested tool, its arguments and the caller's permissions before executing anything. Never treat a timeout or a token limit as a completed action.

## Prepare the next prompt

During a tool exchange, keep the current turn in memory while you append the result and resume generation. Once the assistant finishes its final answer, call `history.extend(completed_turn_history(turn))` with just that turn's messages. Do this for each turn to remove private `analysis` messages before saving the history. The renderer alone can leave them in later prompts.

Pass only cleaned history and the active turn to `completion_tokens`. It disables automatic filtering for both renders so that appending a known final answer doesn't change the prompt prefix.

## Run the tests offline

After running the example once, keep the same environment and vocabulary cache. From this directory in the full checkout, run the tests.

```sh
python -m unittest discover -v
```

The tests check the call in the article, the token IDs, Unicode text, the final reply and malformed completions. They also verify that the third prompt keeps both earlier answers and omits both private messages.

If the first download fails, check access to the vocabulary URL. For a machine without network access, copy the verified `o200k_base.tiktoken` file into a local directory and set `TIKTOKEN_ENCODINGS_BASE` to that directory before starting Python.
