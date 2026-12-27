"""CLI regressions with the bundled customer-service fixtures and no network."""

import csv
import errno
import json
import runpy
import shlex
import sys
from contextlib import nullcontext
from decimal import Decimal
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pandas as pd
import pytest

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from crawl_harness import run_realtime_evals as crawl
from run_harness import run_realtime_evals as run
from shared.realtime_harness_utils import create_run_dir
from shared.scripts.validate_eval_input import validate_input
from shared.scripts.validate_eval_output import validate_output
from walk_harness import generate_audio
from walk_harness import run_realtime_evals as walk


def write_cases(path: Path, *ids: str) -> None:
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(["example_id", "user_text", "gt_tool_call", "gt_tool_call_arg"])
        for case in ids:
            writer.writerow([case, "Where is my order?", "", ""])


def test_caller_ids_preserve_leading_zeros(tmp_path: Path) -> None:
    source = tmp_path / "cases.csv"
    write_cases(source, "01", "1")
    assert crawl.load_dataset(source)["example_id"].tolist() == ["01", "1"]


@pytest.mark.parametrize(
    "ids",
    [
        ("x", "x"),
        ("A", "a"),
        ("café", "cafe\u0301"),
        ("",),
        ("a/b",),
        ("a\\b",),
        ("..",),
    ],
)
def test_reject_ambiguous_case_names(tmp_path: Path, ids: tuple[str, ...]) -> None:
    source = tmp_path / "cases.csv"
    write_cases(source, *ids)
    with pytest.raises(ValueError):
        crawl.load_dataset(source)


def test_only_synthesis_needs_a_caller_transcript(tmp_path: Path) -> None:
    path = tmp_path / "recording.csv"
    wav = ROOT_DIR / "walk_harness/data/audio/cs_001.wav"
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(
            [
                "example_id",
                "user_text",
                "gt_tool_call",
                "gt_tool_call_arg",
                "audio_path",
            ]
        )
        writer.writerow(["01", "", "", "", wav])
    validate_input("walk", path)
    assert walk.load_dataset(path).at[0, "user_text"] == ""
    with pytest.raises(ValueError, match="user_text"):
        validate_input("crawl", path)
    with pytest.raises(ValueError, match="user_text"):
        generate_audio.load_dataset(path)


def test_existing_runs_are_never_reused(tmp_path: Path) -> None:
    run_dir = create_run_dir(tmp_path, "replay")
    with pytest.raises(FileExistsError):
        create_run_dir(tmp_path, "replay")
    assert run_dir.is_dir()


@pytest.mark.parametrize("runner", [crawl, walk, run])
def test_negative_limit_does_not_start_a_full_evaluation(monkeypatch, runner) -> None:
    monkeypatch.setattr(sys, "argv", ["evaluate", "--live", "--max-examples", "-1"])
    with pytest.raises(SystemExit) as error:
        runner.parse_args()
    assert error.value.code == 2


def test_failed_caller_persists_diagnostics_and_exits_nonzero(
    monkeypatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "crawl",
            "--live",
            "--max-examples",
            "1",
            "--skip-plots",
            "--results-dir",
            str(tmp_path),
            "--run-name",
            "demo",
        ],
    )
    monkeypatch.setattr(crawl, "AsyncOpenAI", lambda: nullcontext(object()))
    caller = AsyncMock(side_effect=ValueError("missing audio"))
    monkeypatch.setattr(crawl, "synthesize_caller", caller)
    with pytest.raises(SystemExit, match="evaluation failed"):
        crawl.main()
    caller.assert_awaited_once()
    with (tmp_path / "demo/results.csv").open(newline="") as stream:
        (row,) = csv.DictReader(stream)
    assert row["status"] == "failed" and row["error_type"] == "ValueError"
    assert (tmp_path / "demo/summary.json").is_file()


def test_scaffold_profile_counts_blanks_without_losing_literal_ids(
    tmp_path: Path,
) -> None:
    script = (
        ROOT_DIR / "skills/bootstrap-realtime-eval/scripts/bootstrap_realtime_eval.py"
    )
    profile = runpy.run_path(str(script))["profile_dataframe"]
    path = tmp_path / "cases.csv"
    path.write_text("example_id,user_text\n01,\n1,NA\n002,   \n", encoding="utf-8")
    cases = pd.read_csv(path, dtype=str, keep_default_na=False)
    assert profile(cases)["missing_counts"] == {"user_text": 2}
    assert cases["example_id"].tolist() == ["01", "1", "002"]


