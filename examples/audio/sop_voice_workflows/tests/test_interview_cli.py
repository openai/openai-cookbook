"""Exercise the interview CLI without installed voice packages."""

from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys

import pytest

from interview_app.script import CANCELLED, COMPLETED, QUESTIONS, pending_question
from interview_app.store import ATS


def run_cli(*args, api_key=None):
    env = {
        name: os.environ[name] for name in ("PATH", "SYSTEMROOT") if name in os.environ
    }
    if api_key is not None:
        env["OPENAI_API_KEY"] = api_key
    # Skip site-packages even when pytest runs in the full development environment.
    return subprocess.run(
        [sys.executable, "-B", "-S", "-m", "interview_app", *args],
        cwd=Path(__file__).resolve().parents[1],
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
    )


def describe(database):
    return run_cli("--describe", "--database", database)


def test_help_without_voice_packages():
    result = run_cli("--help")
    assert result.returncode == 0, result.stderr
    assert "--describe" in result.stdout


def test_describe_without_voice_packages_or_key(tmp_path):
    output = tmp_path / "run"
    result = run_cli("--describe", "--output", output)

    assert result.returncode == 0, result.stderr
    assert not result.stderr
    assert not output.exists()
    payload = json.loads(result.stdout)
    assert payload["type"] == "session.start"
    session = payload["session"]
    assert session["instructions"].endswith(QUESTIONS["day"])
    questions = session["triggers"][0]["decisions"]["questions"]
    assert [question["name"] for question in questions] == [
        "needs_backend_v1",
        "condition_v1",
    ]


@pytest.mark.parametrize("existing", [False, True])
def test_missing_aiohttp_leaves_database_and_output_untouched(tmp_path, existing):
    database = tmp_path / "availability.sqlite"
    if existing:
        with closing(sqlite3.connect(database)) as connection:
            connection.execute("CREATE TABLE other_data (value TEXT)")
    before = database.read_bytes() if existing else None
    output = tmp_path / "run"

    result = run_cli(
        "--mic", "--database", database, "--output", output, api_key="test"
    )

    assert not output.exists()
    assert (database.read_bytes() if database.exists() else None) == before
    assert result.returncode == 2
    assert not result.stdout
    assert "aiohttp" in result.stderr and "uv sync --locked" in result.stderr
    assert "Traceback" not in result.stderr


def assert_invalid_database(database):
    before = database.read_bytes() if database.exists() else None

    result = describe(database)

    assert not result.stdout
    assert result.returncode == 2
    assert "Choose an existing SQLite interview created by this example" in result.stderr
    assert "Traceback" not in result.stderr
    assert (database.read_bytes() if database.exists() else None) == before


@pytest.mark.parametrize("kind", ["missing", "unrelated", "not_sqlite"])
def test_describe_explains_an_unusable_interview_database(tmp_path, kind):
    database = tmp_path / "availability.sqlite"
    if kind == "unrelated":
        with closing(sqlite3.connect(database)) as connection:
            connection.execute("CREATE TABLE other_data (value TEXT)")
    elif kind == "not_sqlite":
        database.write_text("Not an SQLite database.")
    assert_invalid_database(database)


@pytest.mark.parametrize(
    "statement",
    [
        "DELETE FROM interview",
        "UPDATE interview SET status='paused'",
        "UPDATE interview SET status='completed'",
        "UPDATE interview SET revision=x'01'",
        "UPDATE interview SET revision=-1",
        "UPDATE interview SET day='Sunday'",
        "UPDATE interview SET shift=NULL",
        "DROP TABLE operations",
        "INSERT INTO pending_conditions VALUES(NULL, NULL, '', 'event')",
        "INSERT INTO pending_conditions VALUES('day', 'Sunday', '', 'event')",
    ],
)
def test_describe_rejects_invalid_saved_progress(tmp_path, statement):
    database = tmp_path / "availability.sqlite"
    with closing(ATS(database)) as store, store.db:
        store.db.execute(statement)
    assert_invalid_database(database)


def test_describe_reports_a_locked_database(tmp_path):
    database = tmp_path / "availability.sqlite"
    with closing(ATS(database)) as store:
        store.db.execute("BEGIN EXCLUSIVE")
        result = describe(database)

    assert result.returncode == 2
    assert not result.stdout
    assert "locked" in result.stderr
    assert "Traceback" not in result.stderr


@pytest.mark.parametrize("journal", ["DELETE", "WAL"])
def test_describe_resumes_saved_progress_without_changing_the_database(tmp_path, journal):
    database = tmp_path / "availability #1.sqlite"
    with closing(ATS(database, day="Tuesday")) as store:
        store.db.execute(f"PRAGMA journal_mode={journal}")
    before = database.read_bytes()
    files = set(tmp_path.iterdir())

    result = describe(database)

    assert result.returncode == 0, result.stderr
    assert not result.stderr
    payload = json.loads(result.stdout)
    assert payload["session"]["instructions"].endswith(QUESTIONS["shift"])
    assert database.read_bytes() == before
    assert set(tmp_path.iterdir()) == files


@pytest.mark.parametrize("offline_copy", [False, True])
def test_describe_sees_committed_answers_in_the_write_ahead_log(tmp_path, offline_copy):
    database = tmp_path / "availability.sqlite"
    with closing(ATS(database)) as store:
        store.db.execute("PRAGMA journal_mode=WAL")
        with store.db:
            store.db.execute("UPDATE interview SET day='Tuesday', revision=1")
        if offline_copy:
            # A copied database and its log have no shared-memory index.
            copy = tmp_path / "copy.sqlite"
            copy.write_bytes(database.read_bytes())
            Path(f"{copy}-wal").write_bytes(Path(f"{database}-wal").read_bytes())
            database = copy
        files = set(tmp_path.iterdir())
        result = describe(database)
        assert set(tmp_path.iterdir()) == files

    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["session"]["instructions"].endswith(QUESTIONS["shift"])


@pytest.mark.parametrize(
    "status, expected", [("completed", COMPLETED), ("cancelled", CANCELLED)]
)
def test_describe_preserves_closed_interviews(tmp_path, status, expected):
    database = tmp_path / "availability.sqlite"
    with closing(ATS(database, day="Tuesday", shift="morning")) as store, store.db:
        store.db.execute("UPDATE interview SET status=?", (status,))

    result = describe(database)

    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["session"]["instructions"].endswith(expected)


def test_describe_preserves_the_latest_pending_condition(tmp_path):
    database = tmp_path / "availability.sqlite"
    scope = {"revision": 0, "source_event_id": "event"}
    with closing(ATS(database, day="Tuesday", shift="morning")) as store:
        store.hold_condition("shift", "afternoon", "if I get a ride", scope)
        store.hold_condition("day", "Monday", "if I can get childcare", scope)

    result = describe(database)

    assert result.returncode == 0, result.stderr
    expected = pending_question("day", "Monday", "if I can get childcare")
    assert json.loads(result.stdout)["session"]["instructions"].endswith(expected)
