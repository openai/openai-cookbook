"""Compare two full UTC days of completions usage and project costs."""

import argparse
import json
import os
from collections import Counter
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from openai import DefaultHttpxClient, OpenAI, OpenAIError

DAY = 86400
TEST_FILTER = "cookbook-synthetic-fixture"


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


def count(row, name):
    value = row[name]
    if type(value) is not int or value < 0:
        raise ValueError("Invalid usage count")
    return value


def summarize(usage, costs):
    if not usage or usage.keys() != costs.keys():
        raise ValueError("Usage and costs must cover the same days")
    requests = Counter()
    charges = Counter()
    daily = {}
    for day, rows in sorted(usage.items()):
        inputs = outputs = 0
        total = Decimal(0)
        for row in rows:
            inputs += count(row, "input_tokens")
            outputs += count(row, "output_tokens")
            requests[row.get("model") or "(unspecified)"] += count(
                row, "num_model_requests"
            )
        for row in costs[day]:
            amount = row["amount"]
            value = amount["value"]
            if (
                amount["currency"] != "usd"
                or type(value) not in (int, Decimal)
                or not Decimal(value).is_finite()
            ):
                raise ValueError("Expected a numeric amount in USD")
            total += value
            charges[row.get("line_item") or "(unspecified)"] += value
        daily[day] = {
            "input_tokens": inputs,
            "output_tokens": outputs,
            "usd": str(total),
        }
    total = sum((Decimal(row["usd"]) for row in daily.values()), Decimal(0))
    if sum(charges.values()) != total:
        raise ValueError("Daily costs disagree with line items")
    return {
        "days": daily,
        "requests_by_model": dict(requests),
        "usd_by_line_item": {k: str(v) for k, v in charges.items()},
        "total_usd": str(total),
    }


def live_report(key, project):
    end = int(datetime.now(UTC).timestamp()) // DAY * DAY
    start = end - 2 * DAY
    with OpenAI(
        admin_api_key=key,
        base_url="https://api.openai.com/v1",
        http_client=DefaultHttpxClient(follow_redirects=False),
        max_retries=0,
        timeout=30,
    ) as client:
        api = client.admin.organization.usage.with_raw_response
        usage = fetch_days(api.completions, start, "model", project)
        costs = fetch_days(api.costs, start, "line_item", project)
    return summarize(usage, costs)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument(
        "--live", action="store_true", help="Read the Admin API with synthetic filters."
    )
    parser.add_argument(
        "--project-id", help="With --live, read actual data for this project instead."
    )
    args = parser.parse_args(argv)
    if args.project_id is not None and (
        not args.live
        or not args.project_id.startswith("proj_")
        or not args.project_id[5:].strip()
    ):
        parser.error("Use --live with a project ID starting with proj_.")
    try:
        if args.live:
            key = os.environ.get("OPENAI_ADMIN_KEY", "").strip()
            if not key:
                parser.error("Set OPENAI_ADMIN_KEY before using --live.")
            result = live_report(key, args.project_id)
            source = "project" if args.project_id else "synthetic filters"
        else:
            sample = json.loads(
                Path(__file__).with_name("sample.json").read_bytes(),
                parse_float=Decimal,
            )
            result = summarize(sample["usage"], sample["costs"])
            source = "fixture"
    except (
        OpenAIError,
        OSError,
        ValueError,
        KeyError,
        TypeError,
        ArithmeticError,
    ) as exc:
        parser.error(
            f"{type(exc).__name__}. Check the input, permissions and page contents. No report produced."
        )
    print(json.dumps({"source": source, **result}, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