def run_audio_generator(
    monkeypatch, output_dir: str, manifest: Path, *flags: str
) -> None:
    write_cases(Path("cases.csv"), "one")
    monkeypatch.setattr(generate_audio.shutil, "which", lambda _: "/usr/bin/ffmpeg")
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "generate",
            "--live",
            "--source-csv",
            "cases.csv",
            "--output-dir",
            output_dir,
            "--output-csv",
            str(manifest),
            *flags,
        ],
    )
    generate_audio.main()


@pytest.mark.parametrize(
    ("manifest_path", "expected"),
    [
        ("replay.csv", "audio/one.wav"),
        ("manifests/replay.csv", "../audio/one.wav"),
        ("audio/manifests/replay.csv", "../one.wav"),
        ("audio/replay.csv", "one.wav"),
    ],
)
@pytest.mark.parametrize("through_link", [False, True])
def test_generated_audio_replays_relative_to_manifest(
    tmp_path: Path, monkeypatch, manifest_path: str, expected: str, through_link: bool
) -> None:
    monkeypatch.chdir(tmp_path)
    root = tmp_path / "runs"
    if through_link:
        # The parent of the link target differs from the parent of the link.
        child = root / "session"
        child.mkdir(parents=True)
        link = tmp_path / "current"
        try:
            link.symlink_to(child, target_is_directory=True)
        except (OSError, NotImplementedError):
            pytest.skip("Directory symlinks are unavailable")
        if not (link / "..").samefile(root):
            pytest.skip("This platform collapses '..' before following links")
        root = link / ".."
    manifest = root / manifest_path
    recording = ROOT_DIR / "walk_harness/data/audio/cs_001.wav"

    def encode(_pcm: bytes, output: Path, *_rates: int) -> None:
        output.write_bytes(recording.read_bytes())

    monkeypatch.setattr(generate_audio, "AsyncOpenAI", lambda: nullcontext(object()))
    monkeypatch.setattr(
        generate_audio, "synthesize_caller", AsyncMock(return_value=b"pcm")
    )
    monkeypatch.setattr(generate_audio, "encode_pcm_to_ulaw_wav", encode)
    run_audio_generator(monkeypatch, "runs/audio", manifest)

    monkeypatch.chdir(tmp_path.parent)
    validate_input("walk", manifest)
    with manifest.open(encoding="utf-8", newline="") as stream:
        (row,) = csv.DictReader(stream)
    assert row["audio_path"] == expected
    replay = walk.resolve_audio_path(row["audio_path"], manifest)
    assert replay.samefile(tmp_path / "runs/audio/one.wav")
    assert walk.read_ulaw_wav(replay, 8000) == walk.read_ulaw_wav(recording, 8000)


@pytest.mark.parametrize("interrupt", [True, False])
def test_audio_and_manifest_are_staged_on_their_own_volume(
    monkeypatch, tmp_path: Path, interrupt: bool
) -> None:
    source = tmp_path / "source.csv"
    write_cases(source, "one")
    destination = tmp_path / "audio"
    destination.mkdir()
    wav = destination / "one.wav"
    wav.write_bytes(b"old recording")
    manifest = tmp_path / "replay.csv"
    manifest.write_bytes(b"old manifest")
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "generate",
            "--live",
            "--source-csv",
            str(source),
            "--output-csv",
            str(manifest),
            "--output-dir",
            str(destination),
            "--overwrite",
        ],
    )
    monkeypatch.setattr(generate_audio.shutil, "which", lambda _: "/usr/bin/ffmpeg")
    monkeypatch.setattr(generate_audio, "AsyncOpenAI", lambda: nullcontext(object()))
    monkeypatch.setattr(
        generate_audio, "synthesize_caller", AsyncMock(return_value=b"abcd")
    )

    def convert(pcm: bytes, file: Path, *_args: int) -> None:
        file.write_bytes(pcm)
        if interrupt:
            raise OSError("interrupted")

    replace = Path.replace

    def rename(src: Path, target: Path) -> Path:
        if src.is_relative_to(destination) != target.is_relative_to(destination):
            raise OSError(errno.EXDEV, "Cross-device rename")
        return replace(src, target)

    monkeypatch.setattr(Path, "replace", rename)
    monkeypatch.setattr(generate_audio, "encode_pcm_to_ulaw_wav", convert)
    monkeypatch.setattr(generate_audio, "read_ulaw_wav", lambda *_: None)
    if interrupt:
        with pytest.raises(OSError, match="interrupted"):
            generate_audio.main()
        assert manifest.read_bytes() == b"old manifest"
        assert wav.read_bytes() == b"old recording"
    else:
        generate_audio.main()
        with manifest.open(encoding="utf-8") as stream:
            (case,) = csv.DictReader(stream)
        assert case["audio_path"] == "audio/one.wav"
        assert wav.read_bytes() == b"abcd"
    assert list(destination.iterdir()) == [wav]


