# Manage short-term memory with the Agents SDK

A customer reports error `E42` and a red light on their router. After a restart, the light turns amber. When they ask what happened, can your agent recall the original error without repeating the outdated light color?

Compare two ways to prepare a model request from the same [Agents SDK session history](https://developers.openai.com/api/docs/guides/agents/running-agents). **Trimming** sends recent turns. **Summarizing** adds a compact record of facts from earlier customer messages. Both strategies leave the original transcript in the session.

## Try the comparison

### Run without an API key

If you already have a checkout, run `cd examples/agents_sdk/session_memory` from the repository root and skip to the test command.

You need Git, [uv](https://docs.astral.sh/uv/) and Python 3.14. The first run installs dependencies. Start with the offline tests to check the actual inputs sent to a scripted model. You don't need an API key.

```bash
git clone --depth 1 https://github.com/openai/openai-cookbook.git
cd openai-cookbook/examples/agents_sdk/session_memory
uv run --no-env-file --python 3.14 --locked python -m unittest discover -s . -p test_session_memory.py -v
```

Look for `OK` at the end of the test run. You can follow the Python examples below with the scripted responses even if you skip the live comparison.

### Compare live responses

The offline tests exercise the SDK runner with in-memory SQLite and scripted replies. Check [the locked project dependencies](https://github.com/openai/openai-cookbook/blob/main/examples/agents_sdk/session_memory/pyproject.toml) if setup fails.

To try the live comparison, set `OPENAI_API_KEY` in your shell. The command makes three paid model calls with synthetic support messages. It uses two separate in-memory SQLite sessions and closes both when the demo finishes.

```bash
uv run --no-env-file --python 3.14 --locked python session_memory.py --live
```

Both runs start with two completed turns. In the third turn, the customer asks which error they reported, whether they restarted the router and what color the light is now. The script checks all three answers.

| Strategy | Original error | Restarted | Current light | Model calls |
| --- | --- | --- | --- | --- |
| Trim | Unknown | Yes | Amber | 1 |
| Summarize | E42 | Yes | Amber | 2 |

The demo prints these values and exits with an error if any value differs.

```text
trim {"error_code":null,"light":"amber","restarted":true}
summarize {"error_code":"E42","light":"amber","restarted":true}
```

## Keep complete turns

Open [session_memory.py](https://github.com/openai/openai-cookbook/blob/main/examples/agents_sdk/session_memory/session_memory.py) and follow `answer()`. The SDK passes the stored history and new question to `RunConfig.session_input_callback`. The callback selects recent turns and, when needed, summarizes older reports before the SDK saves the question.

A turn starts with a user message and includes everything up to the next user message. Cutting the history after a fixed number of items can separate a tool result from the call that produced it. Instead, `split_turns()` finds user messages and slices at a turn boundary. With `keep=2`, the current question counts as one turn.

| Turn | Customer report | What reaches the final model call |
| --- | --- | --- |
| 1 | Error E42 and a red light | Only the summary strategy includes these earlier facts. |
| 2 | Restarted, now amber | Both strategies include the full turn. |
| 3 | What happened? | Both include the current question. |

Try a wider window. In this diagram, the system instructions stay in place and the last three user turns fit. The oldest exchange drops out of the model input.

![Trimming keeps the last three user turns, including the tool result in the first retained turn.](../../../images/trimingSession.jpg)

The caller checks that `keep` is positive. Then `split_turns()` counts back from the last user message.

```python
from agents import TResponseInputItem


def split_turns(
    items: list[TResponseInputItem], keep: int
) -> tuple[list[TResponseInputItem], list[TResponseInputItem]]:
    """Keep whole user turns, including the current request and any tool exchanges."""
    starts = [i for i, item in enumerate(items) if item.get("role") == "user"]
    boundary = starts[-keep] if len(starts) > keep else 0
    return items[:boundary], items[boundary:]
```

Try it on the abbreviated items from the offline test. From the example directory, start Python with `uv run --no-env-file --python 3.14 --locked python`. The call and its result share an ID.

```python
from session_memory import split_turns

items = [
    {"role": "user", "content": "First"},
    {"role": "assistant", "content": "Done"},
    {"role": "user", "content": "Second"},
    {"type": "function_call", "call_id": "c1"},
    {"type": "function_call_output", "call_id": "c1", "output": "ok"},
    {"role": "assistant", "content": "Done"},
    {"role": "user", "content": "Third"},
]
for keep in (2, 1):
    older, recent = split_turns(items, keep)
    print(keep, recent[0]["content"], [x["call_id"] for x in recent if "call_id" in x])
```

```text
2 Second ['c1', 'c1']
1 Third []
```

With two turns, the agent can see the whole tool exchange. With one, it sees just the third question.

When the conversation fits in the window, neither strategy needs a summary. A turn can contain a large tool result, so counting turns alone doesn't enforce a token budget.

## Carry forward just the facts you need

In summary mode, the session callback passes the older customer messages to a separate run of the same agent. That run has no session or input filter, so it cannot recursively summarize itself or append its response to the transcript. The SDK accepts both text strings and lists of content parts. The first report uses a list.

The `Case` schema restricts the result to an error code, light color and restart status. Each field can be unknown. The first turn produces a record like this.

```json
{"error_code":"E42","light":"red","restarted":null}
```

The session callback returns only the recent turns. Just before the final model call, `RunConfig.call_model_input_filter` inserts the summary as a temporary assistant message ahead of those turns. This keeps the summary out of the stored transcript. The agent uses newer reports to resolve contradictions. It should retain `E42`, update red to amber and record the restart. Schema validation checks the shape of the answer. The demo checks the facts.

With the same three-turn window, a summary can carry older facts forward.

![A summary of the older conversation precedes three complete turns.](../../../images/summarizingSession.jpg)

The filter inside `answer()` prepends the earlier facts to a copy of the model input. If there’s no summary, it passes the input through unchanged.

```python
def add_summary(call: CallModelData) -> ModelInputData:
    # Only the model sees the summary. Keep it out of the session callback's result.
    if facts is None:
        return call.model_data
    return ModelInputData(
        input=[
            {
                "role": "assistant",
                "content": f"Earlier case summary: {facts.model_dump_json()}",
            },
            *call.model_data.input,
        ],
        instructions=call.model_data.instructions,
    )
```

The final `await` in `answer()` connects both callbacks. The demo uses a two-turn window.

```python
result = await Runner.run(
    agent,
    input=question,
    session=session,
    run_config=RunConfig(
        tracing_disabled=True,
        session_input_callback=select_turns,
        call_model_input_filter=add_summary,
    ),
    max_turns=1,
)
```

To see what changed, run this in the same Python session. The test model supplies three fixed replies and records what the SDK sends it. Compare the two final inputs after taking out the summary.

```python
import asyncio

from session_memory import demo
from test_session_memory import COMBINED, FIRST, TRIMMED, ScriptedModel

model = ScriptedModel(TRIMMED, FIRST, COMBINED)
asyncio.run(demo(model=model))
trim, summary, combined = model.calls
print(combined["input"][0]["content"])
print(combined["input"][1:] == trim["input"])
```

```text
trim {"error_code":null,"light":"amber","restarted":true}
summarize {"error_code":"E42","light":"amber","restarted":true}
Earlier case summary: {"error_code":"E42","light":"red","restarted":null}
True
```

The last line checks that both calls received the same recent conversation. You can use that check even when the model gives the right answer by chance.

Only customer messages contribute to this summary. If a tool supplies authoritative information in your workflow, select and validate the fields you need before including them. Keep raw tool output and user text out of privileged instructions.

## Choose a strategy for your workload

Start with trimming when recent turns usually contain the information you need. Compare with summarization when users have to repeat older details. Replay representative conversations and measure recall, stale answers, latency and total tokens across both calls.

This example recomputes a summary when the window overflows. For long conversations, the older messages can eventually exceed the summarizer's context window. Consider summarizing bounded batches and recording which messages each summary covers.

## Handle failures and deletion

If summary validation fails, the session callback raises before the SDK saves the question. You can retry that question on the unchanged session. The [offline tests](https://github.com/openai/openai-cookbook/blob/main/examples/agents_sdk/session_memory/test_session_memory.py) compare the retry with a clean run. With `keep=2`, the model still sees the customer's amber-light report and one copy of the question.

This example processes one request at a time per session. A later failure, such as a timeout during the final model call, can leave the question in the transcript. Inspect `await session.get_items()` before retrying in that case. In a service, track request IDs so you can distinguish a retry from a new question with identical text.

In a service, authorize access to each conversation before loading its session. Filtering reduces what the model sees on a given call. The transcript remains in SQLite until you clear it with `await session.clear_session()` or close the in-memory database. The sample disables SDK tracing and sets `store=False` on model calls. Define retention and deletion rules separately for persistent storage, backups and logs.

## Check changes

Run the offline tests above and the following checks from the example directory.

```bash
uv run --no-env-file --project ../../../ci --locked ruff check --select E4,E7,E9,F,I,B,UP --target-version py314 .
uv run --no-env-file --project ../../../ci --locked ruff format --check .
```

This example covers Python only. There is no TypeScript companion yet. A maintainer still needs to accept ownership. The proposed next review is January 22, 2027, or sooner if the SDK or model changes.
