"""Exercise the integer contract on disk, including pandas CSV type inference."""

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from shared.result_types import parse_integer
from shared.scripts.validate_eval_output import validate_output

SUMMARY_FIELDS = [
    ("crawl", "chunk_ms"),
    ("crawl", "sample_rate_hz"),
    ("crawl", "total_examples"),
    ("crawl", "failed_examples"),
    ("walk", "chunk_ms"),
    ("walk", "sample_rate_hz"),
    ("walk", "output_sample_rate_hz"),
    ("walk", "total_examples"),
    ("walk", "failed_examples"),
    ("run", "chunk_ms"),
    ("run", "sample_rate_hz"),
    ("run", "total_rows"),
    ("run", "failed_simulations"),
]


def write_results(
    path: Path, harness: str, turns: tuple[str, ...] = ("1",)
) -> dict[str, object]:
    summary: dict[str, object] = {
        "run_name": "demo",
        "input_audio_format": "pcm16",
        "output_audio_format": "pcm16",
        "chunk_ms": 20,
        "sample_rate_hz": 24000,
        "real_time": False,
        "data_csv": "data.csv",
    }
    row = {
        "user_text": "hello",
        "assistant_text": "hi",
        "tool_calls": "[]",
        "event_log_path": "",
        "status": "ok",
    }
    if harness == "run":
        summary.update(total_rows=len(turns), failed_simulations=0)
        row.update(
            simulation_id="01",
            assistant_model="assistant",
            simulator_model="simulator",
            tool_outputs="[]",
            user_audio_path="",
            assistant_audio_path="",
        )
        rows = [{**row, "turn_index": turn} for turn in turns]
    else:
        summary.update(
            model="assistant",
            voice="alloy",
            system_prompt_file="prompt.txt",
            tools_file="tools.json",
            total_examples=1,
            failed_examples=0,
        )
        row.update(example_id="01")
        if harness == "walk":
            summary.update(output_sample_rate_hz=24000)
            row.update(audio_path="")
        else:
            summary.update(tts_model="tts")
            row.update(input_audio_path="")
        rows = [row]
    pd.DataFrame(rows).to_csv(path / "results.csv", index=False)
    return summary


@pytest.mark.parametrize(("harness", "field"), SUMMARY_FIELDS)
def test_required_summary_integer(tmp_path: Path, harness: str, field: str) -> None:
    summary = write_results(tmp_path, harness)
    path = tmp_path / "summary.json"
    summary[field] = str(summary[field])
    path.write_text(json.dumps(summary), encoding="utf-8")
    validate_output(harness, tmp_path)

    del summary[field]
    path.write_text(json.dumps(summary), encoding="utf-8")
    with pytest.raises(
        ValueError, match=rf"`{field}` must be an integer in .*summary\.json"
    ):
        validate_output(harness, tmp_path)


@pytest.mark.parametrize(("harness", "field"), SUMMARY_FIELDS)
@pytest.mark.parametrize("value", [True, False, 1.5, 1.0, None, "1.0", "1\x1f", ""])
def test_reject_invalid_summary_integer(
    tmp_path: Path, harness: str, field: str, value: object
) -> None:
    summary = write_results(tmp_path, harness)
    summary[field] = value
    (tmp_path / "summary.json").write_text(json.dumps(summary), encoding="utf-8")
    with pytest.raises(
        ValueError, match=rf"`{field}` must be an integer in .*summary\.json"
    ):
        validate_output(harness, tmp_path)


def assert_count_checked(
    run_dir: Path, harness: str, summary: dict[str, object], field: str, wrong: int
) -> None:
    path = run_dir / "summary.json"
    path.write_text(json.dumps(summary), encoding="utf-8")
    validate_output(harness, run_dir)

    path.write_text(json.dumps({**summary, field: wrong}), encoding="utf-8")
    message = (
        rf"`{field}`.*summary\.json.*\b{wrong}\b.*results\.csv.*\b{summary[field]}\b"
    )
    with pytest.raises(ValueError, match=message):
        validate_output(harness, run_dir)