@pytest.mark.parametrize("runner", [crawl, walk, run, generate_audio])
@pytest.mark.parametrize("extra", [[], ["--l"], ["--liv"]])
def test_existing_api_key_does_not_authorize_a_paid_run(
    monkeypatch, runner, extra
) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "test-only")
    monkeypatch.setattr(sys, "argv", ["evaluate", *extra])
    monkeypatch.setattr(
        runner, "AsyncOpenAI", lambda: pytest.fail("Unexpected API client")
    )
    with pytest.raises(SystemExit) as error:
        runner.main()
    assert error.value.code == 2


@pytest.mark.parametrize(
    "output", ["", "{}", '{"grade": true, "rationale": "invalid"}']
)
def test_failed_judge_is_an_error_and_never_a_negative_grade(
    monkeypatch, output
) -> None:
    client = MagicMock()
    client.responses.create.return_value.output_text = output
    monkeypatch.setattr(run, "OpenAI", lambda: nullcontext(client))
    result = run.execute_grade_job(
        {
            "model": run.DEFAULT_JUDGE_MODEL,
            "criteria": "Did the agent help?",
            "context": "Synthetic order",
            "grader_id": "resolved",
        }
    )
    client.responses.create.assert_called_once()
    assert result["error"].failure_stage == "grading"
    assert "grade" not in result


def test_rejected_judge_does_not_retry_or_echo_service_error(monkeypatch) -> None:
    client = MagicMock()
    client.responses.create.side_effect = ValueError("private transcript")
    monkeypatch.setattr(run, "OpenAI", lambda: nullcontext(client))
    result = run.execute_grade_job(
        {
            "model": run.DEFAULT_JUDGE_MODEL,
            "criteria": "Did the agent help?",
            "context": "Synthetic order",
            "grader_id": "resolved",
        }
    )
    client.responses.create.assert_called_once()
    assert "private transcript" not in result["error"].error_message
    assert result["error"].status == "failed"


@pytest.mark.parametrize("runner", [crawl, walk, run])
def test_empty_chunks_fail_before_calls(monkeypatch, runner) -> None:
    monkeypatch.setattr(sys, "argv", ["example", "--live", "--chunk-ms", "0"])
    with pytest.raises(SystemExit) as failure:
        runner.parse_args()
    assert failure.value.code == 2


def test_invalid_expected_args_are_never_treated_as_an_empty_object(
    tmp_path: Path,
) -> None:
    source = tmp_path / "cases.csv"
    write_cases(source, "one")
    source.write_text(source.read_text().replace("?,,", "?,get_order_status,[]"))
    with pytest.raises(ValueError, match="JSON object"):
        crawl.load_dataset(source)


@pytest.mark.parametrize("filename", ["one.wav", "replay.csv"])
def test_generation_will_not_reuse_old_recordings(
    tmp_path: Path, monkeypatch, filename
) -> None:
    source = tmp_path / "cases.csv"
    write_cases(source, "one")
    target = tmp_path / filename
    target.write_bytes(b"old")
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "generate",
            "--live",
            "--source-csv",
            str(source),
            "--output-dir",
            str(tmp_path),
            "--output-csv",
            str(tmp_path / "replay.csv"),
        ],
    )
    monkeypatch.setattr(generate_audio.shutil, "which", lambda _: "/usr/bin/ffmpeg")
    monkeypatch.setattr(
        generate_audio, "AsyncOpenAI", lambda: pytest.fail("Unexpected API client")
    )
    with pytest.raises(FileExistsError, match="fresh"):
        generate_audio.main()
    assert target.read_bytes() == b"old"


