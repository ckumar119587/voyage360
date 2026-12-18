"""Read-only HTTP views over saved VOYAGE 360 observations."""
import http.client
import json
import math
import re
import secrets
import threading
import time
from http.cookies import SimpleCookie, CookieError
from src import demo_orchestrator, demo_scenarios, investigation, network_runner
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit


DATA = Path("/app/data/generated")
WEB = Path(__file__).resolve().parents[1] / "web"
ASSETS = {"/": ("index.html", "text/html"), "/styles.css": ("styles.css", "text/css"),
          "/app.js": ("app.js", "text/javascript")}
ASSETS.update({
    "/architecture-options.html": ("architecture-options.html", "text/html"),
    "/architecture-options.css": ("architecture-options.css", "text/css"),
    "/architecture-options.js": ("architecture-options.js", "text/javascript"),
})
FULL = {"FULL_SNAPSHOT_SIMULATION", "DISTRIBUTED_FIELD_RECONCILIATION"}
SELECTIVE = {"DURABLE_SELECTIVE_RECONCILIATION", "SELECTIVE_DISTRIBUTED_RECONCILIATION"}
STATES = ("PENDING", "PROCESSING", "ACKED", "FAILED")
ERRORS = (OSError, ValueError, TypeError, KeyError, sqlite3.Error, RecursionError, OverflowError)


def source(variable, default):
    return Path(os.environ.get(variable, DATA / default)).resolve()


@contextmanager
def reader(path):
    db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=2)
    try:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        yield db
    finally:
        db.close()


def object_json(value):
    data = json.loads(value)
    if not isinstance(data, dict):
        raise ValueError("Invalid object")
    return data


def timestamp(value):
    if not isinstance(value, str):
        return None
    try:
        dt = datetime.fromisoformat(value)
        return dt.isoformat() if dt.utcoffset() is not None else None
    except ValueError:
        return None


def metrics(data, keys):
    result = {}
    for key in keys.split():
        value = data.get(key)
        if value is not None and (type(value) not in (float, int) or not math.isfinite(value)):
            raise ValueError("Invalid metric")
        result[key] = value
    return result


def overview():
    try:
        report = object_json(source("RECONCILIATION_REPORT_PATH", "activity04_verified_report.json")
                             .read_text(encoding="utf-8-sig"))
        if report.get("scope") not in FULL or report.get("mode", "FULL") != "FULL":
            raise ValueError("Expected full scope")
        full = metrics(report, "shore_records ship_records matched_records exception_count")
        if any(type(n) is not int or n < 0 for n in full.values()):
            raise ValueError("Invalid counts")
        simulated = report["scope"] == "FULL_SNAPSHOT_SIMULATION"
        duration = "local_processing_seconds" if simulated else "total_processing_seconds"
        exchange = "simulated_exchange_bytes" if simulated else "total_exchange_bytes"
        values = metrics(report, f"{duration} {exchange} payload_reduction_percent")
        full.update(scope=report["scope"], source_timestamp=timestamp(report.get("generated_at")),
                    processing_seconds=values[duration], exchange_bytes=values[exchange],
                    reduction_percent=values["payload_reduction_percent"])
    except ERRORS:
        full = None
    benchmark = None
    if os.environ.get("BENCHMARK_REPORT_PATH"):
        try:
            data = object_json(Path(os.environ["BENCHMARK_REPORT_PATH"]).read_text(encoding="utf-8-sig"))
            benchmark = metrics(data, "full_seconds selective_seconds retry_seconds unit_tests_passed acceptance_scenarios_passed")
            if not any(v is not None for v in benchmark.values()):
                raise ValueError("Empty evidence")
            if any(v is not None and (v < 0 or (k.endswith("passed") and type(v) is not int))
                   for k, v in benchmark.items()):
                raise ValueError("Invalid evidence")
            benchmark["source_timestamp"] = timestamp(data.get("generated_at"))
        except ERRORS:
            benchmark = None
    return {"refreshed_at": datetime.now(timezone.utc).isoformat(), "full": full, "benchmark": benchmark}


