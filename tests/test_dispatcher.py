import io
import json
import os
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.error import HTTPError

from src import dispatcher as d
from src.outbox import connect, enqueue


class QueueTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "queue.db"
        self.db = connect(self.path)
        self.addCleanup(self.db.close)
        self.now = 1000
        self.clock = lambda: self.now
        self.policy = d.Policy(lease_seconds=12)

    def put(self, ids=None):
        return enqueue(self.db, {"record_ids": ["test"] if ids is None else ids})

    def claim(self):
        return d.claim_message(self.db, self.policy, self.clock)

    def run_one(self):
        return d.dispatch_once(self.db, self.policy, self.clock)["status"]

    def row(self, mid):
        return self.db.execute("SELECT * FROM outbox WHERE message_id=?", (mid,)).fetchone()

    def test_ack_and_never_reprocess(self):
        mid = self.put()
        response = io.BytesIO(b"{}")
        response.headers = {"X-Snapshot-ID": "test-snapshot"}
        with patch.dict(os.environ, RECONCILIATION_HMAC_KEY="01" * 32), patch(
            "urllib.request.urlopen", return_value=response
        ) as http, patch.object(d, "read_postgresql", return_value={}):
            self.assertEqual(self.run_one(), "ACKED")
            self.assertEqual(self.run_one(), "IDLE")
            http.assert_called_once()
        self.assertEqual(json.loads(self.row(mid)["result"])["absent_on_both"], ["test"])

    def test_crash_after_claim(self):
        mid = self.put()
        first = self.claim()
        self.now += 11
        self.assertIsNone(self.claim())
        self.now += 1
        with closing(connect(self.path)) as fresh:
            second = d.claim_message(fresh, self.policy, self.clock)
        self.assertEqual(second["message_id"], mid)
        self.assertEqual(second["attempts"], 2)
        self.assertNotEqual(first["claim_token"], second["claim_token"])

    def test_crash_before_ack_fences_stale_result(self):
        mid = self.put()
        first = self.claim()
        with patch.object(d, "execute_reconciliation", return_value={"old": True}):
            result = d.compare_with_lease(self.db, first, ["test"], self.policy, self.clock)
        self.now += 12
        for status in ("ACKED", "PENDING", "FAILED"):
            with self.assertRaises(d.LostClaim):
                d.finish(self.db, first, self.clock, status, result=result)
        second = self.claim()
        with self.assertRaises(d.LostClaim):
            d.finish(self.db, first, self.clock, "ACKED", result=result)
        d.finish(self.db, second, self.clock, "ACKED", result={"new": True})
        with self.assertRaises(d.LostClaim):
            d.finish(self.db, first, self.clock, "ACKED", result=result)
        self.assertEqual(json.loads(self.row(mid)["result"]), {"new": True})

    def test_concurrent_claim(self):
        self.put()
        start = threading.Barrier(2)
        def race():
            with closing(connect(self.path)) as db:
                start.wait(timeout=5)
                return d.claim_message(db, self.policy, self.clock)
        with ThreadPoolExecutor(2) as pool:
            contenders = [pool.submit(race) for _ in range(2)]
            self.assertEqual(sum(f.result() is not None for f in contenders), 1)

    def test_backoff_cap_and_exhaustion(self):
        self.policy = d.Policy(max_attempts=4, max_backoff=8)
        mid = self.put()
        with patch.object(d, "execute_reconciliation", side_effect=TimeoutError("sensitive detail")):
            for delay in (5, 8, 8):
                self.assertEqual(self.run_one(), "RETRY_SCHEDULED")
                self.assertEqual(self.row(mid)["next_attempt_at"], self.now + delay)
                self.assertEqual(self.row(mid)["last_error"], "Network unavailable")
                self.now += delay - 1
                self.assertEqual(self.run_one(), "IDLE")
                self.now += 1
            self.assertEqual(self.run_one(), "FAILED")
            self.assertEqual(self.row(mid)["attempts"], 4)
            self.assertEqual(self.run_one(), "IDLE")

    def test_abandoned_final_attempt(self):
        self.policy = d.Policy(max_attempts=1)
        mid = self.put()
        self.claim()
        self.now += self.policy.lease_seconds
        self.assertEqual(self.run_one(), "FAILED")
        self.assertEqual(self.row(mid)["attempts"], 1)

    def test_invalid_job_then_valid_job(self):
        bad = self.put([" "])
        good = self.put()
        with self.db:
            self.db.execute("UPDATE outbox SET created_at='2000-01-01' WHERE message_id=?", (bad,))
        self.assertEqual(self.run_one(), "FAILED")
        self.assertEqual(self.row(bad)["last_error"], "Invalid record identifiers")
        with patch.object(d, "execute_reconciliation", return_value={}):
            self.assertEqual(self.run_one(), "ACKED")
        self.assertEqual(self.row(good)["status"], "ACKED")

    def test_cli_outcomes(self):
        with patch.dict(os.environ, OUTBOX_DB_PATH=str(self.path)), patch("builtins.print") as output:
            self.assertEqual(d.main(), 1)
            self.assertEqual(json.loads(output.call_args.args[0])["status"], "IDLE")
            self.put([])
            self.assertEqual(d.main(), 3)
            self.assertEqual(json.loads(output.call_args.args[0])["status"], "FAILED")
            self.put()
            with patch.object(d, "execute_reconciliation", side_effect=TimeoutError()):
                self.assertEqual(d.main(), 2)
            self.assertEqual(json.loads(output.call_args.args[0])["status"], "RETRY_SCHEDULED")
            self.put()
            with patch.object(d, "execute_reconciliation", return_value={}):
                self.assertEqual(d.main(), 0)
            self.assertEqual(json.loads(output.call_args.args[0])["status"], "ACKED")

    def test_unsupported_and_malformed_jobs(self):
        for column, value in (("message_type", "unsupported"), ("payload", "{"), ("payload", "null")):
            mid = self.put()
            with self.db:
                self.db.execute(f"UPDATE outbox SET {column}=? WHERE message_id=?", (value, mid))
            self.assertEqual(self.run_one(), "FAILED")
            self.assertIsNone(self.row(mid)["next_attempt_at"])

    def test_fresh_comparison_after_snapshot_conflict(self):
        self.put()
        conflict = HTTPError("http://test", 409, "unavailable", {}, None)
        with patch.object(d, "execute_reconciliation", side_effect=[conflict, {}]) as compare:
            self.assertEqual(self.run_one(), "RETRY_SCHEDULED")
            self.now += 5
            self.assertEqual(self.run_one(), "ACKED")
            self.assertEqual(compare.call_count, 2)

    def test_server_and_connection_errors(self):
        for error in (HTTPError("http://test", 503, "temporary", {}, None), ConnectionRefusedError()):
            self.put()
            with patch.object(d, "execute_reconciliation", side_effect=error):
                self.assertEqual(self.run_one(), "RETRY_SCHEDULED")

    def test_renewal_across_initial_expiry(self):
        mid = self.put()
        real_wait = d.wait
        polls = 0
        def poll(futures, timeout):
            nonlocal polls
            self.now += timeout
            polls += 1
            if polls < 4:
                return type("Waiting", (), {"done": set()})()
            self.assertGreater(self.row(mid)["lease_expires_at"], self.now)
            self.assertIsNone(self.claim())
            return real_wait(futures)
        with patch.object(d, "wait", side_effect=poll), patch.object(d, "execute_reconciliation", return_value={}):
            self.assertEqual(self.run_one(), "ACKED")

    def test_legacy_processing_without_lease(self):
        mid = self.put()
        with self.db:
            self.db.execute("UPDATE outbox SET status='PROCESSING', attempts=1 WHERE message_id=?", (mid,))
        self.assertEqual(self.claim()["attempts"], 2)
