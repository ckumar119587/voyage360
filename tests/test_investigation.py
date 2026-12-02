import json
import os
from contextlib import closing
from dataclasses import replace
from http.client import HTTPConnection
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest
from unittest.mock import patch

from src import alerts, dashboard
from src import investigation as inv
from src.operational_events import correlate, event, synthetic


CONFIG = json.loads(inv.CONFIG.read_text(encoding="utf-8"))
AT = "2026-06-01T09:00:00Z"
RUN = "a" * 32


def observation(ref, at=AT, **context):
    return event("test", ref, at, "sync", "SIGNAL", "INFO", "Signal observed.", "observed", **context)


class CorrelationTests(unittest.TestCase):
    def test_three_adapters_and_canonical_contract(self):
        expected = {"Grafana": "HIGH_LATENCY", "Splunk": "COMPARE_TIMEOUT", "Couchbase": "DOCUMENT_CHANGE"}
        for item in CONFIG["fixtures"]:
            raw = dict(item["raw"], secret="private-canary")
            normalized = synthetic(item["source"], raw)
            self.assertEqual(normalized.event_type, expected[item["source"]])
            self.assertEqual(normalized.provenance, "synthetic")
            self.assertEqual(normalized.voyage_id, "VYG-0001")
            self.assertTrue(normalized.timestamp.endswith("+00:00"))
            self.assertNotIn("private-canary", repr(normalized))
            self.assertEqual(normalized, synthetic(item["source"], raw))
        with self.assertRaises(ValueError):
            synthetic("unregistered", {})
        with self.assertRaises(ValueError):
            observation("bad-clock", at="2026-06-01T09:00:00")

    def test_window_is_anchored_and_replay_is_order_independent(self):
        a = observation("a", run_id=RUN, correlation_id="m1")
        b = observation("b", "2026-06-01T11:10:00+02:00", correlation_id="m1")
        c = observation("c", "2026-06-01T09:10:01Z", run_id=RUN)
        grouped = correlate([c, a, b, a])
        self.assertEqual(grouped, correlate([b, c, a]))
        self.assertEqual(sorted(len(g.events) for g in grouped), [1, 2])

    def test_weak_keys_and_provenance_boundaries(self):
        a = observation("1", voyage_id="V1")
        b = observation("2", voyage_id="V1")
        self.assertEqual(len(correlate([a, b])), 1)
        self.assertEqual(len(correlate([a, replace(b, component="database")])), 2)
        self.assertEqual(len(correlate([observation("1"), observation("2")])), 2)
        rows = [observation(str(i), record_id="R1") for i in range(2)]
        self.assertEqual(len(correlate(rows)), 1)
        for change in (dict(provenance="synthetic"), dict(record_id="R2")):
            self.assertEqual(len(correlate([rows[0], replace(rows[1], **change)])), 2)

    def test_conflicting_replays_and_ambiguous_run_mapping(self):
        a = observation("a", run_id="R1", correlation_id="m")
        b = observation("b", run_id="R2", correlation_id="m")
        groups = correlate([a, replace(a, event_type="DIFFERENT"), b, observation("c", correlation_id="m")])
        self.assertEqual(len(groups), 3)
        self.assertTrue(all(case.conflicts for case in groups))
        self.assertTrue(any("Conflicting content" in s for g in groups for s in g.conflicts))
        for group in groups:
            plan = inv.investigate(group, CONFIG)
            self.assertEqual(plan["runbook"], "TRI-01")
            self.assertIn("Conflicting", plan["hypothesis"])

    def test_topology_unknown_and_direction(self):
        self.assertEqual(inv.impact({"unmapped"}, CONFIG), dict(unknown=True, depends_on=[], evidenced=[]))
        view = inv.impact({"financial"}, CONFIG)
        self.assertIn(["Passenger embarkation", "Financial settlement"], view["depends_on"])
        self.assertNotIn(["Financial settlement", "Guest manifest"], view["depends_on"])
        self.assertFalse(view["unknown"])

    def test_approval_guard_refuses_intervention(self):
        self.assertIn("approval", inv.approval_guard("recommend"))
        for operation in ("approve", "resolve", "retry", "execute", "", None):
            with self.assertRaises(PermissionError):
                inv.approval_guard(operation)


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.db = self.root / "historical.db"
        self.archive = self.root / "runs"
        self.folder = self.archive / RUN
        self.folder.mkdir(parents=True)
        self.doc = self.folder / "network.json"
        self.row = dict(alert_id="a1", source_message_id="message-1", record_id="FIN-000001",
                        domain="financial", exception_type="MISSING_ON_SHIP", severity="CRITICAL",
                        alert_created_at="2026-06-01T09:00:04Z", description="private-canary")
        self.run = dict(run_id=RUN, message_id="message-1", events=[
            dict(at=AT, state="DISCONNECTED", description="private-canary"),
            dict(at="2026-06-01T09:00:01Z", state="PENDING", description="Network unavailable"),
            dict(at="2026-06-01T09:00:03Z", state="GENERATING_ALERTS")], alerts=[self.row])
        self.doc.write_text(json.dumps(self.run))
        with closing(sqlite3.connect(self.db)) as db, db:
            alerts.initialize(db)
            row = dict(self.row, snapshot_id="s1", changed_fields="[]", alert_title="private-canary",
                       recommended_action="private-canary", source_result_timestamp=AT)
            db.execute("INSERT INTO alerts (" + ",".join(row) + ") VALUES (" + ",".join("?" for _ in row) + ")",
                       tuple(row.values()))

    def test_observed_hypothesis_references_and_isolation(self):
        before = {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        result = inv.report(self.db, self.archive)
        self.assertEqual(result, inv.report(self.db, self.archive))
        self.assertEqual(before, {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()})
        self.assertEqual(result["warnings"], [])
        actual, example = result["cases"]
        self.assertEqual(actual["alert_refs"], ["alert/a1"])
        self.assertEqual(len(actual["timeline"]), 4)
        self.assertFalse(actual["conflicts"])
        self.assertEqual(actual["runbook"], "NET-01")
        self.assertEqual(actual["references"], [f"run/{RUN}/events/{n}" for n in (0, 1)])
        self.assertIn("likely blocked", actual["hypothesis"])
        self.assertEqual(example["provenance"], "synthetic")
        self.assertIn("Insufficient", example["hypothesis"])
        self.assertNotIn("private-canary", json.dumps(result))

    def test_alert_only_selects_owner_with_unknown_cause(self):
        result = inv.report(self.db, self.root / "missing")
        case = result["cases"][0]
        self.assertEqual(case["timeline"][0]["run_id"], None)
        self.assertEqual(case["runbook"], "FIN-01")
        self.assertIn("Insufficient", case["hypothesis"])
        self.assertTrue(case["missing"])
        self.assertTrue(result["warnings"])

    def test_unrelated_retry_does_not_support_outage_hypothesis(self):
        self.run["events"][1]["description"] = "Snapshot conflict"
        self.doc.write_text(json.dumps(self.run))
        case = inv.report(self.db, self.archive)["cases"][0]
        self.assertIn("Insufficient", case["hypothesis"])
        self.assertEqual(case["runbook"], "FIN-01")

    def test_invalid_archive_and_missing_sources_degrade_independently(self):
        self.run["alerts"][0]["source_message_id"] = "wrong"
        self.doc.write_text(json.dumps(self.run))
        missing = self.root / "missing.db"
        data = inv.report(missing, self.archive)
        self.assertFalse(missing.exists())
        self.assertEqual(len(data["warnings"]), 2)
        self.assertEqual([c["provenance"] for c in data["cases"]], ["synthetic"])

    def test_http_read_only_and_legacy_routes(self):
        with patch.dict(os.environ, ALERT_DB_PATH=str(self.db), NETWORK_EVIDENCE_DIR=str(self.archive),
                        NETWORK_LAB_ENABLED="0"):
            server = dashboard.ThreadingHTTPServer(("127.0.0.1", 0), dashboard.Handler)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                def request(method, path, headers=None):
                    with closing(HTTPConnection("127.0.0.1", server.server_port, timeout=3)) as client:
                        client.request(method, path, headers=headers or {})
                        response = client.getresponse()
                        return response.status, response.read()
                status, body = request("GET", "/api/investigations")
                self.assertEqual(status, 200)
                self.assertEqual(len(json.loads(body)["cases"]), 2)
                self.assertEqual(request("POST", "/api/investigations")[0], 501)
                self.assertEqual(request("GET", "/api/investigations?action=resolve")[0], 400)
                self.assertEqual(request("GET", "/api/investigations", {"Host":"external.invalid"})[0], 403)
                self.assertEqual(request("GET", "/api/alerts")[0], 200)
                self.assertEqual(len(json.loads(request("GET", "/api/demo/scenarios")[1])["scenarios"]), 6)
            finally:
                server.shutdown()
                thread.join()
                server.server_close()
