"""Shared case filter for the image evaluation CLIs."""

import argparse


def add_cases_argument(parser: argparse.ArgumentParser, *case_ids: str) -> None:
    choices = ", ".join(case_ids)

    def parse_cases(value: str) -> set[str]:
        selected = {item.strip() for item in value.split(",") if item.strip()}
        if not selected or not selected.issubset(case_ids):
            raise argparse.ArgumentTypeError(
                f"expected one or more case ids from {choices}; got {value!r}"
            )
        return selected

    parser.add_argument(
        "--cases",
        type=parse_cases,
        default=set(case_ids),
        help=f"Comma-separated list of case ids to run ({choices}).",
    )
