from __future__ import annotations

import argparse
import stat
import sys
from pathlib import Path
from typing import Mapping

ROOT_DIR = Path(__file__).resolve().parents[2]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from crawl_harness.run_realtime_evals import load_dataset as load_crawl_dataset
from run_harness.run_realtime_evals import (
    load_simulation,
    load_simulation_index,
    load_system_prompt,
    load_tools,
    resolve_path,
)
from walk_harness.run_realtime_evals import load_dataset as load_walk_dataset
from walk_harness.run_realtime_evals import read_ulaw_wav

DEFAULT_INPUT_PATHS = {
    "crawl": ROOT_DIR / "crawl_harness" / "data" / "customer_service_synthetic.csv",
    "walk": ROOT_DIR / "walk_harness" / "data" / "customer_service_synthetic.csv",
    "run": ROOT_DIR / "run_harness" / "data" / "simulations.csv",
}
EXPECTED_WALK_SAMPLE_RATE_HZ = 8000


def _require_file(path: Path, field: str, *, missing_label: str | None = None) -> None:
    """Follow symlinks and preserve the existing messages for missing paths."""
    try:
        mode = path.stat().st_mode
    except (FileNotFoundError, NotADirectoryError) as exc:
        raise ValueError(f"{missing_label or field} does not exist: {path}") from exc
    except (OSError, ValueError) as exc:
        raise ValueError(f"Cannot inspect {field}: {path}") from exc
    if not stat.S_ISREG(mode):
        raise ValueError(f"{field} is not a file: {path}")


def _coerce_mapping(
    value: object,
    *,
    field_name: str,
    source_path: Path,
) -> Mapping[str, object]:
    if not isinstance(value, dict):
        raise ValueError(f"`{field_name}` in {source_path} must be an object.")
    return value


def _require_non_empty_string(
    value: object,
    *,
    field_name: str,
    source_path: Path,
) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"`{field_name}` in {source_path} must be a non-empty string.")
    return value.strip()


def _grader_type(
    grader: Mapping[str, object],
    *,
    field_name: str,
    source_path: Path,
) -> str:
    value = grader.get("type", "")
    if not isinstance(value, str):
        raise ValueError(f"`{field_name}` in {source_path} must be a string.")
    normalized = value.strip()
    return normalized or "llm_as_judge"


def validate_crawl_input(data_path: Path) -> None:
    _require_file(data_path, "Crawl dataset")
    load_crawl_dataset(data_path)


def validate_walk_input(data_path: Path) -> None:
    _require_file(data_path, "Walk dataset")
    dataset = load_walk_dataset(data_path)
    for position in range(len(dataset)):
        row_number = position + 2
        row = dataset.iloc[position]
        audio_path_value = str(row.get("audio_path", "")).strip()
        if not audio_path_value:
            raise ValueError(
                f"`audio_path` in row {row_number} of {data_path} must be non-empty."
            )
        audio_path = resolve_path(audio_path_value, data_path.parent)
        _require_file(
            audio_path,
            f"`audio_path` in row {row_number} of {data_path}",
            missing_label="Audio file",
        )
        read_ulaw_wav(audio_path, EXPECTED_WALK_SAMPLE_RATE_HZ)


