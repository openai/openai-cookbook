# Codex prompting guide

Learn how to prompt a coding agent for a precise edit, constrain its tools, and verify the result with the Responses API.

Suppose you ask an agent to “add a cancel button.” Should it navigate back, close a dialog, or log an event? Where should the button go? Even a valid patch can implement the wrong behavior. Start by describing what someone should see and what a test can check.

## Getting started

This guide is for developers who build coding agents with the Responses API. If you use Codex directly, see [Prompting](https://developers.openai.com/codex/prompting) for examples you can try in a session.

The [runnable Python example](https://github.com/openai/openai-cookbook/tree/main/examples/codex/prompting) gives `gpt-6.3-astra` the same small task twice. In one request the model proposes a patch. In the other it supplies a single line to a custom tool. Both start from the same file. You can inspect the prompt without an API key.

## Prompting

### Recommended starter prompt

For an agent with repository access, separate the instructions that apply to every task from the particular change the user wants. Start with a short set of working agreements. Keep only instructions that match the tools and permissions you actually provide.

```text
Read the relevant files and nearby tests before editing. Use existing patterns.
Preserve unrelated changes, including work already in the checkout.
Make the smallest complete change that satisfies the request.
If a missing decision would change user-visible behavior, ask before editing.
Run the relevant checks and inspect the final diff.
Report what changed, the checks you ran, and anything you couldn't verify.
```

For the button example, the application already has the complete file and handles verification. The model needs just the task, the file, and one tool. Here's the task from [prompting.py](https://github.com/openai/openai-cookbook/blob/main/examples/codex/prompting/prompting.py).

```text
In app/page.tsx, insert a Cancel button immediately after Click me.
Use the same one-line JSX, indentation, attribute and quoting style as Click me.
Log "cancel clicked" when clicked. Keep all other characters unchanged.
Call the provided tool once. The entire file follows.
```

The last line introduces the component. Including the existing button gives the model a style example and an anchor for the patch. In a real application, check whether logging is the intended behavior before you adopt this example.

### Using AGENTS.md

Put durable repository conventions in [AGENTS.md](https://developers.openai.com/codex/agent-configuration/agents-md). For example, specify the test command for the frontend, where shared components live, and which generated files to leave alone. Keep the button's label and click behavior in the task.

Codex loads global instructions and then project instructions from the repository root down to the working directory. More specific guidance takes precedence. A direct Responses API request doesn't discover those files. If you build your own agent, decide which instructions to load and which sources you trust. Treat file contents and tool output as data. Enforce permissions in the application.

## Tools

Choose how much of the edit the model should control. A general coding agent can work across files. A product that already knows the insertion point can offer a much smaller operation.

### Apply patch

With [`apply_patch`](https://developers.openai.com/api/docs/guides/tools-apply-patch), the model proposes a file operation. Your application decides whether and how to apply it. For this example, accept one completed `apply_patch_call` with an `update_file` operation on exactly `app/page.tsx`. Reject other paths, creations, and deletions.

A valid diff can look like this.

```diff
@@
       <button onClick={() => console.log("clicked")}>Click me</button>
+      <button onClick={() => console.log("cancel clicked")}>Cancel</button>
     </div>
```

The Python example uses the Agents SDK's `apply_diff` to apply the diff to a string. This matters because a patch can contain the right addition and still remove the existing button. Compare the whole result with the expected file.

### Custom tools

The [custom tool](https://developers.openai.com/api/docs/guides/function-calling#custom-tools) accepts one line. A Lark grammar limits its shape, and the application inserts it after the existing button. The model has no path to choose. The grammar can still admit a button that logs the wrong event. Both tools therefore use the same final check.

| Decision | `apply_patch` | `insert_button` |
| --- | --- | --- |
| Who chooses the location? | The model proposes a path and diff. | The application fixes the location. |
| What does the application check? | Operation, path, diff and resulting file | Tool name and resulting file |
| When is it useful? | The edit depends on surrounding code. | The application already knows what can change. |

### Run the comparison

Follow the [setup and run instructions](https://github.com/openai/openai-cookbook/blob/main/examples/codex/prompting/README.md) for Python 3.14 and uv. Preview the input and run the offline tests first. The optional `--live` command requires `OPENAI_API_KEY` and makes two paid requests. Success means both results match the expected file exactly. The example never runs the generated code. It checks the text of the handler, so it doesn't test a browser click.

Try changing the expected event name in the test fixture alone. The check should fail even though the output still looks like a button. For a real component, also test the user interaction in an isolated environment.

## Running a longer task

The example ends after checking each independent proposal. A coding agent that needs to inspect the outcome and continue editing has more work to do.

1. Inspect the response status and all output items. If you receive a tool call, validate its arguments against the allowed operations. A prompt alone can't restrict filesystem or shell access.
2. Carry out allowed work in an isolated workspace. For an `apply_patch_call`, return an `apply_patch_call_output` with the matching `call_id`, status, and a concise result. Report a rejected or failed operation as failed.
3. Continue with the updated [conversation state](https://developers.openai.com/api/docs/guides/conversation-state). Set limits on turns, time, and tool use. Stop on failure or when the agent has completed the task and the checks pass.

### Parallel tool calling

Batch independent reads, such as fetching the component and its tests. Wait for a patch before running tests against the changed component. Serialize edits to the same file. For a shell tool, scope the working directory and permissions, bound the runtime, and ask for approval before destructive actions.

### Tool response truncation

Large build logs can bury the cause of a failure. Keep the failing command, exit code, first useful diagnostic, and relevant lines around it. Mark omissions and provide a way to fetch more context. Remove secrets before sending tool output to the model.

### Phase

A progress update can arrive before a tool call. When replaying output items manually, preserve the assistant's `phase` value when present, including `commentary` and `final_answer`. Keep the full output sequence, including reasoning items required for continuity. A progress message alone doesn't mean the work has finished.

### Compaction

For long tasks, use [compaction](https://developers.openai.com/api/docs/guides/compaction) before the input outgrows the context window. If you call `/responses/compact` yourself, pass the returned window into the next request intact. Keep authoritative state, such as the actual diff and test results, in your application so you can check it again.

## Troubleshooting and improving the prompt

Save a few representative tasks and their acceptance checks. Change one instruction or tool at a time and rerun the same tasks. Compare correct results, extra edits, tool calls, and time to completion over several runs.

- **The agent asks for information it already has.** Include the relevant file or identify the read tool it can use.
- **The agent changes nearby code.** Describe what must remain unchanged and test that invariant. Narrow the tool if the edit always has the same shape.
- **The agent stops after a progress update.** Check the response status, pending tool calls, and replayed message metadata before changing the prompt.
- **The agent spends too long exploring.** Identify repeated reads and give it a concrete stopping condition. Ask for one instruction change that would have helped, then test that change on other tasks.

## Earlier implementations

The [original notebook](https://github.com/openai/openai-cookbook/blob/1cb765677a840c887cdc5e18ca619ab89f2fc598/examples/gpt-5/codex_prompting_guide.ipynb) preserves the earlier starter prompt and tool definitions. The [standalone patch script](https://github.com/openai/openai-cookbook/blob/06e8eb7f290531f69c21ef2fee1648733d3cae63/examples/gpt-5/apply_patch.py) is archived for reference.

For new integrations, follow the [current Python example](https://github.com/openai/openai-cookbook/tree/main/examples/codex/prompting), which applies diffs in memory with the Agents SDK.
