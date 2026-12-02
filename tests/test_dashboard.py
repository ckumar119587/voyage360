import json
import os
import sqlite3
import tempfile
import threading
import unittest
from contextlib import closing
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch

from src import dashboard as dash


class DashboardTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.report, self.outbox, self.alerts, self.bench = [root / f for f in
            ("verified.json", "outbox.db", "alerts.db", "bench.json")]
        env = patch.dict(os.environ, RECONCILIATION_REPORT_PATH=str(self.report),
                         OUTBOX_DB_PATH=str(self.outbox), ALERT_DB_PATH=str(self.alerts),
                         BENCHMARK_REPORT_PATH=str(self.bench))
        env.start()
        self.addCleanup(env.stop)
        self.full = dict(scope="FULL_SNAPSHOT_SIMULATION", shore_records=20000, ship_records=20000,
                         matched_records=19995, exception_count=6, simulated_exchange_bytes=2500000,
                         local_processing_seconds=3.25, payload_reduction_percent=44.5,
                         generated_at="2026-12-01T00:00:00+00:00", private_value="fixture-private")
        self.report.write_text(json.dumps(self.full))
        with closing(sqlite3.connect(self.outbox)) as db, db:
            db.execute("""CREATE TABLE outbox(message_id TEXT, message_type TEXT, status TEXT,
                attempts INTEGER, updated_at TEXT, result TEXT, payload TEXT)""")
            for index, status in enumerate(("PENDING", "ACKED", "PROCESSING", "ACKED", "FAILED")):
                result = dict(scope="DURABLE_SELECTIVE_RECONCILIATION", requested_records=index,
                              matched_records=2, exception_count=1, total_exchange_bytes=100,
                              exceptions=[{"private_value": "fixture-private"}])
                db.execute("INSERT INTO outbox VALUES (?,?,?,?,?,?,?)",
                           (str(index), "RECONCILIATION_REQUEST", status, index,
                            f"2026-12-01T00:00:0{index}+00:00", json.dumps(result), "fixture-private"))
        with closing(sqlite3.connect(self.alerts)) as db, db:
            db.execute("""CREATE TABLE alerts(alert_id TEXT, record_id TEXT, domain TEXT, severity TEXT,
                exception_type TEXT, status TEXT, changed_fields TEXT, recommended_action TEXT,
                source_result_timestamp TEXT, alert_created_at TEXT)""")
            for i in range(52):
                db.execute("INSERT INTO alerts VALUES (?,?,?,?,?,?,?,?,?,?)",
                           (str(i), f"ID-{i}", "guest" if i else "financial", "HIGH" if i else "CRITICAL",
                            "STALE_SHIP" if i else "MISSING_ON_SHIP", "OPEN", '["version"]',
                            "Review <ledger> & confirm", self.full["generated_at"], self.full["generated_at"]))

    def test_full_overview_and_evidence(self):
        self.bench.write_text(json.dumps({"unit_tests_passed": 8, "full_seconds": 100}))
        view = dash.overview()
        self.assertEqual(view["full"]["matched_records"], 19995)
        self.assertEqual(view["full"]["exchange_bytes"], 2500000)
        self.assertEqual(view["full"]["processing_seconds"], 3.25)
        self.assertEqual(view["benchmark"]["unit_tests_passed"], 8)
        self.assertIsNone(view["benchmark"]["retry_seconds"])
        self.assertNotIn("fixture-private", json.dumps(view))

    def test_selective_cannot_supply_full_metrics(self):
        self.report.write_text(json.dumps(dict(self.full, scope="DURABLE_SELECTIVE_RECONCILIATION")))
        self.assertIsNone(dash.overview()["full"])
        latest = dash.queue()["latest"]
        self.assertEqual(latest["result"]["requested_records"], 3)
        self.assertEqual(latest["result"]["scope"], "DURABLE_SELECTIVE_RECONCILIATION")

    def test_queue_aggregation(self):
        queue = dash.queue()
        self.assertEqual(queue["total"], 5)
        self.assertEqual(queue["counts"], dict(ACKED=2, PENDING=1, PROCESSING=1, FAILED=1))
        self.assertEqual(queue["latest"]["attempts"], 3)
        self.assertNotIn("fixture-private", json.dumps(queue))

    def test_alert_aggregation_filter_and_paging(self):
        result = dash.alerts(dict(severity="CRITICAL", domain="financial", exception_type="MISSING_ON_SHIP", q="id-0"))
        self.assertEqual((result["total"], result["open"], result["matched"]), (52, 52, 1))
        self.assertEqual(result["counts"]["domain"], {"financial": 1, "guest": 51})
        self.assertEqual(result["rows"][0]["changed_fields"], ["version"])
        self.assertEqual(len(dash.alerts({"offset": "50"})["rows"]), 2)
        self.assertEqual(dash.alerts({"q": "%"})["matched"], 0)

    def test_source_preservation(self):
        files = (self.report, self.alerts, self.outbox)
        before = [p.read_bytes() for p in files]
        dash.queue()
        dash.alerts({})
        dash.overview()
        self.assertEqual(before, [p.read_bytes() for p in files])

    def test_malformed_report_is_unavailable(self):
        for value in ("{", "[]", '{"scope":"FULL_SNAPSHOT_SIMULATION"}'):
            self.report.write_text(value)
            self.assertIsNone(dash.overview()["full"])
        self.bench.write_text('{"full_seconds":NaN}')
        self.assertIsNone(dash.overview()["benchmark"])

    def http(self):
        server = dash.ThreadingHTTPServer(("127.0.0.1", 0), dash.Handler)
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        self.addCleanup(server.server_close)
        self.addCleanup(worker.join)
        self.addCleanup(server.shutdown)

        def request(path, method="GET"):
            with closing(HTTPConnection("127.0.0.1", server.server_port, timeout=3)) as client:
                client.request(method, path)
                response = client.getresponse()
                return response.status, response.read().decode("utf-8-sig")
        return request

    def test_endpoints(self):
        get = self.http()
        for path in ("/", "/styles.css", "/app.js", "/api/overview", "/api/alerts", "/api/queue", "/health"):
            self.assertEqual(get(path)[0], 200)
        self.assertEqual(json.loads(get("/health")[1]), {"dashboard_process": "up"})
        self.assertEqual(json.loads(get("/api/alerts?q=ID-51")[1])["matched"], 1)

    def test_missing_sources_do_not_get_created(self):
        for path in (self.report, self.alerts, self.outbox):
            path.unlink()
        get = self.http()
        for path in ("/api/alerts", "/api/queue"):
            code, body = get(path)
            self.assertEqual(code, 503)
            self.assertNotIn(str(self.outbox.parent), body)
        self.assertIsNone(json.loads(get("/api/overview")[1])["full"])
        self.assertFalse(self.alerts.exists() or self.outbox.exists())

    def test_untrusted_text_is_data(self):
        get = self.http()
        action = json.loads(get("/api/alerts?q=ID-0")[1])["rows"][0]["recommended_action"]
        self.assertEqual(action, "Review <ledger> & confirm")
        self.assertNotIn(action, get("/")[1])
        js = get("/app.js")[1]
        self.assertIn(".textContent", js)
        for sink in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write"):
            self.assertNotIn(sink, js)

    def test_route_and_filter_rejection(self):
        get = self.http()
        for path in ("/src/dashboard.py", "/.env", "/../config/alert_rules.json"):
            self.assertEqual(get(path)[0], 404)
        self.assertEqual(get("/api/alerts?offset=-1")[0], 400)
        self.assertEqual(get("/api/alerts?unknown=x")[0], 400)
        self.assertEqual(get("/api/alerts", "POST")[0], 501)


