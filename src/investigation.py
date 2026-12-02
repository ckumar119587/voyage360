"""Read-only VOYAGE evidence adapters and the prototype investigation policy."""
import json
import re
import sqlite3
from contextlib import closing
from dataclasses import asdict
from itertools import islice
from pathlib import Path

from src.operational_events import WINDOW, correlate, event, identifier, synthetic

CONFIG = Path(__file__).resolve().parents[1] / "config" / "investigation.json"
RUN_ID = re.compile(r"[0-9a-f]{32}")
DOMAINS = {"guest", "kyc", "financial", "voyage"}
KINDS = {"MISSING_ON_SHIP", "FIELD_MISMATCH", "STALE_SHIP", "SHIP_AHEAD", "UNEXPECTED_ON_SHIP"}
NETWORK = {
    "CONNECTED": ("network", "INFO", "Shore health check succeeded through the dedicated route."),
    "DISCONNECTED": ("network", "HIGH", "Runner confirmed the dedicated listener was disabled."),
    "COMPARING": ("sync", "INFO", "Runner started a comparison job."),
    "PENDING": ("sync", "HIGH", "Dispatcher scheduled another attempt."),
    "RESTORED": ("sync", "INFO", "Runner recorded the restored workflow state."),
    "GENERATING_ALERTS": ("sync", "INFO", "Dispatcher acknowledged the original message."),
    "COMPLETED": ("sync", "INFO", "The network job completed."),
    "FAILED": ("sync", "HIGH", "The network job reported failure."),
    "RESET": ("network", "INFO", "The dedicated route was reset.")
}
SOURCE_ERRORS = (OSError, ValueError, TypeError, KeyError, sqlite3.Error, OverflowError, RecursionError)


def alert_event(row, run_id=None):
    domain, kind, severity = row["domain"], row["exception_type"], row["severity"]
    if domain not in DOMAINS or kind not in KINDS or severity not in {"LOW", "MEDIUM", "HIGH", "CRITICAL"}:
        raise ValueError("Unknown alert classification")
    return event("VOYAGE alerts", "alert/" + identifier(row["alert_id"]), row["alert_created_at"],
                 domain, kind, severity, "Reconciliation reported " + kind.lower().replace("_", " ") + ".",
                 "observed", run_id=run_id, correlation_id=identifier(row["source_message_id"]),
                 record_id=identifier(row["record_id"]), domain=domain,
                 voyage_id=row["record_id"] if domain == "voyage" else None)


def historical(path, warnings):
    events = []
    try:
        with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro", uri=True, timeout=1)) as db:
            db.row_factory = sqlite3.Row
            # Bound even the sort on an unindexed demonstration archive.
            steps = iter(range(2000))
            db.set_progress_handler(lambda: int(next(steps, None) is None), 1000)
            rows = db.execute("""SELECT alert_id, alert_created_at, source_message_id, record_id,
                domain, exception_type, severity FROM alerts ORDER BY alert_created_at DESC, alert_id LIMIT 121""")
            for index, row in enumerate(rows):
                if index == 120:
                    warnings.add("Historical alerts limited to the latest 120 observations.")
                    break
                try:
                    events.append(alert_event(row))
                except SOURCE_ERRORS:
                    warnings.add("An invalid historical observation was omitted.")
    except SOURCE_ERRORS:
        warnings.add("Historical alert evidence unavailable.")
    return events


def archived(directory, warnings):
    with (directory / "network.json").open("rb") as stream:
        raw = stream.read(1_000_001)
    if len(raw) > 1_000_000:
        raise ValueError("Oversized evidence")
    run = json.loads(raw)
    rid = directory.name
    if run["run_id"] != rid or not isinstance(run["events"], list):
        raise ValueError("Invalid run")
    events = []
    for index, item in enumerate(run["events"][:64]):
        state = item["state"]
        if state not in NETWORK:
            warnings.add("An unsupported network observation was omitted.")
            continue
        component, severity, description = NETWORK[state]
        if state == "PENDING" and item.get("description") == "Network unavailable":
            state, description = "NETWORK_RETRY", "Dispatcher recorded network unavailability and scheduled retry."
        events.append(event("VOYAGE runner", f"run/{rid}/events/{index}", item["at"],
                            component, state, severity, description, "observed",
                            run_id=rid, correlation_id=run.get("message_id")))
    alerts = run.get("alerts", [])
    if not isinstance(alerts, list):
        raise ValueError("Invalid archived alerts")
    for row in alerts[:32]:
        if row["source_message_id"] != run.get("message_id"):
            raise ValueError("Mismatched archived message")
        events.append(alert_event(row, rid))
    if len(run["events"]) > 64 or len(alerts) > 32:
        warnings.add("A network run exceeded the per-run evidence limit.")
    return events


