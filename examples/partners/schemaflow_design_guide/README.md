# SchemaFlow

Use the [OpenAI Agents SDK](https://developers.openai.com/api/docs/guides/agents/quickstart) to review one loyalty-tier change, then check it in a temporary PostgreSQL cluster. The [walkthrough](schemaflow_cookbook.md) explains the [synthetic mapping](data/sample_customer_loyalty_ifd.pdf) and the [expected fields](contract.py). The only supported SQL template is [rehearsal.sql](rehearsal.sql).

## Run the offline checks

Use Python 3.14 and [uv](https://docs.astral.sh/uv/). For the field checks, use Node.js 26 and npm. The `check:fields` script runs [check_fields.ts](check_fields.ts) directly. Install Promptfoo once in `agent_improvement` using the [shared lockfile](../../agents_sdk/agent_improvement/package-lock.json).

The PostgreSQL test needs Bash, macOS or Linux, and a local server installation with `pg_config`, `initdb`, `pg_ctl`, and `psql`. Run it as a regular user.

Start in the repository root without an API key. For Python checks only, skip both npm commands and the PostgreSQL test.

```bash
npm ci --prefix examples/agents_sdk/agent_improvement --ignore-scripts --include=dev --include=optional --no-audit --no-fund
cd examples/partners/schemaflow_design_guide
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python -m unittest discover -s . -p test_schemaflow.py -v
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python schemaflow.py --out out-demo
npm run check:fields -- out-demo/review.json
bash check_postgres.sh out-demo/review.sql
```

Both checks accept absolute paths and paths relative to your current directory. Quote paths that contain spaces. To run the field checks from the repository root, use `--prefix`.

```bash
npm --prefix examples/partners/schemaflow_design_guide run check:fields -- examples/partners/schemaflow_design_guide/out-demo/review.json
```

Expect five passing field checks. The SQL test checks four target rows, three null tiers, a non-unique index in the requested column order, and rollback. It rejects duplicate current rows and an oversized tier. The test creates and removes a temporary cluster on a private socket. It ignores PostgreSQL connection settings. It never executes the file you pass in.

To try a failure, save a copy of `out-demo/review.json` as `out-demo/drift.json` and change `change.only_current` to `false` in the copy. From the SchemaFlow directory, run `npm run check:fields -- out-demo/drift.json`. Only the backfill check should fail. The script generates a fixed Promptfoo suite from local comparisons and sends only `match` or `drift` to its echo provider.

## Run the paid comparison

From this directory, set `OPENAI_API_KEY` in your shell. Choose a new directory under a trusted parent for each run. The live command makes three agent calls to `gpt-6-luna` and uses a temporary vector store for retrieval. API usage and storage can incur charges. It uploads only the packaged synthetic PDF, passes the synthetic request and retrieved text to the agents, disables SDK tracing, and sets `store=False` on model requests.

```bash
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python schemaflow.py --live --out out-live
npm run check:fields -- out-live/review.json
bash check_postgres.sh out-live/review.sql
```

The live run checks deletion of the file and index, with expiration set to one hour after file creation and one day after the index's last activity. If interrupted or cleanup fails, check the project's files and vector stores for the sample PDF and `SchemaFlow synthetic mapping`. A failed run may leave a partial local directory. Inspect it and use a fresh name for the next attempt.

Expect identical SQL in both bundles. The paid report records three agent token counts. The program stops if a proposal disagrees with the reviewed contract. Never point the rehearsal SQL at a real database. It takes strong locks and assumes a fresh fixture.

## Maintenance

This candidate still needs an agreed maintainer and review date. Repeat the offline checks and live comparison when the SDK, model, mapping, or contract changes. Review the PDF before updating its checksum. To reproduce CI lint and formatting locally, run these commands from this directory.

```bash
uv run --no-env-file --project ../../../ci --locked ruff check --select E4,E7,E9,F,I,B,UP --target-version py314 .
uv run --no-env-file --project ../../../ci --locked ruff format --check .
```

To type-check `check_fields.ts` after the shared npm install, run this command from the same directory with TypeScript 7 on your `PATH`.

```bash
tsc --noEmit --strict --module nodenext --erasableSyntaxOnly --types node --typeRoots ../../agents_sdk/agent_improvement/node_modules/@types check_fields.ts
```
