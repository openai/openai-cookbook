"""Deterministic matching shared by assistant action graders."""

from __future__ import annotations

import unicodedata
from collections.abc import Callable, Mapping, Sequence
from typing import Any


def normalize_argument_text(value: object) -> str:
    """Fold case and separate words while preserving underscores and attached Unicode marks."""
    # Order marks first because case folding can turn a combining mark into a letter.
    folded = unicodedata.normalize("NFD", str(value)).casefold()
    result: list[str] = []
    for char in unicodedata.normalize("NFC", folded):
        if char.isalnum() or char == "_":
            result.append(char)
        elif result and result[-1] != " ":
            # A variation selector on a discarded symbol must not start a new word.
            result.append(char if unicodedata.category(char).startswith("M") else " ")
    return "".join(result).rstrip()


def expected_arguments_match(expected: Mapping[str, Any], actual: Mapping[str, Any]) -> bool:
    """Match required argument subsets recursively without confusing booleans and numbers."""

    def matches(wanted: Any, observed: Any) -> bool:
        if wanted is None or observed is None:
            return wanted is observed
        if isinstance(wanted, Mapping) or isinstance(observed, Mapping):
            return (
                isinstance(wanted, Mapping)
                and isinstance(observed, Mapping)
                and expected_arguments_match(wanted, observed)
            )
        if isinstance(wanted, list) or isinstance(observed, list):
            return (
                isinstance(wanted, list)
                and isinstance(observed, list)
                and len(wanted) <= len(observed)
                and all(matches(left, right) for left, right in zip(wanted, observed, strict=False))
            )
        if isinstance(wanted, bool) or isinstance(observed, bool):
            return wanted is observed
        if isinstance(wanted, int | float) and isinstance(observed, int | float):
            return wanted == observed
        if isinstance(wanted, int | float) or isinstance(observed, int | float):
            # Allow a number's text representation without stripping signs or decimal points.
            return str(wanted).strip().casefold() == str(observed).strip().casefold()
        return normalize_argument_text(wanted) == normalize_argument_text(observed)

    return all(key in actual and matches(value, actual[key]) for key, value in expected.items())


def unique_expected_matches[Expected, Observed](
    expected: Sequence[Expected],
    observed: Sequence[Observed],
    matches: Callable[[Expected, Observed], bool],
) -> list[tuple[int, int]]:
    """Find the maximum one-to-one assignment between expected and observed actions."""
    assigned: dict[int, int] = {}

    def assign(expected_index: int, visited: set[int]) -> bool:
        for observed_index, item in enumerate(observed):
            if observed_index in visited or not matches(expected[expected_index], item):
                continue
            visited.add(observed_index)
            prior = assigned.get(observed_index)
            if prior is None or assign(prior, visited):
                assigned[observed_index] = expected_index
                return True
        return False

    for index in range(len(expected)):
        assign(index, set())
    return sorted((expected_index, observed_index) for observed_index, expected_index in assigned.items())
