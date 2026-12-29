# OpenAI Harmony response format

When you run [gpt-oss](https://openai.com/open-models/) directly, you need to tell the model where each message starts, who sent it and when to stop generating. Harmony encodes those boundaries as tokens. If your inference server already applies the gpt-oss chat template, send it structured messages. Formatting the prompt twice can duplicate the assistant prefix.

## Concepts

### Roles

The role tells the model who produced each message.

| Role | Purpose |
| --- | --- |
| `system` | Sets the model identity, dates, reasoning effort and built-in tools. |
| `developer` | Supplies application instructions and defines functions and output formats. |
| `user` | Contains a request or other user input. |
| `assistant` | Carries a reply, reasoning message or tool call. |
| `tool` | Returns a tool result. Its name appears in the message header. |

#### Channels

An assistant message also has a channel. Check the channel and recipient together before displaying content or dispatching a tool.

| Channel | What to do with it |
| --- | --- |
| `final` | Show the answer to the user. |
| `analysis` | Keep reasoning private. Built-in tools can also receive calls on this channel. |
| `commentary` | Look for a function recipient. The assistant can also write a [preamble](#preambles) here. |

## Harmony renderer library

Try the [Python example](https://github.com/openai/openai-cookbook/tree/main/examples/harmony_response_format) to see which tokens belong to the prompt and which belong to the completion. It uses the official [Harmony library](https://github.com/openai/harmony) to render a weather request and parse a tool call and a final answer. The replies and temperature are fixed so you can check the exact result without model weights, a GPU or an API key.

From a Cookbook checkout, use [uv](https://docs.astral.sh/uv/getting-started/installation/) and Python 3.11 through 3.14. The first run downloads and caches the tokenizer vocabulary. For Windows activation or offline setup, see the [local setup instructions](#run-the-example).

```sh
cd examples/harmony_response_format
uv sync --locked
source .venv/bin/activate
python weather.py
```

The script prints `The temperature in Tokyo is 20 degrees Celsius.` only after both parsers agree on the tool call and the answer.

Follow the flow in [weather.py](https://github.com/openai/openai-cookbook/blob/main/examples/harmony_response_format/weather.py).

1. `render_conversation_for_completion` ends the prompt with `<|start|>assistant`. A model would start generating after that prefix.
2. The example uses `render_conversation_for_training` to create a complete sequence from a known reply. It checks the prompt prefix and removes it to get just the new tokens. With a running model, use its generated tokens instead.
3. `parse_messages_from_completion_tokens` reads the completion in one batch. `StreamableParser.process` consumes the same tokens one at a time. Both start with `Role.ASSISTANT` because the prompt already supplied the role.
4. The example checks the exact call to `functions.get_current_weather`, appends a fixed tool result addressed to the assistant, then repeats the process for the final answer.

To see where the completion starts, open `python` in the same environment and directory. Use the fixed Tokyo request from `weather.py`. Give both renders the same settings so they agree on the history leading up to the call.

```python
from openai_harmony import (
    Conversation,
    HarmonyEncodingName,
    Message,
    RenderConversationConfig,
    Role,
    load_harmony_encoding,
)
from weather import RECIPIENT, parse_completion, weather_prompt

encoding = load_harmony_encoding(HarmonyEncodingName.HARMONY_GPT_OSS)
history = weather_prompt()
request = (
    Message.from_role_and_content(Role.ASSISTANT, '{"location":"Tokyo"}')
    .with_channel("commentary")
    .with_recipient(RECIPIENT)
    .with_content_type("<|constrain|>json")
)
config = RenderConversationConfig(auto_drop_analysis=False)
prompt = encoding.render_conversation_for_completion(
    Conversation.from_messages(history), Role.ASSISTANT, config=config
)
complete = encoding.render_conversation_for_training(
    Conversation.from_messages([*history, request]), config=config
)
if complete[: len(prompt)] != prompt:
    raise ValueError("The example completion does not extend the prompt.")

tokens = complete[len(prompt) :]
call = parse_completion(encoding, tokens)
print(call.recipient, call.content[0].text, encoding.decode(tokens[-1:]))
```

```text
functions.get_current_weather {"location":"Tokyo"} <|call|>
```

Now drop the last token. The arguments still look like valid JSON, but `parse_completion` can no longer tell that the model finished the call.

```python
try:
    parse_completion(encoding, tokens[:-1])
except ValueError as error:
    print(error)
```

```text
Expected a complete assistant action including its stop token.
```

This example keeps the action stop token and expects one message per completion. A real completion may contain several messages. If your engine strips a confirmed stop token, use `process_eos()` to finish the streaming parser. A timeout or token limit can leave an incomplete call. Never execute a partial request.

## Prompt format

Use the renderer when possible. If you build your own, compare its output to these message boundaries. For readability, some examples put messages on separate lines. Do not insert extra whitespace between messages.

### Special tokens

The `o200k_harmony` encoding in [tiktoken](https://github.com/openai/tiktoken) assigns the following IDs to common control tokens. Keep untrusted text separate from these markers. Use the renderer to construct structured messages.

| Special token | Purpose | Token ID |
| --- | --- | --- |
| <&#124;start&#124;> | Starts a [message](#message-format) with a [role](#roles). | `200006` |
| <&#124;end&#124;> | Ends a message. More messages can follow. | `200007` |
| <&#124;message&#124;> | Separates the header from the content. | `200008` |
| <&#124;channel&#124;> | Introduces the [channel](#channels). | `200005` |
| <&#124;constrain&#124;> | Introduces a content type such as JSON in a [tool call](#receiving-tool-calls). | `200003` |
| <&#124;return&#124;> | Stops generation after the final answer. | `200002` |
| <&#124;call&#124;> | Stops generation so the application can handle a tool call. | `200012` |

### Message format

A single generation can contain several messages. Each starts with a header.

```text
<|start|>{header}<|message|>{content}<|end|>
```

The header names the role and can specify a recipient, channel and content type. A generated action ends with `<|call|>` or `<|return|>` in place of `<|end|>`.

### Chat conversation format

The shortest chat prompt contains a user message and the start of the next assistant message.

#### Example input

```text
<|start|>user<|message|>What is 2 + 2?<|end|>
<|start|>assistant
```

A completion can contain several messages separated by `<|end|>`. Stop generation on `<|return|>` or `<|call|>`. Use `stop_tokens_for_assistant_actions()` to get those two token IDs. Stopping at the first `<|end|>` can cut off the answer.

#### Example output

```text
<|channel|>analysis<|message|>User asks: "What is 2 + 2?" Simple arithmetic. Provide answer.<|end|>
<|start|>assistant<|channel|>final<|message|>2 + 2 = 4.<|return|>
```

Only the [final answer](#reasoning) belongs in the response to the user. When rendering that answer as history for the next turn, the renderer ends it with `<|end|>` instead of `<|return|>`. A tool call keeps its `<|call|>` marker so that the tool result can follow it.

### System message format

Use the system message to set these fields.

1. Keep the standard model identity. Put application-specific instructions in the [developer message](#developer-message-format).
2. Include the knowledge cutoff and, if relevant, the current date.
3. Set the [reasoning effort](#reasoning) to `low`, `medium` or `high`.
4. List the available channels. If you define functions, specify that function calls use `commentary`.
5. Describe any [built-in tools](#built-in-tools) your application implements.

#### Example system message

The example uses a fixed date for reproducibility.

```text
<|start|>system<|message|>You are ChatGPT, a large language model trained by OpenAI.
Knowledge cutoff: 2024-06
Current date: 2025-06-28

Reasoning: high

# Valid channels: analysis, commentary, final. Channel must be included for every message.<|end|>
```

When the developer message defines functions, add the routing instruction for the `functions` namespace.

```text
<|start|>system<|message|>You are ChatGPT, a large language model trained by OpenAI.
Knowledge cutoff: 2024-06
Current date: 2025-06-28

Reasoning: high

# Valid channels: analysis, commentary, final. Channel must be included for every message.
Calls to these tools must go to the commentary channel: 'functions'.<|end|>
```

### Developer message format

The developer message contains application instructions and any [functions](#function-calling) or [response format](#structured-output). A message with only instructions looks like this.

```text
<|start|>developer<|message|># Instructions

{instructions}<|end|>
```

Replace `{instructions}` with the behavior you want from the assistant.

### Reasoning

The default reasoning effort is `medium`. To request more reasoning, include this line in the [system message](#system-message-format).

```text
Reasoning: high
```

A response can include private reasoning on the `analysis` channel. For the [arithmetic example](#example-output), show only `2 + 2 = 4.` from the `final` channel. Raw reasoning can contain unsafe content. See the [gpt-oss model card](https://openai.com/index/gpt-oss-model-card/).

#### Handling reasoning output in subsequent sampling

When the assistant finishes a turn with a `final` answer, remove that turn's `analysis` messages **before saving it to history**. Repeat this for every completed turn. If you already have several turns in storage, filter each completed turn before reusing it. The default renderer in Harmony 0.0.8 can leave reasoning from later turns in the prompt.

The `completed_turn_history` function in `weather.py` shows this step. After two answers, the prompt for a third question includes both final answers and no private reasoning.

```text
<|start|>user<|message|>What is 2 + 2?<|end|>
<|start|>assistant<|channel|>final<|message|>2 + 2 = 4.<|end|>
<|start|>user<|message|>What about 9 / 2?<|end|>
<|start|>assistant<|channel|>final<|message|>9 / 2 = 4.5.<|end|>
<|start|>user<|message|>What is their sum?<|end|>
<|start|>assistant
```

When a tool call interrupts a turn, keep its preceding reasoning in the model context until the assistant produces a final answer. Add the [tool result](#handling-tool-calls) before resuming generation.

### Function calling

#### Defining available tools

Define application functions in the `# Tools` section of the [developer message](#developer-message-format). The renderer translates the JSON Schema for each function into a TypeScript-like declaration.

- Group the declarations under `namespace functions`.
- Use `type name = () => any` for a function without arguments. Otherwise describe the arguments as fields of a single object named `_`.
- Write descriptions as comments above the fields. Separate definitions with a blank line.

This example defines a single-location forecast and a batch lookup.

```text
<|start|>system<|message|>You are ChatGPT, a large language model trained by OpenAI.
Knowledge cutoff: 2024-06
Current date: 2025-06-28

Reasoning: high

# Valid channels: analysis, commentary, final. Channel must be included for every message.
Calls to these tools must go to the commentary channel: 'functions'.<|end|><|start|>developer<|message|># Instructions

Use a friendly tone.

# Tools

## functions

namespace functions {

// Gets the location of the user.
type get_location = () => any;

// Gets the current weather in the provided location.
type get_current_weather = (_: {
// The city and state, e.g. San Francisco, CA
location: string,
format?: "celsius" | "fahrenheit", // default: celsius
}) => any;

// Gets the current weather in the provided list of locations.
type get_multiple_weathers = (_: {
// List of city and state, e.g. ["San Francisco, CA", "New York, NY"]
locations: string[],
format?: "celsius" | "fahrenheit", // default: celsius
}) => any;

} // namespace functions<|end|><|start|>user<|message|>What is the weather like in SF?<|end|><|start|>assistant
```

#### Receiving tool calls

A function request includes a recipient such as `to=functions.get_current_weather`. The recipient can follow the role or the channel. The optional `<|constrain|>json` marker identifies the argument format. Keep `json` adjacent to the marker.

```text
<|channel|>analysis<|message|>Need to use function get_current_weather.<|end|><|start|>assistant<|channel|>commentary to=functions.get_current_weather <|constrain|>json<|message|>{"location":"San Francisco"}<|call|>
```

#### Handling tool calls

Before executing a function, verify the recipient, the JSON arguments and the caller’s permissions. To continue the conversation, add a message from the named tool addressed to the assistant.

```text
<|start|>{toolname} to=assistant<|channel|>commentary<|message|>{output}<|end|>
```

For a weather lookup, the result can look like this.

```text
<|start|>functions.get_current_weather to=assistant<|channel|>commentary<|message|>{"sunny": true, "temperature": 20}<|end|>
```

Append the result after the call and render the prompt for the next assistant message.

```text
<|start|>system<|message|>You are ChatGPT, a large language model trained by OpenAI.
Knowledge cutoff: 2024-06
Current date: 2025-06-28

Reasoning: high

# Valid channels: analysis, commentary, final. Channel must be included for every message.
Calls to these tools must go to the commentary channel: 'functions'.<|end|><|start|>developer<|message|># Instructions

Use a friendly tone.

# Tools

## functions

namespace functions {

// Gets the location of the user.
type get_location = () => any;

// Gets the current weather in the provided location.
type get_current_weather = (_: {
// The city and state, e.g. San Francisco, CA
location: string,
format?: "celsius" | "fahrenheit", // default: celsius
}) => any;

// Gets the current weather in the provided list of locations.
type get_multiple_weathers = (_: {
// List of city and state, e.g. ["San Francisco, CA", "New York, NY"]
locations: string[],
format?: "celsius" | "fahrenheit", // default: celsius
}) => any;

} // namespace functions<|end|><|start|>user<|message|>What is the weather like in SF?<|end|><|start|>assistant<|channel|>analysis<|message|>Need to use function get_current_weather.<|end|><|start|>assistant<|channel|>commentary to=functions.get_current_weather <|constrain|>json<|message|>{"location":"San Francisco"}<|call|><|start|>functions.get_current_weather to=assistant<|channel|>commentary<|message|>{"sunny": true, "temperature": 20}<|end|><|start|>assistant
```

The prompt preserves the current turn up to the tool call and inserts the result before the next assistant prefix.

#### Preambles

A preamble is a `commentary` message without a tool recipient. It can introduce a plan before the assistant requests a function.

```text
<|channel|>analysis<|message|>{long chain of thought}<|end|><|start|>assistant<|channel|>commentary<|message|>**Action plan**:
1. Generate an HTML file
2. Write the JavaScript for the Node.js server
3. Start the server
---
Will start executing the plan step by step<|end|><|start|>assistant<|channel|>commentary to=functions.generate_file<|constrain|>json<|message|>{"template": "basic_html", "path": "index.html"}<|call|>
```

Route only the call with the function recipient to your tool handler.

### Structured output

To request a JSON response, append a response format to the [developer message](#developer-message-format).

```text
# Response Formats

## {format name}

// {description or context}
{schema}<|end|>
```

Choose a format name and describe the expected output with JSON Schema. This example asks for a shopping list.

```text
<|start|>developer<|message|># Instructions

You are a helpful shopping assistant

# Response Formats

## shopping_list

{"properties":{"items":{"type":"array","description":"entries on the shopping list","items":{"type":"string"}}},"type":"object"}<|end|><|start|>user<|message|>I need to buy coffee, soda and eggs<|end|><|start|>assistant

```

The prompt alone cannot enforce the schema. Use constrained decoding when available and validate the result in your application.

### Built-in tools

The gpt-oss models learned specific formats for browser and Python tools. Define them in the system message only if your application provides them. These descriptions do not create a browser or a sandbox. Isolate any code execution and restrict network access and permissions.

#### Browser tool

The following system message defines three browser actions.

```text
<|start|>system<|message|>You are ChatGPT, a large language model trained by OpenAI.
Knowledge cutoff: 2024-06
Current date: 2025-06-28

Reasoning: high

# Tools

## browser

// Tool for browsing.
// The `cursor` appears in brackets before each browsing display: `[{cursor}]`.
// Cite information from the tool using the following format:
// `【{cursor}†L{line_start}(-L{line_end})?】`, for example: `【6†L9-L11】` or `【8†L3】`.
// Do not quote more than 10 words directly from the tool output.
// sources=web (default: web)
namespace browser {

// Searches for information related to `query` and displays `topn` results.
type search = (_: {
query: string,
topn?: number, // default: 10
source?: string,
}) => any;

// Opens the link `id` from the page indicated by `cursor` starting at line number `loc`, showing `num_lines` lines.
// Valid link ids are displayed with the formatting: `【{id}†.*】`.
// If `cursor` is not provided, the most recent page is implied.
// If `id` is a string, it is treated as a fully qualified URL associated with `source`.
// If `loc` is not provided, the viewport will be positioned at the beginning of the document or centered on the most relevant passage, if available.
// Use this function without `id` to scroll to a new location of an opened page.
type open = (_: {
id?: number | string, // default: -1
cursor?: number, // default: -1
loc?: number, // default: -1
num_lines?: number, // default: -1
view_source?: boolean, // default: false
source?: string,
}) => any;

// Finds exact matches of `pattern` in the current page, or the page given by `cursor`.
type find = (_: {
pattern: string,
cursor?: number, // default: -1
}) => any;

} // namespace browser

# Valid channels: analysis, commentary, final. Channel must be included for every message.<|end|>
```

A browser request typically uses the `analysis` channel and a recipient such as `browser.search`, `browser.open` or `browser.find`.

#### Python tool

```text
<|start|>system<|message|>You are ChatGPT, a large language model trained by OpenAI.
Knowledge cutoff: 2024-06
Current date: 2025-06-28

Reasoning: high

# Tools

## python

Use this tool to execute Python code in your chain of thought. The code will not be shown to the user. This tool should be used for internal reasoning, but not for code that is intended to be visible to the user (e.g. when creating plots, tables, or files).

When you send a message containing Python code to python, it will be executed in a stateful Jupyter notebook environment. python will respond with the output of the execution or time out after 120.0 seconds. The drive at '/mnt/data' can be used to save and persist user files. Internet access for this session is UNKNOWN. Depends on the cluster.

# Valid channels: analysis, commentary, final. Channel must be included for every message.<|end|>
```

Python calls typically use the `analysis` channel with `python` as the recipient.

## Run the example

[weather.py](weather.py) uses the official [Harmony renderer](https://github.com/openai/harmony/tree/v0.0.8) with fixed messages. The weather and both assistant replies are examples. The script runs no model, contacts no weather service and needs no API key or GPU.

Use [uv](https://docs.astral.sh/uv/getting-started/installation/) and Python 3.11 through 3.14. In PowerShell, activate with `.venv\Scripts\Activate.ps1` instead of the `source` command.

See the [renderer commands](#harmony-renderer-library) for the full sequence.

The first run downloads the [o200k vocabulary](https://openaipublic.blob.core.windows.net/encodings/o200k_base.tiktoken) and checks its hash. Harmony caches the file for later runs. Only the vocabulary is fetched during this step. Each conversation stays local.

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
