"""An isolated SQLite applicant tracking system. One connection owns one interview."""

from __future__ import annotations

from contextlib import closing, contextmanager
import json
from pathlib import Path
from shutil import copyfile
import sqlite3
from tempfile import TemporaryDirectory

from .script import CHOICES, QUESTIONS, summary

INTERVIEW_QUERY = "SELECT day, shift, status, revision FROM interview WHERE id=1"
PENDING_QUERY = "SELECT field, choice, quote, source_event_id FROM pending_conditions ORDER BY rowid"


class InvalidInterview(ValueError):
    """The saved state cannot be used to start an interview."""


@contextmanager
def _saved_path(path):
    """Keep SQLite from creating WAL sidecars beside an offline database."""
    if not path.is_file():
        raise InvalidInterview
    with path.open("rb") as file:
        # SQLite stores the write and read format versions at offsets 18 and 19.
        header = file.read(20)

    wal = Path(f"{path}-wal")
    wal_mode = header.startswith(b"SQLite format 3\0") and header[18:20] == b"\x02\x02"
    if wal_mode and wal.exists() and not wal.is_file():
        raise InvalidInterview
    if not wal_mode or (wal.is_file() and Path(f"{path}-shm").is_file()):
        # Let SQLite coordinate the read with any live writer.
        yield path
        return

    # Even mode=ro may create a WAL or rebuild its shared-memory index. Preserve
    # committed changes in a copied log and reject a copy that raced a writer.
    def versions():
        return path.stat().st_mtime_ns, wal.stat().st_mtime_ns if wal.exists() else None

    with TemporaryDirectory() as directory:
        before = versions()
        copy = Path(directory).resolve() / "interview.sqlite"
        copyfile(path, copy)
        if wal.exists():
            copyfile(wal, f"{copy}-wal")
        if versions() != before:
            raise InvalidInterview
        yield copy


