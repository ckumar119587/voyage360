import io
import json
import os
import sqlite3
import unittest
from contextlib import closing, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from src import alerts


def exception(record, domain, kind, *fields):
    return dict(record_id=record, domain=domain, type=kind, changed_fields=list(fields))


SIX = [
    exception("FIN-000001", "financial", "MISSING_ON_SHIP"),
    exception("FIN-000002", "financial", "FIELD_MISMATCH", "payload.amount_minor"),
    exception("KYC-000003", "kyc", "FIELD_MISMATCH", "payload.photo_hash"),
    exception("VYG-0001", "voyage", "FIELD_MISMATCH", "payload.status"),
    exception("GST-000004", "guest", "STALE_SHIP", "version", "payload.boarding_status"),
    exception("GST-EXTRA-DEMO", "guest", "UNEXPECTED_ON_SHIP"),
]


class AlertTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.source = Path(temp.name) / "source #1.db"
        self.dest = Path(temp.name) / "alerts.db"
        with closing(sqlite3.connect(self.source)) as db:
            db.execute("""CREATE TABLE outbox (message_id TEXT PRIMARY KEY, message_type TEXT,
                status TEXT, updated_at TEXT, created_at TEXT, result TEXT)""")

    def put(self, mid="message-1", items=SIX, status="ACKED", kind="RECONCILIATION_REQUEST"):
        result = dict(snapshot_id="snapshot-" + mid, exceptions=items, exception_count=len(items))
        self.insert(mid, json.dumps(result), status, kind)

    def insert(self, mid, raw, status="ACKED", kind="RECONCILIATION_REQUEST"):
        stamp = "2026-12-01T00:00:00+00:00"
        with closing(sqlite3.connect(self.source)) as db, db:
            db.execute("INSERT INTO outbox VALUES (?,?,?,?,?,?)", (mid, kind, status, stamp, stamp, raw))

    def action(self, command):
        return alerts.run(command, self.source, self.dest)

    def test_six_alerts(self):
        self.put()
        self.action("generate")
        rows = self.action("list")
        self.assertEqual({r["record_id"]: r["severity"] for r in rows},
                         {e["record_id"]: ("HIGH" if e["domain"] == "guest" else "CRITICAL") for e in SIX})
        for r in rows:
            self.assertEqual(r["recommended_action"], alerts.ACTIONS[r["domain"]])
            self.assertEqual(r["source_message_id"], "message-1")
            self.assertEqual(r["snapshot_id"], "snapshot-message-1")
            self.assertEqual(r["source_result_timestamp"], "2026-12-01T00:00:00+00:00")
            self.assertEqual(r["status"], "OPEN")
            self.assertTrue(r["alert_created_at"] and r["alert_title"] and r["description"])

    def test_precedence_and_fallback(self):
        rules = alerts.load_rules()
        classify = lambda domain, kind, fields: alerts.severity_for(rules, domain, kind, fields)
        self.assertEqual(classify("financial", "MISSING_ON_SHIP", []), "CRITICAL")
        self.assertEqual(classify("kyc", "MISSING_ON_SHIP", []), "HIGH")
        self.assertEqual(classify("kyc", "FIELD_MISMATCH", ["payload.document_status"]), "MEDIUM")
        self.assertEqual(classify("voyage", "FIELD_MISMATCH", ["payload.departure_at"]), "MEDIUM")
        self.assertEqual(classify("guest", "SHIP_AHEAD", ["version"]), "MEDIUM")

    def test_duplicate_replay_preserves_original_rows(self):
        self.put()
        self.action("generate")
        original = self.action("list")
        report = self.action("generate")
        self.assertEqual(report["duplicate_alerts_skipped"], 6)
        self.assertEqual(report["newly_generated_alerts"], 0)
        self.assertEqual(self.action("list"), original)

    def test_history_and_summary(self):
        self.put("first")
        self.put("second")
        for status in ("PENDING", "PROCESSING", "FAILED"):
            self.put(status, status=status)
        self.put("other", kind="UNRELATED")
        result = self.action("generate")
        self.assertEqual(result, self.action("summary"))
        self.assertEqual(result["newly_generated_alerts"], 12)
        self.assertEqual(result["total_alerts"], result["open_alerts"])
        self.assertEqual(result["severity_counts"], {"CRITICAL": 8, "HIGH": 4})
        self.assertEqual(result["domain_counts"], {"financial": 4, "kyc": 2, "voyage": 2, "guest": 4})
        self.assertEqual(result["exception_type_counts"],
                         {"MISSING_ON_SHIP": 2, "FIELD_MISMATCH": 6, "STALE_SHIP": 2, "UNEXPECTED_ON_SHIP": 2})
        self.assertEqual(len({r["alert_id"] for r in self.action("list")}), 12)

    def test_clean_selective_result_preserves_open_history(self):
        self.assertEqual(self.action("generate")["total_alerts"], 0)
        self.put("clean", [])
        self.assertEqual(self.action("generate")["open_alerts"], 0)
        self.put("failure", SIX[:1])
        self.action("generate")
        self.put("later", [])
        result = self.action("generate")
        self.assertEqual(result["open_alerts"], 1)
        self.assertEqual(result["newly_generated_alerts"], 0)

    def test_invalid_results_are_isolated_and_sanitized(self):
        marker = "private-value-never-echo"
        self.insert("broken-json", marker)
        self.put("partial", [SIX[0], exception("test", "guest", "FIELD_MISMATCH", marker)])
        self.put("valid", SIX[:1])
        out = io.StringIO()
        with patch.dict(os.environ, OUTBOX_DB_PATH=str(self.source), ALERT_DB_PATH=str(self.dest)), redirect_stdout(out):
            self.assertEqual(alerts.main(["generate"]), 2)
        result = json.loads(out.getvalue())
        self.assertEqual(result["invalid_results_skipped"], 2)
        self.assertEqual(result["newly_generated_alerts"], 1)
        self.assertNotIn(marker, out.getvalue())
        self.assertNotIn(marker.encode(), self.dest.read_bytes())

    def test_raw_values_excluded(self):
        markers = ["synthetic-password", "synthetic-photo", "synthetic-amount", "synthetic-HMAC", "synthetic-doc"]
        self.put(items=[dict(SIX[2], payload=markers, details=markers, credentials=markers)])
        self.action("generate")
        self.assertEqual(self.action("list")[0]["changed_fields"], ["payload.photo_hash"])
        for marker in markers:
            self.assertNotIn(marker.encode(), self.dest.read_bytes())

    def test_source_bytes_unchanged_and_overlap_rejected(self):
        self.put()
        original = self.source.read_bytes()
        for action in ("generate", "summary", "list"):
            self.action(action)
            with self.assertRaises(ValueError):
                alerts.run(action, self.source, self.source)
        self.assertEqual(self.source.read_bytes(), original)

    def test_missing_source_is_not_created(self):
        missing = self.source.with_name("absent.db")
        with self.assertRaises(sqlite3.OperationalError):
            alerts.run("generate", missing, self.dest)
        self.assertFalse(missing.exists())