def queue():
    with reader(source("OUTBOX_DB_PATH", "reconciliation_outbox.db")) as db:
        counts = dict.fromkeys(STATES, 0)
        counts.update(db.execute("SELECT status, COUNT(*) FROM outbox GROUP BY status"))
        if set(counts) != set(STATES):
            raise ValueError("Unknown queue status")
        row = db.execute("""SELECT updated_at, attempts, result FROM outbox WHERE status='ACKED'
            AND message_type='RECONCILIATION_REQUEST' ORDER BY updated_at DESC, message_id DESC LIMIT 1""").fetchone()
        latest = None
        if row:
            latest = dict(source_timestamp=timestamp(row["updated_at"]), attempts=row["attempts"], result=None)
            try:
                data = object_json(row["result"])
                if data.get("scope") not in FULL | SELECTIVE:
                    raise ValueError("Unknown scope")
                result = metrics(data, "requested_records matched_records exception_count manifest_bytes_received "
                                 "field_request_bytes field_response_bytes total_exchange_bytes "
                                 "manifest_request_seconds total_processing_seconds")
                latest["result"] = dict(result, scope=data["scope"])
            except ERRORS:
                pass
        return dict(counts=counts, total=sum(counts.values()), latest=latest)


def alerts(filters):
    with reader(source("ALERT_DB_PATH", "reconciliation_alerts.db")) as db:
        counts = {key: dict(db.execute(f"SELECT {key}, COUNT(*) FROM alerts GROUP BY {key}"))
                  for key in ("domain", "severity", "exception_type")}
        base = db.execute("""SELECT COUNT(*), COUNT(CASE WHEN status='OPEN' THEN 1 END),
            MAX(alert_created_at) FROM alerts""").fetchone()
        conditions, values = [], []
        for key in ("severity", "domain", "exception_type"):
            if filters.get(key):
                conditions.append(f"{key}=?")
                values.append(filters[key])
        if filters.get("q"):
            conditions.append("instr(lower(record_id),lower(?))>0")
            values.append(filters["q"])
        where = " WHERE " + " AND ".join(conditions) if conditions else ""
        matched = db.execute("SELECT COUNT(*) FROM alerts" + where, values).fetchone()[0]
        offset = int(filters.get("offset", 0))
        if not 0 <= offset <= 2**63 - 1:
            raise ValueError("Invalid offset")
        rows = []
        for row in db.execute("""SELECT record_id, severity, domain, exception_type, changed_fields,
                recommended_action, source_result_timestamp, alert_created_at, status FROM alerts"""
                + where + " ORDER BY alert_created_at DESC, alert_id LIMIT 50 OFFSET ?", [*values, offset]):
            item = dict(row)
            fields = json.loads(item["changed_fields"])
            if not isinstance(fields, list) or not all(isinstance(f, str) for f in fields):
                raise ValueError("Invalid fields")
            item["changed_fields"] = fields
            rows.append(item)
        return dict(total=base[0], open=base[1], latest_alert_created_at=timestamp(base[2]),
                    counts=counts, matched=matched, rows=rows, offset=offset)


def demo_enabled():
    return os.environ.get("DEMO_MODE_ENABLED", "").lower() in {"1", "true"}


def deployment():
    """Only an explicitly configured container may listen on all interfaces."""
    container = os.environ.get("DASHBOARD_CONTAINER_MODE") == "1"
    host = os.environ.get("DASHBOARD_BIND_ADDRESS", "127.0.0.1")
    origin = os.environ.get("DASHBOARD_ALLOWED_ORIGIN")
    if host not in (("127.0.0.1", "0.0.0.0") if container else ("127.0.0.1",)):
        raise ValueError("Unsupported dashboard listener")
    if origin is not None or container:
        if not origin or not re.fullmatch(r"http://127\.0\.0\.1:[1-9][0-9]{0,4}", origin):
            raise ValueError("Expected an explicit loopback browser origin")
        if urlsplit(origin).port is None:
            raise ValueError("Missing browser port")
    return host, origin


