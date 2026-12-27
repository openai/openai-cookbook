import csv
import json
import sys
from pathlib import Path

import pandas as pd
import pytest

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from run_harness.run_realtime_evals import compute_summary, load_simulation
from shared.result_types import (
    EvalErrorInfo,
    ExpectedToolCall,
    OutputTokenUsage,
    ResultLatencies,
    RunEvalRunConfig,
    RunTurnArtifactPaths,
    RunTurnResult,
    ToolCallGrade,
    ToolCallRecord,
)
from shared.scripts.validate_eval_input import main as validate_input_cli
from shared.scripts.validate_eval_input import validate_input
from shared.scripts.validate_eval_output import validate_output


@pytest.fixture
def run_index(tmp_path: Path) -> Path:
    assistant_prompt_path = tmp_path / "assistant_prompt.txt"
    tools_path = tmp_path / "tools.json"
    assistant_prompt_path.write_text("Prompt", encoding="utf-8")
    tools_path.write_text("[]\n", encoding="utf-8")

    simulation_path = tmp_path / "sim_demo.json"
    simulation_path.write_text(
        json.dumps(
            {
                "simulation_id": "sim_demo",
                "scenario": "Check order status",
                "assistant": {
                    "system_prompt_file": str(assistant_prompt_path),
                    "tools_file": str(tools_path),
                },
                "simulator": {"system_prompt": "Act like a customer."},
                "audio": {},
                "turns": {"fixed_first_user_turn": "Where is my package?"},
                "tool_mocks": [{"name": "lookup_order", "output": {"status": "ok"}}],
                "expected_tool_call": {
                    "name": "lookup_order",
                    "arguments": {"order_id": "A123"},
                },
                "graders": {
                    "turn_level": [
                        {"id": "instruction_following", "criteria": "Be correct."}
                    ],
                    "trace_level": [
                        {"id": "resolved", "criteria": "Issue is resolved."}
                    ],
                },
            }
        ),
        encoding="utf-8",
    )

    simulations_csv_path = tmp_path / "simulations.csv"
    pd.DataFrame(
        [{"simulation_id": "sim_demo", "simulation_path": str(simulation_path)}]
    ).to_csv(simulations_csv_path, index=False)

    return simulations_csv_path


def test_validate_input_accepts_valid_run_bundle(run_index: Path) -> None:
    validate_input("run", run_index)


def test_grader_ids_can_repeat_across_simulations(run_index: Path) -> None:
    path = run_index.with_name("sim_demo.json")
    case = json.loads(path.read_text(encoding="utf-8"))
    case["simulation_id"] = "other"
    case["graders"] = {"trace_level": case["graders"]["turn_level"]}
    path.with_name("other.json").write_text(json.dumps(case), encoding="utf-8")
    with run_index.open("a", encoding="utf-8") as index:
        index.write("other,other.json\n")

    validate_input("run", run_index)


@pytest.mark.parametrize(
    "first,second",
    [
        ("turn_level", "turn_level"),
        ("trace_level", "trace_level"),
        ("turn_level", "trace_level"),
    ],
)
def test_reject_duplicate_grader_ids(run_index: Path, first: str, second: str) -> None:
    path = run_index.with_name("sim_demo.json")
    case = json.loads(path.read_text(encoding="utf-8"))
    graders = case["graders"]
    grader_id = graders[first][0]["id"]
    graders[second].append({"id": grader_id, "criteria": "Check accuracy."})
    path.write_text(json.dumps(case), encoding="utf-8")

    with pytest.raises(ValueError, match="Duplicate grader ID") as error:
        validate_input("run", run_index)
    message = str(error.value)
    assert str(path) in message and grader_id in message
    assert f"graders.{first}[1]" in message
    assert f"graders.{second}[2]" in message


@pytest.mark.parametrize(
    "level,grader,default_id",
    [
        ("turn_level", {}, "turn_grader"),
        ("trace_level", {"type": "  "}, "trace_grader"),
        ("turn_level", {"type": " tool_call "}, "tool_call"),
        ("turn_level", {"type": "tool_call_args"}, "tool_call_args"),
    ],
)
def test_runner_checks_default_grader_ids(
    tmp_path: Path, level: str, grader: dict, default_id: str
) -> None:
    path = tmp_path / "case.json"
    graders = {"turn_level": [{"id": default_id}], "trace_level": []}
    graders[level].append(grader)
    path.write_text(json.dumps({"graders": graders}), encoding="utf-8")
    with pytest.raises(ValueError, match=f"Duplicate grader ID.*{default_id}"):
        load_simulation(path)