@pytest.mark.parametrize("target", ["audio/one.wav", "manifests/replay.csv"])
def test_overwrite_rejects_symlink_targets(
    tmp_path: Path, monkeypatch, target: str
) -> None:
    monkeypatch.chdir(tmp_path)
    original = tmp_path / "original"
    original.write_bytes(b"keep")
    link = Path(target)
    link.parent.mkdir()
    try:
        link.symlink_to(original)
    except (OSError, NotImplementedError):
        pytest.skip("File symlinks are unavailable")
    monkeypatch.setattr(
        generate_audio, "AsyncOpenAI", lambda: pytest.fail("Unexpected API client")
    )
    with pytest.raises(ValueError, match="without links"):
        run_audio_generator(
            monkeypatch, "audio", Path("manifests/replay.csv"), "--overwrite"
        )
    assert link.is_symlink()
    assert original.read_bytes() == b"keep"


def test_summary_uses_effective_audio_settings_and_keeps_mixed_runs() -> None:
    base = {
        "assistant_model": "assistant",
        "simulator_model": "simulator",
        "chunk_ms": 20,
        "real_time": True,
        "input_audio_format": "pcm16",
        "output_audio_format": "pcm16",
        "sample_rate_hz": 24000,
    }
    summary: dict = {"real_time": False, "chunk_ms": 20}
    run.record_settings(summary, {"a": base, "b": {**base, "chunk_ms": 40}})
    assert summary["assistant_model_default"] == "assistant"
    assert summary["real_time"] is True
    assert summary["simulation_settings"]["b"]["chunk_ms"] == 40
    assert summary["simulation_settings"]["a"]["chunk_ms"] == 20


def mock_turns(
    monkeypatch,
    *,
    count: int = 1,
    last_caller: str | None = None,
    tool_calls: list[dict] | None = None,
) -> AsyncMock:
    realtime = MagicMock()
    connection = MagicMock()
    connection.session.update = AsyncMock()
    realtime.realtime.connect.return_value = nullcontext(connection)
    monkeypatch.setattr(run, "AsyncOpenAI", lambda: nullcontext(realtime))
    responses = [
        {"assistant_text": "What's my order status?", "output_audio_bytes": b"ab"},
        {
            "assistant_text": "In transit.",
            "output_audio_bytes": b"cd",
            "tool_calls": tool_calls or [],
            "first_audio_time_ms": 140.0,
            "first_text_time_ms": 180.0,
            "response_done_time_ms": 300.0,
        },
    ] * count
    if last_caller is not None:
        responses.append({"assistant_text": last_caller, "output_audio_bytes": b"ef"})
    call = AsyncMock(side_effect=responses)
    monkeypatch.setattr(run, "collect_realtime_response", call)
    monkeypatch.setattr(run, "stream_audio_to_connection", AsyncMock())
    return call


def use_bundled_simulation(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "run",
            "--live",
            "--max-examples",
            "1",
            "--max-turns",
            "3",
            "--results-dir",
            str(tmp_path),
            "--run-name",
            "demo",
            "--skip-plots",
        ],
    )


