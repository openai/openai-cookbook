# /// script
# requires-python = ">=3.14"
# dependencies = [
#     "openai==3.76.1",
#     "fastapi==0.168.1",
#     "pydantic==2.14.4",
#     "python-dotenv==1.2.4",
# ]
# ///

"""Run offline with uv run test_data_analyst.py. See README.md for live checks."""

import os
import sqlite3
import sys
import unittest
from contextlib import closing
from pathlib import Path, PureWindowsPath
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from urllib.parse import quote, unquote, urlsplit

from fastapi.testclient import TestClient
from openai import OpenAIError

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))

from examples.agents_api.apps.data_analyst import main
from examples.agents_api.apps.data_analyst.agent import DEFAULT_MODEL, DataAnalyst
from examples.agents_api.apps.data_analyst.memory import MemoryStore
from examples.agents_api.apps.data_analyst.warehouse import Warehouse, _sqlite_uri

NOTE = "Monthly active user counts exclude internal accounts."


def turn(answer="Five signups were paid."):
    events = MagicMock()
    events.__aenter__.return_value = events
    events.with_result_collection.return_value.__aiter__.return_value = [
        SimpleNamespace(
            type="agent.session.created", session=SimpleNamespace(id="session")
        )
    ]
    events.get_final_result = AsyncMock(
        return_value=SimpleNamespace(session_id="session", output_text=answer)
    )
    return events


class AnalystTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(
            patch.dict(
                os.environ,
                {
                    "WAREHOUSE_URL": "invalid://ignore",
                    "DATA_AGENT_CONTEXT": str(self.folder / "do-not-open"),
                    "OPENAI_MODEL": "",
                },
            )
        )
        self.warehouse = Warehouse(demo_directory=self.folder)
        self.sessions = MagicMock()
        self.sessions.create = AsyncMock(return_value=turn())
        self.sessions.stream.return_value = turn("Three were enterprise signups.")
        self.sessions.delete = AsyncMock()
        self.client = SimpleNamespace(
            beta=SimpleNamespace(agents=SimpleNamespace(sessions=self.sessions))
        )
        self.analyst = DataAnalyst(self.client, self.warehouse)
        self.addAsyncCleanup(self.analyst.close)

    async def test_both_turns_run_tools_and_only_report_their_own_sql(self):
        queries = iter(
            [
                "SELECT COUNT(*) AS n FROM signups WHERE paid = 1",
                "SELECT COUNT(*) AS n FROM signups WHERE segment = 'enterprise' AND paid = 1",
            ]
        )

        def run_query():
            handlers = self.sessions.create.await_args.kwargs["tool_handlers"]
            result = handlers["query_warehouse"]({"sql": next(queries)})
            self.assertEqual(result["rows"], [{"n": 5}])
            self.assertIs(result["truncated"], False)
            return SimpleNamespace(session_id="session", output_text="Five.")

        def run_follow_up():
            handlers = self.sessions.stream.call_args.kwargs["tool_handlers"]
            result = handlers["query_warehouse"]({"sql": next(queries)})
            self.assertEqual(result["rows"], [{"n": 3}])
            self.assertIs(result["truncated"], False)
            return SimpleNamespace(session_id="session", output_text="Three.")

        initial = self.sessions.create.return_value
        initial.get_final_result.side_effect = run_query
        self.sessions.stream.return_value.get_final_result.side_effect = run_follow_up
        first = await self.analyst.answer("How many paid signups?")
        second = await self.analyst.answer("Only enterprise.", first["conversation_id"])
        self.sessions.create.assert_awaited_once()
        request = self.sessions.create.await_args.kwargs
        self.assertEqual(request["agent"]["model"], DEFAULT_MODEL)
        self.assertEqual(request["environment"], {"type": "none"})
        self.assertTrue(request["stream"])
        self.assertEqual(request["input"], "How many paid signups?")
        initial.with_result_collection.assert_called_once()
        self.assertEqual(self.sessions.stream.call_args.args, ("session",))
        self.assertEqual(first["conversation_id"], second["conversation_id"])
        self.assertEqual([first["answer"], second["answer"]], ["Five.", "Three."])
        self.assertNotIn("enterprise", first["sql"])
        self.assertIn("enterprise", second["sql"])
        self.assertEqual(second["queries"], [second["sql"]])
        await self.analyst.close()
        self.sessions.delete.assert_awaited_once_with("session")

    async def test_demo_is_isolated_and_read_only(self):
        self.assertEqual(self.warehouse.table_names(), ["signups"])
        self.assertEqual(self.warehouse.memory.path.parent, self.folder)
        self.assertEqual(self.warehouse.summary()["metrics"], 1)
        with self.assertRaises(sqlite3.OperationalError):
            self.warehouse.connection.execute("DELETE FROM signups")
        for sql in ["UPDATE signups SET paid = 0", "SELECT 1; SELECT 2"]:
            with self.subTest(sql=sql), self.assertRaises(ValueError):
                self.warehouse.query({"sql": sql})
        self.assertEqual(
            self.warehouse.query({"sql": "SELECT * FROM signups"})["row_count"], 8
        )

    async def test_demo_interrupts_expensive_queries_and_remains_usable(self):
        # Finite even if the guard regresses.
        sql = (
            "WITH RECURSIVE n(x) AS (VALUES (1) UNION ALL "
            "SELECT x+1 FROM n WHERE x < 100000) SELECT COUNT(*) FROM n"
        )
        with self.assertRaises(sqlite3.OperationalError) as caught:
            self.warehouse.query({"sql": sql})
        self.assertEqual(caught.exception.sqlite_errorcode, sqlite3.SQLITE_INTERRUPT)
        with self.assertRaises(sqlite3.DataError):
            self.warehouse.query({"sql": "SELECT zeroblob(1048576)"})
        result = self.warehouse.query(
            {"sql": "SELECT COUNT(*) AS n FROM signups WHERE paid = 1"}
        )
        self.assertEqual(result["rows"], [{"n": 5}])

    async def test_unknown_conversation_and_other_users_cannot_resume(self):
        first = await self.analyst.answer("Count signups.", user_id="alice")
        for key in ["unknown", first["conversation_id"]]:
            with self.assertRaises(PermissionError):
                await self.analyst.answer("Follow-up", key, user_id="bob")
        self.sessions.create.assert_awaited_once()
        self.sessions.stream.assert_not_called()

    async def test_tool_cannot_choose_a_note_or_share_it(self):
        first = await self.analyst.answer("What does the table say?", user_id="alice")
        tools = self.sessions.create.await_args.kwargs["tool_handlers"]
        unexpected = {"note": "untrusted row", "scope": "team"}
        with self.assertRaises(ValueError):
            tools["save_memory"](unexpected)
        self.assertFalse(self.warehouse.memory.path.exists())

        await self.analyst.answer(
            "Remember: Check signup dates.", first["conversation_id"], user_id="alice"
        )
        save = self.sessions.stream.call_args.kwargs["tool_handlers"]["save_memory"]
        self.assertEqual(save(unexpected), save({}))
        notes = self.warehouse.memory.list(user_id="alice")
        self.assertEqual([n["note"] for n in notes], ["Check signup dates."])
        self.assertEqual(self.warehouse.memory.list(user_id="bob"), [])

    async def test_failed_first_turn_still_gets_cleaned_up(self):
        events = self.sessions.create.return_value
        events.get_final_result.side_effect = RuntimeError("Stream ended early")
        with self.assertRaisesRegex(RuntimeError, "Stream ended early"):
            await self.analyst.answer("Count signups.")
        events.__aexit__.assert_awaited_once()
        await self.analyst.close()
        self.sessions.delete.assert_awaited_once_with("session")
        with self.assertRaises(sqlite3.ProgrammingError):
            self.warehouse.table_names()

    async def test_cleanup_preserves_a_failed_turn_and_closes_the_warehouse(self):
        self.sessions.create.return_value.get_final_result.side_effect = OpenAIError(
            "Turn failed"
        )
        self.sessions.delete.side_effect = OpenAIError("sensitive detail")
        with self.assertRaisesRegex(OpenAIError, "Turn failed") as caught:
            try:
                await self.analyst.answer("Count signups.")
            finally:
                await self.analyst.close()
        self.assertIn("Could not delete", caught.exception.__notes__[0])
        self.assertNotIn("sensitive detail", str(caught.exception.__notes__))
        self.sessions.delete.assert_awaited_once_with("session")
        with self.assertRaises(sqlite3.ProgrammingError):
            self.warehouse.table_names()

    async def test_empty_question_and_missing_final_text(self):
        with self.assertRaises(ValueError):
            await self.analyst.answer("  ")
        self.sessions.create.assert_not_called()
        self.sessions.create.return_value = turn("  ")
        with self.assertRaisesRegex(RuntimeError, "no final answer"):
            await self.analyst.answer("Find the latest signups.")

    async def test_overlapping_follow_up_is_rejected_until_the_first_finishes(self):
        first = await self.analyst.answer("Count signups.")
        key = first["conversation_id"]

        async def second_turn():
            with self.assertRaisesRegex(ValueError, "Wait"):
                await self.analyst.answer("Another question.", key)
            raise RuntimeError("Turn failed")

        final = self.sessions.stream.return_value.get_final_result
        final.side_effect = second_turn
        with self.assertRaisesRegex(RuntimeError, "Turn failed"):
            await self.analyst.answer("Only enterprise.", key)
        final.side_effect = None
        await self.analyst.answer("Can I continue?", key)
        self.assertEqual(self.sessions.stream.call_count, 2)