class ATS:
    def __init__(self, path=":memory:", *, day="", shift="", fault=None):
        if (day and day not in CHOICES["day"]) or (shift and shift not in CHOICES["shift"]):
            raise ValueError("Unexpected initial availability")
        self.db = sqlite3.connect(path)
        self.fault = fault
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS interview (
                id INTEGER PRIMARY KEY CHECK(id = 1), day TEXT, shift TEXT,
                status TEXT, revision INTEGER);
            CREATE TABLE IF NOT EXISTS operations (
                operation_id TEXT PRIMARY KEY, name TEXT, arguments TEXT, result TEXT);
            CREATE TABLE IF NOT EXISTS retrieved (field TEXT PRIMARY KEY);
            CREATE TABLE IF NOT EXISTS pending_conditions (
                field TEXT PRIMARY KEY, choice TEXT, quote TEXT, source_event_id TEXT);
        """)
        with self.db:
            self.db.execute(
                "INSERT OR IGNORE INTO interview VALUES(1, ?, ?, 'active', 0)", (day, shift)
            )
            for field, value in self.snapshot()["answers"].items():
                if value:
                    self.db.execute("INSERT OR IGNORE INTO retrieved VALUES(?)", (field,))

    def load_for_description(self, path):
        """Load just the opening state into a fresh in-memory ATS."""
        with (
            _saved_path(path.resolve()) as saved,
            closing(sqlite3.connect(saved.as_uri() + "?mode=ro", uri=True, timeout=1)) as source,
        ):
            # A read transaction takes a consistent snapshot and honors the lock
            # timeout. Connection.backup() would retry a busy database indefinitely.
            source.execute("BEGIN")
            tables = source.execute("SELECT name FROM sqlite_schema WHERE type='table'")
            required = {"interview", "operations", "retrieved", "pending_conditions"}
            if not required.issubset(name for (name,) in tables):
                raise InvalidInterview
            row = source.execute(INTERVIEW_QUERY).fetchone()
            pending = source.execute(PENDING_QUERY).fetchmany(len(CHOICES) + 1)

        if row is None or len(pending) > len(CHOICES):
            raise InvalidInterview
        day, shift, status, revision = row
        if (
            day not in ("", *CHOICES["day"])
            or shift not in ("", *CHOICES["shift"])
            or status not in ("active", "completed", "cancelled")
            or (status == "completed" and not (day and shift))
            or not isinstance(revision, int)
            or revision < 0
        ):
            raise InvalidInterview

        with self.db:
            self.db.execute(
                "UPDATE interview SET day=?, shift=?, status=?, revision=? WHERE id=1", row
            )
            for field, choice, quote, event_id in pending:
                if (
                    field not in CHOICES
                    or (choice is not None and choice not in CHOICES[field])
                    or not isinstance(quote, str)
                    or not isinstance(event_id, str)
                ):
                    raise InvalidInterview
                self.db.execute(
                    "INSERT INTO pending_conditions VALUES(?, ?, ?, ?)",
                    (field, choice, quote, event_id),
                )

    def snapshot(self):
        day, shift, status, revision = self.db.execute(INTERVIEW_QUERY).fetchone()
        return {
            "answers": {"day": day, "shift": shift},
            "status": status,
            "revision": revision,
            "completed": status == "completed",
            "cancelled": status == "cancelled",
        }

    def close(self):
        self.db.close()

    def retrieved_fields(self):
        return {row[0] for row in self.db.execute("SELECT field FROM retrieved")}

    def pending_conditions(self):
        """Application-held qualifications, separate from the ATS answer values."""
        rows = self.db.execute(PENDING_QUERY)
        return {
            field: {"choice": choice, "quote": quote, "source_event_id": source}
            for field, choice, quote, source in rows
        }

    def hold_condition(self, field, choice, quote, scope):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            state = self.snapshot()
            if (
                state["status"] != "active"
                or state["revision"] != scope["revision"]
                or field not in self.retrieved_fields()
            ):
                return False
            self.db.execute(
                "INSERT OR REPLACE INTO pending_conditions VALUES(?, ?, ?, ?)",
                (field, choice, quote, scope["source_event_id"]),
            )
            return True

    def _fault(self, name, phase, args, key):
        return bool(self.fault and self.fault(name, phase, args, self.snapshot(), key))

    def execute(self, name, args, *, operation_id, expected_revision, resolves_condition=None):
        """Look up a saved action by ID if its confirmation did not arrive."""
        if not operation_id or not isinstance(args, dict):
            raise ValueError("An operation ID and arguments object are required")
        if self._fault(name, "before", args, operation_id):
            return {"status": "unavailable", "operation_id": operation_id}
        encoded = json.dumps(args, sort_keys=True, separators=(",", ":"))
        with self.db:
            # Take the SQLite writer lock before checking revision and idempotency.
            self.db.execute("BEGIN IMMEDIATE")
            if name == "get_operation":
                row = self.db.execute(
                    "SELECT result FROM operations WHERE operation_id=?",
                    (args.get("operation_id"),),
                ).fetchone()
                return {
                    "status": "ok" if row else "unknown",
                    "receipt": json.loads(row[0]) if row else None,
                }
            prior = self.db.execute(
                "SELECT name, arguments, result FROM operations WHERE operation_id=?",
                (operation_id,),
            ).fetchone()
            if prior:
                if prior[:2] != (name, encoded):
                    return {"status": "rejected", "reason": "operation_id_conflict"}
                return {**json.loads(prior[2]), "replayed": True}
            current = self.snapshot()
            if current["revision"] != expected_revision:
                return {"status": "stale", "operation_id": operation_id}
            result = self._execute(name, args, current, resolves_condition)
            result.update(operation_id=operation_id, state=self.snapshot())
            self.db.execute(
                "INSERT INTO operations VALUES(?, ?, ?, ?)",
                (operation_id, name, encoded, json.dumps(result)),
            )
        if self._fault(name, "after", args, operation_id):
            return {"status": "unknown", "operation_id": operation_id}
        return result

    def _execute(self, name, args, current, resolves_condition):
        answers = current["answers"]
        if name == "get_next_question" and not args:
            if current["status"] != "active":
                return {"status": "ok", "step": current["status"]}
            field = next((key for key, value in answers.items() if not value), "summary")
            if field in CHOICES:
                self.db.execute("INSERT OR IGNORE INTO retrieved VALUES(?)", (field,))
                return {
                    "status": "ok",
                    "step": field,
                    "question": QUESTIONS[field],
                    "choices": list(CHOICES[field]),
                }
            text = summary(answers["day"], answers["shift"])
            return {"status": "ok", "step": "summary", "question": text}
        if current["status"] != "active":
            return {"status": "rejected", "reason": "interview_closed"}
        if name == "record_answer" and set(args) == {"question_id", "value"}:
            field, value = args["question_id"], args["value"]
            if (
                field not in CHOICES
                or value not in CHOICES[field]
                or not self.db.execute("SELECT 1 FROM retrieved WHERE field=?", (field,)).fetchone()
            ):
                return {"status": "rejected", "reason": "invalid_or_unretrieved_answer"}
            pending = self.pending_conditions().get(field)
            if pending:
                if pending["source_event_id"] != resolves_condition:
                    return {"status": "rejected", "reason": "unresolved_condition"}
                self.db.execute("DELETE FROM pending_conditions WHERE field=?", (field,))
            if answers[field] == value:
                return {"status": "ok", "changed": False}
            # Column names come from the fixed CHOICES dictionary above.
            self.db.execute(
                f"UPDATE interview SET {field}=?, revision=revision+1 WHERE id=1", (value,)
            )
        elif (
            name == "complete_interview"
            and args == answers
            and all(answers.values())
            and not self.pending_conditions()
        ):
            self.db.execute(
                "UPDATE interview SET status='completed', revision=revision+1 WHERE id=1"
            )
        elif name == "cancel_interview" and not args:
            self.db.execute(
                "UPDATE interview SET status='cancelled', revision=revision+1 WHERE id=1"
            )
        else:
            return {"status": "rejected", "reason": "invalid_operation"}
        return {"status": "ok", "changed": True}
