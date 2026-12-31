"""Offline checks for the optional adapter. No credentials, network or PostgreSQL needed."""

from datetime import date, timedelta
from io import BytesIO
from pathlib import Path
import sqlite3
import unittest
from unittest.mock import Mock, patch

import lambda_function as adapter
from make_sample import REFERENCE, records
from renewals import analyse


def fake_sql(statement):
    # SQLite uses ? parameters, has no named schema here, and lacks OR REPLACE VIEW.
    return (statement.replace("renewal.", "").replace("%s", "?")
            .replace("CREATE OR REPLACE VIEW", "CREATE VIEW"))


class OfflineCursor(sqlite3.Cursor):
    """Model date differences using day ordinals, preserving the SQL CASE expressions."""

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

    def execute(self, sql, params=()):
        bindings = tuple(p.toordinal() if isinstance(p, date) else p for p in params)
        return super().execute(fake_sql(sql), bindings)

    def executemany(self, sql, rows):
        def convert(row):
            day, cid, supplier, owner, renewal, *other = row
            return (day.toordinal(), cid, supplier, owner,
                    date.fromisoformat(renewal).toordinal(), *other)
        return super().executemany(fake_sql(sql), map(convert, rows))


class OfflineDatabase(sqlite3.Connection):
    def cursor(self):
        return super().cursor(factory=OfflineCursor)


class SourceTests(unittest.TestCase):
    def setUp(self):
        self.event = dict(bucket="example", key="portfolio.pdf",
                          as_of=REFERENCE.isoformat(), expected_count=24)
        self.env = dict(SNAPSHOT_BUCKET="example", SNAPSHOT_KEY="portfolio.pdf")
        self.store = Mock()

    def test_source_and_date(self):
        self.assertEqual(adapter.validate_request(self.event, self.env), REFERENCE)
        for override in (dict(bucket="other"), dict(key="other"), dict(as_of="2026-02-29"),
                         dict(expected_count=0), dict(expected_count=True), dict(extra="unexpected")):
            with self.assertRaises(ValueError):
                adapter.validate_request({**self.event, **override}, self.env)

    def test_complete_pdf(self):
        stream = BytesIO(b"%PDF-1.7")
        self.store.get_object.return_value = {"Body": stream}
        parse = Mock(return_value=list(records()))
        self.assertEqual(len(adapter.extract(self.event, self.store, parse)), 24)
        parse.assert_called_once_with(b"%PDF-1.7")
        self.store.get_object.assert_called_once_with(Bucket="example", Key="portfolio.pdf")
        self.assertTrue(stream.closed)

    def test_reject_incomplete_imports(self):
        rows = list(records())
        for body, size, parsed in [(b"bad", 3, rows), (b"%PDF-", adapter.MAX_BYTES+1, rows),
                                   (b"%PDF-", 5, rows[:-1]), (b"%PDF-", 5, [rows[0]]*24)]:
            stream = BytesIO(body)
            self.store.get_object.return_value = {"Body": stream, "ContentLength": size}
            with self.assertRaises(ValueError):
                adapter.extract(self.event, self.store, lambda data: parsed)
            self.assertTrue(stream.closed)


