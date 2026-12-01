
import os
from collections import Counter

from src.check_connections import (
    mongo_connection,
    postgres_connection,
)
from src.generate_data import generate_records


def read_mongodb():
    with mongo_connection() as client:
        collection = client[
            os.environ["MONGO_DB"]
        ]["business_records"]

        return {
            record["record_id"]: record
            for record in collection.find({}, {"_id": 0})
        }


def read_postgresql():
    connection = postgres_connection()

    try:
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT record_id, domain, version,
                       updated_at, payload
                FROM business_records
            """)

            return {
                row[0]: {
                    "record_id": row[0],
                    "domain": row[1],
                    "version": row[2],
                    "updated_at": row[3],
                    "payload": row[4],
                }
                for row in cursor.fetchall()
            }
    finally:
        connection.close()


def verify_store(name, actual, expected):
    print(f"\n{name}: {len(actual):,} records")

    counts = Counter(
        r["domain"] for r in actual.values()
    )

    for domain, count in sorted(counts.items()):
        print(f"  {domain}: {count:,}")

    if actual.keys() != expected.keys():
        missing = expected.keys() - actual.keys()
        extra = actual.keys() - expected.keys()

        raise ValueError(
            f"{name}: {len(missing)} missing, "
            f"{len(extra)} unexpected records"
        )

    mismatches = [
        key for key in expected
        if actual[key] != expected[key]
    ]

    if mismatches:
        raise ValueError(
            f"{name}: {len(mismatches)} mismatches. "
            f"First: {mismatches[0]}"
        )

    print(f"[PASS] {name} matches expected baseline")


def main():
    expected = {
        r["record_id"]: r
        for r in generate_records()
    }

    shore = read_mongodb()
    ship = read_postgresql()

    verify_store("MongoDB", shore, expected)
    verify_store("PostgreSQL", ship, expected)

    if shore != ship:
        raise ValueError("Cross-system mismatch")

    print("\n[PASS] Cross-system baseline equality")
    print("[PASS] All 20,000 records validated")


if __name__ == "__main__":
    main()