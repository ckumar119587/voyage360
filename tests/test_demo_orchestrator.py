import json
import tempfile
import threading
import time
import unittest
from contextlib import closing
from pathlib import Path
import sqlite3
from unittest.mock import patch

from src import demo_orchestrator as demo
from src import demo_scenarios as scenarios


def completed(lab, rid):
    deadline = time.monotonic() + 15
    while lab.status()["active"]:
        if time.monotonic() > deadline:
            raise AssertionError("Simulation timed out")
        time.sleep(0.01)
    return lab.get(rid)


class SimulationTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.lab = demo.Laboratory(self.root / "lab")

    def execute(self, name):
        result = completed(self.lab, self.lab.start(name, 32))
        self.assertEqual(result["state"], "COMPLETED")
        return result

    def test_healthy(self):
        run = self.execute("HEALTHY_BASELINE")
        self.assertEqual(run["comparison"]["matched_records"], 32)
        self.assertEqual(run["alerts"], [])
        self.assertEqual(run["comparison"]["exceptions"], [])
        self.assertNotIn("source_change_injection", run["timestamps"])
        self.assertEqual(run["sla"]["assessment"], "NOT_APPLICABLE")

    def test_financial(self):
        run = self.execute("FINANCIAL_FAILURE")
        self.assertEqual(run["severity_counts"], {"CRITICAL": 2})
        self.assertEqual(run["comparison"]["exception_counts"], {"FIELD_MISMATCH": 1, "MISSING_ON_SHIP": 1})

    def test_kyc(self):
        run = self.execute("KYC_MISMATCH")
        self.assertEqual(run["severity_counts"], {"CRITICAL": 1})
        self.assertEqual(run["alerts"][0]["changed_fields"], ["payload.photo_hash"])

    def test_multiple_and_durable_ack(self):
        run = self.execute("MULTIPLE_FAILURES")
        observed = {(e["record_id"], e["type"]) for e in run["comparison"]["exceptions"]}
        self.assertEqual(observed, {("FIN-000001", "MISSING_ON_SHIP"), ("FIN-000002", "FIELD_MISMATCH"),
                                    ("GST-EXTRA-DEMO", "UNEXPECTED_ON_SHIP"), ("GST-000004", "STALE_SHIP"),
                                    ("KYC-000003", "FIELD_MISMATCH"), ("VYG-0001", "FIELD_MISMATCH")})
        self.assertEqual(run["severity_counts"], {"HIGH": 2, "CRITICAL": 4})
        directory = self.lab.root / run["run_id"]
        with closing(sqlite3.connect(directory / "queue.db")) as db:
            status, attempts, result = db.execute("SELECT status, attempts, result FROM outbox").fetchone()
        self.assertEqual((status, attempts), ("ACKED", 1))
        self.assertEqual(json.loads(result), run["comparison"])
        with closing(sqlite3.connect(directory / "alerts.db")) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM alerts").fetchone()[0], 6)
        self.assertEqual(json.loads((directory / "evidence.json").read_text()), run)
        timings = run["timings_seconds"]
        self.assertGreaterEqual(timings["end_to_end"], timings["source_change_to_alert"])
        self.assertGreaterEqual(timings["source_change_to_alert"], timings["alert_generation"] + timings["reconciliation"])
        self.assertEqual(list(run["timestamps"]), ["baseline_initialized", "source_change_injection",
                         "reconciliation_start", "reconciliation_completion", "durable_acknowledgment",
                         "alert_generation_start", "alert_persistence_completion"])
        self.assertEqual(run["events"][-1]["stage"], "COMPLETED")

    def test_invalid_input_and_boundaries(self):
        for name, size in [("FULL_CONSTRAINED_RECONCILIATION", 32), ("OTHER", 32), ("KYC_MISMATCH", True),
                           ("KYC_MISMATCH", 31)]:
            with self.assertRaises(ValueError):
                self.lab.start(name, size)
        self.assertEqual([demo.assessment(i)["assessment"] for i in (180, 300, 301)],
                         ["WITHIN_180_SECONDS", "WITHIN_300_SECONDS", "OVER_300_SECONDS"])

    def test_busy_reset_and_failure(self):
        entered, release = threading.Event(), threading.Event()
        def fail(size):
            entered.set()
            release.wait(timeout=5)
            raise ValueError("private-test-marker")
        with patch.object(scenarios, "baseline", side_effect=fail):
            rid = self.lab.start("HEALTHY_BASELINE", 32)
            try:
                self.assertTrue(entered.wait(2))
                with self.assertRaises(demo.Busy):
                    self.lab.start("KYC_MISMATCH", 32)
                with self.assertRaises(demo.Busy):
                    self.lab.reset()
            finally:
                release.set()
            result = completed(self.lab, rid)
        self.assertEqual(result["state"], "FAILED")
        self.assertNotIn("private-test-marker", json.dumps(result))
        self.assertEqual(self.lab.reset()["state"], "READY")
        self.assertEqual(self.lab.get(rid), result)

    def test_historical_isolation(self):
        historical = self.root / "historical"
        historical.mkdir()
        files = {k: str(historical / k) for k in ("OUTBOX_DB_PATH", "ALERT_DB_PATH",
                                                  "RECONCILIATION_REPORT_PATH", "BENCHMARK_REPORT_PATH")}
        for path in files.values():
            Path(path).write_bytes(b"historical sentinel")
        with patch.dict("os.environ", files):
            with self.assertRaises(ValueError):
                demo.Laboratory(historical).start("KYC_MISMATCH", 32)
            a = self.execute("MULTIPLE_FAILURES")
            self.lab.reset()
            b = self.execute("HEALTHY_BASELINE")
            self.assertNotEqual(a["run_id"], b["run_id"])
        self.assertTrue(all(Path(p).read_bytes() == b"historical sentinel" for p in files.values()))

