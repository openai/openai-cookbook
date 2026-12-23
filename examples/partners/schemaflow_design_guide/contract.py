"""The one change this example can rehearse. No model text enters SQL."""

import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

HERE = Path(__file__).resolve().parent
MODEL = "gpt-6-luna"
REQUEST = """Add LOYALTY_TIER VARCHAR(20) to ODS.ODS_CUSTOMER_PROFILE as nullable.
Backfill from CORE.DIM_CUSTOMER on CUSTOMER_ID where IS_CURRENT=true.
Add a non-unique index on (CUSTOMER_ID, LOYALTY_TIER)."""


class Record(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")


class Change(Record):
    target_table: str
    column: str
    data_type: str
    nullable: bool
    source_table: str
    join_key: str
    only_current: bool
    unique_index: bool
    index_columns: list[str]


class Impact(Record):
    downstream: list[str]
    reject_duplicate_current_rows: bool
    reject_oversized_tiers: bool
    preserve_unmatched_rows: bool


class Plan(Record):
    steps: list[
        Literal[
            "check_inputs",
            "add_column",
            "backfill",
            "create_index",
            "verify",
            "rollback",
        ]
    ]


# Independently reviewed against data/sample_customer_loyalty_ifd.pdf.
CHANGE = Change(
    target_table="ODS.ODS_CUSTOMER_PROFILE",
    column="LOYALTY_TIER",
    data_type="VARCHAR(20)",
    nullable=True,
    source_table="CORE.DIM_CUSTOMER",
    join_key="CUSTOMER_ID",
    only_current=True,
    unique_index=False,
    index_columns=["CUSTOMER_ID", "LOYALTY_TIER"],
)
IMPACT = Impact(
    downstream=["CORE.VW_CUSTOMER_PROFILE", "MARTS.CUSTOMER_LOYALTY_SUMMARY"],
    reject_duplicate_current_rows=True,
    reject_oversized_tiers=True,
    preserve_unmatched_rows=True,
)
PLAN = Plan(
    steps=[
        "check_inputs",
        "add_column",
        "backfill",
        "create_index",
        "verify",
        "rollback",
    ]
)


def require_match(actual: Record, expected: Record):
    if actual != expected:
        raise ValueError(
            f"Review the {type(expected).__name__} stage. No SQL approved."
        )


def write_bundle(
    path: Path, change: Change, impact: Impact, plan: Plan, tokens: list[int]
):
    for proposed, expected in ((change, CHANGE), (impact, IMPACT), (plan, PLAN)):
        require_match(proposed, expected)
    bundle = {
        "source": "live" if tokens else "fixture",
        "model": MODEL if tokens else None,
        "agent_tokens": tokens,
        "change": change.model_dump(),
        "impact": impact.model_dump(),
        "plan": plan.model_dump(),
    }
    path.mkdir(mode=0o700, exist_ok=False)
    (path / "review.json").write_text(
        json.dumps(bundle, indent=2) + "\n", encoding="utf-8"
    )
    # Select a reviewed script for an exact match. The script ends in ROLLBACK.
    (path / "review.sql").write_bytes((HERE / "rehearsal.sql").read_bytes())
