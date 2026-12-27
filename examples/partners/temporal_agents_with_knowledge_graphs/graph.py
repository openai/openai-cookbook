"""A temporal graph with two edge types, backed by an in-memory SQLite database."""

import re
import sqlite3
from datetime import date
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter


class Excerpt(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    source: str
    transcript: int
    issuer: str
    reported_on: date
    quarter: str
    excerpt: str


class Fact(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    source: str
    kind: Literal["launch", "long_term_debt", "forecast", "other"]
    # This corpus uses single-token, uppercase product families.
    product: str | None = Field(pattern=r"^[A-Z][A-Z0-9]+$")
    usd_millions: int | None


class Extraction(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    facts: list[Fact]


def load_examples(folder: Path) -> tuple[list[Excerpt], Extraction]:
    excerpts = TypeAdapter(list[Excerpt]).validate_json(
        (folder / "excerpts.json").read_bytes()
    )
    expected = Extraction.model_validate_json((folder / "expected.json").read_bytes())
    return excerpts, expected


def index_facts(batch: Extraction) -> dict[str, Fact]:
    facts = {fact.source: fact for fact in batch.facts}
    if not facts or len(facts) != len(batch.facts):
        raise ValueError("Expected exactly one fact per source ID.")
    return facts


def populate(
    db: sqlite3.Connection, excerpts: list[Excerpt], batch: Extraction
) -> None:
    """Keep the source date and issuer outside model control."""
    facts = index_facts(batch)
    if len(excerpts) != len(facts) or {s.source for s in excerpts} != facts.keys():
        raise ValueError("Excerpt and fact IDs must match one to one.")

    db.row_factory = sqlite3.Row
    db.execute("""CREATE TABLE launches (
        product TEXT PRIMARY KEY COLLATE NOCASE, issuer TEXT NOT NULL,
        source TEXT NOT NULL, reported_on TEXT NOT NULL
    )""")
    db.execute("""CREATE TABLE balances (
        issuer TEXT NOT NULL, source TEXT NOT NULL, reported_on TEXT NOT NULL,
        quarter TEXT NOT NULL, usd_millions INTEGER NOT NULL,
        PRIMARY KEY (issuer, reported_on), UNIQUE (issuer, quarter)
    )""")
    with db:
        for s in excerpts:
            fact = facts[s.source]
            day = s.reported_on.isoformat()
            if fact.kind == "launch":
                if (
                    not fact.product
                    or fact.product not in re.findall(r"\w+", s.excerpt)
                    or fact.usd_millions is not None
                ):
                    raise ValueError("Expected a product mentioned by the source.")
                db.execute(
                    "INSERT INTO launches VALUES (?, ?, ?, ?)",
                    (fact.product, s.issuer, s.source, day),
                )
            elif fact.kind == "long_term_debt":
                if (
                    fact.usd_millions is None
                    or fact.usd_millions < 0
                    or fact.product is not None
                ):
                    raise ValueError("Expected one balance in millions of dollars.")
                db.execute(
                    "INSERT INTO balances VALUES (?, ?, ?, ?, ?)",
                    (s.issuer, s.source, day, s.quarter, fact.usd_millions),
                )
            elif fact.product is not None or fact.usd_millions is not None:
                raise ValueError("Forecasts and other statements cannot add facts.")


def issuer_for(db: sqlite3.Connection, product: str, as_of: date) -> dict:
    row = db.execute(
        "SELECT issuer, source, reported_on FROM launches WHERE product=? AND reported_on<=?",
        (product, as_of.isoformat()),
    ).fetchone()
    if row is None:
        raise LookupError("No product evidence by the requested date.")
    return dict(row)


def balances_for(db: sqlite3.Connection, issuer: str, as_of: date) -> list[dict]:
    # Filter BEFORE computing intervals. A future disclosure date is itself
    # information an earlier answer must not reveal.
    rows = db.execute(
        """SELECT source, quarter, usd_millions, reported_on,
                  LEAD(reported_on) OVER (ORDER BY reported_on) AS superseded_on
             FROM balances
            WHERE issuer=? AND reported_on<=?
         ORDER BY reported_on DESC LIMIT 2""",
        (issuer, as_of.isoformat()),
    ).fetchall()
    if len(rows) != 2:
        raise LookupError("Need two reported balances to calculate the change.")
    return [dict(row) for row in rows]
