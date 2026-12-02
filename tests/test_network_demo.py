import copy
import http.client
import json
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from contextlib import closing
from unittest.mock import patch

from src import alerts, dashboard, demo_scenarios, dispatcher, network_runner as nr, outbox
from src.reconciliation import reconcile


class FakeManagement(nr.Route):
    def __init__(self):
        self.spec = None
        self.calls = []

    def check_shore(self):
        assert self.inspect()

    def request(self, path, payload=None):
        self.calls.append((path, payload))
        if path == "/proxies":
            self.spec = dict(payload, toxics=[])
            return 201, self.spec
        if self.spec is None:
            return 404, {}
        if path == nr.ROUTE+"/toxics":
            self.spec["toxics"].append(copy.deepcopy(payload))
            return 200, payload
        if path != nr.ROUTE:
            raise AssertionError("Access outside dedicated proxy")
        if payload:
            self.spec.update(payload)
        return 200, self.spec


def settle(controller):
    deadline = time.monotonic()+8
    while controller.status()["busy"] and time.monotonic()<deadline:
        time.sleep(.01)
    result = controller.status()
    if result["busy"]:
        raise AssertionError("Worker did not finish")
    return result


class NetworkTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.route = FakeManagement()
        self.route.configure()
        self.controller = nr.Controller(self.root/"runs", self.route, self.dispatch)

    def dispatch(self, action, path):
        self.assertEqual(action,"dispatch")
        def comparison(ids):
            self.assertEqual(set(ids), set(nr.IDS))
            if not self.route.inspect():
                raise ConnectionRefusedError()
            shore,ship = demo_scenarios.baseline(32)
            demo_scenarios.inject("MULTIPLE_FAILURES",shore,ship)
            result = reconcile({i:shore[i] for i in ids if i in shore},
                               {i:ship[i] for i in ids if i in ship}, b"fixture")
            result.update(snapshot_id="fixture", total_processing_seconds=result["comparison_seconds"],
                          total_exchange_bytes=result["simulated_exchange_bytes"])
            return result
        with closing(outbox.connect(path)) as db, patch.object(dispatcher,"execute_reconciliation",comparison):
            return dispatcher.dispatch_once(db, dispatcher.Policy(initial_backoff=1))

    def test_proxy_profile_and_scope(self):
        self.route.configure()
        self.assertEqual(len(self.route.spec["toxics"]),3)
        self.assertEqual(self.route.spec["listen"],"127.0.0.1:8666")
        self.assertEqual(self.route.spec["upstream"],"shore:8080")
        self.assertEqual([(t["stream"], t["attributes"]) for t in self.route.spec["toxics"]],
                         [("downstream",{"rate":16}),("upstream",{"latency":300}),("downstream",{"latency":300})])
        self.route.spec["toxics"][0]["attributes"]["rate"]=128
        with self.assertRaises(ValueError):
            self.route.inspect()

    def test_outage_backoff_recovery_alerts_and_isolation(self):
        historical=self.root/"historical.db"
        historical.write_bytes(b"preserve")
        c=self.controller
        with patch.dict(os.environ,OUTBOX_DB_PATH=str(historical),ALERT_DB_PATH=str(historical)):
            c.action("initialize")
            c.action("disconnect")
            self.assertFalse(c.status()["proxy_enabled"])
            c.action("submit")
            pending=settle(c)
            self.assertEqual(pending["queue"]["status"],"PENDING")
            self.assertEqual(pending["queue"]["attempts"],1)
            self.assertNotIn("result",pending["run"])
            mid=pending["queue"]["message_id"]
            c.action("restore")
            with self.assertRaises(nr.Conflict):
                c.action("retry")
            time.sleep(c.status()["retry_in_seconds"]+.02)
            c.action("retry")
            done=settle(c)
            self.assertEqual(done["state"],"COMPLETED")
            self.assertEqual((done["queue"]["status"],done["queue"]["attempts"],done["queue"]["message_id"]),
                             ("ACKED",2,mid))
            run=done["run"]
            self.assertEqual(run["subsequent_dispatch"],"IDLE")
            self.assertEqual(run["result"]["exception_count"],6)
            self.assertEqual(run["alert_counts"]["severity_counts"],{"CRITICAL":4,"HIGH":2})
            self.assertGreaterEqual(run["timings"]["outage_to_ack_seconds"],run["timings"]["outage_seconds"])
            self.assertEqual(alerts.run("generate",c.db_path,c.directory/"alerts.db")["duplicate_alerts_skipped"],6)
            evidence=c.directory/"network.json"
            c.action("reset")
            self.assertTrue(c.status()["proxy_enabled"])
            self.assertTrue(evidence.exists())
        self.assertEqual(historical.read_bytes(),b"preserve")

    def test_full_benchmark_excludes_queue_and_reset_while_busy(self):
        entered,release=threading.Event(),threading.Event()
        def full(action, path):
            self.assertEqual(action,"full")
            entered.set()
            release.wait(3)
            return {"matched_records":31,"exception_count":1}
        c=nr.Controller(self.root/"full",self.route,full)
        c.action("full")
        try:
            self.assertTrue(entered.wait(2))
            for action in ("initialize","reset","retry","full"):
                with self.assertRaises(nr.Conflict):
                    c.action(action)
        finally:
            release.set()
        done=settle(c)
        self.assertIsNone(done["queue"])
        self.assertEqual(done["run"]["result"]["matched_records"],31)
        self.assertNotIn("alert_counts",done["run"])

    def test_full_worker_uses_actual_comparator(self):
        from src import network_job
        with patch.dict(os.environ, RECONCILIATION_HMAC_KEY="03"*32):
            from src import ship_service as ship
        shore, target = demo_scenarios.baseline(32)
        demo_scenarios.inject("MULTIPLE_FAILURES", shore, target)
        manifest = ship.build_manifest(shore, ship.KEY)
        def fields(snapshot, ids):
            self.assertEqual(snapshot, "offline-snapshot")
            return {i: ship.field_fingerprints(shore[i], ship.KEY) for i in ids}, 100, 200
        with patch.object(ship,"fetch_manifest",return_value=(manifest,"offline-snapshot",300,0.2)), \
             patch.object(ship,"fetch_fields", side_effect=fields), \
             patch.object(ship,"read_postgresql",return_value=target):
            result = network_job.full_comparison()
        self.assertEqual(result["exception_count"],6)
        self.assertEqual(result["matched_records"],27)
        self.assertEqual(result["total_exchange_bytes"],600)
        self.assertNotIn("alert_counts", result)

    def test_runner_http_contract(self):
        server=nr.ThreadingHTTPServer(("127.0.0.1",0),nr.Handler)
        server.controller=self.controller
        server.token="a"*64
        thread=threading.Thread(target=server.serve_forever,daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        def rpc(path,body=None,token=server.token):
            return nr.call("127.0.0.1",server.server_port,path,body,token)
        self.assertEqual(rpc("/initialize",{},token="incorrect")[0],403)
        self.assertEqual(rpc("/reset",{"url":"other"})[0],400)
        self.assertEqual(rpc("/unknown",{})[0],404)
        self.assertEqual(rpc("/status")[1]["state"],"READY")
        self.assertEqual(rpc("/initialize",{})[0],202)
        self.assertEqual(rpc("/initialize",{})[0],409)
        self.assertEqual(rpc("/disconnect",{})[0],202)
        self.assertEqual(rpc("/reset",{})[0],202)
        self.assertTrue(self.route.inspect())

    def test_dashboard_unavailable_fallback_and_csrf(self):
        with patch.dict(os.environ, DEMO_MODE_ENABLED="true", DEMO_DATA_DIR=str(self.root/"lab")):
            server=dashboard.DemoServer(("127.0.0.1",0),dashboard.Handler)
            thread=threading.Thread(target=server.serve_forever,daemon=True)
            thread.start()
            try:
                with patch.object(dashboard,"runner_rpc",return_value=(503,{"available":False})) as rpc:
                    def request(path,method="GET"):
                        with closing(http.client.HTTPConnection("127.0.0.1",server.server_port,timeout=2)) as client:
                            client.request(method,"/api/demo/"+path,"{}" if method=="POST" else None)
                            resp=client.getresponse()
                            return resp.status,json.loads(resp.read())
                    self.assertEqual(sum(x["available"] for x in request("scenarios")[1]["scenarios"]),4)
                    self.assertFalse(request("network")[1]["available"])
                    rpc.reset_mock()
                    self.assertEqual(request("network/disconnect","POST")[0],403)
                    rpc.assert_not_called()
            finally:
                server.shutdown()
                thread.join()
                server.server_close()

