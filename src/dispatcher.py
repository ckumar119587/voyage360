"""Run one eligible job. JSON status / exit: ACKED 0, IDLE 1,
RETRY_SCHEDULED 2, FAILED 3, dispatcher or ownership error 4.
Invoke again to process subsequent or newly eligible work.
"""
import json
import os
import sqlite3
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError

from src.outbox import connect
from src.verify_data import read_postgresql
from src.fingerprints import build_manifest


@dataclass(frozen=True)
class Policy:
    lease_seconds: int = 300
    max_attempts: int = 5
    initial_backoff: int = 5
    max_backoff: int = 300

    def __post_init__(self):
        if any(type(v) is not int or v < 1 for v in vars(self).values()):
            raise ValueError("Queue policy settings must be positive integers")

    @classmethod
    def from_env(cls):
        return cls(**{
            name: int(os.environ.get("OUTBOX_" + name.upper(), default))
            for name, default in vars(cls()).items()
        })


class InvalidJob(ValueError):
    pass


class LostClaim(RuntimeError):
    pass


def stamp(epoch):
    return datetime.fromtimestamp(epoch, timezone.utc).isoformat()


def claim_message(connection, policy, clock):
    with connection:
        connection.execute("BEGIN IMMEDIATE")
        now = clock()
        row = connection.execute("""
            SELECT * FROM outbox
            WHERE (status = 'PENDING' AND COALESCE(next_attempt_at, 0) <= ?)
               OR (status = 'PROCESSING' AND COALESCE(lease_expires_at, 0) <= ?)
            ORDER BY created_at, message_id LIMIT 1
        """, (now, now)).fetchone()
        if row is None:
            return None
        message = dict(row)
        if message["attempts"] >= policy.max_attempts:
            connection.execute("""
                UPDATE outbox SET status='FAILED', updated_at=?, last_error=?,
                    claim_token=NULL, lease_expires_at=NULL, next_attempt_at=NULL
                WHERE message_id=?
            """, (stamp(now), "Attempt limit reached", message["message_id"]))
            message["status"] = "FAILED"
            return message
        token = uuid.uuid4().hex
        connection.execute("""
            UPDATE outbox SET status='PROCESSING', attempts=attempts+1,
                updated_at=?, claim_token=?, lease_expires_at=?, next_attempt_at=NULL
            WHERE message_id=?
        """, (stamp(now), token, now + policy.lease_seconds, message["message_id"]))
        message.update(status="PROCESSING", attempts=message["attempts"] + 1,
                       claim_token=token)
        return message


def update_owned(connection, message, clock, changes):
    """Evaluate time after acquiring the writer lock, including for renewals."""
    with connection:
        connection.execute("BEGIN IMMEDIATE")
        now = clock()
        clause, values = changes(now)
        cursor = connection.execute(f"""
            UPDATE outbox SET updated_at=?, {clause}
            WHERE message_id=? AND status='PROCESSING'
                AND claim_token=? AND lease_expires_at>?
        """, (stamp(now), *values, message["message_id"], message["claim_token"], now))
        if cursor.rowcount != 1:
            raise LostClaim("Claim no longer owned")


def finish(connection, message, clock, status, result=None, error=None, delay=None):
    encoded = json.dumps(result, separators=(",", ":")) if result is not None else None
    update_owned(connection, message, clock, lambda now: (
        "status=?, result=?, last_error=?, next_attempt_at=?, claim_token=NULL, lease_expires_at=NULL",
        (status, encoded, error, None if delay is None else now + delay),
    ))


def validated_ids(message):
    if message["message_type"] != "RECONCILIATION_REQUEST":
        raise InvalidJob("Unsupported request")
    try:
        payload = json.loads(message["payload"])
    except (ValueError, TypeError, RecursionError):
        raise InvalidJob("Invalid job payload") from None
    if not isinstance(payload, dict) or "record_ids" not in payload:
        raise InvalidJob("Invalid job payload")
    ids = payload["record_ids"]
    if (not isinstance(ids, list) or not 1 <= len(ids) <= 1000
            or not all(isinstance(i, str) and i.strip() for i in ids)):
        raise InvalidJob("Invalid record identifiers")
    return sorted(set(ids))


