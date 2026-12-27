import sys
from pathlib import Path
from unittest.mock import Mock

import pandas as pd

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from results_viewer import app
from shared.realtime_harness_utils import create_run_dir
from walk_harness.run_realtime_evals import resolve_audio_path


def test_harness_results_roots_include_bootstrap_eval_results(
    tmp_path: Path, monkeypatch
) -> None:
    built_in_results = tmp_path / "crawl_harness" / "results"
    built_in_results.mkdir(parents=True)

    scaffolded_eval_dir = tmp_path / "billing_realtime_eval"
    (scaffolded_eval_dir / "results").mkdir(parents=True)
    (scaffolded_eval_dir / "bootstrap_manifest.json").write_text(
        '{"harness":"crawl"}\n',
        encoding="utf-8",
    )

    other_eval_dir = tmp_path / "other_realtime_eval"
    (other_eval_dir / "results").mkdir(parents=True)
    (other_eval_dir / "bootstrap_manifest.json").write_text(
        '{"harness":"walk"}\n',
        encoding="utf-8",
    )

    monkeypatch.setattr(app, "ROOT_DIR", tmp_path)
    monkeypatch.setattr(
        app,
        "HARNESS_RESULTS_DIRS",
        {
            "crawl": built_in_results,
            "walk": tmp_path / "walk_harness" / "results",
            "run": tmp_path / "run_harness" / "results",
        },
    )

    results_roots = app.harness_results_roots("crawl")

    assert results_roots == [
        built_in_results,
        scaffolded_eval_dir / "results",
    ]


def test_discover_result_directories_uses_root_relative_labels(
    tmp_path: Path, monkeypatch
) -> None:
    built_in_results = tmp_path / "crawl_harness" / "results"
    run_a = built_in_results / "run_a"
    run_a.mkdir(parents=True)
    (run_a / "results.csv").write_text("example_id\nex_001\n", encoding="utf-8")

    scaffolded_results = tmp_path / "billing_realtime_eval" / "results"
    run_b = scaffolded_results / "smoke"
    run_b.mkdir(parents=True)
    (run_b / "summary.json").write_text("{}\n", encoding="utf-8")

    monkeypatch.setattr(app, "ROOT_DIR", tmp_path)

    paths = app.discover_result_directories([built_in_results, scaffolded_results])
    labels = sorted(app.relative_directory_labels(paths))

    assert labels == [
        "billing_realtime_eval/results/smoke",
        "crawl_harness/results/run_a",
    ]


def test_comparison_legends_keep_long_run_labels(monkeypatch) -> None:
    labels = [
        f"crawl_harness/results/release_candidate/{batch}/demo_run"
        for batch in ("batch_a", "batch_b")
    ]
    summaries: list[dict[str, object]] = [
        {
            "run_label": label,
            "run_display_label": label,
            "grade_mean": grade,
            "latency_response_done_ms_p95": latency,
        }
        for label, grade, latency in zip(labels, [0.25, 0.75], [500, 200], strict=True)
    ]
    chart = Mock()
    monkeypatch.setattr(app.st, "vega_lite_chart", chart)
    monkeypatch.setattr(app.st, "caption", Mock())

    app.render_grouped_bar_chart(app.build_score_chart_frame(summaries, ["grade_mean"]))
    app.render_percentile_ladder_chart(
        app.build_percentile_chart_frame(
            summaries, {"Response done": ["latency_response_done_ms_p95"]}
        ),
        "Latency (ms)",
    )

    assert chart.call_count == 2
    for call in chart.call_args_list:
        data, spec = call.args
        assert data["run_label"].tolist() == labels
        encoding = spec["layer"][0]["encoding"]
        assert encoding["color"]["field"] == encoding["xOffset"]["field"] == "run_label"
        assert encoding["color"]["legend"]["labelLimit"] == 0
        assert spec["autosize"]["type"] == "fit-x"


def test_row_text_value_returns_first_non_empty_candidate() -> None:
    row = pd.Series(
        {
            "assistant_text": "",
            "response_text": "Fallback assistant response",
        }
    )

    assert (
        app.row_text_value(row, ("assistant_text", "response_text"))
        == "Fallback assistant response"
    )


