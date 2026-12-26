"""Exercise the host checks without a sandbox, network or model."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

from evals import validate_output_root
from src.run_migration_agent import (
    DEFAULT_MIGRATION_TASKS,
    MigrationCampaignResult,
    MigrationResult,
    MigrationTask,
    MigrationTaskSummary,
    append_audit_event,
    run_migration_campaign,
    summarize_task_result,
    write_campaign_summary,
    write_host_artifacts,
)

TEST = "python -m unittest discover -s tests -t ."


def write_bundle(
    root: Path, task: MigrationTask, package: str, module: str
) -> MigrationTaskSummary:
    out = root / task.name
    edits = {
        f"{package}/client.py": (
            "-    completion = client.chat.completions.create(\n"
            "+    completion = client.responses.create(\n"
            "@@\n-    return completion.choices[0].message.content\n"
            "+    return completion.output_text"
        ),
        f"{package}/{module}.py": "-        messages=[\n+        input_items=[",
        "tests/test_client.py": "-class FakeChatCompletions:\n+class FakeResponses:",
        f"tests/test_{module}.py": "-from unittest import TestCase\n+from unittest import TestCase  # migrated",
    }
    updates = "".join(
        f"*** Update File: repo/{file}\n@@\n{diff}\n" for file, diff in edits.items()
    )
    result = MigrationResult(
        baseline_test_command=TEST,
        baseline_test_result="passed",
        check_command=f"python -m compileall -q {package} tests",
        check_result="passed",
        final_test_command=TEST,
        final_test_result="passed",
        changed_files=[f"repo/{file}" for file in edits],
        migration_report="Responses migration and test results.",
        migration_patch=f"*** Begin Patch\n{updates}*** End Patch",
    )
    write_host_artifacts(out, result)
    append_audit_event(
        out / "migration_audit.jsonl", {"event": "host_artifacts_written"}
    )
    return summarize_task_result(task=task, output_dir=out, result=result)


@pytest.fixture
def campaign(tmp_path: Path) -> Path:
    summary = write_bundle(
        tmp_path, DEFAULT_MIGRATION_TASKS[0], "customer_support_bot", "replies"
    )
    write_campaign_summary(tmp_path, MigrationCampaignResult(task_summaries=[summary]))
    return tmp_path


def test_check_both_services(tmp_path: Path) -> None:
    support, cases = DEFAULT_MIGRATION_TASKS
    summaries = [
        write_bundle(tmp_path, support, "customer_support_bot", "replies"),
        write_bundle(tmp_path, cases, "case_summary_service", "summaries"),
    ]
    write_campaign_summary(tmp_path, MigrationCampaignResult(task_summaries=summaries))
    validate_output_root(tmp_path)
    validate_output_root(tmp_path / cases.name)


def test_check_batch_and_individual_bundle(campaign: Path) -> None:
    validate_output_root(campaign)
    validate_output_root(campaign / "support_reply_service")


@pytest.mark.parametrize("newline", ["\n", "\r\n", "\r"])
def test_end_of_file_update_survives_writing(campaign: Path, newline: str) -> None:
    out = campaign / "support_reply_service"
    record = json.loads((out / "migration_result.json").read_text(encoding="utf-8"))
    patch = record["migration_patch"].replace(
        "+    return completion.output_text\n",
        "+    return completion.output_text\n*** End of File\n",
    )
    record["migration_patch"] = patch.replace("\n", newline)
    record["migration_report"] = f"Responses migration{newline}Tests passed."
    write_host_artifacts(out, MigrationResult.model_validate(record))
    assert "*** End of File" in (out / "migration.patch").read_text(encoding="utf-8")
    validate_output_root(campaign)


@pytest.mark.parametrize(
    "field", ["baseline_test_result", "check_result", "final_test_result"]
)
@pytest.mark.parametrize(
    "value",
    [
        "not OK",
        "did not pass",
        "0 passed, 2 failed",
        "broken",
        "failed",
        "not_run",
        None,
    ],
)
def test_only_an_explicit_pass_counts(
    campaign: Path, field: str, value: str | None
) -> None:
    out = campaign / "support_reply_service"
    path = out / "migration_result.json"
    record = json.loads(path.read_text(encoding="utf-8"))
    record[field] = value
    path.write_text(json.dumps(record), encoding="utf-8")
    with pytest.raises(ValueError, match="explicit pass"):
        validate_output_root(out)


def test_wrong_command(campaign: Path) -> None:
    out = campaign / "support_reply_service"
    path = out / "migration_result.json"
    record = json.loads(path.read_text(encoding="utf-8"))
    record["check_command"] = "echo compileall"
    path.write_text(json.dumps(record), encoding="utf-8")
    with pytest.raises(ValueError, match="command"):
        validate_output_root(out)


def test_patch_must_match_the_result(campaign: Path) -> None:
    path = campaign / "support_reply_service/migration.patch"
    path.write_text(path.read_text(encoding="utf-8") + "stale copy", encoding="utf-8")
    with pytest.raises(ValueError):
        validate_output_root(campaign)


@pytest.mark.parametrize(
    "before,after",
    [
        (
            "*** Update File: repo/tests/test_client.py",
            "*** Update File: ../test_client.py",
        ),
        ("-class FakeChatCompletions:", "-class NoSuchClient:"),
        ("+class FakeResponses:", "+class FakeResponses:\n"),
        ("\n+class FakeResponses:", "\u2028+class FakeResponses:"),
        (
            "\n+    return completion.output_text",
            "\f+    return completion.output_text",
        ),
        ("-class FakeChatCompletions:", "*** End of File\n-class FakeChatCompletions:"),
        ("+    return completion.output_text", "+    return completion.text"),
    ],
)
def test_invalid_edits(campaign: Path, before: str, after: str) -> None:
    out = campaign / "support_reply_service"
    path = out / "migration.patch"
    path.write_text(
        path.read_text(encoding="utf-8").replace(before, after), encoding="utf-8"
    )
    result = out / "migration_result.json"
    record = json.loads(result.read_text(encoding="utf-8"))
    record["migration_patch"] = path.read_text(encoding="utf-8")
    result.write_text(json.dumps(record), encoding="utf-8")
    with pytest.raises(ValueError):
        validate_output_root(out)


@pytest.mark.parametrize(
    "change", ["duplicate", "redirect", "patch_path", "stale", "wrong_service"]
)
def test_inconsistent_summary(campaign: Path, change: str) -> None:
    path = campaign / "batch_summary.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    task = data["task_summaries"][0]
    if change == "duplicate":
        data["task_summaries"].append(task)
    elif change == "redirect":
        task["output_dir"] = str(campaign.parent / task["task_name"])
    elif change == "patch_path":
        task["patch_path"] = str(campaign / "other.patch")
    elif change == "stale":
        task["final_test_result"] = "failed"
    else:
        task["task_name"] = "case_summary_service"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError):
        validate_output_root(campaign)


def test_unlisted_service_directory(campaign: Path) -> None:
    (campaign / "case_summary_service").mkdir()
    with pytest.raises(ValueError, match="missing"):
        validate_output_root(campaign)


@pytest.mark.parametrize(
    "filename,key,bad",
    [
        ("migration_result.json", "check_result", "failed"),
        ("batch_summary.json", "final_test_result", "not_run"),
        ("migration_audit.jsonl", "event", "tool_called"),
    ],
)
def test_conflicting_fields(campaign: Path, filename: str, key: str, bad: str) -> None:
    root = (
        campaign
        if filename == "batch_summary.json"
        else campaign / "support_reply_service"
    )
    artifact = root / filename
    original = artifact.read_text(encoding="utf-8")
    field = json.dumps(key) + ":"
    assert original.count(field) == 1
    artifact.write_text(
        original.replace(field, f"{field}{json.dumps(bad)},{field}"), encoding="utf-8"
    )
    with pytest.raises(ValueError, match="Duplicate"):
        validate_output_root(campaign)


def test_incomplete_audit(campaign: Path) -> None:
    log = campaign / "support_reply_service/migration_audit.jsonl"
    append_audit_event(log, {"event": "tool_called"})
    with pytest.raises(ValueError, match="finish writing"):
        validate_output_root(campaign)


@pytest.mark.parametrize("duplicate", [True, False])
def test_reject_repeated_tasks_and_stale_outputs_before_launch(
    tmp_path: Path, duplicate: bool
) -> None:
    tasks = list(DEFAULT_MIGRATION_TASKS)
    if duplicate:
        tasks.append(tasks[0])
    else:
        (tmp_path / tasks[1].name).mkdir()
    with (
        patch(
            "src.run_migration_agent.run_migration_task", new_callable=AsyncMock
        ) as launch,
        pytest.raises(ValueError),
    ):
        asyncio.run(
            run_migration_campaign(
                tasks=tasks,
                backend="docker",
                model="unused",
                prompt="unused",
                docker_image="unused",
                output_root=tmp_path,
                enable_hosted_tracing=False,
            )
        )
    launch.assert_not_awaited()