def runner_rpc(action="status"):
    if os.environ.get("NETWORK_LAB_ENABLED") != "1":
        return 503, {"available": False}
    try:
        token = Path("/run/network-auth/token").read_text(encoding="ascii")
        return network_runner.call("phase4-control-runner", 8091, "/" + action,
                                   None if action == "status" else {}, token, timeout=8)
    except (OSError, ValueError, http.client.HTTPException):
        return 503, {"available": False}


class DemoServer(ThreadingHTTPServer):
    def __init__(self, address, handler):
        host, self.allowed_origin = deployment()
        if address[0] != host:
            raise ValueError("Listener does not match deployment policy")
        super().__init__(address, handler)
        self.lab = demo_orchestrator.Laboratory()
        self.sessions = {}
        self.session_lock = threading.Lock()
        self.action_lock = threading.Lock()
        self.network_reserved = False

    def session(self, sid, create=False):
        with self.session_lock:
            now = time.monotonic()
            if sid in self.sessions:
                token, expiry = self.sessions[sid]
                if expiry > now:
                    return sid, token
                del self.sessions[sid]
            if not create:
                return None, None
            if len(self.sessions) >= 128:
                del self.sessions[next(iter(self.sessions))]
            sid, token = secrets.token_hex(32), secrets.token_hex(32)
            self.sessions[sid] = (token, now + 1800)
            return sid, token


