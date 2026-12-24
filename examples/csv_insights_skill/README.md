# Test a CSV skill with hosted shell

Run the bundled script on three synthetic orders, then check the same results in a hosted container. Read the [Skills guide](https://developers.openai.com/api/docs/guides/tools-skills) and the [Cookbook walkthrough](../skills_in_api.md) for the packaging and versioning steps.

## Check the files locally

Start in `examples/csv_insights_skill` with [uv](https://docs.astral.sh/uv/) and Python 3.14. These commands install the packages in `requirements.txt` and require no API key.

```bash
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python run.py --input assets/example.csv --outdir output
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python demo.py
```

Open `output/report.md`. You should see three rows, three columns, and one missing `quantity`. The text histogram in `output/histogram.txt` shows the two recorded quantities, 2 and 3. The histogram groups more than ten distinct values into ten intervals. Each bar stops at 40 marks and the count in parentheses gives the exact frequency. Use a new or empty directory for each run. Delete the generated directory when you're done.

`demo.py` builds a ZIP in memory and lists the three files it includes. It skips the API by default. Use the original checkout and trusted inputs. The local script includes column names in Markdown.

## Check the hosted run

Review [SKILL.md](SKILL.md), [run.py](run.py), and [the sample](assets/example.csv). These are the only files the next command uploads. Set `OPENAI_API_KEY` in your environment for a project with access to Skills, Containers, and `gpt-6.3-astra` with hosted shell. Keep credentials out of the skill folder.

The live check incurs model and container charges. It creates a skill and a container with outbound network access disabled, makes one Responses API request, and retrieves the two outputs in memory. It checks the report counts and both histogram entries, then tries to delete the container and skill, even on errors. It runs no model-generated commands on your machine.

```bash
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python demo.py --live
```

Look for the verification and removal message. If the upload times out or the process stops, check the project's skills and containers before retrying. Use the [Skills API](https://developers.openai.com/api/reference/resources/skills/methods/delete) and [Containers API](https://developers.openai.com/api/reference/resources/containers/methods/delete) to identify and remove only resources from your own run. A failed delete prints the affected ID locally. The container expires after 20 minutes of inactivity. The skill needs explicit deletion.

## Run the offline tests

```bash
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python ../test_skills_in_api.py -v
uv run --no-env-file --python 3.14 --with ruff==0.17.8 ruff check --select E4,E7,E9,F,I,B,UP --target-version py314 . ../test_skills_in_api.py
uv run --no-env-file --python 3.14 --with ruff==0.17.8 ruff format --check . ../test_skills_in_api.py
```

The tests run the CSV analysis and simulate the API calls, including a delayed skill version, invalid output, and cleanup failures.
