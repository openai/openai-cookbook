import sys
from collections.abc import Callable
from pathlib import Path

import pandas as pd
import pytest

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from crawl_harness.run_realtime_evals import load_dataset as load_crawl
from results_viewer.app import load_results_frame
from run_harness.run_realtime_evals import load_simulation_index
from walk_harness.generate_audio import load_dataset as load_audio_source
from walk_harness.run_realtime_evals import load_dataset as load_walk


@pytest.mark.parametrize("load", [load_crawl, load_audio_source, load_walk])
def test_example_ids_stay_distinct(
    tmp_path: Path, load: Callable[[Path], pd.DataFrame]
) -> None:
    path = tmp_path / "examples.csv"
    path.write_text(
        "example_id,user_text,gt_tool_call,gt_tool_call_arg,audio_path\n"
        "001,Hello,,,first.wav\n"
        "1,Goodbye,,,second.wav\n"
        "NA,Repeat,,,third.wav\n",
        encoding="utf-8",
    )

    assert load(path)["example_id"].tolist() == ["001", "1", "NA"]


def test_simulation_index_preserves_distinct_ids(tmp_path: Path) -> None:
    path = tmp_path / "simulations.csv"
    path.write_text(
        "simulation_id,simulation_path\n001,first.json\n1,second.json\n",
        encoding="utf-8",
    )

    assert load_simulation_index(path)["simulation_id"].tolist() == ["001", "1"]


@pytest.mark.parametrize("column", ["example_id", "simulation_id"])
def test_viewer_preserves_ids_and_numeric_grades(tmp_path: Path, column: str) -> None:
    (tmp_path / "results.csv").write_text(
        f"{column},grade\n001,1\n1,0\n", encoding="utf-8"
    )

    results, error = load_results_frame(tmp_path)

    assert error is None
    assert results is not None
    assert results[column].tolist() == ["001", "1"]
    assert results["grade"].mean() == 0.5
