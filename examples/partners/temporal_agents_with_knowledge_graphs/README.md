# Answer questions with a time-aware knowledge graph

Ask the same question twice. For the company that launched EPYC, how much did reported long-term debt change between its last two quarters? Use October 23, 2017 as your first cutoff and October 24 as your second.

The company is the same. The latest report changes overnight. A system that always retrieves the most recent balance would miss that distinction.

In this example, you’ll build a small graph from six earnings call excerpts. You’ll follow two relationships, **product → issuer → reported balance**, and verify which source supports each step. Start with the local run. Then try the same questions with a model extracting facts and calling tools.

## Run the example

Use Python 3.14, [uv](https://docs.astral.sh/uv/) and a checkout of the [Cookbook](https://github.com/openai/openai-cookbook). From the repository root, run these commands. The first run installs the [Python dependencies](https://github.com/openai/openai-cookbook/blob/main/examples/partners/temporal_agents_with_knowledge_graphs/pyproject.toml). The local example uses reviewed facts and an in-memory SQLite database. It needs no API key and makes no model calls.

```bash
cd examples/partners/temporal_agents_with_knowledge_graphs
uv run --no-env-file --python 3.14 --locked python temporal_agents.py
```

Read the source IDs beside the amounts. All figures are USD millions as reported in the selected [historical excerpts](https://github.com/openai/openai-cookbook/blob/main/examples/partners/temporal_agents_with_knowledge_graphs/excerpts.json).

| Information available through | Previous balance | Latest balance | Change |
| --- | --- | --- | ---: |
| October 23 | Q1 2017, 1,410 [s1] | Q2 2017, 1,380 [s4] | −30 |
| October 24 | Q2 2017, 1,380 [s4] | Q3 2017, 1,360 [s6] | −20 |

The Q3 figure refers to a quarter that had already ended. The Q3 call entered this dataset on October 24. Returning that figure a day earlier would reveal information outside the cutoff.

## Separate what happened from when you learned it

The [source records](https://github.com/openai/openai-cookbook/blob/main/examples/partners/temporal_agents_with_knowledge_graphs/excerpts.json) preserve the issuer, fiscal quarter, call date and a short passage from each transcript. The call date is the first day a statement can appear in this exercise. Treat the whole day as available. For a question about a particular hour, you’d need a timestamp, a time zone and a record of when your system received the report.

Start with AMD’s July 25 call (`s3`).

> In our server business, last month, we launched our EPYC family of high-performance data center processors, reentering the incredibly important $16 billion data center market and setting several new industry performance records.

Use `s3` to connect EPYC to AMD. The passage mentions a launch “last month.” It supports the relationship by the call date. It doesn’t give an exact launch day.

Now read the May 1 call (`s1`). Which amount would you attach to the first quarter?

> Long-term debt on the balance sheet was $1.41 billion, down from $1.44 billion at year-end, primarily due to debt reduction activities.

Use `s1` to distinguish the current balance from a comparison. It mentions both $1.41 billion and $1.44 billion. The first is the balance for Q1 2017. The second describes an earlier period. The [reviewed extraction](https://github.com/openai/openai-cookbook/blob/main/examples/partners/temporal_agents_with_knowledge_graphs/expected.json) records 1,410 for `s1`. The model never receives the reviewed labels. Two other excerpts contain forecasts. They contribute no balance.

For this dataset, a sentence is enough context for each extraction. When working with full transcripts, keep the speaker and reporting period with each chunk. Preserve the original quote and a stable source ID so reviewers can check every number. Resolve company names to a stable identifier before joining statements from different calls.

## Keep the old facts

The [graph](https://github.com/openai/openai-cookbook/blob/main/examples/partners/temporal_agents_with_knowledge_graphs/graph.py) uses one SQLite table for launches and another for balances. Each edge carries a source ID and report date. A new balance ends the previous balance’s time as the **latest known report**. Both records remain available for historical questions.

Consider the change of CEO in the original notebook. When the new CEO takes office, the old relationship gains an end date. You can still answer who ran the company the year before.

![The previous CEO’s term ends on December 31, 2023, and the new CEO’s term starts on January 1, 2024.](../../../images/03_statement_invalidation.png)

For the debt question, we care about when a reader could have learned each balance. Each call date marks the point when a new balance supersedes the previous one.

Filter the reports by issuer and cutoff before computing the next disclosure date.

```sql
SELECT source, quarter, usd_millions, reported_on,
       LEAD(reported_on) OVER (ORDER BY reported_on) AS superseded_on
FROM balances
WHERE issuer = ? AND reported_on <= ?
ORDER BY reported_on DESC
LIMIT 2
```

For the first question, the Q2 row has no known successor. For the second, Q2 has a successor dated October 24. Computing `LEAD` across the entire history before filtering would reveal the next report date even if you hid its balance.

Trace both lookups in the same database. From the example directory, run `uv run --no-env-file --python 3.14 --locked python`. Load the reviewed extractions, including Q3, before asking either question.

```python
import sqlite3
from contextlib import closing
from datetime import date

from graph import balances_for, issuer_for, load_examples, populate
from temporal_agents import HERE

with closing(sqlite3.connect(":memory:")) as db:
    populate(db, *load_examples(HERE))
    for day in (date(2017, 10, 23), date(2017, 10, 24)):
        launch = issuer_for(db, "EPYC", day)
        latest, previous = balances_for(db, launch["issuer"], day)
        change = latest["usd_millions"] - previous["usd_millions"]
        print(day, launch["issuer"], launch["source"], change)
        for row in (previous, latest):
            print(row["source"], row["reported_on"], row["superseded_on"])
```

```text
2017-10-23 AMD s3 -30
s1 2017-05-01 2017-07-25
s4 2017-07-25 None
2017-10-24 AMD s3 -20
s4 2017-07-25 2017-10-24
s6 2017-10-24 None
```

Follow `s4` across the two answers. Its report date stays July 25. On October 23 the graph returns `None` for its successor date. A day later `s6` supplies that date and `s4` becomes the previous balance. Exit Python to return to the shell.

The example rejects conflicting reports for the same issuer and day or quarter. If you need to handle restatements, store each version with its own publication time and the period it corrects. Decide which version was visible at the requested instant before you calculate a change.

## Ask the model to extract facts and cite its sources

The optional live run uses `gpt-6-luna`. [The runner](https://github.com/openai/openai-cookbook/blob/main/examples/partners/temporal_agents_with_knowledge_graphs/temporal_agents.py) calls the Responses API once to classify all six passages using [Structured Outputs](https://developers.openai.com/api/docs/guides/structured-outputs). It checks the resulting source IDs, statement types, product name and amounts against the reviewed labels before building the graph. The launch in this dataset uses a single uppercase product code. The schema rejects a phrase such as `EPYC family`. An unrelated code can still match that format, so the label check matters.

The historical questions each start with a fresh conversation.

1. The model calls `find_issuer` with the product name. The host applies the cutoff to the launch evidence and returns the issuer and source `s3`.
2. The model calls `find_balances` with the returned ticker. The host checks the argument and runs the parameterized query for the same cutoff.
3. The model identifies the three sources in a structured answer. The runner checks their order and computes the difference from the database using integer arithmetic.

The host fixes the [tool sequence](https://developers.openai.com/api/docs/guides/function-calling) and the dates. The model cannot supply SQL or extend the cutoff. Retrieval only sees eligible rows. Extraction is a separate batch step that reads the full fixture, so this exercise tests retrieval boundaries and citation accuracy. It cannot establish what a model knew on a historical date.

**The live command incurs API charges.** It makes up to seven requests and sends the six public passages, metadata, questions and lookup results to OpenAI. Set `OPENAI_API_KEY` securely in your shell. Run this command in the same directory.

```bash
uv run --no-env-file --python 3.14 --locked python temporal_agents.py --live
```

The SDK runs with retries disabled and `store=False`. Each run starts with a fresh in-memory database. Expect the same two answers. The live command stops if extraction differs from the reviewed labels, a tool argument is unexpected or a citation is wrong. A stopped run can still cost money. Check access, compare the source excerpts with the labels and rerun the offline tests before trying again. Never paste keys or raw provider logs into an issue.

## Test the cutoff

The [regression tests](https://github.com/openai/openai-cookbook/blob/main/examples/partners/temporal_agents_with_knowledge_graphs/test_temporal_agents.py) build a second graph that never received the Q3 disclosure. Its answer for October 23 must match the complete graph’s answer, including the dates and source IDs returned by the tool. The tests also reverse ingestion order and reject a future citation, a wrong amount and an extra tool argument.

Test the first step of the lookup, too. The July 25 call describes a launch that happened “last month.” From the example directory, ask which company launched EPYC using only the reports available on each day.

```bash
uv run --no-env-file --python 3.14 --locked python - <<'PY'
import sqlite3
from contextlib import closing
from datetime import date

from graph import issuer_for, load_examples, populate
from temporal_agents import HERE

with closing(sqlite3.connect(":memory:")) as db:
    populate(db, *load_examples(HERE))
    for day in (date(2017, 7, 24), date(2017, 7, 25)):
        try:
            result = issuer_for(db, "EPYC", day)
        except LookupError:
            print(day, "No evidence yet")
        else:
            print(day, result["issuer"], result["source"])
PY
```

Expect `2017-07-24 No evidence yet` followed by `2017-07-25 AMD s3`. An earlier answer of AMD would identify the right company using evidence the graph didn’t have yet.

The six excerpts come from four calls in the [earnings call dataset](https://huggingface.co/datasets/jlh-ibm/earnings_call) used by the [original notebook](https://github.com/openai/openai-cookbook/blob/b5521a531be298393de15fc74f814ae0330b5c1d/examples/partners/temporal_agents_with_knowledge_graphs/temporal_agents.ipynb). That version describes semantic chunking, entity resolution and open-ended retrieval over a larger corpus. This exercise uses a fixed query plan so you can test each decision directly.

In `excerpts.json`, the `transcript` number matches the filename in the [historical snapshot](https://github.com/openai/openai-cookbook/tree/b5521a531be298393de15fc74f814ae0330b5c1d/examples/partners/temporal_agents_with_knowledge_graphs/transcripts). Keep the historical serialized files out of the runtime. The sample reads only JSON.

CI runs the offline [tests](test_temporal_agents.py), Ruff lint and formatting. You can run the same checks here.

```bash
uv run --no-env-file --python 3.14 --locked python -m unittest discover -s . -p test_temporal_agents.py -v
uv run --no-env-file --project ../../../ci --locked ruff check --select E4,E7,E9,F,I,B,UP --target-version py314 .
uv run --no-env-file --project ../../../ci --locked ruff format --check .
```

Repeat the offline tests and live comparison after changing the model, SDK, statements or extraction schema. Review updated facts against their sources before changing any expected result.

## Contributors

OpenAI and [Tomoro](https://tomoro.ai/) collaborated on the original example.

- [Alex Heald](https://www.linkedin.com/in/alexandra-heald/)
- [Douglas Adams](https://www.linkedin.com/in/douglas-adams99/)
- [Rishabh Sagar](https://www.linkedin.com/in/rish-sagar/)
- [Danny Wigg](https://www.linkedin.com/in/dannywigg/)
- [Shikhar Kwatra](https://www.linkedin.com/in/shikharkwatra/)