@pytest.mark.parametrize("harness", ["crawl", "walk"])
@pytest.mark.parametrize(
    ("field", "wrong"), [("total_examples", 99), ("failed_examples", 0)]
)
def test_example_counts_match_results(
    tmp_path: Path, harness: str, field: str, wrong: int
) -> None:
    summary = write_results(tmp_path, harness)
    results_path = tmp_path / "results.csv"
    results = pd.read_csv(results_path, dtype=str, keep_default_na=False)
    failed = results.assign(example_id="02", status="failed")
    pd.concat([results, failed, failed.assign(example_id="03")]).to_csv(
        results_path, index=False
    )
    summary.update(total_examples=3, failed_examples=2)
    assert_count_checked(tmp_path, harness, summary, field, wrong)


@pytest.mark.parametrize(
    ("field", "wrong", "legacy"),
    [
        ("total_rows", 99, False),
        ("failed_simulations", 0, False),
        ("failed_simulations", 3, True),
        ("total_simulations", 99, False),
    ],
)
def test_run_counts_match_distinct_simulations(
    tmp_path: Path, field: str, wrong: int, legacy: bool
) -> None:
    summary = write_results(tmp_path, "run", ("1", "1", "2", "3", "4", "1"))
    results_path = tmp_path / "results.csv"
    results = pd.read_csv(results_path, dtype=str, keep_default_na=False)
    # "01" and "1" are distinct. Two failed turns in "1" count only once.
    results["simulation_id"] = ["01", "1", "1", "1", "1", "NA"]
    results["status"] = ["failed", "ok", "failed", "failed", "ok", "ok"]
    results.to_csv(results_path, index=False)
    summary.update(total_rows="6", failed_simulations="2")
    if not legacy:
        summary["total_simulations"] = "3"
    assert_count_checked(tmp_path, "run", summary, field, wrong)


@pytest.mark.parametrize(
    ("turns", "row_number"),
    [
        (("1", "2.5"), 3),
        (("1", "2", "3.5"), 4),
        (("1", "2.5", "bad"), 3),
        (("1", "2.0"), 3),
        (("1", "2e0"), 3),
        (("1", ""), 3),
        (("True",), 2),
        (("1\x1e",), 2),
        (("1\x00.5",), 2),
    ],
)
def test_report_first_invalid_turn(
    tmp_path: Path, turns: tuple[str, ...], row_number: int
) -> None:
    summary = write_results(tmp_path, "run", turns)
    (tmp_path / "summary.json").write_text(json.dumps(summary), encoding="utf-8")
    with pytest.raises(
        ValueError,
        match=rf"`turn_index` in results row {row_number} must be an integer",
    ):
        validate_output("run", tmp_path)


def test_accept_integer_turns_without_float_conversion(tmp_path: Path) -> None:
    summary = write_results(tmp_path, "run", ("0", "001", "9223372036854775808 "))
    (tmp_path / "summary.json").write_text(json.dumps(summary), encoding="utf-8")
    validate_output("run", tmp_path)


@pytest.mark.parametrize(
    "key", ["total_simulations", "chunk_ms", "sample_rate_hz", "max_turns"]
)
def test_run_metadata_when_present(tmp_path: Path, key: str) -> None:
    summary = write_results(tmp_path, "run")
    path = tmp_path / "summary.json"
    settings: dict[str, object] = {}
    summary["simulation_settings"] = {"sim-01": settings}
    target = summary if key == "total_simulations" else settings
    target[key] = "1"
    path.write_text(json.dumps(summary), encoding="utf-8")
    validate_output("run", tmp_path)

    target[key] = 1.5
    path.write_text(json.dumps(summary), encoding="utf-8")
    with pytest.raises(ValueError, match=rf"`{key}` must be an integer") as exc:
        validate_output("run", tmp_path)
    if target is settings:
        assert "sim-01" in str(exc.value)


@pytest.mark.parametrize("settings", [None, [], {"sim-01": "bad"}])
def test_malformed_simulation_settings(tmp_path: Path, settings: object) -> None:
    summary = write_results(tmp_path, "run")
    summary["simulation_settings"] = settings
    (tmp_path / "summary.json").write_text(json.dumps(summary), encoding="utf-8")
    with pytest.raises(ValueError, match=r"must be an object in .*summary\.json"):
        validate_output("run", tmp_path)


def test_integer_scalars() -> None:
    assert parse_integer(np.int64(42)) == 42
    assert parse_integer(np.uint64(2**64 - 1)) == 2**64 - 1
    for value in (np.bool_(True), np.float64(1.5), np.timedelta64(1, "ns")):
        with pytest.raises(ValueError, match="integer"):
            parse_integer(value)
