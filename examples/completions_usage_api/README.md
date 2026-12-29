# Monitor project usage and costs with the Admin API

If your project's costs changed yesterday, start with two questions. Did the number of tokens change? Which line items contributed to the total?

The [Python example](https://github.com/openai/openai-cookbook/blob/main/examples/completions_usage_api/report.py) reads [completions usage](https://developers.openai.com/api/reference/resources/admin/subresources/organization/subresources/usage/methods/completions) and [costs](https://developers.openai.com/api/reference/resources/admin/subresources/organization/subresources/usage/methods/costs) over the same two complete UTC days. The usage endpoint reports activity. The costs endpoint reports charges and credits that can include services beyond completions. Keep the two measurements separate when you build a dashboard.

## Inspect a small report

### Start offline

Start in a Cookbook checkout with Python 3.14 and [uv](https://docs.astral.sh/uv/). You can run this command without a key. The first run installs the pinned Python SDK and reads `sample.json`.

```bash
cd examples/completions_usage_api
uv run --no-env-file --python 3.14 --locked python report.py
```

The [synthetic fixture](https://github.com/openai/openai-cookbook/blob/main/examples/completions_usage_api/sample.json) contains two models and a credit. Its daily totals are easy to check by hand.

| UTC day | Input tokens | Output tokens | USD |
| --- | ---: | ---: | ---: |
| January 1 | 300 | 90 | 0.30 |
| January 2 | 160 | 40 | 0.055 |

The report also groups requests by model. Each mark represents one request across the two days, for seven requests in total. The labels and prices are fictional.

```text
example-a  ######  6
example-b  #       1
```

The line items show $0.10 for input and $0.28 for output. Subtract the $0.025 credit to get $0.355. That matches the sum of the two days. The script parses JSON amounts with Python's `Decimal` and returns dollar amounts as strings. Round only for display.

## Read all pages before reporting

Use yesterday and the day before so today's partial activity doesn't distort the comparison. The interval starts at midnight UTC two days ago and ends just before midnight at the start of today.

The example sets `bucket_width="1d"` and `limit=1` to exercise pagination on both endpoints. Each request returns one daily bucket. To read the second day, keep the same dates, grouping and filters, then pass the first response's `next_page` as `page`. Use a separate cursor for each endpoint.

| Endpoint | Grouping for a project | Dashboard view |
| --- | --- | --- |
| Completions usage | `model` and `project_id` | Chart daily input and output tokens and compare request counts by model. |
| Costs | `line_item` and `project_id` | Chart daily USD totals and break down charges and credits by line item. |

An empty `results` list inside a bucket is valid. A missing bucket or a failed second request leaves a gap. In that case, the example stops before printing any totals. If you choose a different date range or page size, change the two-page validation to match it.

## Verify the live requests

### Check pagination against the API

Use an organization Admin API key as described in the [Admin APIs guide](https://developers.openai.com/api/docs/guides/admin-apis). An organization owner can create an [Admin API key](https://platform.openai.com/settings/organization/admin-keys). The key grants sensitive permissions. Set `OPENAI_ADMIN_KEY` through your secret manager in a trusted local environment. Keep the key out of your checkout, logs, client applications, and CI.

This command makes four read-only requests using a fictitious model and cost line item. It makes no model calls and creates no remote resources. It checks for empty results on both days and prints the report only after both pages from each endpoint pass validation.

```bash
uv run --no-env-file --python 3.14 --locked python report.py --live
```

Look for `"source": "synthetic filters"`, two days with zero tokens, and `"total_usd": "0"`. A total of zero confirms the filtered test completed. An empty result under these filters says nothing about your actual bill. To inspect real data, [read one authorized project](#read-one-authorized-project). Otherwise, remove the credential from your shell when finished.

### Read one authorized project

For actual project data, set `PROJECT_ID` to a project you have permission to inspect. Adding `--project-id` replaces the synthetic filters with that project's ID. The command sends the same four read-only requests and prints sensitive usage and cost aggregates to your terminal. Keep the output private. The script writes no files. Remove the key from your shell afterward and revoke any temporary key you created.

```bash
uv run --no-env-file --python 3.14 --locked python report.py --live --project-id "${PROJECT_ID:?Set PROJECT_ID first}"
```

If a request fails or a page is inconsistent, the script exits with an error and discards partial results. Verify the key, project access, and dates before retrying. A new run uses the latest two full UTC days.

## Build a dashboard

For a daily refresh, replace the stored totals for a given project and UTC date only after both queries succeed. Adding a second copy of yesterday's totals would inflate the dashboard every time you refresh it. Show the last successful refresh time so readers can spot stale figures.

Use the costs report for dollar amounts. A request share chart tells you how frequently a model ran. Its share of costs can differ with the number of tokens, the mix of input and output, and other services on the project.

## Run offline tests and lint

Run these checks from `examples/completions_usage_api`. They need no credentials.

```bash
uv run --no-env-file --python 3.14 --locked python -m unittest discover -s tests -v
uv run --no-env-file --project ../../ci --locked ruff check --select E4,E7,E9,F,I,B,UP --target-version py314 .
uv run --no-env-file --project ../../ci --locked ruff format --check .
```

## Maintenance

This example is a candidate for ongoing maintenance. A maintainer and review date are still pending. Repeat the offline tests and the filtered live check whenever the Python SDK or either API's pagination contract changes.
