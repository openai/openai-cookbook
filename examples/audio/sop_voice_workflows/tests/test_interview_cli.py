"""Exercise the availability interview's offline command with SQLite fixtures."""

from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys

import pytest

from interview_app.script import QUESTIONS
from interview_app.store import ATS


def describe(database):
    env = os.environ.copy()
    env.pop("OPENAI_API_KEY", None)
    return subprocess.run(
        [sys.executable, "-m", "interview_app", "--describe", "--database", str(database)],
        cwd=Path(__file__).resolve().parents[1],
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
    )


@pytest.mark.parametrize("kind", ["missing", "unrelated", "not_sqlite"])
def test_describe_explains_an_unusable_interview_database(tmp_path, kind):
    database = tmp_path / "availability.sqlite"
    if kind == "unrelated":
        with closing(sqlite3.connect(database)) as connection:
            connection.execute("CREATE TABLE other_data (value TEXT)")
    elif kind == "not_sqlite":
        database.write_text("Not an SQLite database.")
    before = database.read_bytes() if database.exists() else None

    result = describe(database)

    assert not result.stdout
    assert result.returncode == 2
    assert "Choose an existing SQLite interview created by this example" in result.stderr
    assert "Traceback" not in result.stderr
    assert (database.read_bytes() if database.exists() else None) == before


def test_describe_resumes_saved_progress_without_changing_the_database(tmp_path):
    database = tmp_path / "availability #1.sqlite"
    with closing(ATS(database, day="Tuesday")):
        pass
    before = database.read_bytes()

    result = describe(database)

    assert result.returncode == 0, result.stderr
    assert not result.stderr
    payload = json.loads(result.stdout)
    assert payload["session"]["instructions"].endswith(QUESTIONS["shift"])
    assert database.read_bytes() == before