def test_only_the_runner_supplies_missing_grader_ids(run_index: Path) -> None:
    path = run_index.with_name("sim_demo.json")
    case = json.loads(path.read_text(encoding="utf-8"))
    del case["graders"]["turn_level"][0]["id"]
    path.write_text(json.dumps(case), encoding="utf-8")
    simulation = load_simulation(path)
    assert simulation["graders"]["turn_level"][0]["id"] == "turn_grader"
    with pytest.raises(ValueError, match="id.*non-empty string"):
        validate_input("run", run_index)


@pytest.mark.parametrize("harness", ["crawl", "walk", "run"])
def test_reject_dataset_directory(tmp_path: Path, harness: str) -> None:
    with pytest.raises(ValueError, match="is not a file") as error:
        validate_input(harness, tmp_path)
    assert str(tmp_path) in str(error.value)


def test_input_cli_rejects_symlink_loop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    link = tmp_path / "loop.csv"
    try:
        link.symlink_to(link.name)
    except (OSError, NotImplementedError):
        pytest.skip("File symlinks are unavailable")
    monkeypatch.setattr(
        sys, "argv", ["validate", "--harness", "walk", "--data-path", str(link)]
    )
    with pytest.raises(ValueError, match="loop[.]csv"):
        validate_input_cli()


@pytest.mark.parametrize("directory", [False, True], ids=["missing", "directory"])
def test_invalid_audio_on_second_row(tmp_path: Path, directory: bool) -> None:
    target = tmp_path / "invalid audio.wav"
    if directory:
        target.mkdir()
    index = tmp_path / "walk.csv"
    pd.DataFrame(
        {
            "example_id": ["one", "two"],
            "user_text": "",
            "gt_tool_call": "",
            "gt_tool_call_arg": "",
            "audio_path": [
                ROOT_DIR / "walk_harness/data/audio/cs_001.wav",
                target.name,
            ],
        }
    ).to_csv(index, index=False)
    with pytest.raises(ValueError) as error:
        validate_input("walk", index)
    if directory:
        assert (
            str(error.value)
            == f"`audio_path` in row 3 of {index} is not a file: {target}"
        )
    else:
        assert str(error.value) == f"Audio file does not exist: {target}"


@pytest.mark.parametrize("directory", [False, True], ids=["missing", "directory"])
def test_invalid_simulation_on_second_row(run_index: Path, directory: bool) -> None:
    target = run_index.parent / "invalid simulation.json"
    if directory:
        target.mkdir()
    with run_index.open("a", encoding="utf-8") as stream:
        stream.write(f"second,{target.name}\n")
    with pytest.raises(ValueError) as error:
        validate_input("run", run_index)
    reason = "is not a file" if directory else "does not exist"
    assert (
        str(error.value)
        == f"`simulation_path` in row 3 of {run_index} {reason}: {target}"
    )


@pytest.mark.parametrize("directory", [False, True], ids=["missing", "directory"])
@pytest.mark.parametrize(
    "filename,field,missing_label",
    [
        ("assistant_prompt.txt", "system_prompt_file", "Assistant system prompt file"),
        ("tools.json", "tools_file", "Assistant tools file"),
    ],
)
def test_invalid_assistant_file(
    run_index: Path, directory: bool, filename: str, field: str, missing_label: str
) -> None:
    target = run_index.parent / filename
    target.unlink()
    if directory:
        target.mkdir()
    with pytest.raises(ValueError) as error:
        validate_input("run", run_index)
    if directory:
        assert f"`assistant.{field}`" in str(error.value)
        assert f"is not a file: {target}" in str(error.value)
    else:
        assert str(error.value) == f"{missing_label} does not exist: {target}"