class SimulationAPITests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        env = patch.dict(os.environ, DEMO_DATA_DIR=temp.name, DEMO_MODE_ENABLED="true")
        env.start()
        self.addCleanup(env.stop)
        self.server = dash.DemoServer(("127.0.0.1", 0), dash.Handler)
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(self.server.shutdown)
        self.port = self.server.server_port
        self.origin = f"http://127.0.0.1:{self.port}"

    def request(self, path, body=None, headers=None):
        with closing(HTTPConnection("127.0.0.1", self.port, timeout=5)) as client:
            client.request("POST" if body is not None else "GET", "/api/demo/" + path,
                           body, headers or {})
            response = client.getresponse()
            return response.status, json.loads(response.read()), response.getheader("Set-Cookie")

    def session(self):
        code, status, cookie = self.request("status")
        self.assertEqual(code, 200)
        return {"Origin": self.origin, "Content-Type": "application/json",
                "X-CSRF-Token": status["csrf_token"], "Cookie": cookie.split(";")[0]}

    def test_disabled_by_default(self):
        del os.environ["DEMO_MODE_ENABLED"]
        self.assertFalse(self.request("status")[1]["enabled"])
        self.assertEqual(self.request("start", "{}")[0], 403)

    def test_session_and_request_validation(self):
        headers = self.session()
        second = self.session()
        for change in ({"Origin": "http://unrelated.invalid"}, {"Cookie": second["Cookie"]},
                       {"X-CSRF-Token": ""}, {"Host": "unrelated.invalid"}, {"Origin": ""}):
            self.assertEqual(self.request("start", "{}", dict(headers, **change))[0], 403)
        for payload in ("{}", "[]", "{", '{"scenario_id":"unknown","dataset_size":32}',
                        '{"scenario_id":"KYC_MISMATCH","dataset_size":false}'):
            self.assertEqual(self.request("start", payload, headers)[0], 400)
        self.assertEqual(self.request("start", " " * 1025, headers)[0], 413)
        self.assertEqual(self.request("reset", "{}", dict(headers, **{"Content-Type": "text/plain"}))[0], 415)

    def test_api_run_and_reset(self):
        import time
        headers = self.session()
        scenarios = self.request("scenarios")[1]["scenarios"]
        self.assertEqual(sum(s["available"] for s in scenarios), 4)
        payload = json.dumps({"scenario_id": "FINANCIAL_FAILURE", "dataset_size": 32})
        # Hold worker initialization so the HTTP concurrency check is deterministic.
        from src import demo_scenarios
        original = demo_scenarios.baseline
        release = threading.Event()
        def baseline(size):
            release.wait(5)
            return original(size)
        with patch.object(demo_scenarios, "baseline", side_effect=baseline):
            code, run, _ = self.request("start", payload, headers)
            self.assertEqual(code, 202)
            try:
                self.assertEqual(self.request("start", payload, headers)[0], 409)
                self.assertEqual(self.request("reset", "{}", headers)[0], 409)
            finally:
                release.set()
            deadline = time.monotonic() + 10
            while self.server.lab.status()["active"] and time.monotonic() < deadline:
                time.sleep(0.01)
        path = "runs/" + run["run_id"]
        self.assertEqual(self.request(path)[1]["state"], "COMPLETED")
        self.assertEqual(self.request(path + "/events")[1][-1]["stage"], "COMPLETED")
        self.assertEqual(len(self.request(path + "/alerts")[1]), 2)
        self.assertEqual(self.request("reset", "{}", headers)[1]["state"], "READY")
        self.assertEqual(self.request(path)[0], 200)
        self.assertEqual(self.request("runs/" + "1" * 32)[0], 404)

    def test_explicit_container_origin(self):
        with patch.dict(os.environ, DASHBOARD_CONTAINER_MODE="1", DASHBOARD_BIND_ADDRESS="0.0.0.0",
                        DASHBOARD_ALLOWED_ORIGIN="http://127.0.0.1:8090"):
            address, self.server.allowed_origin = dash.deployment()
            self.assertEqual(address, "0.0.0.0")
            self.assertEqual(self.request("status")[0], 403)
            code, status, cookie = self.request("status", headers={"Host": "127.0.0.1:8090"})
            self.assertEqual(code, 200)
            headers = {"Host": "127.0.0.1:8090", "Origin": self.server.allowed_origin,
                       "Content-Type": "application/json", "Cookie": cookie.split(";")[0],
                       "X-CSRF-Token": status["csrf_token"]}
            self.assertEqual(self.request("reset", "{}", headers)[0], 200)
            self.assertEqual(self.request("reset", "{}", dict(headers, Origin=self.origin))[0], 403)
            self.assertEqual(self.request("reset", "{}", dict(headers, Host="localhost:8090"))[0], 403)

    def test_fail_closed_listener(self):
        with patch.dict(os.environ, clear=True):
            self.assertEqual(dash.deployment(), ("127.0.0.1", None))
            os.environ["DASHBOARD_BIND_ADDRESS"] = "0.0.0.0"
            with self.assertRaises(ValueError):
                dash.deployment()
            os.environ["DASHBOARD_CONTAINER_MODE"] = "1"
            with self.assertRaises(ValueError):
                dash.deployment()
            for origin in ("*", "http://somewhere.invalid:8090", "http://127.0.0.1:99999"):
                os.environ["DASHBOARD_ALLOWED_ORIGIN"] = origin
                with self.assertRaises(ValueError):
                    dash.deployment()
