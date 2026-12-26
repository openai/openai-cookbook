"""Exercise the documented commands without microphones, credentials, or network access."""

import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from delivery import credit_grade, runner
from interview_app.live import run_interview
from voice.webrtc import run as run_store

ROOT = Path(__file__).resolve().parents[1]


def cli(module, *args, cwd):
    env = {**os.environ, "PYTHONPATH": str(ROOT)}
    env.pop("OPENAI_API_KEY", None)
    return subprocess.run(
        [sys.executable, "-m", module, *args],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )


def test_scripted_replacement(tmp_path):
    result = cli("delivery.runner", "--reference", "--out", "sample", cwd=tmp_path)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["pass"] is True
    trace = json.loads((tmp_path / "sample/reference.json").read_text())
    assert trace["effects"] == [{"kind": "replacement", "ref": "REPL-LAMP-1"}]
    assert any(e.get("result", {}).get("replacement_id") == "RP001" for e in trace["events"])


@pytest.mark.parametrize("module", ["delivery_voice", "interview_app"])
def test_describe_is_offline(module, tmp_path):
    result = cli(module, "--describe", cwd=tmp_path)
    assert result.returncode == 0, result.stderr
    data = json.loads(result.stdout)
    session = data["session"]
    assert session["model"] == "gpt-live-1.2"
    assert session["store"] is False
    assert session["delegation"]["type"] == "client"
    if module == "delivery_voice":
        assert data["backend_model"] == "gpt-6.1-terra"
        assert len(data["tools"]) == 5
    else:
        assert session["triggers"][0]["type"] == "decisions"
    assert not list(tmp_path.iterdir())


def test_credit_reviewer_uses_current_model():
    assert credit_grade.request("Example offer")["model"] == "gpt-6.2-sol"


@pytest.mark.parametrize("args", [[], ["--liv"], ["--reference", "--live"]])
def test_text_requests_need_explicit_permission(args):
    with pytest.raises(SystemExit) as failure:
        runner.parse_args([*args, "--out", "unused"])
    assert failure.value.code == 2


@pytest.mark.parametrize("module", ["delivery_voice", "interview_app"])
@pytest.mark.parametrize("duration", ["0", "nan", "inf"])
def test_bad_duration_stops_before_opening_a_call(module, duration, tmp_path):
    result = cli(module, "--input-wav", "absent.wav", "--duration", duration, cwd=tmp_path)
    assert result.returncode == 2 and "positive" in result.stderr
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("duration", [0, float("nan"), float("inf")])
def test_call_boundary_rejects_unbounded_duration(tmp_path, duration):
    out = tmp_path / "call"
    with pytest.raises(ValueError, match="duration"):
        asyncio.run(run_interview(None, out, api_key="test", duration=duration))
    with pytest.raises(ValueError, match="duration"):
        asyncio.run(
            run_store(
                out,
                api_key="test",
                duration=duration,
                audio_source=None,
                adapter_factory=None,
                stop=None,
                on_ready=None,
            )
        )
    assert not out.exists()


@pytest.mark.parametrize("ids", [["invalid/name"], ["same", "SAME"], ["missing", None]])
def test_invalid_or_duplicate_case_names_stop_before_calls(tmp_path, ids):
    cases = tmp_path / "cases.json"
    cases.write_text(json.dumps([{"id": name} for name in ids]))
    result = cli("delivery.runner", "--live", "--cases", cases, "--out", "demo", cwd=tmp_path)
    assert result.returncode == 2 and "case IDs" in result.stderr
    assert not (tmp_path / "demo").exists()


def test_duplicate_models_cannot_share_a_result(tmp_path):
    model = runner.DEFAULT_BACKEND_MODEL
    result = cli(
        "delivery.runner", "--live", "--models", model, model, "--out", "demo", cwd=tmp_path
    )
    assert result.returncode == 2 and "each model once" in result.stderr
    assert not list(tmp_path.iterdir())
