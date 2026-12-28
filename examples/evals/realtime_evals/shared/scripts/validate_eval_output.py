from __future__ import annotations

import argparse
import csv
import json
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

import pandas as pd

ROOT_DIR = Path(__file__).resolve().parents[2]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from shared.result_types import (
    CrawlEvalRunConfig,
    CrawlEvalRunSummary,
    NumericMetricSummary,
    RunEvalRunConfig,
    RunEvalRunSummary,
    WalkEvalRunConfig,
    WalkEvalRunSummary,
    parse_integer,
    required_summary_int,
)

DEFAULT_RESULTS_DIRS = {
    "crawl": ROOT_DIR / "crawl_harness" / "results",
    "walk": ROOT_DIR / "walk_harness" / "results",
    "run": ROOT_DIR / "run_harness" / "results",
}


def _load_summary(summary_path: Path) -> Mapping[str, object]:
    payload = json.loads(summary_path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"`summary.json` must contain an object: {summary_path}")
    return payload


def _required_string(summary: Mapping[str, object], key: str, summary_path: Path) -> str:
    value = summary.get(key, "")
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"`{key}` is required in {summary_path}.")
    return value


def _string_value(
    summary: Mapping[str, object],
    key: str,
    summary_path: Path,
    *,
    allow_empty: bool = False,
) -> str:
    value = summary.get(key, "")
    if not isinstance(value, str):
        raise ValueError(f"`{key}` must be a string in {summary_path}.")
    if not allow_empty and not value.strip():
        raise ValueError(f"`{key}` is required in {summary_path}.")
    return value


def _required_bool(summary: Mapping[str, object], key: str, summary_path: Path) -> bool:
    value = summary.get(key)
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in {"true", "1"}:
            return True
        if normalized in {"false", "0"}:
            return False
    raise ValueError(f"`{key}` must be a boolean in {summary_path}.")


def _load_results(results_path: Path) -> pd.DataFrame:
    return pd.read_csv(
        results_path,
        dtype={"example_id": str},
        keep_default_na=False,
    )


def _path_from_value(path_value: object, *, field_name: str, row_number: int) -> Path:
    text = str(path_value).strip()
    if not text:
        raise ValueError(f"`{field_name}` is required in results row {row_number}.")
    return Path(text)


def _parse_json_list(cell_value: object, *, field_name: str, row_number: int) -> list[object]:
    text = str(cell_value).strip()
    if not text:
        return []
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(
            f"`{field_name}` in results row {row_number} is not valid JSON."
        ) from exc
    if not isinstance(parsed, list):
        raise ValueError(f"`{field_name}` in results row {row_number} must be a JSON list.")
    return parsed


def _optional_existing_path(
    path_value: object,
    *,
    row_status: str,
    field_name: str,
    row_number: int,
) -> None:
    text = str(path_value).strip()
    if not text:
        return
    path = Path(text)
    if row_status != "failed" and not path.exists():
        raise ValueError(
            f"`{field_name}` in results row {row_number} points to a missing file: {path}"
        )


def _validate_numeric_summary(
    summary: Mapping[str, object],
    prefix: str,
    *,
    summary_path: Path,
) -> NumericMetricSummary | None:
    return NumericMetricSummary.from_flat_summary(summary, prefix)


def _validate_crawl_results(results: pd.DataFrame, results_path: Path) -> None:
    required_columns = {
        "example_id",
        "user_text",
        "assistant_text",
        "tool_calls",
        "input_audio_path",
        "event_log_path",
        "status",
    }
    missing = required_columns.difference(results.columns)
    if missing:
        raise ValueError(f"Missing required columns in {results_path}: {sorted(missing)}")

    for position in range(len(results)):
        row_number = position + 2
        row = results.iloc[position]
        row_status = str(row.get("status", "")).strip()
        _parse_json_list(row.get("tool_calls", "[]"), field_name="tool_calls", row_number=row_number)
        _optional_existing_path(
            row.get("input_audio_path", ""),
            row_status=row_status,
            field_name="input_audio_path",
            row_number=row_number,
        )
        _optional_existing_path(
            row.get("output_audio_path", ""),
            row_status=row_status,
            field_name="output_audio_path",
            row_number=row_number,
        )
        _optional_existing_path(
            row.get("event_log_path", ""),
            row_status=row_status,
            field_name="event_log_path",
            row_number=row_number,
        )


