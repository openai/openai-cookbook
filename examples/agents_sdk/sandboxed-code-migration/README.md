# Migrate a legacy codebase with sandbox agents

Two small Python services call Chat Completions. One drafts a support reply and the other summarizes a case. Move both to the [Responses API](https://developers.openai.com/api/docs/guides/migrate-to-responses) and keep the public functions and their behavior intact.

Use the [OpenAI Agents SDK](https://developers.openai.com/api/docs/guides/agents/sandboxes) to give the agent a disposable copy of each service. The agent edits code and tests in that copy. You review a patch for each service before deciding whether to use it.

![The host prepares a service, runs the agent in a sandbox and collects the proposed changes.](assets/sandbox-as-a-tool-architecture.svg)

## 1. Establish a baseline

Start at the root of an [OpenAI Cookbook checkout](https://github.com/openai/openai-cookbook). Use [uv](https://docs.astral.sh/uv/getting-started/installation/) with Python 3.10 or newer. Create a virtual environment and install the dependencies for the [migration example](https://github.com/openai/openai-cookbook/tree/main/examples/agents_sdk/sandboxed-code-migration). The offline tests need no API key or Docker daemon.

```bash
cd examples/agents_sdk/sandboxed-code-migration
uv sync --locked
source .venv/bin/activate
python -m pytest -q tests
ruff check --select E4,E7,E9,F,I,B,UP --target-version py310 src tests evals.py
```

Read the [support service brief](https://github.com/openai/openai-cookbook/blob/main/examples/agents_sdk/sandboxed-code-migration/repo_fixtures/support_reply_service/MIGRATION.md). The caller should still pass the same case ID and customer message to `draft_reply`. The [client wrapper](https://github.com/openai/openai-cookbook/blob/main/examples/agents_sdk/sandboxed-code-migration/repo_fixtures/support_reply_service/customer_support_bot/client.py) is where the API call changes. Its target implementation passes the two messages as `input` and reads the answer from `output_text`.

```python
def complete_support_prompt(client, *, model, input_items):
    response = client.responses.create(
        model=model,
        input=input_items,
        temperature=0,
    )
    return response.output_text
```

The [case summary brief](https://github.com/openai/openai-cookbook/blob/main/examples/agents_sdk/sandboxed-code-migration/repo_fixtures/case_summary_service/MIGRATION.md) asks for the same change while preserving `summarize_case`. Both services use fake clients in their tests. This lets you check the request and the returned text without making a network call from the sandbox.

## 2. Give each task a separate workspace

In the [Python runner](https://github.com/openai/openai-cookbook/blob/main/examples/agents_sdk/sandboxed-code-migration/src/run_migration_agent.py), `build_manifest` stages just the selected service at `/workspace/repo` and the [migration instructions](https://github.com/openai/openai-cookbook/blob/main/examples/agents_sdk/sandboxed-code-migration/migration_agent/AGENTS.md) at `/workspace/migration_agent/AGENTS.md`. Keep the fixture directories free of secrets and unrelated files.

`build_agent` gives the agent shell and filesystem tools. The host creates a sandbox, passes the session to `Runner.run_streamed`, records tool activity and deletes the sandbox in a `finally` block. The default Docker setup disables container networking. The host still calls the OpenAI API. Code, tool input and output can appear in model requests and the local audit log.

## 3. Run the two migrations

Start Docker. Set `OPENAI_API_KEY` in the host environment and keep it out of the fixtures. The following command runs a paid campaign with `gpt-6.3-astra`. Each service can take up to 30 agent turns.

```bash
docker pull python:3.14-slim &&
  python src/run_migration_agent.py --backend docker
```

The runner processes the services in sequence. It writes `outputs/batch_summary.json` after both finish.

## 4. Check the proposed changes

Run the [artifact checker](https://github.com/openai/openai-cookbook/blob/main/examples/agents_sdk/sandboxed-code-migration/evals.py) in the same directory only after the runner succeeds. If the runner rejects an existing directory, the files there belong to a previous run.

```bash
python evals.py
```

A successful check prints this reminder.

```text
Artifact checks passed. Review the patches and rerun tests in a fresh sandbox.
```

For each service, examine the four files in its output directory.

| File | What to check |
| --- | --- |
| `migration_result.json` | The agent reports `passed` for the baseline tests, compilation and final tests. Each command matches the brief. |
| `migration.patch` | The proposed changes cover the wrapper, the caller and both tests. |
| `migration_report.md` | The report explains the Responses changes and test results. |
| `migration_audit.jsonl` | The host finished saving the files. Keep the tool activity private. |

The checker rejects failed, skipped or ambiguous results. It compares the saved report and patch with the structured result and applies the edits to copies of the four expected files in memory. A passing check confirms the shape of the proposal. The commands and outcomes are still the agent’s account of what happened.

For example, the [artifact tests](https://github.com/openai/openai-cookbook/blob/main/examples/agents_sdk/sandboxed-code-migration/tests/test_artifacts.py) build a synthetic patch for the support service. It passes the checker. Here’s the entire edit to `customer_support_bot/replies.py` in that fixture.

```diff
-        messages=[
+        input_items=[
```

Follow that keyword into `customer_support_bot/client.py`. The test patch changes the API call and the return value, but the wrapper still expects `messages`. Calling `draft_reply` with this patch would fail before it reached the client.

```text
TypeError: complete_support_prompt() got an unexpected keyword argument 'input_items'
```

Compare that patch with the wrapper in step 1. For the migration to work, the wrapper must accept `input_items` from the caller and pass the list to `responses.create` as `input`.

Read the patch and review changes to the tests. In a fresh, network-isolated sandbox with no credentials, run the original tests, apply the reviewed edits to a copy, and repeat the compile and test commands in the service brief. Check that the public functions still return the expected strings and that the fake client receives the requested model, messages and temperature. Keep generated code off the host.

In the sandbox, run this check from the root of the reviewed, migrated support service. The fake client returns a fixed reply. Inspect its call to verify that the case ID and customer message actually reached it.

```python
from unittest.mock import Mock

from customer_support_bot import draft_reply

client = Mock()
client.responses.create.return_value.output_text = "We are reviewing case CS-123."
reply = draft_reply(
    client,
    model="gpt-5.4-mini",
    case_id="CS-123",
    customer_message="My shipment is late. Can someone check?",
)
client.responses.create.assert_called_once()
call = client.responses.create.call_args.kwargs
print(call["model"], call["temperature"])
for item in call["input"]:
    print(item["role"], item["content"])
print(reply)
```

For the two messages in the support fixture, expect this output.

```text
gpt-5.4-mini 0
system You draft concise, empathetic support replies.
user Case CS-123: My shipment is late. Can someone check?
We are reviewing case CS-123.
```

To run just the support service, use a fresh output directory.

```bash
python src/run_migration_agent.py --backend docker --task support_reply_service --output-dir outputs/support-run &&
  python evals.py --output-dir outputs/support-run
```

Choose a new `--output-dir` for each run, including retries after interruption.
Batch summaries include absolute paths, so check a campaign in its original
location. To check a copied service directory, point the checker directly at
that directory and keep its name. Older bundles with free-form test summaries
cannot satisfy the explicit status checks. Keep those results separately.

## Optional configuration

- Use `--model` to choose a model available to your project.
- To let the host consult the OpenAI documentation, set `OPENAI_DOCS_MCP_URL` to `https://developers.openai.com/mcp`. Leave it unset for the default run.
- Hosted tracing is off by default. Use `--enable-hosted-tracing` only if you can share the trace contents. Set `OPENAI_AGENTS_DISABLE_TRACING=1` to disable tracing across the process.
- To use your own Cloudflare Worker, check its access and networking settings, then set `CLOUDFLARE_SANDBOX_WORKER_URL` and `CLOUDFLARE_SANDBOX_API_KEY` on the host and select `--backend cloudflare`. The optional E2B backend requires a separate provider installation and `E2B_API_KEY`. This walkthrough uses Docker.