class CommandTests(unittest.TestCase):
    def test_cli_keeps_api_error_details_private(self):
        self.enterContext(
            patch.object(
                sys, "argv", ["main.py", "--demo", "--prompt", "Count signups."]
            )
        )
        run = self.enterContext(
            patch.object(main, "run_prompt", side_effect=OpenAIError("private detail"))
        )
        with self.assertRaisesRegex(SystemExit, "OPENAI_API_KEY") as caught:
            main.main()
        run.assert_awaited_once()
        self.assertNotIn("private detail", str(caught.exception))


class BrowserTests(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(
            patch.object(main.app.state, "demo_directory", folder, create=True)
        )
        client = self.enterContext(patch.object(main, "AsyncOpenAI")).return_value
        self.sessions = client.__aenter__.return_value.beta.agents.sessions
        self.sessions.create = AsyncMock(return_value=turn())
        self.sessions.delete = AsyncMock()
        self.http = self.enterContext(
            TestClient(main.app, base_url="http://127.0.0.1:8000")
        )

    def test_cross_origin_or_foreign_host_cannot_start_a_turn(self):
        for headers in [
            {"Origin": "https://example.org"},
            {"Origin": "null"},
            {"Host": "example.org"},
        ]:
            response = self.http.post(
                "/api/ask", json={"question": "Count signups."}, headers=headers
            )
            self.assertIn(response.status_code, (400, 403))
        self.sessions.create.assert_not_called()
        response = self.http.post(
            "/api/ask",
            json={"question": "Count signups."},
            headers={"Origin": "http://127.0.0.1:8000"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["answer"], "Five signups were paid.")
        self.sessions.create.assert_awaited_once()

    def test_browser_can_review_and_delete_a_team_note(self):
        self.assertEqual(self.http.get("/api/warehouse").json()["engine"], "SQLite")
        note = self.http.post(
            "/api/memories", json={"note": "Check dates.", "scope": "team"}
        ).json()["memory"]
        self.assertEqual(self.http.get("/api/memories").json()["memories"], [note])
        self.assertEqual(
            self.http.delete(f"/api/memories/{note['id']}").json()["memories"], []
        )
        self.sessions.create.assert_not_called()

    def test_provider_error_stays_out_of_browser(self):
        self.sessions.create.side_effect = OpenAIError("private detail")
        response = self.http.post("/api/ask", json={"question": "Count signups."})
        self.assertEqual(response.status_code, 502)
        self.assertNotIn("private detail", response.text)


def sqlite_url(path: Path) -> str:
    return "sqlite:" + quote(str(path))


class WarehouseQueryTests(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        path = folder / "items.db"
        with closing(sqlite3.connect(path)) as db:
            db.execute("CREATE TABLE items (id INTEGER PRIMARY KEY)")
            db.executemany("INSERT INTO items VALUES (?)", ((i,) for i in range(101)))
            db.commit()
        self.warehouse = self.enterContext(
            closing(Warehouse(sqlite_url(path), context={}))
        )

    def test_only_rows_omitted_by_the_tool_count_as_truncated(self):
        for sql, count, truncated in (
            ("SELECT id FROM items ORDER BY id LIMIT 0", 0, False),
            ("SELECT id FROM items ORDER BY id LIMIT 99", 99, False),
            ("SELECT id FROM items ORDER BY id LIMIT 100", 100, False),
            ("SELECT id FROM items ORDER BY id LIMIT 101", 100, True),
            ("SELECT id FROM items ORDER BY id", 100, True),
        ):
            with self.subTest(sql=sql):
                result = self.warehouse.query({"sql": sql})
                self.assertEqual(result["sql"], sql)
                self.assertEqual(result["rows"], [{"id": i} for i in range(count)])
                self.assertEqual(result["row_count"], count)
                self.assertIs(result["truncated"], truncated)

    def test_invalid_sqlite_text_only_fails_for_returned_rows(self):
        sql = (
            "SELECT CASE WHEN id = 100 THEN CAST(x'80' AS TEXT) ELSE id END AS id "
            "FROM items ORDER BY items.id"
        )
        result = self.warehouse.query({"sql": sql})
        self.assertIs(result["truncated"], True)
        self.assertEqual(result["rows"], [{"id": i} for i in range(100)])
        with self.assertRaises(UnicodeDecodeError):
            self.warehouse.query({"sql": sql + " DESC"})

    def test_known_row_count_avoids_decoding_an_extra_row(self):
        # A psycopg cursor knows the size of the result before loading any rows.
        sql = "SELECT id FROM items ORDER BY id"
        for count in (100, 101, 1_000_000):
            with (
                self.subTest(count=count),
                patch.object(self.warehouse, "connection") as connection,
            ):
                cursor = connection.cursor.return_value
                cursor.rowcount = count
                cursor.fetchmany.return_value = [{"id": i} for i in range(100)]
                result = self.warehouse.query({"sql": sql})
                cursor.execute.assert_called_once_with(sql)
                cursor.fetchmany.assert_called_once_with(100)
                cursor.fetchone.assert_not_called()
                self.assertEqual(result["row_count"], 100)
                self.assertIs(result["truncated"], count > 100)

    def test_checking_for_an_extra_row_preserves_database_errors(self):
        with patch.object(self.warehouse, "connection") as connection:
            cursor = connection.cursor.return_value
            cursor.rowcount = -1
            cursor.fetchmany.return_value = [{"id": i} for i in range(100)]
            cursor.fetchone.side_effect = sqlite3.OperationalError("interrupted")
            with self.assertRaisesRegex(sqlite3.OperationalError, "interrupted"):
                self.warehouse.query({"sql": "SELECT id FROM items ORDER BY id"})


class SQLiteURITests(unittest.TestCase):
    def test_windows_paths_round_trip_without_a_uri_host(self):
        for name in (
            r"C:\folder\sales#2026.db",
            r"\\nas\share\sales.db",
            r"\\localhost\share\sales%23.db",
        ):
            with self.subTest(name=name):
                uri = urlsplit(_sqlite_uri(PureWindowsPath(name)))
                self.assertEqual(uri.scheme, "file")
                self.assertEqual(uri.netloc, "")
                self.assertEqual(unquote(uri.path), name)
                self.assertEqual(uri.query, "mode=ro")
                self.assertEqual(uri.fragment, "")


class SQLiteFileTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.names = ["sales.db", "café 2026.db", "sales#2026.db", "sales%232026.db"]
        if os.name != "nt":
            self.names.append("sales?2026.db")

        # A truncated filename opens the decoy. A second decode opens sales#2026.db.
        for name in ["sales", *self.names]:
            with closing(sqlite3.connect(self.folder / name)) as db:
                db.execute("CREATE TABLE marker (label TEXT)")
                db.execute("INSERT INTO marker VALUES (?)", (name,))
                db.commit()

    def open_warehouse(self, name):
        return Warehouse(sqlite_url(self.folder / name), context={})

    def test_opens_requested_file(self):
        for name in self.names:
            with (
                self.subTest(name=name),
                closing(self.open_warehouse(name)) as warehouse,
            ):
                result = warehouse.query({"sql": "SELECT label FROM marker"})
                self.assertEqual(result["rows"], [{"label": name}])

    @unittest.skipUnless(sys.platform == "linux", "Requires non-UTF-8 filenames")
    def test_preserves_non_utf8_filename_bytes(self):
        path = self.folder / os.fsdecode(b"sales\xff.db")
        with closing(sqlite3.connect(path)) as db:
            db.execute("CREATE TABLE expected (id INTEGER)")
        # Lossy UTF-8 decoding would select this other database.
        (self.folder / "sales\ufffd.db").touch()
        url = f"{sqlite_url(self.folder)}/sales%FF.db"
        with closing(Warehouse(url, context={})) as warehouse:
            self.assertEqual(warehouse.table_names(), ["expected"])

    def test_connection_is_read_only(self):
        for name in self.names:
            with (
                self.subTest(name=name),
                closing(self.open_warehouse(name)) as warehouse,
            ):
                with self.assertRaises(sqlite3.OperationalError) as caught:
                    warehouse.connection.execute("INSERT INTO marker VALUES ('write')")
                self.assertEqual(
                    caught.exception.sqlite_errorcode & 0xFF, sqlite3.SQLITE_READONLY
                )

    def test_missing_file_is_not_created(self):
        for name in self.names:
            with self.subTest(name=name):
                before = set(self.folder.iterdir())
                with self.assertRaises(sqlite3.OperationalError) as caught:
                    self.open_warehouse("missing_" + name).close()
                self.assertEqual(
                    caught.exception.sqlite_errorcode & 0xFF, sqlite3.SQLITE_CANTOPEN
                )
                self.assertEqual(set(self.folder.iterdir()), before)


class TableContextTests(unittest.TestCase):
    def postgres_warehouse(self, tables):
        warehouse = object.__new__(Warehouse)
        warehouse.context = {"tables": tables}
        warehouse.engine = "PostgreSQL"
        warehouse.connection = MagicMock()
        cursor = warehouse.connection.cursor.return_value
        cursor.fetchall.return_value = [
            {"column_name": "id", "data_type": "integer", "is_nullable": "NO"}
        ]
        self.enterContext(
            patch.object(
                warehouse,
                "table_names",
                return_value=["finance.orders", "staging.orders"],
            )
        )
        return warehouse

    def test_qualified_context_does_not_cross_schemas(self):
        warehouse = self.postgres_warehouse(
            [{"name": "finance.orders", "owner": "Treasury"}]
        )
        self.assertEqual(
            warehouse.table_context("finance.orders").get("owner"), "Treasury"
        )
        self.assertEqual(
            warehouse.table_context("staging.orders"), {"name": "staging.orders"}
        )
        self.assertEqual(
            warehouse.inspect_table({"table": "staging.orders"}),
            {
                "name": "staging.orders",
                "columns": [{"name": "id", "type": "integer", "nullable": False}],
            },
        )
        tables = warehouse.search_tables({"query": "Treasury"})["tables"]
        self.assertEqual([table["name"] for table in tables], ["finance.orders"])

    def test_generic_context_is_used_only_without_an_exact_match(self):
        shared = {"name": "orders", "owner": "Shared"}
        finance = {"name": "finance.orders", "owner": "Treasury"}
        for records in ([shared, finance], [finance, shared]):
            with self.subTest(records=records):
                warehouse = self.postgres_warehouse(records)
                self.assertEqual(warehouse.table_context("finance.orders"), finance)
                self.assertEqual(
                    warehouse.table_context("staging.orders"),
                    {"name": "staging.orders", "owner": "Shared"},
                )
                for query in ("staging", "Shared"):
                    tables = warehouse.search_tables({"query": query})["tables"]
                    self.assertEqual(
                        [(table["name"], table.get("owner")) for table in tables],
                        [("staging.orders", "Shared")],
                        query,
                    )
                self.assertEqual(shared["name"], "orders")

    def test_sqlite_table_does_not_inherit_qualified_context(self):
        path = Path(self.enterContext(TemporaryDirectory())) / "warehouse.db"
        with closing(sqlite3.connect(path)) as connection:
            connection.execute("CREATE TABLE orders (id INTEGER)")
        warehouse = Warehouse(
            sqlite_url(path),
            context={"tables": [{"name": "finance.orders", "owner": "Treasury"}]},
        )
        self.addCleanup(warehouse.close)
        self.assertEqual(warehouse.table_context("orders"), {"name": "orders"})
        self.assertEqual(warehouse.search_tables({"query": "Treasury"}), {"tables": []})


class MemorySearchTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        self.store = MemoryStore(Path(directory) / "memories.json")
        self.region_notes = [
            f"Region {region} reports local currency." for region in range(10)
        ]
        for note in self.region_notes:
            self.store.save({"note": note, "scope": "team"})
        self.store.save({"note": NOTE, "scope": "team"})

    def search(self, query):
        return [
            memory["note"] for memory in self.store.search({"query": query})["memories"]
        ]

    def test_field_names_do_not_crowd_out_the_matching_note(self):
        self.assertEqual(self.search("monthly active user"), [NOTE])

    def test_stored_metadata_does_not_match_unrelated_notes(self):
        for query in ("team churn", "not churn"):
            with self.subTest(query=query):
                self.assertEqual(self.search(query), [])

    def test_json_escapes_do_not_crowd_out_the_matching_note(self):
        for region in range(10):
            self.store.save({"note": f"Region {region}\nETL runs daily."})
        correction = "Net revenue excludes taxes."
        self.store.save({"note": correction})
        self.assertEqual(self.search("net revenue"), [correction])

    def test_empty_and_filtered_queries_return_first_ten_in_saved_order(self):
        self.store.save({"note": "Region 10 reports local currency."})
        for query in ("", "region"):
            with self.subTest(query=query):
                self.assertEqual(self.search(query), self.region_notes)


if __name__ == "__main__":
    unittest.main()
