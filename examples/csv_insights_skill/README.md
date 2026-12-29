# Run a CSV analysis skill with hosted shell

Suppose your team needs the same checks on every CSV file. You want to count missing values, summarize numeric columns, and plot the first numeric column that has observations. Put the procedure in a [skill](https://developers.openai.com/api/docs/guides/tools-skills) so you can test and version it as a unit.

In this example, the model chooses how to invoke a Python script. The script calculates the statistics. Your application checks the resulting files before it reports success.

## What is a skill?

A skill is a directory of instructions, scripts, and supporting files for a repeatable task. The model first sees the skill's name, description, and path. It can use those details to decide whether to open `SKILL.md`.

Use application instructions for rules that apply to every task, such as which data the assistant may use. Enable a tool for the capability the model needs, such as running a command. Give the skill a narrow job and package the files it needs to do that job.

The [CSV example](https://github.com/openai/openai-cookbook/tree/main/examples/csv_insights_skill) puts three files under one top-level folder in the ZIP.

```text
csv-insights/
├── SKILL.md
├── run.py
└── assets/
    └── example.csv
```

### SKILL.md frontmatter

The name and description in [SKILL.md](https://github.com/openai/openai-cookbook/blob/main/examples/csv_insights_skill/SKILL.md) tell the model when to use the skill. The body explains how to run the script and when to expect a histogram. Keep the description specific enough to distinguish the skill from other ways to analyze a spreadsheet.

## Establish the expected result

From the root of the Cookbook checkout, use Python 3.14 and [uv](https://docs.astral.sh/uv/) to run the script on three synthetic orders. Choose an empty output directory. You don't need an API key for this step.

```bash
cd examples/csv_insights_skill
uv run --no-env-file --python 3.14 --locked python run.py --input assets/example.csv --outdir output
uv run --no-env-file --python 3.14 --locked python demo.py
```

Check `output/report.md` for three rows, three columns, and one missing `quantity`. The last order has a price but no quantity. The text histogram in `output/histogram.txt` should include only the quantities 2 and 3. Remove the output directory when you're finished.

Each bar counts one order. The missing quantity doesn't add a bar at zero.

```text
quantity
2 | # (1)
3 | # (1)
```

The second command builds a ZIP in memory. [demo.py](https://github.com/openai/openai-cookbook/blob/main/examples/csv_insights_skill/demo.py) names each file explicitly so local results, credentials, and tests stay out of the archive. Review the three files before uploading. Only run code you trust.

```text
Packaged in memory: SKILL.md, run.py, assets/example.csv
```

## Mount a specific version

When you upload the ZIP, the API returns a skill ID and a default version. A newly created version can briefly return a 404. The example retries that lookup with a short delay and uses the returned version to create a container. Pinning the version keeps the run independent of future changes to the default.

These excerpts come from the paid `--live` path in `demo.py`. The script passes the ZIP bytes from `bundle(ROOT)` to `hosted` as `archive`. It uploads the ZIP once, then `ready_version` looks up the default version using the ID from that upload.

```python
skill = client.skills.create(files=("csv-insights.zip", archive, "application/zip"))
cleanup.callback(remove, client.skills.delete, skill.id)
version = ready_version(client, skill)
```

Here `client` is the OpenAI client and `cleanup` is an `ExitStack`. Registering the delete callback immediately lets the script clean up the skill even if the version lookup fails. The mount uses the same `skill.id` and the version that the lookup returned.

```python
container = client.containers.create(
    name="cookbook-csv-insights",
    expires_after={"anchor": "last_active_at", "minutes": 20},
    network_policy={"type": "disabled"},
    skills=[{"type": "skill_reference", "skill_id": skill.id, "version": version}],
)
```

The script passes the container ID to the shell tool as a `container_reference`. The model can run the bundled script inside that container. With [local shell](https://developers.openai.com/api/docs/guides/tools-shell#local-shell-mode), your application would need to review, isolate, and execute commands and return their outcomes. This example uses hosted shell throughout the API request.

## Verify the hosted outputs

The following command incurs model and container charges. Set `OPENAI_API_KEY` in your environment for a project with access to Skills, Containers, and `gpt-6.3-astra` with hosted shell. It uploads the three files, runs a single Responses API request, and retrieves the report and histogram in memory. The script attempts to delete the container and skill on exit. If interrupted, check for resources from your run and follow the [cleanup instructions](#check-the-hosted-run).

```bash
uv run --no-env-file --python 3.14 --locked python demo.py --live
```

## Operational best practices

Design the script as a small command-line program. Give it explicit inputs and output paths, make any status messages predictable, and exit with a useful error on invalid arguments. For example, `run.py` refuses a nonempty directory so an old histogram can't pass for a new one.

A completed response alone doesn't tell you whether the analysis produced usable files. The example checks for a shell call, looks up both files in `/mnt/data/csv-insights-output`, checks the three counts against the sample, and verifies both histogram entries. For a production workflow, add checks specific to your data before using a report in a decision.

## Check the files locally

Follow the [local run](#establish-the-expected-result) from a Cookbook checkout with uv and Python 3.14. Neither the CSV analysis nor the ZIP preview needs an API key.

Open `output/report.md`. You should see three rows, three columns, and one missing `quantity`. The text histogram in `output/histogram.txt` shows the two recorded quantities, 2 and 3. The histogram groups more than ten distinct values into ten intervals. Each bar stops at 40 marks and the count in parentheses gives the exact frequency. Use a new or empty directory for each run. Delete the generated directory when you're done.

`demo.py` builds a ZIP in memory and lists the three files it includes. It skips the API by default. Use the original checkout and trusted inputs. The local script includes column names in Markdown.

## Check the hosted run

Review [SKILL.md](SKILL.md), [run.py](run.py), and [the sample](./assets/example.csv). These are the only files the hosted run uploads. Set `OPENAI_API_KEY` in your environment for a project with access to Skills, Containers, and `gpt-6.3-astra` with hosted shell. Keep credentials out of the skill folder.

The live check incurs model and container charges. It creates a skill and a container with outbound network access disabled, makes one Responses API request, and retrieves the two outputs in memory. It checks the report counts and both histogram entries, then tries to delete the container and skill, even on errors. It runs no model-generated commands on your machine.

See [Verify the hosted outputs](#verify-the-hosted-outputs) for the command.

Look for the verification and removal message. If the upload times out or the process stops, check the project's skills and containers before retrying. Use the [Skills API](https://developers.openai.com/api/reference/resources/skills/methods/delete) and [Containers API](https://developers.openai.com/api/reference/resources/containers/methods/delete) to identify and remove only resources from your own run. A failed delete prints the affected ID locally. The container expires after 20 minutes of inactivity. The skill needs explicit deletion.

## Run the offline tests

```bash
uv run --no-env-file --python 3.14 --locked python ../test_skills_in_api.py -v
uv run --no-env-file --project ../../ci --locked ruff check --select E4,E7,E9,F,I,B,UP --target-version py314 . ../test_skills_in_api.py
uv run --no-env-file --project ../../ci --locked ruff format --check . ../test_skills_in_api.py
```

The tests run the CSV analysis and simulate the API calls, including a delayed skill version, invalid output, and cleanup failures.
