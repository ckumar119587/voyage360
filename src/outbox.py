
import os
import json
import uuid
import sqlite3
import argparse

from pathlib import Path
from datetime import datetime, timezone
from contextlib import closing

from src.delta import (
    identify_delta,
    read_local_manifest,
    load_checkpoint,
)


# ============================================================
# 1. CONFIGURATION
# ============================================================

DATA_DIR = Path("/app/data/generated")

DB_PATH = DATA_DIR / "reconciliation_outbox.db"

REPORT_PATH = DATA_DIR / "activity04_verified_report.json"


def utc_now():

    return datetime.now(timezone.utc).isoformat()


# ============================================================
# 2. INITIALIZE PERSISTENT OUTBOX
# ============================================================

def connect(path=None):
    """Open the queue and atomically upgrade legacy databases in place."""
    path = Path(path if path is not None else os.environ.get("OUTBOX_DB_PATH", DB_PATH))
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=10)
    connection.row_factory = sqlite3.Row
    try:
        connection.execute("PRAGMA synchronous = FULL")
        with connection:
            connection.execute("BEGIN IMMEDIATE")
            initialize_schema(connection)
    except BaseException:
        connection.close()
        raise
    return connection


def initialize_schema(connection):
    connection.execute("""
        CREATE TABLE IF NOT EXISTS outbox (
            message_id TEXT PRIMARY KEY,

            message_type TEXT NOT NULL,

            payload TEXT NOT NULL,

            status TEXT NOT NULL
                DEFAULT 'PENDING'
                CHECK (
                    status IN (
                        'PENDING',
                        'PROCESSING',
                        'ACKED',
                        'FAILED'
                    )
                ),

            attempts INTEGER NOT NULL DEFAULT 0,

            created_at TEXT NOT NULL,

            updated_at TEXT NOT NULL,

            last_error TEXT,

            result TEXT
        )
    """)
    columns = {row[1] for row in connection.execute("PRAGMA table_info(outbox)")}
    for column, sql_type in (("claim_token", "TEXT"), ("lease_expires_at", "REAL"),
                             ("next_attempt_at", "REAL")):
        if column not in columns:
            connection.execute(f"ALTER TABLE outbox ADD COLUMN {column} {sql_type}")


# ============================================================
# 3. IDENTIFY LOCAL DELTA
# ============================================================

def get_delta(side):

    path = DATA_DIR / f"{side}_checkpoint.json"

    previous = load_checkpoint(
        path,
        side
    )

    current = read_local_manifest(
        side
    )

    return identify_delta(
        previous,
        current
    )


# ============================================================
# 4. LOAD PREVIOUS RECONCILIATION EXCEPTIONS
# ============================================================

def get_open_exceptions(report_path):

    with report_path.open(
        "r",
        encoding="utf-8"
    ) as file:

        report = json.load(file)

    exceptions = report["exceptions"]

    if not isinstance(exceptions, list):

        raise ValueError(
            "Invalid reconciliation report"
        )

    record_ids = set()

    for exception in exceptions:

        record_id = exception["record_id"]

        if (
            not isinstance(record_id, str)
            or not record_id.strip()
        ):

            raise ValueError(
                "Invalid exception record ID"
            )

        record_ids.add(record_id)

    return record_ids


# ============================================================
# 5. BUILD RECONCILIATION CANDIDATES
# ============================================================

def build_candidates(report_path):

    shore_delta = get_delta("shore")

    ship_delta = get_delta("ship")

    open_exceptions = get_open_exceptions(
        report_path
    )

    candidates = sorted(
        set(shore_delta["selected_record_ids"])
        | set(ship_delta["selected_record_ids"])
        | open_exceptions
    )

    return {
        "shore_delta_count": shore_delta["delta_count"],

        "ship_delta_count": ship_delta["delta_count"],

        "open_exception_count": len(open_exceptions),

        "candidate_count": len(candidates),

        "record_ids": candidates
    }


# ============================================================
# 6. ENQUEUE A DURABLE MESSAGE
# ============================================================

def enqueue(connection, payload):

    message_id = uuid.uuid4().hex

    timestamp = utc_now()

    with connection:

        connection.execute("""
            INSERT INTO outbox (
                message_id,
                message_type,
                payload,
                status,
                attempts,
                created_at,
                updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (
            message_id,
            "RECONCILIATION_REQUEST",
            json.dumps(
                payload,
                sort_keys=True,
                separators=(",", ":")
            ),
            "PENDING",
            0,
            timestamp,
            timestamp
        ))

    return message_id


# ============================================================
# 7. DISPLAY PERSISTED MESSAGES
# ============================================================

def list_messages(connection):

    rows = connection.execute("""
        SELECT *
        FROM outbox
        ORDER BY created_at, message_id
    """).fetchall()

    messages = []

    for row in rows:

        message = dict(row)
        message.pop("claim_token", None)

        message["payload"] = json.loads(
            message["payload"]
        )

        if message["result"] is not None:

            message["result"] = json.loads(
                message["result"]
            )

        messages.append(message)

    return messages


# ============================================================
# 8. OUTBOX STATUS SUMMARY
# ============================================================

def get_status(connection):

    rows = connection.execute("""
        SELECT status, COUNT(*) AS count
        FROM outbox
        GROUP BY status
    """).fetchall()

    summary = {
        "PENDING": 0,
        "PROCESSING": 0,
        "ACKED": 0,
        "FAILED": 0
    }

    for row in rows:

        summary[row["status"]] = row["count"]

    summary["total_messages"] = sum(
        summary.values()
    )

    return summary


# ============================================================
# 9. COMMAND-LINE INTERFACE
# ============================================================

def main():

    parser = argparse.ArgumentParser(
        description="VOYAGE 360 Durable Outbox"
    )

    parser.add_argument(
        "action",
        choices=[
            "enqueue",
            "list",
            "status"
        ]
    )

    parser.add_argument(
        "--report",
        type=Path,
        default=REPORT_PATH
    )

    args = parser.parse_args()

    with closing(connect()) as connection:

        if args.action == "enqueue":

            payload = build_candidates(
                args.report
            )

            if payload["candidate_count"] == 0:

                print(
                    "No reconciliation candidates"
                )

                return

            if payload["candidate_count"] > 1000:

                raise ValueError(
                    "Candidate batch exceeds "
                    "current API limit of 1000 IDs"
                )

            message_id = enqueue(
                connection,
                payload
            )

            result = {
                "message_id": message_id,
                "status": "PENDING",
                "payload": payload,
                "database": str(DB_PATH)
            }

        elif args.action == "list":

            result = list_messages(
                connection
            )

        else:

            result = get_status(
                connection
            )

        print(
            json.dumps(
                result,
                indent=2
            )
        )


# ============================================================
# 10. APPLICATION ENTRY POINT
# ============================================================

if __name__ == "__main__":

    main()