def test_resolve_active_row_index_prefers_navigation_state_until_selection_changes() -> None:
    assert app.resolve_active_row_index(
        table_selected_index=3,
        previous_table_selected_index=1,
        stored_active_index=2,
        total_rows=5,
    ) == 3

    assert app.resolve_active_row_index(
        table_selected_index=1,
        previous_table_selected_index=1,
        stored_active_index=2,
        total_rows=5,
    ) == 2

    assert app.resolve_active_row_index(
        table_selected_index=None,
        previous_table_selected_index=None,
        stored_active_index=None,
        total_rows=4,
    ) == 0


def test_run_viewer_table_widget_key_changes_when_selection_is_reset() -> None:
    selected_path = ROOT_DIR / "crawl_harness" / "results" / "batch_a" / "shared_name"

    assert app.normalize_table_revision(None) == 0
    assert app.normalize_table_revision(3) == 3
    assert app.run_viewer_table_widget_key(
        "crawl",
        selected_path,
        table_revision=0,
    ) != app.run_viewer_table_widget_key(
        "crawl",
        selected_path,
        table_revision=1,
    )


def test_resolve_run_viewer_table_selected_index_prefers_latest_checked_row() -> None:
    table_data = pd.DataFrame(
        {
            app.RUN_VIEWER_SELECTED_COLUMN: [True, True, False],
            "example_id": ["ex_1", "ex_2", "ex_3"],
        }
    )
    editing_state = {
        "edited_rows": {
            1: {app.RUN_VIEWER_SELECTED_COLUMN: True},
        }
    }

    assert (
        app.resolve_run_viewer_table_selected_index(
            table_data,
            editing_state,
            current_active_index=0,
        )
        == 1
    )


def test_run_viewer_table_matches_active_row_requires_single_checked_row() -> None:
    table_data = pd.DataFrame(
        {
            app.RUN_VIEWER_SELECTED_COLUMN: [False, True, False],
            "example_id": ["ex_1", "ex_2", "ex_3"],
        }
    )

    assert app.run_viewer_table_matches_active_row(table_data, 1) is True

    table_data.loc[0, app.RUN_VIEWER_SELECTED_COLUMN] = True

    assert app.run_viewer_table_matches_active_row(table_data, 1) is False


def test_literal_ids_select_their_own_recordings(tmp_path: Path) -> None:
    (tmp_path / "results.csv").write_text(
        "simulation_id,example_id,turn_index\n01,01,1\n1,1,1\n", encoding="utf-8"
    )
    (tmp_path / "conversations").mkdir()
    for ident in ("01", "1"):
        (tmp_path / "conversations" / f"{ident}.txt").write_text(
            ident, encoding="utf-8"
        )
        folder = tmp_path / "audio" / ident
        folder.mkdir(parents=True)
        (folder / "turn_01_user.wav").touch()
    rows, error = app.load_results_frame(tmp_path)
    assert error is None and rows is not None
    assert rows["example_id"].tolist() == ["01", "1"]
    for position, ident in enumerate(("01", "1")):
        row = rows.iloc[position]
        assert (
            app.simulation_transcript_path_for_row(tmp_path, row)
            == tmp_path.resolve() / "conversations" / f"{ident}.txt"
        )
        assert app.simulation_audio_paths_for_row(tmp_path, row) == [
            tmp_path.resolve() / "audio" / ident / "turn_01_user.wav"
        ]


def test_viewer_opens_outputs_from_repo_relative_commands(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.chdir(tmp_path)
    root = Path("examples/evals/realtime_evals")
    monkeypatch.setattr(app, "ROOT_DIR", root.resolve())
    data = root / "sample" / "data"
    data.mkdir(parents=True)
    (data / "call.wav").touch()
    run = create_run_dir(root / "sample" / "results", "smoke")
    (run / "events").mkdir()
    log = run / "events" / "01.jsonl"
    log.touch()
    audio = resolve_audio_path("call.wav", data / "cases.csv")
    row = pd.Series(
        {"example_id": "01", "audio_path": str(audio), "event_log_path": str(log)}
    )
    expected_run, expected_log, expected_wav = run.resolve(), log.resolve(), audio.resolve()
    monkeypatch.chdir(root)
    assert app.event_log_path_for_row(expected_run, row) == expected_log
    assert app.input_audio_path_for_row(expected_run, row) == expected_wav
