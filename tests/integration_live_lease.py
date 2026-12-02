
import os
import json
import time
import subprocess
import sys
import sqlite3

from contextlib import closing
from src.outbox import connect, enqueue


def main():

    # Safety: never use the demonstration outbox.

    path = os.environ.get("OUTBOX_DB_PATH")

    if path != "/queue/live-test.db":
        raise RuntimeError("Isolated test database required")

    if os.environ.get("SHORE_URL") != "http://toxiproxy:8667":
        raise RuntimeError("Toxiproxy route required")

    print("LIVE LEASE RENEWAL TEST", flush=True)

    # Prepare a larger reconciliation scope.

    record_ids = [
        f"FIN-{i:06d}"
        for i in range(1, 801)
    ]

    record_ids += [
        "GST-000004",
        "GST-EXTRA-DEMO",
        "KYC-000003",
        "VYG-0001"
    ]

    with closing(connect()) as db:

        count = db.execute(
            "SELECT COUNT(*) FROM outbox"
        ).fetchone()[0]

        assert count == 0, "Test queue must be empty"

        message_id = enqueue(db, {
            "record_ids": record_ids
        })

    print("Message ID:", message_id, flush=True)
    print("Requested records:", len(record_ids), flush=True)

    # Start the real dispatcher in another process.

    started = time.perf_counter()

    process = subprocess.Popen([
        sys.executable,
        "-B",
        "-m",
        "src.dispatcher"
    ])

    initial_expiry = None
    latest_expiry = None
    initial_token = None
    renewals = 0

    try:

        with closing(sqlite3.connect(path)) as db:

            db.row_factory = sqlite3.Row

            while process.poll() is None:

                row = db.execute("""
                    SELECT *
                    FROM outbox
                    WHERE message_id = ?
                """, (message_id,)).fetchone()

                if row["status"] == "PROCESSING":

                    expiry = row["lease_expires_at"]
                    token = row["claim_token"]

                    if initial_expiry is None:

                        initial_expiry = expiry
                        latest_expiry = expiry
                        initial_token = token

                        print(
                            "Initial lease observed",
                            flush=True
                        )

                    else:

                        assert token == initial_token

                        if expiry > latest_expiry:

                            latest_expiry = expiry
                            renewals += 1

                            print(
                                "Lease renewal observed:",
                                renewals,
                                flush=True
                            )

                if time.perf_counter() - started > 60:

                    raise TimeoutError(
                        "Integration test exceeded 60 seconds"
                    )

                time.sleep(0.15)

    finally:

        if process.poll() is None:
            process.kill()

        process.wait()

    assert process.returncode == 0

    elapsed = time.perf_counter() - started

    # Verify the durable reconciliation result.

    with closing(connect()) as db:

        row = db.execute("""
            SELECT *
            FROM outbox
            WHERE message_id = ?
        """, (message_id,)).fetchone()

        assert row["status"] == "ACKED"
        assert row["attempts"] == 1

        result = json.loads(row["result"])

        assert result["exception_count"] == 6
        assert result["matched_records"] == 798
        assert result["requested_records"] == 804

    assert renewals >= 1, "No lease renewal observed"

    assert elapsed > 4, (
        "Test did not exceed the initial lease duration"
    )

    print("=" * 50)
    print("Message ID:", message_id)
    print("Final status:", row["status"])
    print("Attempts:", row["attempts"])
    print("Lease renewals observed:", renewals)
    print("Exceptions detected:", result["exception_count"])
    print("Matched records:", result["matched_records"])
    print("Total elapsed seconds:", round(elapsed, 4))
    print("PASS: Live HTTP reconciliation with lease renewal")


if __name__ == "__main__":
    main()