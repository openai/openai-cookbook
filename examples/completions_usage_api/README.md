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

### Inspect the usage records

The sample groups usage by day. The first record for January 1 represents four requests to one model. The second model accounts for another 20 input tokens and 10 output tokens that day.

```json
{"model": "example-a", "num_model_requests": 4, "input_tokens": 280, "output_tokens": 80}
```

To count requests by model across the two days, start `uv run --no-env-file --python 3.14 --locked python` from the same directory. Parse the cost amounts as decimals before adding them.

```python
import json
from decimal import Decimal
from pathlib import Path

from report import summarize

sample = json.loads(Path("sample.json").read_bytes(), parse_float=Decimal)
report = summarize(sample["usage"], sample["costs"])
for model, count in report["requests_by_model"].items():
    print(f"{model}  {'#' * count:<6}  {count}")
```

The report also groups requests by model. Each mark represents one request across the two days, for seven requests in total. The labels and prices are fictional.

```text
example-a  ######  6
example-b  #       1
```

The line items show $0.10 for input and $0.28 for output. Subtract the $0.025 credit to get $0.355. That matches the sum of the two days. The script parses JSON amounts with Python's `Decimal` and returns dollar amounts as strings. Round only for display.

To verify the credit, inspect the costs by line item in the same Python session.

```python
for item, usd in sorted(report["usd_by_line_item"].items()):
    print(item, usd)

print("Total", report["total_usd"])
```

```text
Credit -0.025
Input 0.10
Output 0.28
Total 0.355
```

Exit Python to return to the shell.

## Read all pages before reporting

Use yesterday and the day before so today's partial activity doesn't distort the comparison. The interval starts at midnight UTC two days ago and ends just before midnight at the start of today.

The example sets `bucket_width="1d"` and `limit=1` to exercise pagination on both endpoints. Each request returns one daily bucket. To read the second day, keep the same dates, grouping and filters, then pass the first response's `next_page` as `page`. Use a separate cursor for each endpoint.

| Endpoint | Grouping for a project | Dashboard view |
| --- | --- | --- |
| Completions usage | `model` and `project_id` | Chart daily input and output tokens and compare request counts by model. |
| Costs | `line_item` and `project_id` | Chart daily USD totals and break down charges and credits by line item. |

Here is how `live_report` uses the SDK for the two read-only queries. This excerpt runs only with `--live`. The raw response lets `fetch_days` parse the amounts as decimals.

```python
api = client.admin.organization.usage.with_raw_response
usage = fetch_days(api.completions, start, "model", project)
costs = fetch_days(api.costs, start, "line_item", project)
```

Each call builds its own query. In `fetch_days`, the first page must include a cursor and the second must end the interval. This check catches a missing day before you publish a misleading total.

```python
def fetch_days(fetch, start, group, project):
    """Read both pages before returning any records."""
    query = dict(start_time=start, end_time=start + 2 * DAY, bucket_width="1d", limit=1)
    query["group_by"] = [group]
    if project:
        query["project_ids"] = [project]
        query["group_by"].append("project_id")
    else:
        query["models" if group == "model" else "line_items"] = [TEST_FILTER]

    days = {}
    for offset in range(2):
        # Retain the precision of the cost values in the original JSON.
        page = json.loads(fetch(**query).content, parse_float=Decimal)
        if len(page["data"]) != 1:
            raise ValueError("Expected one bucket per page")
        bucket = page["data"][0]
        stamp = start + offset * DAY
        if bucket["start_time"] != stamp or bucket["end_time"] != stamp + DAY:
            raise ValueError("Unexpected bucket interval")
        rows = bucket["results"]
        if not isinstance(rows, list) or (not project and rows):
            raise ValueError("Unexpected results for the test filter")
        if any(row["project_id"] != project for row in rows):
            raise ValueError("Unexpected project")
        days[datetime.fromtimestamp(stamp, UTC).date().isoformat()] = rows
        cursor = page.get("next_page")
        if offset == 0:
            if (
                page["has_more"] is not True
                or not isinstance(cursor, str)
                or not cursor.strip()
            ):
                raise ValueError("Missing second page")
            query["page"] = cursor
        elif page["has_more"] is not False or cursor:
            raise ValueError("Unexpected extra page")
    return days
```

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

Look for `"source": "project"` in the output. If a request fails or a page is inconsistent, the script exits with an error and discards partial results. Verify the key, project access, and dates before retrying. A new run uses the latest two full UTC days.

## Build a dashboard

### Visualize usage and costs

To plot the synthetic data offline, start a new Python session with Matplotlib. The first run downloads the plotting library. The report itself needs only the dependencies in the example.

```bash
uv run --no-env-file --python 3.14 --locked --with matplotlib python
```

The code below uses the same fixture even if you ran a live query earlier. It writes `usage.png` in the current directory. Change the filename first if you want to keep an existing copy.

```python
import json
from decimal import Decimal
from pathlib import Path

import matplotlib.pyplot as plt

from report import summarize

sample = json.loads(Path("sample.json").read_bytes(), parse_float=Decimal)
report = summarize(sample["usage"], sample["costs"])
days = report["days"]
models = report["requests_by_model"]
charges = report["usd_by_line_item"]

fig, axes = plt.subplots(2, 2, figsize=(9, 6), layout="constrained")
tokens, requests, daily, items = axes.flat
inputs = [row["input_tokens"] for row in days.values()]
outputs = [row["output_tokens"] for row in days.values()]
tokens.bar(list(days), inputs, label="Input")
tokens.bar(list(days), outputs, bottom=inputs, label="Output")
tokens.set_title("Tokens per day")
tokens.legend()
requests.pie(list(models.values()), labels=list(models), autopct="%.1f%%")
requests.set_title("Requests by model")
daily.bar(list(days), [float(row["usd"]) for row in days.values()])
daily.set_title("Daily cost (USD)")
items.bar(list(charges), [float(value) for value in charges.values()])
items.axhline(0, color="black", linewidth=0.8)
items.set_title("Cost by line item (USD)")
fig.savefig("usage.png", dpi=150)
```

![Daily token usage and costs fall on January 2. Model example-a accounts for six of seven requests, and the credit appears below zero.](../../images/completions-usage-dashboard.png)

The [full-size chart](../../images/completions-usage-dashboard.png) uses floating-point amounts only for display. Model `example-a` handled six of seven requests, or about 86%. The costs in this example are grouped by line item, so we can't assign 86% of the bill to that model.

### Refresh the dashboard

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
