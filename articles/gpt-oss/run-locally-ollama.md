# How to run gpt-oss locally with Ollama

Use [Ollama](https://ollama.com/) to run OpenAI’s [gpt-oss models](https://openai.com/open-models) on your PC or Mac. You can chat with the model in a terminal, call it from Python, or connect it to the OpenAI Agents SDK.

For servers with dedicated GPUs, see the [archived vLLM guide](https://developers.openai.com/cookbook/articles/gpt-oss/run-vllm).

## Pick your model

Both models use MXFP4 quantization. The hardware examples below come from [Ollama’s gpt-oss model page](https://ollama.com/library/gpt-oss). Longer conversations can require more memory.

| Ollama model | Example hardware |
| --- | --- |
| `gpt-oss:20b` | A computer with 16 GB of memory |
| `gpt-oss:120b` | A single GPU with 80 GB of VRAM |

If you offload some of the model to the CPU, expect slower responses.

## Quick setup

[Install Ollama](https://ollama.com/download), start it, and pull the 20B model used in the examples.

```shell
ollama pull gpt-oss:20b
```

For the larger model, run `ollama pull gpt-oss:120b` and replace `gpt-oss:20b` with `gpt-oss:120b` in the remaining examples, including the Agents SDK script.

## Chat with gpt-oss

Start a terminal session with the model.

```shell
ollama run gpt-oss:20b
```

Ollama applies the [Harmony chat template](https://developers.openai.com/cookbook/articles/openai-harmony) for you. Type a message to start the conversation.

## Use Chat Completions

Ollama exposes an OpenAI-compatible API at `http://localhost:11434/v1`. In a new terminal, use [uv](https://docs.astral.sh/uv/getting-started/installation/) to start Python with the OpenAI SDK.

```shell
uv run --isolated --with openai python
```

Run the next three Python snippets in the same session. The SDK requires an API key value, but the local Ollama server ignores it.

```py
from openai import OpenAI

client = OpenAI(base_url="http://localhost:11434/v1", api_key="ollama")
model = "gpt-oss:20b"

response = client.chat.completions.create(
    model=model,
    messages=[
        {"role": "system", "content": "You are a helpful assistant."},
        {"role": "user", "content": "Explain what MXFP4 quantization is."},
    ],
)

print(response.choices[0].message.content)
```

You can also use Ollama’s [Python](https://github.com/ollama/ollama-python) or [JavaScript](https://github.com/ollama/ollama-js) SDK directly.

## Request a tool call

To let the model request a weather lookup, pass the function definition in `tools`. This example prints the assistant’s message so you can inspect any tool calls.

```py
tools = [
    {
        "type": "function",
        "function": {
            "name": "get_weather",
            "description": "Get current weather in a given city",
            "parameters": {
                "type": "object",
                "properties": {"city": {"type": "string"}},
                "required": ["city"],
            },
        },
    }
]

response = client.chat.completions.create(
    model=model,
    messages=[{"role": "user", "content": "What's the weather in Berlin right now?"}],
    tools=tools,
)

print(response.choices[0].message)
```

If the model requests a tool, run the function in your application. Append the assistant message to the conversation, then add a `tool` message for each result with the matching `tool_call_id`. Send the updated conversation back to the model. The Agents SDK handles this loop for you.

## Use the Responses API

Ollama v0.13.3 and later support [stateless requests to `/v1/responses`](https://docs.ollama.com/api/openai-compatibility#responses-api). Include any conversation history in `input` for each request. Ollama doesn’t support `previous_response_id` or `conversation`.

```py
response = client.responses.create(
    model=model,
    input="Explain what MXFP4 quantization is.",
)
print(response.output_text)
```

## Agents SDK integration

The Python Agents SDK can connect to Ollama through [LiteLLM](https://openai.github.io/openai-agents-python/models/litellm/). The [`ollama_chat/` prefix](https://docs.litellm.ai/docs/providers/ollama) sends messages and tool definitions to Ollama’s native `/api/chat` endpoint.

Save this standalone example as `agent.py`. The weather tool returns a fixed forecast so you can test the tool call without a weather service.

```py
import asyncio

from agents import Agent, Runner, function_tool, set_tracing_disabled
from agents.extensions.models.litellm_model import LitellmModel

set_tracing_disabled(True)


@function_tool
def get_weather(city: str) -> str:
    """Return a sample forecast for the requested city."""
    print(f"[debug] getting weather for {city}")
    return f"The weather in {city} is sunny."


async def main() -> None:
    agent = Agent(
        name="Assistant",
        instructions="You only respond in haikus.",
        model=LitellmModel(model="ollama_chat/gpt-oss:20b"),
        tools=[get_weather],
    )

    result = await Runner.run(agent, "What's the weather in Tokyo?")
    print(result.final_output)


if __name__ == "__main__":
    asyncio.run(main())
```

In the directory where you saved the script, run it with the Agents SDK and its LiteLLM extra.

```shell
uv run --isolated --with 'openai-agents[litellm]' python agent.py
```

If the agent calls the tool, you’ll see a debug line with the city before the final answer.

For TypeScript, use the [AI SDK extension](https://openai.github.io/openai-agents-js/extensions/ai-sdk/) with the [Ollama adapter](https://ai-sdk.dev/providers/community-providers/ollama).
