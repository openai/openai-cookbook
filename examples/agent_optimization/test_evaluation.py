"""Offline regression checks for empty and populated answer evaluations."""

from unittest.mock import patch

import pandas as pd
import pytest

from evaluation import evaluate_answer_traces, summarize_answer_evals
from simulation import simulate_trace
from support import EVAL_SET


@pytest.fixture
def populated_results():
    ticket = EVAL_SET[0]
    trace = simulate_trace(ticket, "01_prompt_tool_context_controls")
    return evaluate_answer_traces([ticket], [trace])


def test_empty_traces_preserve_schema_without_judging(populated_results):
    with patch("evaluation.live_judge_response") as judge:
        empty = evaluate_answer_traces(EVAL_SET, [], client=object())
    judge.assert_not_called()
    assert empty.empty
    assert list(empty.columns) == list(populated_results.columns)


def test_empty_evaluation_pipeline_can_render_the_notebook_summary(populated_results):
    empty = evaluate_answer_traces(EVAL_SET, [])
    summary = summarize_answer_evals(empty)
    assert summary.empty
    expected_columns = list(summarize_answer_evals(populated_results).columns)
    assert list(summary.columns) == expected_columns
    assert summary.drop(columns="variant").empty
    assert empty.loc[empty["judge_status"].eq("error"), ["ticket_id", "reason"]].empty


def test_filtered_empty_results_keep_the_summary_schema(populated_results):
    filtered = populated_results.loc[populated_results["ticket_id"].eq("not-present")]
    summary = summarize_answer_evals(filtered)
    assert summary.empty
    expected_columns = list(summarize_answer_evals(populated_results).columns)
    assert list(summary.columns) == expected_columns


def test_populated_results_preserve_coverage_and_unknown_metrics(populated_results):
    summary = summarize_answer_evals(populated_results)
    assert len(summary) == 1
    row = summary.iloc[0]
    assert row["variant"] == "01_prompt_tool_context_controls"
    assert row["tickets"] == 1
    assert row["judge_graded"] == 0
    assert row["judge_coverage"] == 0
    assert row["judge_errors"] == 0
    assert pd.isna(row["judge_pass_rate"])
    assert pd.isna(row["both_pass_rate"])
    assert pd.isna(row["known_judge_cost_usd"])