@unittest.skipIf(sqlite3.sqlite_version_info < (3, 35), "SQLite 3.35+ needed for RETURNING")
class SnapshotTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:", factory=OfflineDatabase)
        self.addCleanup(self.db.close)
        self.db.execute("PRAGMA foreign_keys = ON")
        ddl = Path(__file__).with_name("postgres.sql").read_text(encoding="utf-8")
        self.db.executescript(fake_sql(ddl.replace("CREATE SCHEMA IF NOT EXISTS renewal;", "")))
        self.rows = list(records())

    def load(self, day=REFERENCE):
        return adapter.save_snapshot(lambda: self.db, day, self.rows)

    def test_original_sample_and_idempotent_replay(self):
        self.assertEqual(self.load()["drafts_created"], 16)
        self.rows.reverse()
        self.assertEqual(self.load()["result"], "unchanged")
        totals = self.db.execute("SELECT * FROM summary").fetchone()
        self.assertEqual(totals[1:], (24, 16, 457200, 8, 252000, 2))
        self.assertEqual(self.db.execute("SELECT count(*) FROM review_queue").fetchone()[0], 16)

    def test_handler_with_stubbed_dependencies(self):
        sdk = Mock()
        sdk.client.return_value.get_object.return_value = {"Body": BytesIO(b"%PDF-1.7")}
        event = dict(bucket="example", key="portfolio.pdf",
                     as_of=REFERENCE.isoformat(), expected_count=24)
        with patch.dict("sys.modules", {"boto3": sdk}), \
             patch.dict("os.environ", SNAPSHOT_BUCKET="example", SNAPSHOT_KEY="portfolio.pdf"), \
             patch.object(adapter, "parse_pdf", return_value=self.rows), \
             patch.object(adapter, "connect_rds", return_value=self.db):
            result = adapter.lambda_handler(event, None)
        self.assertEqual(result["drafts_created"], 16)
        sdk.client.assert_called_once_with("s3")

    def test_sql_agrees_with_python_across_dates(self):
        for offset in (-90, -7, 0, 1, 42, 169):
            day = REFERENCE + timedelta(days=offset)
            self.load(day)
            actual = self.db.execute("""
                SELECT contract_id, notice_date, days_to_renewal, bucket, priority
                FROM analysis WHERE as_of = ? ORDER BY notice_date, contract_id
            """, (day.toordinal(),)).fetchall()
            expected = [(r["contract_id"], date.fromisoformat(r["notice_date"]).toordinal(),
                         r["days_to_renewal"], r["bucket"], r["priority"])
                        for r in analyse(self.rows, day)]
            self.assertEqual(actual, expected)

    def test_window_and_notice_boundaries(self):
        self.load()
        windows = dict(self.db.execute("SELECT days_to_renewal, bucket FROM analysis WHERE status = 'Open'"))
        for offset, label in [(-1, "Overdue"), (0, "0-30"), (30, "0-30"), (31, "31-60"),
                              (60, "31-60"), (61, "61-90"), (90, "61-90"), (91, "Later")]:
            self.assertEqual(windows[offset], label)
        notices = dict(self.db.execute(
            "SELECT notice_date - as_of, priority FROM analysis WHERE in_window"))
        for days, label in [(0, "Today"), (7, "Next 7 days"), (8, "Upcoming")]:
            self.assertEqual(notices[days], label)

    def test_next_day_and_retired_records(self):
        self.load()
        self.rows[1]["status"] = "Renewed"
        result = self.load(REFERENCE + timedelta(days=1))
        # Days 31 and 61 enter new windows and day 91 enters the 90-day pipeline.
        self.assertEqual(result["drafts_created"], 3)
        self.assertEqual(self.db.execute("SELECT count(*) FROM reminder_drafts").fetchone()[0], 19)
        self.assertEqual(self.db.execute("SELECT count(*) FROM review_queue").fetchone()[0], 15)
        self.assertEqual(self.db.execute("SELECT count(*) FROM summary").fetchone()[0], 2)

    def test_conflict_and_rollback(self):
        self.load()
        self.rows[0]["annual_gbp"] += 1
        with self.assertRaises(ValueError):
            self.load()
        self.rows[-1]["annual_gbp"] = -1
        with self.assertRaises(sqlite3.IntegrityError):
            self.load(REFERENCE + timedelta(days=1))
        for table, n in [("snapshots", 1), ("contracts", 24), ("reminder_drafts", 16)]:
            self.assertEqual(self.db.execute("SELECT count(*) FROM " + table).fetchone()[0], n)


if __name__ == "__main__":
    unittest.main()