def _validate_walk_results(results: pd.DataFrame, results_path: Path) -> None:
    required_columns = {
        "example_id",
        "user_text",
        "assistant_text",
        "tool_calls",
        "audio_path",
        "event_log_path",
        "status",
    }
    missing = required_columns.difference(results.columns)
    if missing:
        raise ValueError(f"Missing required columns in {results_path}: {sorted(missing)}")

    for position in range(len(results)):
        row_number = position + 2
        row = results.iloc[position]
        row_status = str(row.get("status", "")).strip()
        _parse_json_list(row.get("tool_calls", "[]"), field_name="tool_calls", row_number=row_number)
        _optional_existing_path(
            row.get("audio_path", ""),
            row_status="ok",
            field_name="audio_path",
            row_number=row_number,
        )
        _optional_existing_path(
            row.get("output_audio_path", ""),
            row_status=row_status,
            field_name="output_audio_path",
            row_number=row_number,
        )
        _optional_existing_path(
            row.get("event_log_path", ""),
            row_status=row_status,
            field_name="event_log_path",
            row_number=row_number,
        )


@dataclass(frozen=True)
class _RunResults:
    total_rows: int
    total_simulations: int
    failed_simulations: int
    scored_columns: set[str]


def _read_run_results(results_path: Path) -> _RunResults:
    with results_path.open(encoding="utf-8-sig", newline="") as stream:
        # Transcripts and tool outputs can exceed the csv module's default limit.
        previous_limit = csv.field_size_limit()
        try:
            csv.field_size_limit(max(previous_limit, results_path.stat().st_size))
            records = csv.reader(stream, strict=True)
            return _validate_run_results((row for row in records if row), results_path)
        except csv.Error as exc:
            raise ValueError(f"Invalid CSV in {results_path}: {exc}") from exc
        finally:
            csv.field_size_limit(previous_limit)


def _validate_run_results(
    records: Iterator[list[str]], results_path: Path
) -> _RunResults:
    # Pandas would rename duplicate graders and pad truncated rows with blanks.
    columns = next(records, [])
    seen: set[str] = set()
    for column in columns:
        if column in seen:
            raise ValueError(f"Duplicate column `{column}` in {results_path}.")
        seen.add(column)
    required_columns = {
        "simulation_id",
        "assistant_model",
        "simulator_model",
        "turn_index",
        "user_text",
        "assistant_text",
        "tool_calls",
        "tool_outputs",
        "user_audio_path",
        "assistant_audio_path",
        "event_log_path",
        "status",
    }
    missing = required_columns.difference(seen)
    if missing:
        raise ValueError(
            f"Missing required columns in {results_path}: {sorted(missing)}"
        )

    grade_columns = [name for name in columns if name.endswith("_grade")]
    scored_columns: set[str] = set()
    simulation_ids: set[str] = set()
    failed_ids: set[str] = set()
    row_count = 0
    for row_count, fields in enumerate(records, start=1):
        row_number = row_count + 1
        if len(fields) != len(columns):
            raise ValueError(
                f"Expected {len(columns)} fields in results row {row_number}, "
                f"found {len(fields)}."
            )
        row = dict(zip(columns, fields, strict=True))
        simulation_ids.add(row["simulation_id"])
        if row["status"] == "failed":
            failed_ids.add(row["simulation_id"])
        # Only empty fields represent missing scores. A zero still needs a mean.
        scored_columns.update(name for name in grade_columns if row[name] != "")
        row_status = row["status"].strip()
        try:
            parse_integer(row["turn_index"])
        except ValueError as exc:
            raise ValueError(
                f"`turn_index` in results row {row_number} must be an integer."
            ) from exc
        for field in ("tool_calls", "tool_outputs"):
            _parse_json_list(row[field], field_name=field, row_number=row_number)
        for field in ("user_audio_path", "assistant_audio_path", "event_log_path"):
            _optional_existing_path(
                row[field],
                row_status=row_status,
                field_name=field,
                row_number=row_number,
            )
    return _RunResults(
        total_rows=row_count,
        total_simulations=len(simulation_ids),
        failed_simulations=len(failed_ids),
        scored_columns=scored_columns,
    )


