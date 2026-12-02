"""Internal, authenticated controller for one dedicated impaired shore route."""
import copy
import hmac
import http.client
import json
import os
import secrets
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import uuid
from contextlib import closing
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from src import alerts, outbox

IDS = ["FIN-000001", "FIN-000002", "GST-000004", "GST-EXTRA-DEMO", "KYC-000003", "VYG-0001"]
NAME = "voyage_phase4"
ROUTE = "/proxies/" + NAME
LISTEN = "127.0.0.1:8666"
LIMITS = {"downstream_kbps": 128, "upstream_latency_ms": 300, "downstream_latency_ms": 300}
TOXICS = [
    dict(name="down_rate", type="bandwidth", stream="downstream", attributes={"rate": 16}),
    dict(name="up_delay", type="latency", stream="upstream", attributes={"latency": 300}),
    dict(name="down_delay", type="latency", stream="downstream", attributes={"latency": 300}),
]
ACTIONS = {"initialize", "disconnect", "submit", "restore", "retry", "reset", "full"}
NEXT = {"READY": ["initialize", "full"], "CONNECTED": ["disconnect"], "DISCONNECTED": ["submit"],
        "PENDING": ["restore"], "RESTORED": ["retry"], "COMPLETED": [], "FAILED": []}


class Conflict(Exception):
    pass


def call(host, port, path, payload=None, token=None, timeout=3):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    with closing(http.client.HTTPConnection(host, port, timeout=timeout)) as client:
        client.request("GET" if payload is None else "POST", path,
                       None if payload is None else json.dumps(payload), headers)
        response = client.getresponse()
        body = response.read(2_000_001)
        if len(body) > 2_000_000:
            raise ValueError("Response limit exceeded")
        return response.status, json.loads(body or b"{}")


class Route:
    def request(self, path, payload=None):
        return call("127.0.0.1", 8474, path, payload)

    def configure(self):
        status, spec = self.request(ROUTE)
        if status == 404:
            status, spec = self.request("/proxies", dict(name=NAME, listen=LISTEN, upstream="shore:8080", enabled=True))
        if status not in (200, 201) or spec.get("upstream") != "shore:8080" or spec.get("listen") != LISTEN:
            raise ValueError("Unknown dedicated route")
        existing = {item["name"] for item in (spec.get("toxics") or [])}
        for toxic in TOXICS:
            if toxic["name"] not in existing:
                status, _ = self.request(ROUTE+"/toxics", toxic)
                if status not in (200, 201):
                    raise ValueError("Route configuration failed")
        self.set_link(True)

    def inspect(self):
        code, spec = self.request(ROUTE)
        if (code != 200 or spec.get("listen") != LISTEN or spec.get("upstream") != "shore:8080"
                or type(spec.get("enabled")) is not bool):
            raise ValueError("Invalid demo route")
        toxics = spec.get("toxics", [])
        if len(toxics) != len(TOXICS):
            raise ValueError("Unexpected impairment profile")
        for expected in TOXICS:
            if not any(all(t.get(k) == expected[k] for k in ("name","type","stream"))
                       and t.get("toxicity", 1) == 1 and t.get("attributes", {}).get("jitter", 0) == 0
                       and expected["attributes"].items() <= t.get("attributes", {}).items() for t in toxics):
                raise ValueError("Unexpected impairment profile")
        return spec["enabled"]

    def check_shore(self):
        code, health = call("127.0.0.1", 8666, "/health", timeout=5)
        if code != 200 or health.get("status") != "UP":
            raise ValueError("Shore did not confirm readiness through the proxy")

    def set_link(self, enabled):
        code, _ = self.request(ROUTE, {"enabled": enabled})
        if code != 200 or self.inspect() != enabled:
            raise ValueError("Link change unconfirmed")


def worker(action, db_path):
    if action not in ("dispatch", "full"):
        raise ValueError("Unknown worker")
    env = dict(os.environ, OUTBOX_DB_PATH=str(db_path), SHORE_URL="http://"+LISTEN)
    job = subprocess.run([sys.executable, "-m", "src.network_job", action], env=env,
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True,
                         timeout=420 if action == "full" else 75)
    return json.loads(job.stdout)


def now():
    return datetime.now(timezone.utc).isoformat()