def test_duplicate_grader_fails_before_connecting(monkeypatch, tmp_path: Path) -> None:
    template = run.DEFAULT_DATA_CSV.with_name("sim_cs_order_status.json")
    case = json.loads(template.read_text(encoding="utf-8"))
    case["graders"]["trace_level"][0]["id"] = "status_response_quality"
    (tmp_path / "case.json").write_text(json.dumps(case), encoding="utf-8")
    index = tmp_path / "index.csv"
    index.write_text(
        "simulation_id,simulation_path\nsim_cs_order_status,case.json\n",
        encoding="utf-8",
    )
    use_bundled_simulation(monkeypatch, tmp_path)
    monkeypatch.setattr(sys, "argv", [*sys.argv, "--data-csv", str(index)])
    client = MagicMock()
    monkeypatch.setattr(run, "AsyncOpenAI", lambda: nullcontext(client))
    judge = MagicMock()
    monkeypatch.setattr(run, "execute_grade_job", judge)

    with pytest.raises(SystemExit, match="evaluation failed"):
        run.main()
    client.realtime.connect.assert_not_called()
    judge.assert_not_called()
    out = tmp_path / "demo"
    validate_output("run", out)
    with (out / "results.csv").open(newline="") as stream:
        (row,) = csv.DictReader(stream)
    assert row["status"] == "failed" and row["turn_index"] == "0"
    assert "status_response_quality" in row["error_message"]


def test_simulated_turn_survives_rejected_judge(monkeypatch, tmp_path: Path) -> None:
    use_bundled_simulation(monkeypatch, tmp_path)
    call = mock_turns(monkeypatch, last_caller="END_CALL")
    judge = MagicMock()
    judge.responses.create.side_effect = ValueError("private transcript")
    monkeypatch.setattr(run, "OpenAI", lambda: nullcontext(judge))
    with pytest.raises(SystemExit, match="evaluation failed"):
        run.main()
    assert call.await_count == 3
    assert judge.responses.create.call_count == 2
    out = tmp_path / "demo"
    with (out / "results.csv").open(newline="") as stream:
        (turn,) = csv.DictReader(stream)
    assert turn["turn_index"] == "1" and turn["assistant_text"] == "In transit."
    assert turn["status"] == "failed" and turn["failure_stage"] == "grading"
    assert "private transcript" not in turn["error_message"]
    assert not turn.get("goal_completion_grade")
    summary = json.loads((out / "summary.json").read_text())
    assert summary["total_simulations"] == summary["failed_simulations"] == 1
    assert summary["real_time"] is True
    assert summary["simulation_settings"]["sim_cs_order_status"]["max_turns"] == 3


def test_incomplete_turn_keeps_completed_audio_and_queued_grade(
    monkeypatch, tmp_path: Path
) -> None:
    use_bundled_simulation(monkeypatch, tmp_path)
    call = mock_turns(monkeypatch, last_caller=" ")
    judge = MagicMock(return_value={"grade": 1, "rationale": "Correct."})
    monkeypatch.setattr(run, "execute_grade_job", judge)
    with pytest.raises(SystemExit, match="evaluation failed"):
        run.main()
    assert call.await_count == 3
    judge.assert_called_once()
    out = tmp_path / "demo"
    validate_output("run", out)
    with (out / "results.csv").open(newline="") as stream:
        first, second = csv.DictReader(stream)
    assert first["turn_index"] == "1" and first["status"] == "ok"
    assert first["assistant_text"] == "In transit."
    assert float(first["status_response_quality_grade"]) == 1
    assert Path(first["assistant_audio_path"]).is_file()
    assert second["turn_index"] == "2" and second["status"] == "failed"
    assert second["failure_stage"] == "turn_execution"
    assert "Missing caller transcript" in second["error_message"]
    assert not second["status_response_quality_grade"]
    assert not second.get("goal_completion_grade")
    assert second["assistant_model"] == first["assistant_model"]
    assert second["user_audio_path"].endswith("turn_02_user.wav")
    summary = json.loads((out / "summary.json").read_text())
    assert summary["failed_simulations"] == summary["total_simulations"] == 1


