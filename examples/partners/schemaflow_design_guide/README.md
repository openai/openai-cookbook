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

Use Python 3.14 and [uv](https://docs.astral.sh/uv/). Start the [SchemaFlow example](https://github.com/openai/openai-cookbook/tree/main/examples/partners/schemaflow_design_guide) at the root of an OpenAI Cookbook checkout. Run the following commands in the same shell. Choose a new output directory each time.

```bash
cd examples/partners/schemaflow_design_guide
uv run --no-env-file --python 3.14 --locked python schemaflow.py --out out-demo
```

This run uses the expected answers in the contract. It needs no key, creates no database, and writes two files.

| File | What to review |
| --- | --- |
| `out-demo/review.json` | The target and source, current-row filter, nullable type, index order, downstream consumers, and rehearsal steps |
| `out-demo/review.sql` | The matching PostgreSQL transaction with input checks, a backfill, an index, verification, and a final `ROLLBACK` |

Read the join rule before looking at the SQL. From the example directory, start Python with `uv run --no-env-file --python 3.14 --locked python`.

```python
import json
from pathlib import Path

report = json.loads(Path("out-demo/review.json").read_text())
change = report["change"]
print(change["source_table"], change["join_key"], change["only_current"])
print(" → ".join(report["plan"]["steps"]))
```

```text
CORE.DIM_CUSTOMER CUSTOMER_ID True
check_inputs → add_column → backfill → create_index → verify → rollback
```

Exit Python. In the [fixture](https://github.com/openai/openai-cookbook/blob/main/examples/partners/schemaflow_design_guide/fixture.sql), the last field is `is_current`. Matching on `customer_id` alone would give customer 1 two possible values.

```sql
INSERT INTO core.dim_customer VALUES
  (1, 'Bronze', false), (1, 'Gold', true), (2, 'Silver', false),
  (4, NULL, true), (5, 'Platinum', true);
```

Read these excerpts together inside `review.sql`. Run the full transaction only through the rehearsal below. It checks for ambiguous matches and oversized values before changing the table.

```sql
DO $$
BEGIN
  IF EXISTS (SELECT customer_id FROM core.dim_customer WHERE is_current
             GROUP BY customer_id HAVING count(*) > 1) THEN
    RAISE EXCEPTION 'duplicate current rows';
  END IF;
  IF EXISTS (SELECT 1 FROM core.dim_customer WHERE length(loyalty_tier) > 20) THEN
    RAISE EXCEPTION 'tier exceeds 20 characters';
  END IF;
END $$;
```

The join then selects Gold. The same filter rules out Silver for customer 2.

```sql
ALTER TABLE ods.ods_customer_profile ADD COLUMN loyalty_tier varchar(20);

UPDATE ods.ods_customer_profile AS profile
SET loyalty_tier = source.loyalty_tier
FROM core.dim_customer AS source
WHERE source.customer_id = profile.customer_id AND source.is_current;

CREATE INDEX profile_loyalty_idx ON ods.ods_customer_profile (customer_id, loyalty_tier);
```

## Rehearse against PostgreSQL

Use macOS or Linux with Bash and a local PostgreSQL installation that includes the server tools. Check that `pg_config --bindir` points to the directory containing `initdb`, `pg_ctl`, and `psql`. Run as a regular user.

```bash
bash check_postgres.sh out-demo/review.sql
```

[The script](https://github.com/openai/openai-cookbook/blob/main/examples/partners/schemaflow_design_guide/check_postgres.sh) compares the draft byte for byte with [the reviewed SQL](https://github.com/openai/openai-cookbook/blob/main/examples/partners/schemaflow_design_guide/rehearsal.sql). It runs only the checked-in SQL against a new cluster with a private Unix socket and no TCP listener. It checks the rows, the column type, the index, and that rollback removed the column and index. It also tests two requests that must fail.

After checking the values, column and index, the transaction returns the counts and individual rows, then rolls back.

```sql
SELECT count(*) AS profiles, count(*) FILTER (WHERE loyalty_tier IS NULL) AS unmatched_or_null
FROM ods.ods_customer_profile;
SELECT customer_id, loyalty_tier FROM ods.ods_customer_profile ORDER BY customer_id;
ROLLBACK;
```

The script compares the query output with these rows. The first line counts four profiles, three with a null tier. An empty field after `|` represents SQL `NULL` here.

```text
4|3
1|Gold
2|
3|
4|
```

If the rows, rollback and rejection tests all pass, the script prints this message.

```text
PostgreSQL verified the backfill, index, rollback and both rejection cases.
```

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

Inside [`stage()`](https://github.com/openai/openai-cookbook/blob/main/examples/partners/schemaflow_design_guide/live.py), `output_type` constrains the shape of the reply. `require_match()` checks its values. An answer can supply a valid Boolean for `only_current` and still get the join wrong.

```python
async def stage(
    client, expected: Record, instructions: str, payload: dict, tokens: list[int]
):
    agent = Agent(
        name=type(expected).__name__,
        model=OpenAIResponsesModel(MODEL, client),
        model_settings=ModelSettings(
            store=False, reasoning=Reasoning(effort="low"), max_tokens=1024
        ),
        instructions=instructions,
        output_type=type(expected),
    )
    result = await Runner.run(
        agent,
        json.dumps(payload),
        max_turns=1,
        run_config=RunConfig(tracing_disabled=True),
    )
    require_match(result.final_output, expected)
    total = result.context_wrapper.usage.total_tokens
    if total <= 0:
        raise ValueError("Missing usage.")
    tokens.append(total)
    return result.final_output
```

The live JSON includes token counts for the three agent calls. The default and paid runs should produce identical SQL. No model response becomes executable SQL. Adding a different change requires its own reviewed contract, SQL, and fixtures.

## Evaluate the report

Use Node.js 26 and npm to run [the field checks](check_fields.ts). SchemaFlow shares a Promptfoo installation with the [agent improvement example](https://github.com/openai/openai-cookbook/tree/main/examples/agents_sdk/agent_improvement). From the SchemaFlow directory, install Promptfoo once, then run the five offline checks on the saved report.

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
