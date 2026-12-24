# Migrate two Python services with a sandbox agent

The agent moves two small fixtures from Chat Completions to the Responses API.
It works on copies inside separate Docker containers. You get a patch, a test
report and an audit log for each service. Your checkout stays unchanged.

The [walkthrough](sandboxed_code_migration_agent.ipynb) uses the same
[Python runner](src/run_migration_agent.py) as the command line.

## Check the fixtures offline

Use Python 3.10 or newer. From this directory, run the following commands in a
virtual environment. The tests need neither Docker nor an API key.

```bash
python -m pip install -r requirements.txt
python -m pytest -q tests
python -m ruff check --select E4,E7,E9,F,I,B,UP --target-version py310 src tests evals.py
```

## Run the migration

Start a local Docker daemon and set `OPENAI_API_KEY` in the host environment.
This step sends the bundled fixtures to the model and incurs API charges.
The default model is `gpt-6.3-astra`. Use `--model` to change it.

```bash
docker pull python:3.14-slim
python src/run_migration_agent.py --backend docker
python evals.py
```

Open `outputs/batch_summary.json` to find the two result directories. Each
contains `migration.patch`, `migration_report.md`, `migration_result.json` and
`migration_audit.jsonl`. The evaluator checks the returned files and reported
test results. Review each patch and rerun the tests before using it. A new run
replaces results for the same task, so use `--output-dir` on both commands to
keep runs separate.

The host sends model requests. Docker runs the fixture tests with networking
disabled. Use the bundled fixtures and keep secrets out of them. Audit logs can
include tool input and output. Keep them private.

To try a single service, add `--task support_reply_service` to the runner.
See the walkthrough for the optional Cloudflare setup. E2B requires a separate
provider installation and is outside the default environment.