def _validate_run_simulation_file(
    simulation_path: Path,
    *,
    expected_simulation_id: str,
) -> None:
    simulation = load_simulation(simulation_path, expected_simulation_id)

    _require_non_empty_string(
        simulation.get("scenario", ""),
        field_name="scenario",
        source_path=simulation_path,
    )

    assistant_config = _coerce_mapping(
        simulation.get("assistant", {}),
        field_name="assistant",
        source_path=simulation_path,
    )
    prompt_path = resolve_path(
        _require_non_empty_string(
            assistant_config.get("system_prompt_file", ""),
            field_name="assistant.system_prompt_file",
            source_path=simulation_path,
        ),
        ROOT_DIR,
    )
    _require_file(
        prompt_path,
        f"`assistant.system_prompt_file` in {simulation_path}",
        missing_label="Assistant system prompt file",
    )
    try:
        load_system_prompt(prompt_path)
    except (OSError, UnicodeDecodeError) as exc:
        raise ValueError(
            f"Cannot read assistant system prompt as UTF-8: {prompt_path}"
        ) from exc

    tools_path = resolve_path(
        _require_non_empty_string(
            assistant_config.get("tools_file", ""),
            field_name="assistant.tools_file",
            source_path=simulation_path,
        ),
        ROOT_DIR,
    )
    _require_file(
        tools_path,
        f"`assistant.tools_file` in {simulation_path}",
        missing_label="Assistant tools file",
    )
    try:
        tools = load_tools(tools_path)
    except (OSError, ValueError) as exc:
        raise ValueError(
            f"Cannot read assistant tools as UTF-8 JSON: {tools_path}"
        ) from exc
    if not isinstance(tools, list) or not all(isinstance(tool, dict) for tool in tools):
        raise ValueError(
            f"Assistant tools must be a JSON array of objects: {tools_path}"
        )

    simulator_config = _coerce_mapping(
        simulation.get("simulator", {}),
        field_name="simulator",
        source_path=simulation_path,
    )
    _require_non_empty_string(
        simulator_config.get("system_prompt", ""),
        field_name="simulator.system_prompt",
        source_path=simulation_path,
    )

    turns_config = _coerce_mapping(
        simulation.get("turns", {}),
        field_name="turns",
        source_path=simulation_path,
    )
    _require_non_empty_string(
        turns_config.get("fixed_first_user_turn", ""),
        field_name="turns.fixed_first_user_turn",
        source_path=simulation_path,
    )

    tool_mocks = simulation.get("tool_mocks", [])
    if not isinstance(tool_mocks, list):
        raise ValueError(f"`tool_mocks` in {simulation_path} must be a list.")
    for entry_index, tool_mock in enumerate(tool_mocks, start=1):
        tool_mock_mapping = _coerce_mapping(
            tool_mock,
            field_name=f"tool_mocks[{entry_index}]",
            source_path=simulation_path,
        )
        _require_non_empty_string(
            tool_mock_mapping.get("name", ""),
            field_name=f"tool_mocks[{entry_index}].name",
            source_path=simulation_path,
        )
        _coerce_mapping(
            tool_mock_mapping.get("output", {}),
            field_name=f"tool_mocks[{entry_index}].output",
            source_path=simulation_path,
        )

    expected_tool_call = _coerce_mapping(
        simulation.get("expected_tool_call", {}),
        field_name="expected_tool_call",
        source_path=simulation_path,
    )
    arguments = expected_tool_call.get("arguments", {})
    if arguments not in ({}, None) and not isinstance(arguments, dict):
        raise ValueError(
            f"`expected_tool_call.arguments` in {simulation_path} must be an object."
        )

    graders = _coerce_mapping(
        simulation.get("graders", {}),
        field_name="graders",
        source_path=simulation_path,
    )
    for level_name in ("turn_level", "trace_level"):
        level_value = graders.get(level_name, [])
        if not isinstance(level_value, list):
            raise ValueError(
                f"`graders.{level_name}` in {simulation_path} must be a list."
            )
        for grader_index, grader in enumerate(level_value, start=1):
            grader_mapping = _coerce_mapping(
                grader,
                field_name=f"graders.{level_name}[{grader_index}]",
                source_path=simulation_path,
            )
            _require_non_empty_string(
                grader_mapping.get("id", ""),
                field_name=f"graders.{level_name}[{grader_index}].id",
                source_path=simulation_path,
            )
            grader_type = _grader_type(
                grader_mapping,
                field_name=f"graders.{level_name}[{grader_index}].type",
                source_path=simulation_path,
            )
            if grader_type == "llm_as_judge":
                _require_non_empty_string(
                    grader_mapping.get("criteria", ""),
                    field_name=f"graders.{level_name}[{grader_index}].criteria",
                    source_path=simulation_path,
                )


def validate_run_input(data_path: Path) -> None:
    _require_file(data_path, "Simulation index")
    simulation_index = load_simulation_index(data_path)

    for position in range(len(simulation_index)):
        row_number = position + 2
        row = simulation_index.iloc[position]
        simulation_id = str(row["simulation_id"]).strip()
        simulation_path = resolve_path(str(row["simulation_path"]), data_path.parent)
        _require_file(
            simulation_path, f"`simulation_path` in row {row_number} of {data_path}"
        )
        _validate_run_simulation_file(
            simulation_path,
            expected_simulation_id=simulation_id,
        )


def validate_input(harness: str, data_path: Path) -> None:
    if harness == "crawl":
        validate_crawl_input(data_path)
    elif harness == "walk":
        validate_walk_input(data_path)
    elif harness == "run":
        validate_run_input(data_path)
    else:
        raise ValueError(f"Unsupported harness: {harness}")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Validate the input contract for a realtime eval harness."
    )
    parser.add_argument(
        "--harness",
        choices=sorted(DEFAULT_INPUT_PATHS),
        required=True,
        help="Harness whose input contract should be validated.",
    )
    parser.add_argument(
        "--data-path",
        type=Path,
        default=None,
        help="Override the default dataset/simulation index path for the harness.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    data_path = args.data_path or DEFAULT_INPUT_PATHS[args.harness]
    try:
        data_path = data_path.resolve()
    except (OSError, RuntimeError) as exc:
        # Before Python 3.13, resolve() raises RuntimeError on symlink loops.
        raise ValueError(f"Cannot resolve dataset path: {data_path}") from exc
    validate_input(args.harness, data_path)
    print(f"Validated {args.harness} input: {data_path}")


if __name__ == "__main__":
    main()
