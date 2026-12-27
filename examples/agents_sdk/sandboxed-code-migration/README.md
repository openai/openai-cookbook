# Migrate two Python services with a sandbox agent

Move two example services from Chat Completions to the Responses API.
The [runner](src/run_migration_agent.py) sends each service to a separate
[sandbox](https://developers.openai.com/api/docs/guides/agents/sandboxes).
The [walkthrough](sandboxed_code_migration_agent.md) explains how to set up
the agent and review the patches.

## Check the examples offline

Use [uv](https://docs.astral.sh/uv/getting-started/installation/) with Python 3.10 or newer. Run these commands
from this directory. The tests use the bundled services and need no Docker
daemon or API key.

```bash
uv venv
source .venv/bin/activate
uv pip install -r requirements.txt
python -m pytest -q tests
ruff check --select E4,E7,E9,F,I,B,UP --target-version py310 src tests evals.py
```

## Run a paid migration

Start Docker and set `OPENAI_API_KEY` on the host. The host calls
`gpt-6.3-astra` by default. API usage costs money. Keep secrets out of the
service directories. Model requests can include their contents and the
results of commands. The runner deletes each sandbox after use. It leaves
your original files in place and saves the proposed changes and audit logs
locally. Keep those logs private.

```bash
docker pull python:3.14-slim &&
  python src/run_migration_agent.py --backend docker &&
  python evals.py
```

Expect two service directories under `outputs/` and one `batch_summary.json`.
The [checker](evals.py) looks for three explicit passes per service and
reconstructs each patch in memory. It never executes the returned code.
Review the patch and rerun the tests in a new isolated sandbox before use.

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
See the walkthrough for optional providers and tracing.
