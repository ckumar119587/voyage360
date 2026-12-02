"""Generate local operational alerts from completed reconciliation observations."""
import argparse
import hashlib
import json
import os
import re
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from src.contracts import DOMAINS


DATA = Path("/app/data/generated")
RULE_PATH = Path(__file__).resolve().parents[1] / "config" / "alert_rules.json"
SEVERITIES = ("CRITICAL", "HIGH", "MEDIUM", "LOW")
ACTIONS = {
    "financial": "Verify the settlement ledger and initiate an approved financial reconciliation workflow.",
    "kyc": "Verify document integrity with the authorized identity compliance team.",
    "guest": "Check the passenger manifest and boarding workflow.",
    "voyage": "Verify the authoritative voyage status with the ship operations team.",
}
FIELD_NAMES = {"domain", "updated_at", "version"} | {
    f"payload.{name}" for schema in DOMAINS.values() for name in schema
}
IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")
TYPE = re.compile(r"[A-Z][A-Z0-9_]{0,63}")


def load_rules():
    config = json.loads(RULE_PATH.read_text(encoding="utf-8-sig"))
    if not isinstance(config, dict) or config.get("default_severity") not in SEVERITIES:
        raise ValueError("Invalid severity configuration")
    if not isinstance(config.get("rules"), list):
        raise ValueError("Invalid rule list")
    for rule in config["rules"]:
        if (not isinstance(rule, dict) or set(rule) - {"type", "domain", "field", "severity"}
                or not isinstance(rule.get("type"), str) or not TYPE.fullmatch(rule["type"])
                or rule.get("severity") not in SEVERITIES
                or ("domain" in rule and rule["domain"] not in DOMAINS)
                or ("field" in rule and rule["field"] not in FIELD_NAMES)):
            raise ValueError("Invalid severity rule")
    return config


def severity_for(config, domain, kind, fields):
    for rule in config["rules"]:
        if (rule["type"] == kind and rule.get("domain", domain) == domain
                and ("field" not in rule or rule["field"] in fields)):
            return rule["severity"]
    return config["default_severity"]


def identifier(value):
    if not isinstance(value, str) or not IDENTIFIER.fullmatch(value):
        raise ValueError("Invalid observation identifier")
    return value


def observations(row, config, created):
    message_id = identifier(row["message_id"])
    timestamp = datetime.fromisoformat(row["updated_at"])
    if timestamp.utcoffset() is None:
        raise ValueError("Missing ACK timezone")
    result = json.loads(row["result"])
    if not isinstance(result, dict) or result.get("message_id", message_id) != message_id:
        raise ValueError("Invalid result")
    snapshot = identifier(result["snapshot_id"])
    exceptions = result["exceptions"]
    if not isinstance(exceptions, list):
        raise ValueError("Invalid exceptions")
    count = result.get("exception_count", len(exceptions))
    if type(count) is not int or count != len(exceptions):
        raise ValueError("Inconsistent exception count")
    alerts = []
    for item in exceptions:
        if not isinstance(item, dict):
            raise ValueError("Invalid exception")
        record = identifier(item["record_id"])
        domain, kind, fields = item["domain"], item["type"], item["changed_fields"]
        if (domain not in ACTIONS or not isinstance(kind, str) or not TYPE.fullmatch(kind)
                or not isinstance(fields, list) or not all(f in FIELD_NAMES for f in fields)):
            raise ValueError("Invalid exception metadata")
        fields = sorted(set(fields))
        identity = json.dumps([message_id, record, kind], separators=(",", ":")).encode()
        title = f"{domain.upper() if domain == 'kyc' else domain.capitalize()} {kind.lower().replace('_', ' ')}"
        description = f"Reconciliation reported {kind} for {record}."
        if fields:
            description += " Changed fields: " + ", ".join(fields) + "."
        alerts.append((
            hashlib.sha256(identity).hexdigest(), message_id, snapshot, record, domain, kind,
            severity_for(config, domain, kind, fields), json.dumps(fields), title, description,
            ACTIONS[domain], timestamp.isoformat(), created,
        ))
    return alerts


