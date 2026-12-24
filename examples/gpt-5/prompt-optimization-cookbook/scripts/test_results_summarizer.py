"""From the example directory, run python -m pytest scripts/test_results_summarizer.py."""

import warnings

import pytest

from .results_summarizer import summarize_groups


def summarize(tmp_path, rows):
    runs = tmp_path / "runs.csv"
    runs.write_text("File Name,Compiled\na.py,True\nb.py,True\n")
    judge = tmp_path / "judgement_summary.csv"
    judge.write_text("File,adherence_score,code_quality_score\n" + rows)
    return summarize_groups(
        quant_paths={"test": runs}, judge_paths={"test": judge}
    )["test"]


@pytest.mark.parametrize("invalid", ["7", "0", "2.5", "NaN", "inf", "bad"])
def test_exclude_only_the_invalid_score(tmp_path, invalid):
    with pytest.warns(UserWarning, match=r"judgement_summary\.csv.*b\.py.*adherence_score"):
        result = summarize(tmp_path, f"a.py,3,4\nb.py,{invalid},1\n")

    assert result.avg_adherence == 3
    assert result.avg_code_quality == 2.5


def test_missing_and_invalid_quality_scores_leave_no_average(tmp_path):
    with pytest.warns(UserWarning, match=r"b\.py.*code_quality_score"):
        result = summarize(tmp_path, "a.py,1,\nb.py,5,6\n")

    assert result.avg_adherence == 3
    assert result.avg_code_quality is None


def test_blank_quality_and_whole_number_scores_are_valid(tmp_path):
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        result = summarize(tmp_path, "a.py,1,\nb.py,5.0,4\n")

    assert result.avg_adherence == 3
    assert result.avg_code_quality == 4