@pytest.mark.parametrize(
    "filename,contents",
    [
        ("assistant_prompt.txt", b"\xff"),
        ("tools.json", b"\xff"),
        ("tools.json", b"["),
        ("tools.json", b"{}"),
        ("tools.json", b"[null]"),
    ],
)
def test_invalid_assistant_contents(
    run_index: Path, filename: str, contents: bytes
) -> None:
    target = run_index.parent / filename
    target.write_bytes(contents)
    with pytest.raises(ValueError) as error:
        validate_input("run", run_index)
    assert str(target) in str(error.value)


def test_validate_input_rejects_walk_audio_with_wrong_format(tmp_path: Path) -> None:
    dataset_path = tmp_path / "walk.csv"
    invalid_audio_path = tmp_path / "bad.wav"
    invalid_audio_path.write_text("not-a-wave-file", encoding="utf-8")

    pd.DataFrame(
        [
            {
                "example_id": "ex_1",
                "user_text": "hello",
                "gt_tool_call": "",
                "gt_tool_call_arg": "",
                "audio_path": str(invalid_audio_path),
            }
        ]
    ).to_csv(dataset_path, index=False)

    with pytest.raises(
        ValueError, match="Expected RIFF/WAVE header|Invalid WAV header"
    ):
        validate_input("walk", dataset_path)


@pytest.fixture
def run_report(tmp_path: Path) -> Path:
    run_dir = tmp_path / "run_harness" / "results" / "demo_run"
    user_audio_path = run_dir / "audio" / "sim_1" / "turn_01_user.wav"
    assistant_audio_path = run_dir / "audio" / "sim_1" / "turn_01_assistant.wav"
    event_log_path = run_dir / "events" / "sim_1.jsonl"
    user_audio_path.parent.mkdir(parents=True)
    event_log_path.parent.mkdir(parents=True)
    user_audio_path.write_bytes(b"RIFF")
    assistant_audio_path.write_bytes(b"RIFF")
    event_log_path.write_text("{}\n", encoding="utf-8")

    row = RunTurnResult(
        simulation_id="sim_1",
        assistant_model="assistant-model",
        simulator_model="simulator-model",
        turn_index=1,
        user_text="hello",
        assistant_text="done",
        expected_tool_call=ExpectedToolCall(
            name="lookup_order",
            arguments_json='{"order_id":"ORD-1"}',
        ),
        tool_calls=[
            ToolCallRecord(name="lookup_order", arguments={"order_id": "ORD-1"})
        ],
        tool_outputs=[],
        tool_call_grade=ToolCallGrade(),
        artifact_paths=RunTurnArtifactPaths(
            user_audio_path=user_audio_path,
            assistant_audio_path=assistant_audio_path,
            event_log_path=event_log_path,
        ),
        latencies=ResultLatencies(response_done_ms=250.0),
        output_tokens=OutputTokenUsage(output_tokens=10),
        error_info=EvalErrorInfo(),
    )
    row.set_grader_result("instruction_following", 1, "ok")

    first = row.to_csv_row()
    results = pd.DataFrame([first, {**first, "turn_index": 2}])
    results["trace_grade"] = [None, 0]
    results["unscored_grade"] = None
    results.to_csv(run_dir / "results.csv", index=False)

    summary = compute_summary(
        results,
        RunEvalRunConfig(
            run_name="demo_run",
            assistant_model_default="assistant-model",
            simulator_model_default="simulator-model",
            input_audio_format="pcm16",
            output_audio_format="pcm16",
            chunk_ms=20,
            sample_rate_hz=24000,
            real_time=False,
            data_csv=tmp_path / "run_harness" / "data" / "simulations.csv",
        ),
    )
    assert summary.grade_means == {
        "instruction_following_grade_mean": 1.0,
        "trace_grade_mean": 0.0,
    }
    (run_dir / "summary.json").write_text(
        json.dumps(summary.to_flat_summary()), encoding="utf-8"
    )
    return run_dir


def test_validate_output_accepts_unscored_grader(run_report: Path) -> None:
    validate_output("run", run_report)


@pytest.mark.parametrize(
    "replacement", [{}, {"trace_grade_mean": None}, {"trace_grade_mean": ""}]
)
def test_validate_output_requires_mean_for_zero(
    run_report: Path, replacement: dict
) -> None:
    path = run_report / "summary.json"
    summary = json.loads(path.read_text(encoding="utf-8"))
    del summary["trace_grade_mean"]
    path.write_text(json.dumps({**summary, **replacement}), encoding="utf-8")
    with pytest.raises(ValueError, match="trace_grade_mean"):
        validate_output("run", run_report)