class Controller:
    def __init__(self, root, route, execute=worker):
        self.root, self.route, self.execute = Path(root).resolve(), route, execute
        self.lock = threading.RLock()
        self.run = None
        self.busy = False

    def mark(self, state, detail):
        self.run["state"] = state
        self.run["events"].append({"at": now(), "state": state, "description": detail})
        path = self.directory / "network.json"
        temp = path.with_suffix(".tmp")
        temp.write_text(json.dumps(self.run, allow_nan=False), encoding="utf-8")
        temp.replace(path)

    def row(self):
        if not self.run or not self.run.get("message_id"):
            return None
        with closing(sqlite3.connect(self.db_path.as_uri()+"?mode=ro", uri=True, timeout=1)) as db:
            db.row_factory = sqlite3.Row
            row = db.execute("""SELECT message_id,status,attempts,next_attempt_at,updated_at,last_error
                FROM outbox WHERE message_id=?""", (self.run["message_id"],)).fetchone()
            return dict(row) if row else None

    def status(self):
        with self.lock:
            link = self.route.inspect()
            state = self.run["state"] if self.run else "READY"
            row = self.row()
            remaining = max(0, (row["next_attempt_at"] or 0) - time.time()) if row else 0
            actions = [] if self.busy else list(NEXT.get(state, []))
            if not self.busy and self.run:
                actions.append("reset")
            if "retry" in actions and remaining:
                actions.remove("retry")
            return dict(available=True, proxy_enabled=link, profile=LIMITS, state=state, busy=self.busy,
                        reserved=state not in ("READY", "COMPLETED", "FAILED") or self.busy,
                        actions=actions, queue=row, retry_in_seconds=remaining, run=copy.deepcopy(self.run))

    def action(self, action):
        with self.lock:
            if action not in ACTIONS:
                raise ValueError("Unknown action")
            status = self.status()
            if action not in status["actions"]:
                raise Conflict()
            if action == "reset":
                self.route.configure()
                self.mark("RESET", "Dedicated proxy restored; run evidence retained")
                self.run = None
            elif action in ("initialize", "full"):
                self.route.configure()
                self.route.check_shore()
                rid = uuid.uuid4().hex
                self.directory = self.root / rid
                self.directory.mkdir(parents=True, exist_ok=False, mode=0o700)
                self.db_path = self.directory / "queue.db"
                self.run = dict(run_id=rid, mode="FULL_PROCESSING_ONLY" if action=="full" else "SELECTIVE_DURABLE",
                                events=[], timings={}, confidence="UNKNOWN")
                self.mark("CONNECTED", "Shore health response received through the configured proxy")
                if action == "full":
                    self.launch("full")
            elif action == "disconnect":
                self.route.set_link(False)
                self.disconnected = time.monotonic()
                self.disconnect_epoch = time.time()
                self.mark("DISCONNECTED", "Dedicated proxy listener disabled")
            elif action == "restore":
                self.route.set_link(True)
                self.run["timings"]["outage_seconds"] = time.monotonic()-self.disconnected
                self.mark("RESTORED", "Dedicated listener enabled; previous comparison remains pending")
            elif action == "submit":
                if status["proxy_enabled"]:
                    raise Conflict()
                self.request_epoch = time.time()
                with closing(outbox.connect(self.db_path)) as db:
                    self.run["message_id"] = outbox.enqueue(db, {"record_ids": IDS})
                self.launch("submit")
            elif action == "retry":
                if not status["proxy_enabled"]:
                    raise Conflict()
                scheduled = datetime.fromisoformat(status["queue"]["updated_at"]).timestamp()
                self.run["timings"]["pending_before_retry_seconds"] = max(0, time.time()-scheduled)
                self.launch("retry")
            return {"accepted": action, "run_id": self.run["run_id"] if self.run else None}

    def launch(self, action):
        self.mark("COMPARING", "Started full benchmark" if action=="full" else "Dispatching one eligible message")
        self.busy = True
        threading.Thread(target=self.perform, args=(action,), daemon=True).start()

    def perform(self, action):
        try:
            outcome = self.execute("full" if action=="full" else "dispatch", self.db_path)
            with self.lock:
                if action == "full":
                    self.run.update(result=outcome, confidence="OBSERVED")
                    self.mark("COMPLETED", "Full distributed comparison completed; processing only")
                    return
                row = self.row()
                if outcome.get("message_id") != self.run["message_id"] or not row:
                    raise ValueError("Unexpected queue identity")
                if outcome["status"] == "RETRY_SCHEDULED" and row["status"] == "PENDING":
                    self.run["confidence"] = "STALE"
                    scheduled = datetime.fromisoformat(row["updated_at"]).timestamp()
                    self.run["timings"]["retry_eligibility_wait_seconds"] = row["next_attempt_at"]-scheduled
                    self.mark("PENDING" if action=="submit" else "RESTORED", row["last_error"])
                    return
                if action != "retry" or row["status"] != "ACKED" or outcome["status"] != "ACKED":
                    raise ValueError("Unexpected dispatch outcome")
                result = outcome["result"]
                self.run["timings"].update(successful_comparison_seconds=result["total_processing_seconds"],
                                           request_to_ack_seconds=datetime.fromisoformat(row["updated_at"]).timestamp()-self.request_epoch,
                                           outage_to_ack_seconds=datetime.fromisoformat(row["updated_at"]).timestamp()-self.disconnect_epoch)
                self.run.update(result=result, confidence="OBSERVED")
                self.mark("GENERATING_ALERTS", "Original message acknowledged")
            start = time.perf_counter()
            alert_path = self.directory / "alerts.db"
            counts = alerts.run("generate", self.db_path, alert_path)
            duration = time.perf_counter()-start
            observations = alerts.run("list", self.db_path, alert_path)
            if counts["invalid_results_skipped"]:
                raise ValueError("Invalid acknowledged observation")
            with closing(outbox.connect(self.db_path)) as db:
                idle = dispatcher_idle(db)
            with self.lock:
                self.run["timings"]["alert_generation_seconds"] = duration
                self.run.update(alert_counts=counts, alerts=observations, subsequent_dispatch=idle)
                self.mark("COMPLETED", "Persisted alert observations and checked queue eligibility")
        except Exception:
            with self.lock:
                self.mark("FAILED", "Network job failed; inspect queue state or reset the dedicated run")
        finally:
            with self.lock:
                self.busy = False


