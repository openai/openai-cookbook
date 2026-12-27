"""Exercise the crawl harness's CSV format with independently missing token counts."""

import csv
import io
import sys
from pathlib import Path

import pandas as pd
import pytest

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from shared.result_types import CrawlEvalResult, OutputTokenUsage


def result_row(**fields: object) -> dict[str, object]:
    return {
        "input_audio_path": "input.wav",
        "event_log_path": "events.jsonl",
        **fields,
    }


@pytest.mark.parametrize("reader", ["stdlib", "pandas"])
def test_reload_mixed_success_csv(reader: str) -> None:
    results = [
        CrawlEvalResult.from_csv_row(
            result_row(
                example_id="full",
                output_tokens=42,
                output_audio_tokens=39,
                output_text_tokens=3,
            )
        ),
        CrawlEvalResult.from_csv_row(result_row(example_id="failed", status="failed")),
        CrawlEvalResult.from_csv_row(
            result_row(example_id="partial", output_tokens=7, output_text_tokens=0)
        ),
    ]
    stream = io.StringIO()
    pd.DataFrame([result.to_csv_row() for result in results]).to_csv(
        stream, index=False
    )
    stream.seek(0)
    if reader == "stdlib":
        records = list(csv.DictReader(stream))
    else:
        records = [
            {str(key): value for key, value in record.items()}
            for record in pd.read_csv(stream, keep_default_na=False).to_dict("records")
        ]

    restored = [CrawlEvalResult.from_csv_row(record) for record in records]
    assert [result.output_tokens for result in restored] == [
        OutputTokenUsage(42, 39, 3),
        OutputTokenUsage(),
        OutputTokenUsage(7, None, 0),
    ]
    assert restored[1].error_info.status == "failed"
    assert restored[0].artifact_paths == results[0].artifact_paths


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (None, None),
        ("", None),
        ("0", 0),
        ("42", 42),
        ("4_2", 42),
        ("42.0", 42),
        ("-2.0", -2),
        ("4.2e1", 42),
        ("420E-1", 42),
        ("0e10000", 0),
        ("9007199254740993.0", 9007199254740993),
    ],
)
def test_exact_token_count(text: str | None, expected: int | None) -> None:
    result = CrawlEvalResult.from_csv_row(result_row(output_tokens=text))
    assert result.output_tokens.output_tokens == expected


@pytest.mark.parametrize(
    "text",
    [
        "1.5",
        "1.00000000000000001",
        "1e-30",
        "NaN",
        "Infinity",
        "-Infinity",
        "not a number",
        "1e+",
        "4__2",
        "1e_2",
        "1\x1f",
        "1.0\x1e",
    ],
)
def test_invalid_token_count(text: str) -> None:
    with pytest.raises(ValueError):
        CrawlEvalResult.from_csv_row(result_row(output_audio_tokens=text))


def test_exponent_cannot_bypass_integer_digit_limit() -> None:
    limit = sys.get_int_max_str_digits() or sys.int_info.default_max_str_digits
    with pytest.raises(ValueError, match="digit limit"):
        CrawlEvalResult.from_csv_row(result_row(output_text_tokens=f"1e{limit}"))
