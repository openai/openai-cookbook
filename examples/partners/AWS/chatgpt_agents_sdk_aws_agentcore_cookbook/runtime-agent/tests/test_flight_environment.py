from __future__ import annotations

import json
import os
from pathlib import Path
from unittest.mock import patch

import pytest

from flight_helpers import evaluation_environment, run_agent_evaluation


@pytest.mark.parametrize("tracing_mode", [None, "aws", "dual"])
def test_flight_evaluation_preserves_tracing_mode_and_limits_environment(
    tracing_mode: str | None,
) -> None:
    allowed_environment = {
        "PATH": "/usr/bin",
        "AWS_REGION": "us-west-2",
        "AWS_PROFILE": "cookbook-test",
        "OPENAI_API_KEY": "bedrock-model-key",
        "OPENAI_BASE_URL": "https://bedrock-mantle.us-west-2.api.aws/v1",
        "OPENAI_TRACE_API_KEY": "separate-openai-trace-key",
        "OPENAI_PROJECT_ID": "trace-project",
        "LOCAL_AGENT_LOG_GROUP": "test-spans",
        "PROMPTFOO_AGENT_EVALUATION_CASE_IDS": "upcoming-status",
    }
    if tracing_mode is not None:
        allowed_environment["COOKBOOK_TRACING_MODE"] = tracing_mode
    environment = {
        **allowed_environment,
        "AWS_UNRELATED_SECRET": "not-for-this-evaluation",
        "GITHUB_TOKEN": "not-for-this-evaluation",
        "OPENAI_ADMIN_KEY": "not-for-this-evaluation",
        "UNRELATED_PROJECT_TOKEN": "not-for-this-evaluation",
        "UV_INDEX_URL": "https://user:password@packages.example/simple",
    }
    original_environment = environment.copy()

    with patch.dict(os.environ, environment, clear=True):
        selected = evaluation_environment()
        assert dict(os.environ) == original_environment

    # The checked-in runner normalizes an absent mode to aws and removes the
    # OpenAI trace credentials in that mode; dual must reach it unchanged.
    assert selected == {
        **allowed_environment,
        "RUN_PROMPTFOO_AGENT_EVALUATION": "1",
    }
    assert environment == original_environment


def test_evaluation_requires_explicit_opt_in(tmp_path: Path) -> None:
    with patch.dict(os.environ, {}, clear=True), patch("flight_helpers.run") as run:
        with pytest.raises(RuntimeError, match="RUN_PROMPTFOO_AGENT_EVALUATION=1"):
            run_agent_evaluation("node", tmp_path)
        run.assert_not_called()


def test_evaluation_passes_only_selected_environment_to_node(tmp_path: Path) -> None:
    results = tmp_path / "evals" / "results"
    results.mkdir(parents=True)
    report = {"results": {"stats": {"successes": 1, "failures": 0, "errors": 0}, "results": []}}
    (results / "promptfoo-agent-old.json").write_text("{}", encoding="utf-8")
    allowed = {"RUN_PROMPTFOO_AGENT_EVALUATION": "1", "AWS_PROFILE": "test"}
    with (
        patch.dict(os.environ, {**allowed, "UNRELATED_SECRET": "private"}, clear=True),
        patch("flight_helpers.run") as run,
    ):
        run.side_effect = lambda *args, **kwargs: (
            results / "promptfoo-agent-new.json"
        ).write_text(json.dumps(report), encoding="utf-8")
        summary = run_agent_evaluation("node", tmp_path)
    run.assert_called_once_with(
        ["node", "evals/run-agent-evaluation.cjs"], tmp_path, allowed, timeout_seconds=2_000
    )
    assert summary["successes"] == 1
    assert summary["report"].endswith("promptfoo-agent-new.json")
