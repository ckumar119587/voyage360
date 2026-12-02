"""Single-process, thread-safe controller for isolated local comparisons."""
import json
import os
import re
import secrets
import threading
import time
import uuid
from contextlib import closing
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path

from src import alerts, demo_scenarios as scenarios, dispatcher, outbox
from src.reconciliation import reconcile


class Busy(Exception):
    pass


def utc():
    return datetime.now(timezone.utc).isoformat()


def event(run, stage, component, description, severity="INFO", outcome="SUCCESS"):
    run["state"] = stage
    run["events"].append(dict(event_id=uuid.uuid4().hex, run_id=run["run_id"], timestamp=utc(),
                              stage=stage, component=component, severity=severity,
                              description=description, outcome=outcome))


def assessment(seconds):
    return {"customer_thresholds_seconds": [180, 300],
            "assessment": ("NOT_APPLICABLE" if seconds is None else
                           "WITHIN_180_SECONDS" if seconds <= 180 else
                           "WITHIN_300_SECONDS" if seconds <= 300 else "OVER_300_SECONDS")}


def local_queue_compare(directory, shore, ship, run_id, stamp, record):
    """Full-fixture adapter. Expiry prevents persistence by a stale owner."""
    with closing(outbox.connect(directory / "queue.db")) as db:
        mid = outbox.enqueue(db, {"scope": "SANDBOX_FULL_FIXTURE", "run_id": run_id})
        claim = dispatcher.claim_message(db, dispatcher.Policy(), time.time)
        if claim is None or claim["message_id"] != mid or claim["status"] != "PROCESSING":
            raise RuntimeError("Sandbox claim unavailable")
        try:
            stamp("reconciliation_start")
            result = reconcile(shore, ship, secrets.token_bytes(32))
            stamp("reconciliation_completion")
            record("RECONCILING", "reconciliation", "Fingerprint comparison completed")
            result.update(message_id=mid, snapshot_id=run_id, attempt=claim["attempts"])
        except Exception:
            dispatcher.finish(db, claim, time.time, "FAILED", error="Sandbox comparison failed")
            raise
        dispatcher.finish(db, claim, time.time, "ACKED", result=result)
        stamp("durable_acknowledgment")
        row = db.execute("SELECT message_id, status, attempts FROM outbox WHERE message_id=?", (mid,)).fetchone()
    return result, dict(row)