def _build_crawl_config(
    summary: Mapping[str, object], summary_path: Path
) -> CrawlEvalRunConfig:
    return CrawlEvalRunConfig(
        run_name=_required_string(summary, "run_name", summary_path),
        model=_required_string(summary, "model", summary_path),
        tts_model=_required_string(summary, "tts_model", summary_path),
        voice=_required_string(summary, "voice", summary_path),
        chunk_ms=required_summary_int(summary, "chunk_ms", summary_path),
        sample_rate_hz=required_summary_int(summary, "sample_rate_hz", summary_path),
        input_audio_format=_required_string(summary, "input_audio_format", summary_path),
        output_audio_format=_required_string(
            summary, "output_audio_format", summary_path
        ),
        real_time=_required_bool(summary, "real_time", summary_path),
        data_csv=_path_from_value(summary.get("data_csv", ""), field_name="data_csv", row_number=1),
        system_prompt_file=_path_from_value(
            summary.get("system_prompt_file", ""),
            field_name="system_prompt_file",
            row_number=1,
        ),
        tools_file=_path_from_value(summary.get("tools_file", ""), field_name="tools_file", row_number=1),
    )


def _build_walk_config(summary: Mapping[str, object], summary_path: Path) -> WalkEvalRunConfig:
    return WalkEvalRunConfig(
        run_name=_required_string(summary, "run_name", summary_path),
        model=_required_string(summary, "model", summary_path),
        voice=_required_string(summary, "voice", summary_path),
        chunk_ms=required_summary_int(summary, "chunk_ms", summary_path),
        sample_rate_hz=required_summary_int(summary, "sample_rate_hz", summary_path),
        input_audio_format=_required_string(summary, "input_audio_format", summary_path),
        output_audio_format=_required_string(
            summary, "output_audio_format", summary_path
        ),
        output_sample_rate_hz=required_summary_int(
            summary, "output_sample_rate_hz", summary_path
        ),
        real_time=_required_bool(summary, "real_time", summary_path),
        data_csv=_path_from_value(summary.get("data_csv", ""), field_name="data_csv", row_number=1),
        system_prompt_file=_path_from_value(
            summary.get("system_prompt_file", ""),
            field_name="system_prompt_file",
            row_number=1,
        ),
        tools_file=_path_from_value(summary.get("tools_file", ""), field_name="tools_file", row_number=1),
    )


def _build_run_config(summary: Mapping[str, object], summary_path: Path) -> RunEvalRunConfig:
    return RunEvalRunConfig(
        run_name=_required_string(summary, "run_name", summary_path),
        assistant_model_default=_string_value(
            summary,
            "assistant_model_default",
            summary_path,
            allow_empty=True,
        ),
        simulator_model_default=_string_value(
            summary,
            "simulator_model_default",
            summary_path,
            allow_empty=True,
        ),
        input_audio_format=_required_string(summary, "input_audio_format", summary_path),
        output_audio_format=_required_string(
            summary, "output_audio_format", summary_path
        ),
        chunk_ms=required_summary_int(summary, "chunk_ms", summary_path),
        sample_rate_hz=required_summary_int(summary, "sample_rate_hz", summary_path),
        real_time=_required_bool(summary, "real_time", summary_path),
        data_csv=_path_from_value(summary.get("data_csv", ""), field_name="data_csv", row_number=1),
    )


def _validate_count(field: str, reported: int, actual: int, summary_path: Path) -> None:
    if reported != actual:
        raise ValueError(
            f"`{field}` in {summary_path} is {reported}, "
            f"but the count in results.csv is {actual}."
        )


def _validate_example_counts(
    summary: CrawlEvalRunSummary | WalkEvalRunSummary,
    results: pd.DataFrame,
    summary_path: Path,
) -> None:
    _validate_count(
        "total_examples", summary.total_examples, len(results), summary_path
    )
    _validate_count(
        "failed_examples",
        summary.failed_examples,
        int((results["status"] == "failed").sum()),
        summary_path,
    )


def _validate_crawl_summary(
    summary: Mapping[str, object], summary_path: Path, results: pd.DataFrame
) -> None:
    parsed_summary = CrawlEvalRunSummary.from_flat_summary(
        summary,
        _build_crawl_config(summary, summary_path),
        summary_path=summary_path,
    )
    _validate_example_counts(parsed_summary, results, summary_path)
    _validate_numeric_summary(summary, "latency_first_audio_ms", summary_path=summary_path)