def execute_reconciliation(record_ids):
    from src.ship_service import KEY, compare_manifests, fetch_manifest

    started = time.perf_counter()
    # Fetch selected shore fingerprints through HTTP.

    shore, snapshot_id, size, elapsed = fetch_manifest(
        record_ids
    )

    # Read the local ship database.

    records = read_postgresql()

    # Apply identical reconciliation scope.

    records = {
        i: records[i]
        for i in record_ids
        if i in records
    }

    # Generate local fingerprints.

    ship = build_manifest(
        records,
        KEY
    )

    # Reuse the existing reconciliation engine.

    result = compare_manifests(
        shore,
        ship,
        records,
        snapshot_id
    )

    result["scope"] = (
        "DURABLE_SELECTIVE_RECONCILIATION"
    )

    result["snapshot_id"] = snapshot_id

    result["requested_records"] = len(
        record_ids
    )

    result["absent_on_both"] = sorted(
        set(record_ids)
        - set(shore)
        - set(ship)
    )

    result["manifest_bytes_received"] = size

    result["total_exchange_bytes"] = (
        size
        + result["field_request_bytes"]
        + result["field_response_bytes"]
    )

    result["manifest_request_seconds"] = round(
        elapsed,
        4
    )

    result["total_processing_seconds"] = round(
        time.perf_counter() - started,
        4
    )

    return result


def compare_with_lease(connection, message, ids, policy, clock):
    # Only the invoking thread uses SQLite. The worker performs read-only I/O.
    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(execute_reconciliation, ids)
        while not wait((future,), timeout=policy.lease_seconds / 3).done:
            update_owned(connection, message, clock, lambda now: (
                "lease_expires_at=?", (now + policy.lease_seconds,),
            ))
        return future.result()


def classify(error):
    if isinstance(error, InvalidJob):
        return False, str(error)
    if isinstance(error, HTTPError):
        if error.code == 409:
            return True, "Snapshot conflict"
        if error.code in (408, 429) or 500 <= error.code < 600:
            return True, "Temporary HTTP failure"
        return False, "HTTP request rejected"
    if isinstance(error, (URLError, TimeoutError, ConnectionError)):
        return True, "Network unavailable"
    # Operational failures (including database reads) get a bounded retry.
    return True, "Comparison unavailable"


def dispatch_once(connection, policy=None, clock=time.time):
    policy = policy or Policy.from_env()
    message = claim_message(connection, policy, clock)
    if message is None:
        return {"status": "IDLE"}
    info = {"message_id": message["message_id"], "attempts": message["attempts"]}
    if message["status"] == "FAILED":
        return dict(info, status="FAILED", error="Attempt limit reached")
    try:
        ids = validated_ids(message)
        result = compare_with_lease(connection, message, ids, policy, clock)
    except (LostClaim, sqlite3.Error):
        raise
    except Exception as error:
        retry, summary = classify(error)
        if retry and message["attempts"] < policy.max_attempts:
            exponent = min(message["attempts"] - 1, policy.max_backoff.bit_length())
            delay = min(policy.max_backoff, policy.initial_backoff * 2 ** exponent)
            finish(connection, message, clock, "PENDING", error=summary, delay=delay)
            return dict(info, status="RETRY_SCHEDULED", retry_delay_seconds=delay, error=summary)
        finish(connection, message, clock, "FAILED", error=summary)
        return dict(info, status="FAILED", error=summary)
    result.update(message_id=message["message_id"], attempt=message["attempts"])
    finish(connection, message, clock, "ACKED", result=result)
    return dict(info, status="ACKED", result=result)


EXIT_CODES = {"ACKED": 0, "IDLE": 1, "RETRY_SCHEDULED": 2, "FAILED": 3, "ERROR": 4}


def main():
    try:
        with closing(connect()) as connection:
            outcome = dispatch_once(connection)
    except LostClaim:
        outcome = {"status": "ERROR", "error": "Claim no longer owned"}
    except Exception:
        outcome = {"status": "ERROR", "error": "Dispatcher unavailable"}
    print(json.dumps(outcome, indent=2))
    return EXIT_CODES[outcome["status"]]


if __name__ == "__main__":
    raise SystemExit(main())
