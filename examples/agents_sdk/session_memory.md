# Manage short-term memory with the Agents SDK

A customer reports error `E42` and a red light on their router. After a restart, the light turns amber. When they ask what happened, can your agent recall the original error without repeating the outdated light color?

Compare two ways to prepare a model request from the same [Agents SDK session history](https://developers.openai.com/api/docs/guides/agents/running-agents). **Trimming** sends recent turns. **Summarizing** adds a compact record of facts from earlier customer messages. Both strategies leave the original transcript in the session.

## Try the comparison

You need Git, [uv](https://docs.astral.sh/uv/) and Python 3.14. The first run installs dependencies. Start with the offline tests to check the actual inputs sent to a scripted model. You don't need an API key.

```bash
git clone --depth 1 https://github.com/openai/openai-cookbook.git
cd openai-cookbook/examples/agents_sdk/session_memory
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python -m unittest discover -s . -p test_session_memory.py -v
```

To try the live comparison, set `OPENAI_API_KEY` in your shell. The command makes three paid model calls with synthetic support messages. It uses two separate in-memory SQLite sessions and closes both when the demo finishes.

```bash
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python session_memory.py --live
```

Both runs start with two completed turns. In the third turn, the customer asks which error they reported, whether they restarted the router and what color the light is now. The script checks all three answers.

| Strategy | Original error | Restarted | Current light | Model calls |
| --- | --- | --- | --- | --- |
| Trim | Unknown | Yes | Amber | 1 |
| Summarize | E42 | Yes | Amber | 2 |

## Keep complete turns

Open [session_memory.py](https://github.com/openai/openai-cookbook/blob/main/examples/agents_sdk/session_memory/session_memory.py) and follow `answer()`. The SDK loads the session and combines it with the new question. The example uses `RunConfig.call_model_input_filter` to choose which items reach the model.

A turn starts with a user message and includes everything up to the next user message. Cutting the history after a fixed number of items can separate a tool result from the call that produced it. Instead, `split_turns()` finds user messages and slices at a turn boundary. With `keep=2`, the current question counts as one turn.

| Turn | Customer report | What reaches the final model call |
| --- | --- | --- |
| 1 | Error E42 and a red light | Only the summary strategy includes these earlier facts. |
| 2 | Restarted, now amber | Both strategies include the full turn. |
| 3 | What happened? | Both include the current question. |

When the conversation fits in the window, neither strategy needs a summary. A turn can contain a large tool result, so counting turns alone doesn't enforce a token budget.

## Carry forward just the facts you need

In summary mode, the filter passes the older customer messages to a separate run of the same agent. That run has no session or input filter, so it cannot recursively summarize itself or append its response to the transcript. The SDK accepts both text strings and lists of content parts. The first report uses a list.

The `Case` schema restricts the result to an error code, light color and restart status. Each field can be unknown. The first turn produces a record like this.

```json
{"error_code":"E42","light":"red","restarted":null}
```

The filter inserts this record as a temporary assistant message before the recent turns. The agent uses newer reports to resolve contradictions. It should retain `E42`, update red to amber and record the restart. Schema validation checks the shape of the answer. The demo checks the facts.

Only customer messages contribute to this summary. If a tool supplies authoritative information in your workflow, select and validate the fields you need before including them. Keep raw tool output and user text out of privileged instructions.

## Choose a strategy for your workload

Start with trimming when recent turns usually contain the information you need. Compare with summarization when users have to repeat older details. Replay representative conversations and measure recall, stale answers, latency and total tokens across both calls.

This example recomputes a summary when the window overflows. For long conversations, the older messages can eventually exceed the summarizer's context window. Consider summarizing bounded batches and recording which messages each summary covers.

## Handle failures and deletion

A malformed summary stops the run. The SDK may already have saved the customer's latest question. Inspect `session.get_items()` before retrying so you don't append it twice. The [offline tests](https://github.com/openai/openai-cookbook/blob/main/examples/agents_sdk/session_memory/test_session_memory.py) check this case and verify that the summary stays out of the stored transcript.

In a service, authorize access to each conversation before loading its session. Filtering reduces what the model sees on a given call. The transcript remains in SQLite until you clear it with `await session.clear_session()` or close the in-memory database. The sample disables SDK tracing and sets `store=False` on model calls. Define retention and deletion rules separately for persistent storage, backups and logs.