def dispatcher_idle(db):
    from src.dispatcher import dispatch_once
    return dispatch_once(db)["status"]


class Handler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(5)

    def reply(self, code, value):
        data = json.dumps(value, allow_nan=False).encode()
        self.send_response(code)
        self.send_header("Content-Type","application/json")
        self.send_header("Content-Length",str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def handle_api(self, mutate):
        supplied = self.headers.get("Authorization","")
        if not supplied.isascii() or not hmac.compare_digest(supplied, "Bearer "+self.server.token):
            return self.reply(403, {"error":"Forbidden"})
        try:
            if not mutate and self.path == "/status":
                return self.reply(200,self.server.controller.status())
            if mutate and self.path in {"/"+a for a in ACTIONS}:
                if self.headers.get("Transfer-Encoding") or self.headers.get("Content-Length") != "2" or self.rfile.read(2) != b"{}":
                    return self.reply(400, {"error":"Expected empty object"})
                return self.reply(202,self.server.controller.action(self.path[1:]))
            self.reply(404, {"error":"Unknown runner route"})
        except Conflict:
            self.reply(409, {"error":"Action unavailable in current state"})
        except (OSError, sqlite3.Error, ValueError, http.client.HTTPException):
            self.reply(503, {"error":"Network demonstration unavailable"})

    def do_GET(self):
        self.handle_api(False)

    def do_POST(self):
        self.handle_api(True)


if __name__ == "__main__":
    credential = Path("/run/network-auth/token")
    if not credential.exists():
        with credential.open("x", encoding="ascii") as file:
            credential.chmod(0o400)
            file.write(secrets.token_hex(32))
    token = credential.read_text(encoding="ascii")
    if len(token) != 64:
        raise SystemExit("Invalid private runner credential")
    route = Route()
    for attempt in range(30):
        try:
            route.configure()
            break
        except (OSError, ValueError, http.client.HTTPException):
            if attempt == 29:
                raise SystemExit("Dedicated proxy unavailable")
            time.sleep(1)
    server = ThreadingHTTPServer((socket.gethostbyname("phase4-control-runner"), 8091), Handler)
    server.token = token
    server.controller = Controller("/app/network-runs", route)
    server.serve_forever()