def initialize(db):
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='outbox'").fetchone():
        raise ValueError("Destination is an outbox")
    db.execute("""CREATE TABLE IF NOT EXISTS alerts (
        alert_id TEXT PRIMARY KEY, source_message_id TEXT NOT NULL, snapshot_id TEXT NOT NULL,
        record_id TEXT NOT NULL, domain TEXT NOT NULL, exception_type TEXT NOT NULL,
        severity TEXT NOT NULL, changed_fields TEXT NOT NULL, alert_title TEXT NOT NULL,
        description TEXT NOT NULL, recommended_action TEXT NOT NULL, source_result_timestamp TEXT NOT NULL,
        alert_created_at TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'OPEN'
    )""")
    db.execute("""CREATE TABLE IF NOT EXISTS last_generation (
        id INTEGER PRIMARY KEY CHECK(id=1), newly_generated INTEGER NOT NULL,
        duplicates INTEGER NOT NULL, invalid INTEGER NOT NULL
    )""")


def generate(db, source_path):
    config = load_rules()
    generated = duplicates = invalid = 0
    created = datetime.now(timezone.utc).isoformat()
    with closing(sqlite3.connect(source_path.as_uri() + "?mode=ro", uri=True)) as source:
        source.row_factory = sqlite3.Row
        rows = source.execute("""SELECT message_id, updated_at, result FROM outbox
            WHERE status='ACKED' AND message_type='RECONCILIATION_REQUEST'
            ORDER BY created_at, message_id""")
        for row in rows:
            try:
                batch = observations(row, config, created)
            except (KeyError, TypeError, ValueError, RecursionError, OverflowError):
                invalid += 1
                continue
            inserted = db.executemany("""INSERT INTO alerts (
                alert_id, source_message_id, snapshot_id, record_id, domain, exception_type,
                severity, changed_fields, alert_title, description, recommended_action,
                source_result_timestamp, alert_created_at
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(alert_id) DO NOTHING""", batch).rowcount
            generated += inserted
            duplicates += len(batch) - inserted
    db.execute("INSERT OR REPLACE INTO last_generation VALUES (1,?,?,?)",
               (generated, duplicates, invalid))


def summary(db):
    counts = {}
    for column in ("severity", "domain", "exception_type"):
        counts[column + "_counts"] = dict(db.execute(
            f"SELECT {column}, COUNT(*) FROM alerts GROUP BY {column} ORDER BY {column}"))
    total, opened = db.execute("SELECT COUNT(*), COUNT(CASE WHEN status='OPEN' THEN 1 END) FROM alerts").fetchone()
    run = db.execute("SELECT newly_generated, duplicates, invalid FROM last_generation WHERE id=1").fetchone()
    new, duplicates, invalid = run or (0, 0, 0)
    return dict(total_alerts=total, open_alerts=opened, newly_generated_alerts=new,
                duplicate_alerts_skipped=duplicates, invalid_results_skipped=invalid, **counts)


def run(action, source_path, alert_path):
    source_path, alert_path = Path(source_path).resolve(), Path(alert_path).resolve()
    for suffix in ("", "-wal", "-shm", "-journal"):
        reserved = Path(str(source_path) + suffix)
        if alert_path == reserved or (alert_path.exists() and reserved.exists() and alert_path.samefile(reserved)):
            raise ValueError("Alert destination overlaps source database")
    alert_path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(alert_path, timeout=15)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN IMMEDIATE" if action == "generate" else "BEGIN")
        initialize(db)
        if action == "generate":
            generate(db, source_path)
        if action == "list":
            alerts = []
            for row in db.execute("SELECT * FROM alerts ORDER BY source_result_timestamp, alert_id"):
                alert = dict(row)
                alert["changed_fields"] = json.loads(alert["changed_fields"])
                alerts.append(alert)
            return alerts
        return summary(db)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("generate", "list", "summary"))
    action = parser.parse_args(argv).action
    try:
        result = run(action, os.environ.get("OUTBOX_DB_PATH", DATA / "reconciliation_outbox.db"),
                     os.environ.get("ALERT_DB_PATH", DATA / "reconciliation_alerts.db"))
    except (sqlite3.Error, OSError, ValueError, TypeError, RecursionError):
        print(json.dumps({"error": "Unable to process alerts. Check database paths, schema and rule configuration."}))
        return 1
    print(json.dumps(result, indent=2))
    return 2 if action == "generate" and result["invalid_results_skipped"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
