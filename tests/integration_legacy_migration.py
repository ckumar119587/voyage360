
import os
import json
import sqlite3

from contextlib import closing

from src.outbox import connect


DB_PATH = "/queue/migration-test.db"

EXPECTED_MESSAGE_ID = (
    "232e9182a20e4be485cdfa25b58f1ea5"
)

NEW_COLUMNS = {
    "claim_token",
    "lease_expires_at",
    "next_attempt_at"
}


def read_state(connection):

    connection.row_factory = sqlite3.Row

    columns = {
        row["name"]
        for row in connection.execute(
            "PRAGMA table_info(outbox)"
        )
    }

    messages = [
        dict(row)
        for row in connection.execute(
            "SELECT * FROM outbox ORDER BY message_id"
        )
    ]

    return columns, messages


def main():

    if os.environ.get("OUTBOX_DB_PATH") != DB_PATH:

        raise RuntimeError(
            "Isolated migration database required"
        )

    print("LEGACY OUTBOX MIGRATION TEST")

    # 1. Inspect the original schema before migration.

    with closing(sqlite3.connect(DB_PATH)) as db:

        old_columns, old_messages = read_state(db)

    assert len(old_messages) == 1

    old_message = old_messages[0]

    assert old_message["message_id"] == EXPECTED_MESSAGE_ID
    assert old_message["status"] == "ACKED"
    assert old_message["attempts"] == 2
    assert old_message["result"] is not None

    assert NEW_COLUMNS.isdisjoint(old_columns)

    print("Original message:", old_message["message_id"])
    print("Original status:", old_message["status"])
    print("Original attempts:", old_message["attempts"])
    print("Original columns:", len(old_columns))

    # 2. Execute the new schema migration.

    with closing(connect()) as db:

        new_columns, new_messages = read_state(db)

        integrity = db.execute(
            "PRAGMA integrity_check"
        ).fetchone()[0]

    assert integrity == "ok"

    assert new_columns == old_columns | NEW_COLUMNS

    assert len(new_messages) == len(old_messages)

    # 3. Verify all historical fields are preserved.

    for old, new in zip(old_messages, new_messages):

        for column in old_columns:

            assert old[column] == new[column], (
                f"Historical data changed: {column}"
            )

    result = json.loads(new_messages[0]["result"])

    assert result["exception_count"] == 6

    print("New columns:", sorted(NEW_COLUMNS))
    print("Historical message preserved: YES")
    print("Historical result preserved: YES")
    print("Historical exceptions:", result["exception_count"])
    print("Database integrity:", integrity)

    # 4. Reopen the upgraded database.
    #    Migration must be repeatable.

    with closing(connect()) as db:

        repeated_columns, repeated_messages = read_state(db)

    assert repeated_columns == new_columns
    assert repeated_messages == new_messages

    print("Repeated migration: PASS")
    print("PASS: Legacy outbox migration")


if __name__ == "__main__":

    main()