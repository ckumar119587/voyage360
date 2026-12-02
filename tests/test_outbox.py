import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from src.outbox import connect


class MigrationTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "legacy.db"
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("""CREATE TABLE outbox (
                message_id TEXT PRIMARY KEY, message_type TEXT, payload TEXT,
                status TEXT, attempts INTEGER, created_at TEXT, updated_at TEXT,
                last_error TEXT, result TEXT)""")
            for status in ("PENDING", "PROCESSING", "ACKED", "FAILED"):
                db.execute("INSERT INTO outbox VALUES (?,?,?,?,?,?,?,?,?)",
                           (status, "RECONCILIATION_REQUEST", '{"record_ids":["test"]}',
                            status, 2, "original-created", "original-updated",
                            None, '{"matched_records":1}' if status == "ACKED" else None))
            self.original = db.execute("SELECT * FROM outbox ORDER BY message_id").fetchall()

    def test_preserve_all_statuses_and_acked_result(self):
        with closing(connect(self.path)) as db:
            rows = db.execute("SELECT * FROM outbox ORDER BY message_id").fetchall()
            self.assertEqual([tuple(row)[:9] for row in rows], self.original)
            self.assertEqual(rows[0].keys()[9:], ["claim_token", "lease_expires_at", "next_attempt_at"])
            self.assertTrue(all(tuple(row)[9:] == (None, None, None) for row in rows))

    def test_repeat_migration_preserves_new_state(self):
        with closing(connect(self.path)) as db, db:
            db.execute("UPDATE outbox SET claim_token='owner', lease_expires_at=123 WHERE status='PROCESSING'")
            before = db.execute("SELECT * FROM outbox ORDER BY message_id").fetchall()
        with closing(connect(self.path)) as db:
            self.assertEqual(before, db.execute("SELECT * FROM outbox ORDER BY message_id").fetchall())
