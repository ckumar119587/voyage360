
import os
import sys
import time

from contextlib import closing
from unittest.mock import patch

from src import dispatcher
from src.dispatcher import Policy, claim_message
from src.outbox import connect, enqueue


# ============================================================
# 1. SAFETY VALIDATION
# ============================================================

def validate_environment():

    if os.environ.get("OUTBOX_DB_PATH") != "/queue/test.db":

        raise RuntimeError(
            "This test requires an isolated queue database"
        )


# ============================================================
# 2. FIRST CONTAINER: CLAIM AND CRASH
# ============================================================

def claim_and_crash():

    print("CONTAINER A: CLAIM AND CRASH", flush=True)

    with closing(connect()) as db:

        count = db.execute(
            "SELECT COUNT(*) FROM outbox"
        ).fetchone()[0]

        assert count == 0, "Expected an empty test queue"

        message_id = enqueue(
            db,
            {"record_ids": ["SYNTHETIC-VOLUME-001"]}
        )

        message = claim_message(
            db,
            Policy(lease_seconds=2),
            time.time
        )

        assert message is not None

        assert message["message_id"] == message_id

        row = db.execute("""
            SELECT *
            FROM outbox
            WHERE message_id = ?
        """, (message_id,)).fetchone()

        assert row["status"] == "PROCESSING"
        assert row["attempts"] == 1

        print("Message ID:", message_id, flush=True)

        print("Status:", row["status"], flush=True)

        print("Attempts:", row["attempts"], flush=True)

        print(
            "Simulating abrupt container termination",
            flush=True
        )

        os._exit(77)


# ============================================================
# 3. SECOND CONTAINER: RECOVER AND ACKNOWLEDGE
# ============================================================

def recover():

    print("CONTAINER B: RECOVERY")

    with closing(connect()) as db:

        rows = db.execute(
            "SELECT * FROM outbox"
        ).fetchall()

        assert len(rows) == 1

        row = rows[0]

        message_id = row["message_id"]

        assert row["status"] == "PROCESSING"
        assert row["attempts"] == 1

        print("Recovered message ID:", message_id)
        print("Persisted status:", row["status"])
        print("Persisted attempts:", row["attempts"])

        remaining = max(
            0,
            row["lease_expires_at"] - time.time()
        )

        time.sleep(remaining + 0.1)

        # Mock network processing.
        # The SQLite recovery itself is real.

        with patch.object(
            dispatcher,
            "execute_reconciliation",
            return_value={}
        ):

            outcome = dispatcher.dispatch_once(db)

        assert outcome["status"] == "ACKED"
        assert outcome["attempts"] == 2

        row = db.execute("""
            SELECT *
            FROM outbox
            WHERE message_id = ?
        """, (message_id,)).fetchone()

        assert row["status"] == "ACKED"
        assert row["attempts"] == 2
        assert row["message_id"] == message_id

        print("Final message ID:", row["message_id"])
        print("Final status:", row["status"])
        print("Final attempts:", row["attempts"])

        outcome = dispatcher.dispatch_once(db)

        assert outcome["status"] == "IDLE"

        print("Subsequent dispatch:", outcome["status"])

    print("PASS: Cross-container persistent recovery")


# ============================================================
# 4. APPLICATION ENTRY POINT
# ============================================================

if __name__ == "__main__":

    validate_environment()

    if len(sys.argv) != 2:

        raise ValueError("Expected claim or recover")

    if sys.argv[1] == "claim":

        claim_and_crash()

    elif sys.argv[1] == "recover":

        recover()

    else:

        raise ValueError("Unsupported test action")