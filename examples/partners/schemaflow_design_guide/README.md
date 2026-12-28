# Rehearse a database change with the OpenAI Agents SDK

A customer used to have a Bronze loyalty tier. Today the customer has Gold. Both rows are in the warehouse. Which one should your migration copy?

The change request says to use only the current row. A SQL statement can run successfully and still copy the wrong value if it drops that condition. SchemaFlow checks the request, the proposed plan, and the resulting rows separately.

This example handles one synthetic change. Three agents propose typed values. The application checks those values against the [mapping specification](https://github.com/openai/openai-cookbook/blob/main/examples/partners/schemaflow_design_guide/data/sample_customer_loyalty_ifd.pdf). The [reviewed contract](https://github.com/openai/openai-cookbook/blob/main/examples/partners/schemaflow_design_guide/contract.py) defines which proposal can use the checked-in SQL script. A separate rehearsal tests it on an isolated PostgreSQL instance.

## Read the request

> Add LOYALTY_TIER VARCHAR(20) to ODS.ODS_CUSTOMER_PROFILE as nullable.
> Backfill from CORE.DIM_CUSTOMER on CUSTOMER_ID where IS_CURRENT=true.
> Add a non-unique index on (CUSTOMER_ID, LOYALTY_TIER).

The mapping also lists two downstream consumers, `CORE.VW_CUSTOMER_PROFILE` and `MARTS.CUSTOMER_LOYALTY_SUMMARY`. Review them for assumptions about column order and `SELECT *` before planning a deployment. The rehearsal changes only the operational profile table in a disposable database.

## Start with a known proposal

From the root of an [OpenAI Cookbook checkout](https://github.com/openai/openai-cookbook), use Python 3.14 and [uv](https://docs.astral.sh/uv/). Run the following commands in the same shell. Choose a new output directory each time.

```bash
cd examples/partners/schemaflow_design_guide
uv run --no-env-file --python 3.14 --locked python schemaflow.py --out out-demo
```

This run uses the expected answers in the contract. It needs no key, creates no database, and writes two files.

| File | What to review |
| --- | --- |
| `out-demo/review.json` | The target and source, current-row filter, nullable type, index order, downstream consumers, and rehearsal steps |
| `out-demo/review.sql` | The matching PostgreSQL transaction with input checks, a backfill, an index, verification, and a final `ROLLBACK` |

## Rehearse against PostgreSQL

Use macOS or Linux with Bash and a local PostgreSQL installation that includes the server tools. Check that `pg_config --bindir` points to the directory containing `initdb`, `pg_ctl`, and `psql`. Run as a regular user.

```bash
bash check_postgres.sh out-demo/review.sql
```

[The script](https://github.com/openai/openai-cookbook/blob/main/examples/partners/schemaflow_design_guide/check_postgres.sh) compares the draft byte for byte with [the reviewed SQL](https://github.com/openai/openai-cookbook/blob/main/examples/partners/schemaflow_design_guide/rehearsal.sql). It runs only the checked-in SQL against a new cluster with a private Unix socket and no TCP listener. It checks the rows, the column type, the index, and that rollback removed the column and index. It also tests two requests that must fail.

| Synthetic customer | Source data | Expected tier |
| --- | --- | --- |
| 1 | Historical Bronze and current Gold | Gold |
| 2 | Historical Silver only | `NULL` |
| 3 | No matching customer | `NULL` |
| 4 | Current row with a null tier | `NULL` |

A fifth customer appears only in the source. The test expects four target rows after the backfill. Two current rows for one ID or a tier longer than 20 characters must abort the transaction. Fix the data before retrying.

The rehearsal takes strong locks and assumes a new column. Keep it in the disposable fixture. A production rollout needs its own locking, batching, downstream verification, rollback, and approval plan.

## Try the agents

Set `OPENAI_API_KEY` in your shell for the following paid run. It sends the synthetic request and the bundled PDF to OpenAI. It needs access to `gpt-6-luna`, files, and vector stores. The [live example](https://github.com/openai/openai-cookbook/blob/main/examples/partners/schemaflow_design_guide/live.py) verifies the PDF checksum before upload, requests expiration, and checks that OpenAI confirms deletion of the temporary index and file. The example disables SDK tracing and sets `store=False` on model requests. API usage and storage can incur charges. The file expires one hour after creation and the index one day after its last activity. If interrupted, check your project’s files and vector stores for the sample PDF and `SchemaFlow synthetic mapping`.

```bash
uv run --no-env-file --python 3.14 --locked python schemaflow.py --live --out out-live
bash check_postgres.sh out-live/review.sql
```

The [Agents SDK](https://developers.openai.com/api/docs/guides/agents/quickstart) runs each stage with a Python output type. Here's what the application verifies between calls.

1. **Parse the request.** Check the exact source and target, column, type, nullability, join key, current-row filter, and non-unique index. A mismatch stops the run before upload.
2. **Check the impact.** Use [vector store search](https://developers.openai.com/api/docs/guides/retrieval) to retrieve the relevant mapping. Restrict the evidence to hits from the uploaded file. Verify both downstream objects and the rules for unmatched, duplicate, and oversized values.
3. **Order the steps.** Require prechecks, column creation, backfill, indexing, verification, and rollback in that order. A syntactically valid response that skips verification still fails.

The live JSON includes token counts for the three agent calls. The default and paid runs should produce identical SQL. No model response becomes executable SQL. Adding a different change requires its own reviewed contract, SQL, and fixtures.

## Evaluate the report

Use Node.js 26 and npm to run [the field checks](check_fields.ts). From the SchemaFlow directory, install Promptfoo once using the [shared lockfile](https://github.com/openai/openai-cookbook/blob/main/examples/agents_sdk/agent_improvement/package-lock.json), then run the five offline checks on the saved report.

```bash
npm ci --prefix ../../agents_sdk/agent_improvement --ignore-scripts --include=dev --include=optional --no-audit --no-fund
npm run check:fields -- out-demo/review.json
```

Expect five passing checks. For the paid run, use `out-live/review.json` instead. To try a failure, save a copy of `out-demo/review.json` as `out-demo/drift.json` and change `change.only_current` to `false` in the copy. From the SchemaFlow directory, run `npm run check:fields -- out-demo/drift.json`. Only the backfill check should fail. The script generates a fixed Promptfoo suite from local comparisons and sends only `match` or `drift` to its echo provider. The database rehearsal and the field checks catch different mistakes. Run both after a prompt or model change.

The [original notebook](https://github.com/openai/openai-cookbook/blob/5c77c7f651af51a26ed07eb867a2a7f0e3490140/examples/partners/schemaflow_design_guide/schemaflow_cookbook.ipynb) preserves the broader SQL drafting, hosted tool, and optional Neo4j dashboard examples.

## Test the example

Repeat the offline checks and live comparison when the SDK, model, mapping, or contract changes. Review the PDF before updating its checksum. To reproduce the Python tests, lint and formatting checks locally, run these commands from this directory.

```bash
uv run --no-env-file --python 3.14 --locked python -m unittest discover -s . -p test_schemaflow.py -v
uv run --no-env-file --project ../../../ci --locked ruff check --select E4,E7,E9,F,I,B,UP --target-version py314 .
uv run --no-env-file --project ../../../ci --locked ruff format --check .
```

To type-check `check_fields.ts` after the shared npm install, run this command from the same directory with TypeScript 7 on your `PATH`.

```bash
tsc --noEmit --strict --module nodenext --erasableSyntaxOnly --types node --typeRoots ../../agents_sdk/agent_improvement/node_modules/@types check_fields.ts
```

## Contributors

OpenAI and [Altimetrik](https://www.altimetrik.com/) developed SchemaFlow together. Contributors include [Shikhar Kwatra](https://www.linkedin.com/in/shikharkwatra/), [Atharva Joshi](https://www.linkedin.com/in/attharvaj3147/), [Mohan Kocherlakota](https://www.linkedin.com/in/mohan-kocherlakota/), [Adam Horvath](https://www.linkedin.com/in/horadam/), and [Shashwat Jha](https://www.linkedin.com/in/shashjha/).
