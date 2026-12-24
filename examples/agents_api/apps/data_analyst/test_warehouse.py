"""Regression tests for the data analyst's query result limit."""

import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from examples.agents_api.apps.data_analyst.warehouse import MAX_ROWS, Warehouse


class WarehouseQueryTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        path = Path(directory.name) / "warehouse.db"
        with closing(sqlite3.connect(path)) as connection, connection:
            connection.execute("CREATE TABLE items (id INTEGER PRIMARY KEY)")
            connection.executemany(
                "INSERT INTO items VALUES (?)", ((i,) for i in range(MAX_ROWS + 1))
            )
        self.warehouse = Warehouse(f"sqlite://{path.as_posix()}", context={})
        self.addCleanup(self.warehouse.close)

    def test_query_reports_only_rows_omitted_by_the_warehouse(self):
        for limit in (0, MAX_ROWS - 1, MAX_ROWS, MAX_ROWS + 1):
            with self.subTest(limit=limit):
                sql = f"SELECT id FROM items ORDER BY id LIMIT {limit}"
                result = self.warehouse.query({"sql": sql})
                expected_count = min(limit, MAX_ROWS)
                self.assertEqual(result["sql"], sql)
                self.assertEqual(result["row_count"], expected_count)
                self.assertEqual(
                    result["rows"], [{"id": i} for i in range(expected_count)]
                )
                self.assertIs(result["truncated"], limit > MAX_ROWS)