def retrieve(alert_path, run_root, config):
    warnings = set()
    events = historical(alert_path, warnings)
    try:
        entries = list(islice(run_root.iterdir(), 129))
        if len(entries) > 128:
            raise ValueError("Archive exceeds bounded inventory")
        files = []
        for directory in entries:
            if not RUN_ID.fullmatch(directory.name) or directory.is_symlink():
                continue
            path = directory / "network.json"
            if path.is_file() and not path.is_symlink():
                files.append((path.stat().st_mtime_ns, directory))
        if len(files) > 8:
            warnings.add("Network evidence limited to the eight most recently updated runs.")
        for _, directory in sorted(files, reverse=True)[:8]:
            try:
                events.extend(archived(directory, warnings))
            except SOURCE_ERRORS:
                warnings.add("A network run had unreadable or inconsistent evidence.")
    except SOURCE_ERRORS:
        warnings.add("Network archive unavailable or above its inventory limit.")
    for item in config["fixtures"]:
        events.append(synthetic(item["source"], item["raw"]))
    return events, sorted(warnings)


def impact(components, config):
    """Return only modeled dependency paths upstream of evidenced components."""
    known = set(components) & config["services"].keys()
    reached = set(known)
    for _ in range(len(config["services"])):
        parents = {parent for parent, deps in config["dependencies"].items() if reached.intersection(deps)}
        if parents <= reached:
            break
        reached.update(parents)
    edges = [[config["services"][parent], config["services"][dep]]
             for parent, deps in config["dependencies"].items() for dep in deps
             if parent in reached and dep in reached]
    return {"evidenced": [config["services"][key] for key in sorted(known)], "depends_on": edges,
            "unknown": bool(set(components) - known) or not known}


def approval_guard(operation):
    if operation != "recommend":
        raise PermissionError("Intervention requires separate human authorization")
    return "Human approval required before intervention."


def investigate(case, config):
    items = case.events
    observations = [e for e in items if e.source == "VOYAGE alerts"]
    missing = ["Operator confirmation of business impact and current service health."]
    conflicts = list(case.conflicts)
    for alert in observations:
        if any(e.correlation_id == alert.correlation_id and e.record_id == alert.record_id
               and e.event_type != alert.event_type for e in observations):
            conflicts.append("The same comparison reported incompatible classifications for a record.")
            break
    reason = "Insufficient evidence to identify a cause."
    refs = []
    book = "review"
    if observations:
        # A case can span domains. Route to the owner of the highest-severity observation.
        priority = ("CRITICAL", "HIGH", "MEDIUM", "LOW")
        lead = min(observations, key=lambda e: (priority.index(e.severity), e.event_id))
        book = lead.domain
        missing.append("Authoritative record version and source-change history for the alerted record.")
        refs = [lead.evidence_ref]
    disabled = None
    for item in items:
        if item.event_type == "DISCONNECTED":
            disabled = item
        elif item.event_type in {"RESET", "RESTORED", "CONNECTED"}:
            disabled = None
        elif (item.event_type == "NETWORK_RETRY" and disabled and disabled.run_id
              and disabled.run_id == item.run_id and disabled.timestamp < item.timestamp
              and disabled.provenance == item.provenance == "observed"):
            reason = "The disabled demonstration route likely blocked this comparison attempt. Its role in the underlying record discrepancies is unknown."
            refs = [disabled.evidence_ref, item.evidence_ref]
            book = "network"
            break
    if conflicts:
        reason, refs, book = "Conflicting evidence requires operator review.", [], "review"
    if not observations:
        missing.append("A persisted reconciliation alert associated with this case.")
    if not refs:
        missing.append("Independent observations that explain the reported symptom.")
    runbook, owner, action = config["runbooks"][book]
    return dict(case_id=case.case_id, basis=case.basis, provenance=items[0].provenance,
                timeline=[asdict(e) for e in items], alert_refs=[e.evidence_ref for e in observations],
                impact=impact({e.component for e in items}, config), hypothesis=reason, references=refs,
                conflicts=conflicts, missing=missing, runbook=runbook, owner=owner, recommendation=action,
                approval=approval_guard("recommend"))


def report(alert_path, run_root):
    config = json.loads(CONFIG.read_text(encoding="utf-8"))
    events, warnings = retrieve(alert_path, run_root, config)
    return {"warnings": warnings, "window_minutes": int(WINDOW.total_seconds() // 60),
            "cases": [investigate(case, config) for case in correlate(events)]}