class Laboratory:
    def __init__(self, root=None):
        self.root = Path(root or os.environ.get("DEMO_DATA_DIR", "/app/data/simulation")).resolve()
        self.lock = threading.RLock()
        self.current = None
        self.active = False

    def status(self):
        with self.lock:
            run = self.current or {}
            return {"run_id": run.get("run_id"), "state": run.get("state", "READY"), "active": self.active}

    def start(self, scenario_id, dataset_size):
        if scenario_id not in scenarios.AVAILABLE or type(dataset_size) is not int or dataset_size not in scenarios.SIZES:
            raise ValueError("Unsupported simulation")
        with self.lock:
            if self.active:
                raise Busy()
            historical = [Path("/app/data/generated"), Path(__file__).resolve().parents[1] / "data/generated"]
            historical.extend(Path(os.environ[k]).resolve().parent for k in
                              ("OUTBOX_DB_PATH", "ALERT_DB_PATH", "RECONCILIATION_REPORT_PATH", "BENCHMARK_REPORT_PATH")
                              if os.environ.get(k))
            if any(self.root.is_relative_to(path.resolve()) for path in historical):
                raise ValueError("Sandbox overlaps historical evidence")
            rid = uuid.uuid4().hex
            run = {"run_id": rid, "scenario_id": scenario_id, "dataset_size": dataset_size,
                   "execution_mode": "LOCAL_SANDBOX_FULL_SNAPSHOT", "timestamps": {}, "events": [],
                   "limitations": ["In-memory synthetic stores and modeled application bodies.",
                                   "No satellite, HTTP data transfer or native CDC.",
                                   "Local timings cannot certify the production SLA."]}
            directory = self.root / rid
            directory.mkdir(mode=0o700, parents=True, exist_ok=False)
            self.current, self.active = run, True
            event(run, "INITIALIZING", "orchestrator", "Run accepted", outcome="STARTED")
            try:
                threading.Thread(target=self._execute, args=(run, directory), daemon=True).start()
            except RuntimeError:
                event(run, "FAILED", "orchestrator", "Worker unavailable", "ERROR", "FAILED")
                self.active = False
                raise
            return rid

    def reset(self):
        # Reset the controller selection. Previous isolated evidence stays addressable.
        with self.lock:
            if self.active:
                raise Busy()
            self.current = None
            return self.status()

    def get(self, rid):
        if not re.fullmatch("[a-f0-9]{32}", rid):
            raise KeyError(rid)
        with self.lock:
            if self.current and self.current["run_id"] == rid:
                return deepcopy(self.current)
            file = self.root / rid / "evidence.json"
            if file.resolve() != file or not file.is_file():
                raise KeyError(rid)
            return json.loads(file.read_text(encoding="utf-8"))

    def _execute(self, run, directory):
        start = time.perf_counter()
        ticks = {}

        def stamp(name):
            with self.lock:
                ticks[name] = time.perf_counter()
                run["timestamps"][name] = utc()

        def record(stage, component, text, **kwargs):
            with self.lock:
                event(run, stage, component, text, **kwargs)

        try:
            shore, ship = scenarios.baseline(run["dataset_size"])
            stamp("baseline_initialized")
            record("INJECTING", "fixtures", "Synthetic baseline initialized")
            changed = run["scenario_id"] != "HEALTHY_BASELINE"
            if changed:
                stamp("source_change_injection")
            scenarios.inject(run["scenario_id"], shore, ship)
            record("RECONCILING", "fixtures", "Scenario changes applied" if changed else "Clean baseline retained")
            result, queue = local_queue_compare(directory, shore, ship, run["run_id"], stamp, record)
            record("GENERATING_ALERTS", "dispatcher", "Queue acknowledgment persisted")
            queue_path, alert_path = directory / "queue.db", directory / "alerts.db"
            stamp("alert_generation_start")
            counts = alerts.run("generate", queue_path, alert_path)
            stamp("alert_persistence_completion")
            if counts["invalid_results_skipped"] or counts["total_alerts"] != result["exception_count"]:
                raise ValueError("Incomplete persisted observations")
            observations = alerts.run("list", queue_path, alert_path)
            for alert in observations:
                record("GENERATING_ALERTS", "alerts", f"{alert['severity']} alert persisted for {alert['record_id']}",
                       severity=alert["severity"])
            latency = ticks["alert_persistence_completion"] - ticks["source_change_injection"] if changed else None
            with self.lock:
                run.update(comparison=result, queue=queue, alerts=observations,
                           severity_counts=counts["severity_counts"], sla=assessment(latency),
                           timings_seconds={
                               "reconciliation": ticks["reconciliation_completion"] - ticks["reconciliation_start"],
                               "alert_generation": ticks["alert_persistence_completion"] - ticks["alert_generation_start"],
                               "source_change_to_alert": latency,
                               "end_to_end": time.perf_counter() - start})
                event(run, "COMPLETED", "orchestrator", "Simulation completed")
                self._save(run, directory)
                self.active = False
        except Exception:
            with self.lock:
                event(run, "FAILED", "orchestrator", "Simulation stage failed", "ERROR", "FAILED")
                try:
                    self._save(run, directory)
                except OSError:
                    # Retain sanitized failure evidence in memory if storage is unavailable.
                    pass
                finally:
                    self.active = False

    @staticmethod
    def _save(run, directory):
        temp = directory / "evidence.tmp"
        temp.write_text(json.dumps(run, allow_nan=False), encoding="utf-8")
        temp.replace(directory / "evidence.json")