@pytest.mark.parametrize(
    ("turns", "override", "expected"), [(1, 0, 1), (6, 1, 1), (6, 0, 3)]
)
def test_generated_smoke_command_caps_paid_turns(
    monkeypatch, tmp_path: Path, turns: int, override: int, expected: int
) -> None:
    script = (
        ROOT_DIR / "skills/bootstrap-realtime-eval/scripts/bootstrap_realtime_eval.py"
    )
    scaffold = runpy.run_path(str(script))
    command = scaffold["build_run_commands"]("run", scaffold["ROOT_DIR"] / "demo", {})[
        "smoke"
    ]
    monkeypatch.chdir(tmp_path)
    data = Path("demo/data")
    data.mkdir(parents=True)
    Path("demo/system_prompt.txt").write_text("Help the caller.", encoding="utf-8")
    Path("demo/tools.json").write_text("[]", encoding="utf-8")
    case = json.loads(
        (run.DEFAULT_DATA_CSV.parent / "sim_cs_order_status.json").read_text()
    )
    case["turns"]["max_turns"] = turns
    case["graders"] = {}
    (data / "sim.json").write_text(json.dumps(case), encoding="utf-8")
    (data / "simulations.csv").write_text(
        "simulation_id,simulation_path,max_turns_override\n"
        f"sim_cs_order_status,sim.json,{override}\n",
        encoding="utf-8",
    )
    argv = shlex.split(command)
    monkeypatch.setattr(
        sys, "argv", [*argv[argv.index("python") + 1 :], "--skip-plots"]
    )
    call = mock_turns(monkeypatch, count=3)
    run.main()
    assert call.await_count == 2 * expected
    summary = json.loads(Path("demo/results/smoke/summary.json").read_text())
    assert (
        summary["simulation_settings"]["sim_cs_order_status"]["max_turns"] == expected
    )


def test_legacy_turn_overrides_preserve_ids_and_defaults(tmp_path: Path) -> None:
    path = tmp_path / "simulations.csv"
    path.write_text(
        "simulation_id,simulation_path,max_turns_override\n"
        "01,first.json,2.0\n1,second.json,\n2,last.json,0\n",
        encoding="utf-8",
    )
    cases = run.load_simulation_index(path)
    assert cases["simulation_id"].tolist() == ["01", "1", "2"]
    assert cases["max_turns_override"].tolist() == [2, 0, 0]


@pytest.mark.parametrize("invalid", ["1.5", "-1", "nan", "inf"])
def test_reject_invalid_turn_overrides_before_running(
    tmp_path: Path, invalid: str
) -> None:
    path = tmp_path / "simulations.csv"
    path.write_text(
        f"simulation_id,simulation_path,max_turns_override\nsim,first.json,{invalid}\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="max_turns_override"):
        run.load_simulation_index(path)


@pytest.mark.parametrize(
    "expected,actual,score",
    [
        ("9007199254740993.0", "9007199254740993.0", 1),
        ("9007199254740993.0", "9007199254740992.0", 0),
        ("9007199254740993.0", '"9007199254740993-0"', 0),
        ("1e-400", "0", 0),
        ("1e400", "1e400", 1),
    ],
)
def test_scenario_preserves_numeric_tool_expectations(
    tmp_path: Path, monkeypatch, expected, actual, score
):
    template = run.DEFAULT_DATA_CSV.with_name("sim_cs_order_status.json")
    scenario = json.loads(template.read_text(encoding="utf-8"))
    scenario["expected_tool_call"]["arguments"] = {"items": [{"id": "TOKEN"}]}
    scenario["turns"]["max_turns"] = 1
    scenario["tool_mocks"][0]["output"]["price"] = 2.5
    scenario["graders"] = {"turn_level": [{"type": "tool_call_args"}]}
    path = tmp_path / "scenario.json"
    path.write_text(json.dumps(scenario).replace('"TOKEN"', expected), encoding="utf-8")
    index = tmp_path / "cases.csv"
    index.write_text(
        "simulation_id,simulation_path\nsim_cs_order_status,scenario.json\n",
        encoding="utf-8",
    )
    use_bundled_simulation(monkeypatch, tmp_path)
    monkeypatch.setattr(sys, "argv", [*sys.argv, "--data-csv", str(index)])
    raw = '{"items":[{"id":' + actual + "}]}"
    mock_turns(
        monkeypatch,
        tool_calls=[
            {
                "name": "get_order_status",
                "call_id": "1",
                "raw_arguments": raw,
                "arguments": json.loads(raw),
            }
        ],
    )
    run.main()

    with (tmp_path / "demo/results.csv").open(newline="") as stream:
        (row,) = csv.DictReader(stream)
    assert row["status"] == "ok"
    assert int(row["tool_call_arg_correctness"]) == score
    assert json.loads(row["gt_tool_call_arg"], parse_float=Decimal) == {
        "items": [{"id": Decimal(expected)}]
    }
