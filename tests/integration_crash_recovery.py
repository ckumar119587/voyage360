
import subprocess
import sys
import time

from contextlib import closing
from unittest.mock import patch

from src import dispatcher
from src.outbox import connect, enqueue


def main():

    print("CRASH RECOVERY INTEGRATION TEST")
    print("=" * 50)

    # 1. Create a synthetic reconciliation job.

    with closing(connect()) as db:

        message_id = enqueue(
            db,
            {"record_ids": ["SYNTHETIC-1"]}
        )

    print("Message created:", message_id)

    # 2. Start an independent dispatcher process.
    #    Terminate immediately after the claim commits.

    child = """
import os
import time

from src.dispatcher import Policy, claim_message
from src.outbox import connect

db = connect()

message = claim_message(
    db,
    Policy(lease_seconds=2),
    time.time
)

assert message is not None

print("Child claimed message:", message["message_id"], flush=True)
print("Simulating abrupt process termination", flush=True)

os._exit(77)
"""

    process = subprocess.run([
        sys.executable,
        "-B",
        "-c",
        child
    ])

    assert process.returncode == 77

    print("Child exit code:", process.returncode)

    # 3. Inspect the persisted message.

    with closing(connect()) as db:

        row = db.execute("""
            SELECT *
            FROM outbox
            WHERE message_id = ?
        """, (message_id,)).fetchone()

        assert row["status"] == "PROCESSING"
        assert row["attempts"] == 1

        original_token = row["claim_token"]

        print("Persisted status:", row["status"])
        print("Persisted attempts:", row["attempts"])

        # 4. Wait until the abandoned lease expires.

        remaining = max(
            0,
            row["lease_expires_at"] - time.time()
        )

        print("Waiting for abandoned lease expiry")

        time.sleep(remaining + 0.1)

        # 5. Recover using the replacement dispatcher.
        #    Network comparison is mocked.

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

        print("Recovered message:", message_id)
        print("Final status:", row["status"])
        print("Final attempts:", row["attempts"])

        # 6. Ensure acknowledged work is not repeated.

        outcome = dispatcher.dispatch_once(db)

        assert outcome["status"] == "IDLE"

        print("Subsequent dispatch:", outcome["status"])

    print("=" * 50)
    print("PASS: Abrupt process crash recovery")


if __name__ == "__main__":

    main()