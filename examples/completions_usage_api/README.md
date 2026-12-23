# Report completions usage and project costs

Compare token counts, requests by model, and costs by line item for the last two complete UTC days. See the [Admin APIs guide](https://developers.openai.com/api/docs/guides/admin-apis) for credentials and the [walkthrough](../completions_usage_api.md) for the reporting logic.

## Start offline

Use [uv](https://docs.astral.sh/uv/) with Python 3.14 from `examples/completions_usage_api`. The first command installs the pinned Python SDK and reads `sample.json`. It needs no credentials.

```bash
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python report.py
```

Expect seven requests, six for `example-a` and one for `example-b`. Daily amounts of $0.30 and $0.055 add up to $0.355, including a credit. The labels and prices are fictional.

## Check pagination against the API

Use a trusted local environment. Set `OPENAI_ADMIN_KEY` through your secret manager. An organization owner can create an [Admin API key](https://platform.openai.com/settings/organization/admin-keys). It grants sensitive permissions. Keep it out of the checkout, logs, client applications and CI.

The following command makes four read-only requests to the OpenAI Admin API. It uses a fictitious model and line item, creates no resources and makes no billable model calls. It prints a report only after both pages from both endpoints pass validation.

```bash
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python report.py --live
```

Expect `"source": "synthetic filters"`, two days with zero tokens, and `"total_usd": "0"`. An empty result under these filters says nothing about your actual bill.

## Read one authorized project

For actual project data, set `PROJECT_ID` to a project you have permission to inspect. Adding `--project-id` replaces the synthetic filters with that project's ID. The command sends the same four read-only requests and prints sensitive usage and cost aggregates to your terminal. Keep the output private. The script writes no files. Remove the key from your shell afterward and revoke any temporary key you created.

```bash
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python report.py --live --project-id "${PROJECT_ID:?Set PROJECT_ID first}"
```

If a request fails or a page is inconsistent, the script exits with an error and discards partial results. Verify the key, project access, and dates before retrying. A new run uses the latest two full UTC days.

## Run offline tests and lint

```bash
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python -m unittest discover -s tests -v
uv run --no-env-file --python 3.14 --with ruff==0.17.8 ruff check --select E4,E7,E9,F,I,B,UP --target-version py314 .
uv run --no-env-file --python 3.14 --with ruff==0.17.8 ruff format --check .
```

## Maintenance

This example is a candidate for ongoing maintenance. A maintainer and review date are still pending. Repeat the offline tests and the filtered live check whenever the Python SDK or either API's pagination contract changes.