class Handler(BaseHTTPRequestHandler):
    def log_request(self, code="-", size="-"):
        # Omit query text from access logs.
        self.log_message("response %s", code)

    def local_host(self):
        hosts = self.headers.get_all("Host", [])
        origin = getattr(self.server, "allowed_origin", None)
        allowed = {urlsplit(origin).netloc} if origin else {
            f"{name}:{self.server.server_port}" for name in ("localhost", "127.0.0.1")
        }
        if not origin and self.server.server_port == 80:
            allowed.update(("localhost", "127.0.0.1"))
        if len(hosts) == 1 and hosts[0] in allowed:
            return hosts[0]
        return None

    def session_id(self):
        cookie = SimpleCookie()
        try:
            cookie.load(self.headers.get("Cookie", ""))
        except CookieError:
            return None
        item = cookie.get("voyage_demo")
        return item.value if item else None

    def demo_get(self, path):
        if path == "/api/demo/network":
            code, status = runner_rpc()
            return self.send_json(200, status if code == 200 else {"available": False})
        if path == "/api/demo/scenarios":
            catalog = demo_scenarios.catalog()
            code, status = runner_rpc()
            for item in catalog["scenarios"]:
                if item["scenario_id"] in demo_scenarios.NETWORK_ONLY:
                    item["available"] = code == 200 and status.get("available", False)
            return self.send_json(200, catalog)
        if path == "/api/demo/status":
            data = self.server.lab.status()
            data["enabled"] = demo_enabled()
            if data["enabled"] and self.local_host():
                sid, data["csrf_token"] = self.server.session(self.session_id(), create=True)
                self.session_cookie = f"voyage_demo={sid}; HttpOnly; SameSite=Strict; Path=/api/demo; Max-Age=1800"
            return self.send_json(200, data)
        match = re.fullmatch(r"/api/demo/runs/([a-f0-9]{32})(?:/(events|alerts))?", path)
        if match:
            try:
                run = self.server.lab.get(match[1])
            except KeyError:
                pass
            else:
                return self.send_json(200, run if not match[2] else run.get(match[2], []))
        return self.send_json(404, {"error": "Unknown simulation resource"})

    def do_POST(self):
        network_action = self.path.removeprefix("/api/demo/network/")
        if self.path not in {"/api/demo/start", "/api/demo/reset"} and not (
                self.path.startswith("/api/demo/network/") and network_action in network_runner.ACTIONS):
            return self.send_error(501)
        if not demo_enabled():
            return self.send_json(403, {"error": "Simulation control disabled"})
        host = self.local_host()
        origins = self.headers.get_all("Origin", [])
        _, token = self.server.session(self.session_id())
        supplied = self.headers.get_all("X-CSRF-Token", [])
        if (not host or origins != ["http://" + host] or not token or len(supplied) != 1
                or not supplied[0].isascii() or not secrets.compare_digest(supplied[0], token)):
            return self.send_json(403, {"error": "Invalid simulation session"})
        try:
            sizes = self.headers.get_all("Content-Length", [])
            if len(sizes) != 1 or not sizes[0].isascii() or not sizes[0].isdigit() or "Transfer-Encoding" in self.headers:
                raise ValueError()
            size = int(sizes[0])
            if size > 1024:
                return self.send_json(413, {"error": "Request too large"})
            if self.headers.get_content_type() != "application/json":
                return self.send_json(415, {"error": "Expected JSON"})
            data = object_json(self.rfile.read(size))
            with self.server.action_lock:
                if network_action in network_runner.ACTIONS:
                    if data:
                        raise ValueError()
                    if self.server.lab.status()["active"]:
                        raise demo_orchestrator.Busy()
                    code, result = runner_rpc(network_action)
                    if code == 202:
                        self.server.network_reserved = network_action != "reset"
                    return self.send_json(code, result if code == 202 else {"error": "Network action unavailable"})
                if self.path.endswith("/reset") and not data:
                    return self.send_json(200, self.server.lab.reset())
                if not self.path.endswith("/start") or set(data) != {"scenario_id", "dataset_size"}:
                    raise ValueError()
                code, status = runner_rpc()
                if code == 200:
                    self.server.network_reserved = status["reserved"]
                if self.server.network_reserved:
                    raise demo_orchestrator.Busy()
                rid = self.server.lab.start(data["scenario_id"], data["dataset_size"])
            self.send_json(202, {"run_id": rid})
        except demo_orchestrator.Busy:
            self.send_json(409, {"error": "A simulation is active"})
        except (ValueError, TypeError, RecursionError):
            self.send_json(400, {"error": "Invalid simulation request"})
        except (OSError, RuntimeError):
            self.send_json(503, {"error": "Sandbox unavailable"})

    def do_GET(self):
        if not self.local_host():
            return self.send_json(403, {"error": "Unrecognized dashboard host"})
        try:
            url = urlsplit(self.path)
            if url.path.startswith("/api/demo/"):
                return self.demo_get(url.path)
            if url.path in ASSETS:
                filename, mime = ASSETS[url.path]
                self.respond(200, mime, (WEB / filename).read_bytes())
                return
            if url.path == "/api/alerts":
                try:
                    query = parse_qs(url.query, max_num_fields=5, strict_parsing=True)
                    if set(query) - {"severity", "domain", "exception_type", "q", "offset"} or any(
                            len(v) != 1 or len(v[0]) > 128 for v in query.values()):
                        raise ValueError()
                    filters = {k: v[0] for k, v in query.items()}
                    if "offset" in filters and not 0 <= int(filters["offset"]) < 2**63:
                        raise ValueError()
                except ValueError:
                    self.send_json(400, {"error": "Invalid alert filters"})
                    return
                data = alerts(filters)
            elif url.path == "/api/investigations":
                if url.query:
                    return self.send_json(400, {"error": "Investigation takes no parameters"})
                data = investigation.report(source("ALERT_DB_PATH", "reconciliation_alerts.db"),
                                            Path(os.environ.get("NETWORK_EVIDENCE_DIR", "/app/network-evidence")))
            elif url.path == "/api/overview":
                data = overview()
            elif url.path == "/api/queue":
                data = queue()
            elif url.path == "/health":
                data = {"dashboard_process": "up"}
            else:
                self.send_json(404, {"error": "Route not found"})
                return
            self.send_json(200, data)
        except ERRORS:
            self.send_json(503, {"error": "Data source unavailable"})

    def send_json(self, status, data):
        self.respond(status, "application/json", json.dumps(data, allow_nan=False).encode())

    def respond(self, status, mime, body):
        self.send_response(status)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'")
        if getattr(self, "session_cookie", None):
            self.send_header("Set-Cookie", self.session_cookie)
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    DemoServer((deployment()[0], int(os.environ.get("DASHBOARD_PORT", "8090"))), Handler).serve_forever()

