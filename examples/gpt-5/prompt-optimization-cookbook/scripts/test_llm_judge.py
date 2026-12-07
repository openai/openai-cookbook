"""Offline tests for the Top-K judge's CSV summaries.

From the example directory, run `python -m pytest scripts/test_llm_judge.py`.
"""

import csv
import json
from importlib import import_module
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

MALFORMED = {"final_judgement": ["unexpected"]}
VALID = {"final_judgement": {"adherence_score": 4, "code_quality_score": 5}}


@pytest.fixture
def llm_judge(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parent))
    return import_module("llm_judge")


def assert_summary(csv_path):
    with csv_path.open(newline="", encoding="utf-8") as handle:
        bad, good = csv.DictReader(handle)

    assert bad["File"] == "bad.py"
    assert bad["adherence_score"] == ""
    assert bad["code_quality_score"] == ""
    assert "final_judgement" in bad["parse_error"]

    assert good["File"] == "good.py"
    assert good["adherence_score"] == "4"
    assert good["code_quality_score"] == "5"
    assert good["parse_error"] == ""


def test_judge_folder_reports_malformed_judgement_and_keeps_valid_row(
    tmp_path, monkeypatch, llm_judge
):
    inputs = tmp_path / "inputs"
    inputs.mkdir()
    for filename in ("bad.py", "good.py"):
        (inputs / filename).write_text("top_k = []\n", encoding="utf-8")

    create = Mock(
        side_effect=[
            SimpleNamespace(output_text=json.dumps(payload))
            for payload in (MALFORMED, VALID)
        ]
    )
    monkeypatch.setattr(
        llm_judge,
        "OpenAI",
        lambda: SimpleNamespace(responses=SimpleNamespace(create=create)),
    )

    out_dir = llm_judge.judge_folder(
        results_dir=str(inputs),
        out_dir=str(tmp_path / "judgements"),
        system_prompt_path=str(
            Path(__file__).resolve().parents[1] / "llm_as_judge.txt"
        ),
        concurrency=1,
        max_retries=1,
    )

    assert create.call_count == 2
    assert_summary(out_dir / "judgement_summary.csv")


def test_rebuild_summary_reports_malformed_judgement_and_keeps_valid_row(
    tmp_path, llm_judge
):
    for filename, payload in (("bad.py", MALFORMED), ("good.py", VALID)):
        saved_judgement = {"file": filename, "parsed": payload, "parse_error": None}
        (tmp_path / Path(filename).with_suffix(".json")).write_text(
            json.dumps(saved_judgement), encoding="utf-8"
        )

    assert_summary(llm_judge.rebuild_summary(out_dir=str(tmp_path)))
