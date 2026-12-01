
import os
from collections import Counter

from src.check_connections import (
    mongo_connection,
    postgres_connection,
)
from src.generate_data import generate_records
from src.contracts import validate_record


BASELINE_COUNTS = {"voyage": 1, "guest": 6666, "financial": 6667, "kyc": 6666}


def baseline_index(records):
    counts = Counter(record["domain"] for record in records)
    if counts != BASELINE_COUNTS:
        raise ValueError(f"Unexpected baseline domain counts: {counts}")
    indexed = {record["record_id"]: record for record in records}
    if len(indexed) != sum(counts.values()):
        raise ValueError("Duplicate baseline record identifier")
    return indexed


def index_documents(documents):
    records = {}
    for document in documents:
        record_id = document.get("record_id")
        if not isinstance(record_id, str) or document.pop("_id") != record_id:
            raise ValueError("MongoDB document and business identifiers differ")
        if record_id in records:
            raise ValueError("Duplicate MongoDB business identifier")
        records[record_id] = document
    return records


def read_mongodb():
    with mongo_connection() as client:
        collection = client[
            os.environ["MONGO_DB"]
        ]["business_records"]

        return index_documents(collection.find({}))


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
                for row in cursor
            }
    finally:
        connection.close()


def verify_store(name, actual, expected):
    print(f"\n{name}: {len(actual):,} records")

    counts = Counter()
    for record_id, record in actual.items():
        try:
            validate_record(record)
        except ValueError as error:
            raise ValueError(f"{name}: {record_id}: {error}") from error
        counts[record["domain"]] += 1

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


def verify_baselines(expected):
    verify_store("MongoDB", read_mongodb(), expected)
    verify_store("PostgreSQL", read_postgresql(), expected)

    print("\n[PASS] Cross-system baseline equality")
    print(f"[PASS] All {len(expected):,} records validated")


def main():
    verify_baselines(baseline_index(generate_records()))


if __name__ == "__main__":
    main()
