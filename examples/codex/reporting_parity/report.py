"""Check a report migration against a fixed, synthetic reference output."""

import argparse
import sys
from decimal import ROUND_HALF_EVEN, ROUND_HALF_UP, Decimal

# Four-character account ID followed by an amount in thousandths.
ROWS = (
    ("0001", "1.005"),
    ("0003", "0.004"),
    ("0002", "-1.005"),
    ("0004", "2.540"),
    ("0003", "0.004"),
)
# Keep the captured results independent of the implementation under test.
REFERENCE = {"0001": "1.01", "0002": "-1.01", "0003": "0.01", "0004": "2.54"}
CENT = Decimal("0.01")
ROUNDING = {"even": ROUND_HALF_EVEN, "away": ROUND_HALF_UP}


def report(rows, *, stage: str, ties: str) -> dict[str, str]:
    """Group by account, rounding once per row or once per account."""
    if stage not in ("row", "account") or ties not in ROUNDING:
        raise ValueError("Unknown rounding rule.")
    mode = ROUNDING[ties]
    totals: dict[str, Decimal] = {}
    for account, raw in rows:
        amount = Decimal(raw)
        if stage == "row":
            amount = amount.quantize(CENT, rounding=mode)
        totals[account] = totals.get(account, Decimal(0)) + amount
    return {
        key: str(total.quantize(CENT, rounding=mode)) for key, total in totals.items()
    }


def differences(actual: dict[str, str]) -> list[str]:
    issues = []
    for account in sorted(REFERENCE.keys() | actual.keys()):
        expected = REFERENCE.get(account)
        observed = actual.get(account)
        if expected != observed:
            issues.append(f"{account}: expected {expected}, got {observed}")
    return issues


def prompt() -> str:
    return f"""Diagnose this synthetic migration using only these data.
Do not access files, run commands or use tools.
Input pairs (account ID, decimal amount): {ROWS}
Expected report in hundredths: {REFERENCE}
The draft rounds each row to the nearest hundredth with ties to even.
Which rule reproduces every expected account total?
Choose row (round each amount before summing) or account (sum first).
Choose even (nearest, ties to even) or away (nearest, ties away from zero).
Reply with exactly two lowercase words, stage then tie rule. No other text."""


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    options = parser.add_mutually_exclusive_group()
    options.add_argument("--prompt", action="store_true", help="Print the Codex task.")
    options.add_argument("--check", action="store_true", help="Read a rule from stdin.")
    args = parser.parse_args()
    if args.prompt:
        print(prompt())
        return
    stage, ties = "row", "even"
    if args.check:
        words = sys.stdin.read().split()
        if (
            len(words) != 2
            or words[0] not in ("row", "account")
            or words[1] not in ROUNDING
        ):
            parser.error("Expected row or account followed by even or away.")
        stage, ties = words

    issues = differences(report(ROWS, stage=stage, ties=ties))
    if issues:
        raise SystemExit("\n".join(issues))
    print(f"All {len(REFERENCE)} accounts match with rule: {stage} {ties}")


if __name__ == "__main__":
    main()