def _validate_walk_summary(
    summary: Mapping[str, object], summary_path: Path, results: pd.DataFrame
) -> None:
    parsed_summary = WalkEvalRunSummary.from_flat_summary(
        summary,
        _build_walk_config(summary, summary_path),
        summary_path=summary_path,
    )
    _validate_example_counts(parsed_summary, results, summary_path)
    _validate_numeric_summary(summary, "latency_first_audio_ms", summary_path=summary_path)


def _validate_simulation_settings(
    summary: Mapping[str, object], summary_path: Path
) -> None:
    settings = summary.get("simulation_settings", {})
    if not isinstance(settings, dict):
        raise ValueError(f"`simulation_settings` must be an object in {summary_path}.")
    for simulation_id, case in settings.items():
        if not isinstance(case, dict):
            raise ValueError(
                f"Settings for {simulation_id!r} must be an object in {summary_path}."
            )
        for key in ("chunk_ms", "sample_rate_hz", "max_turns"):
            if key not in case:
                continue
            try:
                parse_integer(case[key])
            except ValueError as exc:
                raise ValueError(
                    f"`{key}` must be an integer for simulation {simulation_id!r} in {summary_path}."
                ) from exc


def _validate_run_summary(
    summary: Mapping[str, object],
    summary_path: Path,
    results: _RunResults,
) -> None:
    parsed_summary = RunEvalRunSummary.from_flat_summary(
        summary,
        _build_run_config(summary, summary_path),
        summary_path=summary_path,
    )
    _validate_count(
        "total_rows", parsed_summary.total_rows, results.total_rows, summary_path
    )
    _validate_count(
        "failed_simulations",
        parsed_summary.failed_simulations,
        results.failed_simulations,
        summary_path,
    )
    # Older runs did not record the total number of simulations.
    if "total_simulations" in summary:
        _validate_count(
            "total_simulations",
            required_summary_int(summary, "total_simulations", summary_path),
            results.total_simulations,
            summary_path,
        )
    for column in sorted(results.scored_columns):
        mean_key = f"{column}_mean"
        if mean_key not in parsed_summary.grade_means:
            raise ValueError(
                f"Missing `{mean_key}` in {summary_path} for results column `{column}`."
            )
    _validate_simulation_settings(summary, summary_path)
    _validate_numeric_summary(summary, "latency_response_done_ms", summary_path=summary_path)


def latest_run_dir(harness: str) -> Path:
    results_root = DEFAULT_RESULTS_DIRS[harness]
    candidates = [path for path in results_root.iterdir() if path.is_dir()]
    if not candidates:
        raise ValueError(f"No runs found under {results_root}")
    return max(candidates, key=lambda path: path.stat().st_mtime)


def validate_output(harness: str, run_dir: Path) -> None:
    results_path = run_dir / "results.csv"
    summary_path = run_dir / "summary.json"
    if not results_path.exists():
        raise ValueError(f"Missing results file: {results_path}")
    if not summary_path.exists():
        raise ValueError(f"Missing summary file: {summary_path}")

    summary = _load_summary(summary_path)

    if harness == "crawl":
        results = _load_results(results_path)
        _validate_crawl_results(results, results_path)
        _validate_crawl_summary(summary, summary_path, results)
    elif harness == "walk":
        results = _load_results(results_path)
        _validate_walk_results(results, results_path)
        _validate_walk_summary(summary, summary_path, results)
    elif harness == "run":
        _validate_run_summary(summary, summary_path, _read_run_results(results_path))
    else:
        raise ValueError(f"Unsupported harness: {harness}")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Validate the on-disk output data contract consumed by the realtime "
            "eval results viewer."
        )
    )
    parser.add_argument(
        "--harness",
        choices=sorted(DEFAULT_RESULTS_DIRS),
        required=True,
        help="Harness whose results-app output contract should be validated.",
    )
    parser.add_argument(
        "--run-dir",
        type=Path,
        default=None,
        help="Override the run directory to validate. Defaults to the latest run for the harness.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    run_dir = (args.run_dir or latest_run_dir(args.harness)).resolve()
    validate_output(args.harness, run_dir)
    print(f"Validated {args.harness} output: {run_dir}")


if __name__ == "__main__":
    main()
