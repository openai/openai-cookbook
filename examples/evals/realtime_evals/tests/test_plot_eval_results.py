import json
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import plot_eval_results


@pytest.fixture
def plot_run(tmp_path, monkeypatch):
    (tmp_path / "results.csv").write_text(
        "example_id,simulation_id,status\n001,NA,completed\n", encoding="utf-8"
    )
    monkeypatch.setattr(sys, "argv", ["plot", "--run-dir", str(tmp_path)])
    plot = Mock(return_value=[])
    monkeypatch.setattr(plot_eval_results, "build_realtime_eval_plots", plot)
    return plot


@pytest.mark.parametrize("summary", [None, [], ["item"], "text", 42, True])
def test_rejects_non_object_summary_before_plotting(tmp_path, plot_run, summary):
    path = tmp_path / "summary.json"
    path.write_text(json.dumps(summary), encoding="utf-8")

    with pytest.raises(ValueError, match="JSON object") as exc:
        plot_eval_results.main()

    assert str(path) in str(exc.value)
    plot_run.assert_not_called()
    assert not (tmp_path / "plots").exists()


@pytest.mark.parametrize("summary", [{}, {"total_examples": 1}])
def test_accepts_object_summary_and_preserves_literal_ids(tmp_path, plot_run, summary):
    (tmp_path / "summary.json").write_text(json.dumps(summary), encoding="utf-8")

    plot_eval_results.main()

    plot_run.assert_called_once()
    kwargs = plot_run.call_args.kwargs
    assert kwargs["summary"] == summary
    assert kwargs["results"]["example_id"].tolist() == ["001"]
    assert kwargs["results"]["simulation_id"].tolist() == ["NA"]