@pytest.mark.parametrize(
    ("columns", "fields", "error"),
    [
        (["x_grade", "x_grade"], ["", "0"], "Duplicate column `x_grade`"),
        (["x_grade"], [], "fields"),
        (["x_grade"], ["", "0"], "fields"),
        (["x_grade"], [" "], "x_grade_mean"),
        (["x_grade"], ["NaN"], "x_grade_mean"),
        (["x_grade"], ["\x000"], "x_grade_mean"),
    ],
)
def test_validate_output_rejects_malformed_grades(
    run_report: Path, columns: list[str], fields: list[str], error: str
) -> None:
    path = run_report / "results.csv"
    with path.open(encoding="utf-8", newline="") as stream:
        header, first, last = csv.reader(stream)
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(header + columns)
        writer.writerow(first + [""] * len(columns))
        writer.writerow(last + fields)
    with pytest.raises(ValueError, match=error):
        validate_output("run", run_report)


def test_validate_output_rejects_truncated_report(run_report: Path) -> None:
    path = run_report / "results.csv"
    header = path.read_text(encoding="utf-8").splitlines()[0]
    path.write_text(header + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="total_rows"):
        validate_output("run", run_report)


def test_validate_output_accepts_long_multiline_text(run_report: Path) -> None:
    path = run_report / "results.csv"
    results = pd.read_csv(path, keep_default_na=False)
    results["assistant_text"] = "hello,\n" * 20_000
    results.to_csv(path, index=False)
    limit = csv.field_size_limit()
    validate_output("run", run_report)
    assert csv.field_size_limit() == limit


def test_validate_output_rejects_missing_run_grade_mean(tmp_path: Path) -> None:
    run_dir = tmp_path / "run_harness" / "results" / "demo_run"
    run_dir.mkdir(parents=True)
    pd.DataFrame(
        [
            {
                "simulation_id": "sim_1",
                "assistant_model": "assistant-model",
                "simulator_model": "simulator-model",
                "turn_index": 1,
                "user_text": "hello",
                "assistant_text": "done",
                "tool_calls": "[]",
                "tool_outputs": "[]",
                "user_audio_path": "",
                "assistant_audio_path": "",
                "event_log_path": "",
                "status": "failed",
                "instruction_following_grade": 1,
            }
        ]
    ).to_csv(run_dir / "results.csv", index=False)
    (run_dir / "summary.json").write_text(
        json.dumps(
            {
                "run_name": "demo_run",
                "assistant_model_default": "assistant-model",
                "simulator_model_default": "simulator-model",
                "input_audio_format": "pcm16",
                "output_audio_format": "pcm16",
                "chunk_ms": 20,
                "sample_rate_hz": 24000,
                "real_time": False,
                "data_csv": str(tmp_path / "run_harness" / "data" / "simulations.csv"),
                "total_rows": 1,
                "failed_simulations": 1,
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="instruction_following_grade_mean"):
        validate_output("run", run_dir)


@pytest.mark.parametrize(
    "ident,audio,match",
    [
        (1, {}, "simulation_id"),
        ("01", {"chunk_ms": 0}, "chunk_ms"),
        ("01", {"chunk_ms": True}, "chunk_ms"),
        ("01", {"input_format": "g711_ulaw"}, "24 kHz"),
        ("01", {"output_format": "g711_alaw"}, "24 kHz"),
        ("01", {"sample_rate_hz": 8000}, "24 kHz"),
        ("01", {"real_time": "false"}, "real_time"),
    ],
)
def test_reject_incompatible_simulation_before_live_use(
    tmp_path: Path, ident, audio, match
) -> None:
    index = tmp_path / "index.csv"
    index.write_text("simulation_id,simulation_path\n01,case.json\n", encoding="utf-8")
    scenario = json.loads(
        (ROOT_DIR / "run_harness/data/sim_cs_order_status.json").read_text(
            encoding="utf-8"
        )
    )
    scenario.update(simulation_id=ident, audio=audio)
    (tmp_path / "case.json").write_text(json.dumps(scenario), encoding="utf-8")
    with pytest.raises(ValueError, match=match):
        validate_input("run", index)
