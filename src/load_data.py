
import os
from collections import Counter

from pymongo import ReplaceOne
from psycopg2.extras import Json, execute_values

from src.check_connections import (
    mongo_connection,
    postgres_connection,
)
from src.generate_data import generate_records


def load_mongodb(records):
    with mongo_connection() as client:
        database = client[os.environ["MONGO_DB"]]
        collection = database["business_records"]

        collection.create_index("domain")

        operations = [
            ReplaceOne(
                {"_id": record["record_id"]},
                {"_id": record["record_id"], **record},
                upsert=True,
            )
            for record in records
        ]

        collection.bulk_write(operations, ordered=False)

    print("[PASS] MongoDB baseline loaded")


def load_postgresql(records):
    connection = postgres_connection()

    try:
        with connection:
            with connection.cursor() as cursor:
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS business_records (
                        record_id TEXT PRIMARY KEY,
                        domain TEXT NOT NULL,
                        version INTEGER NOT NULL CHECK (version > 0),
                        updated_at TEXT NOT NULL,
                        payload JSONB NOT NULL
                    )
                """)

                cursor.execute("""
                    CREATE INDEX IF NOT EXISTS idx_business_domain
                    ON business_records (domain)
                """)

                rows = [
                    (
                        r["record_id"],
                        r["domain"],
                        r["version"],
                        r["updated_at"],
                        Json(r["payload"]),
                    )
                    for r in records
                ]

                execute_values(
                    cursor,
                    """
                    INSERT INTO business_records (
                        record_id,
                        domain,
                        version,
                        updated_at,
                        payload
                    ) VALUES %s
                    ON CONFLICT (record_id)
                    DO UPDATE SET
                        domain = EXCLUDED.domain,
                        version = EXCLUDED.version,
                        updated_at = EXCLUDED.updated_at,
                        payload = EXCLUDED.payload
                    """,
                    rows,
                    page_size=1000,
                )
    finally:
        connection.close()

    print("[PASS] PostgreSQL baseline loaded")


def main():
    records = generate_records()

    counts = Counter(r["domain"] for r in records)

    if len(records) != 20000:
        raise ValueError("Unexpected baseline record count")

    if len({r["record_id"] for r in records}) != len(records):
        raise ValueError("Duplicate record identifiers")

    print("Generated dataset:")

    for domain, count in sorted(counts.items()):
        print(f"  {domain}: {count:,}")

    print(f"Total: {len(records):,}")

    load_mongodb(records)
    load_postgresql(records)

    print("Baseline loading completed.")


if __name__ == "__main__":
    main()