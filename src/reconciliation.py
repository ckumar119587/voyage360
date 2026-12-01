
import argparse
import json
import os
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from src.fingerprints import (
    build_manifest,
    canonical_bytes,
    field_fingerprints,
)

from src.verify_data import (
    read_mongodb,
    read_postgresql,
)


def reconcile(shore, ship, key):
    """Compare complete source and target inventories."""

    started = time.perf_counter()

    # 1. Shore prepares its record manifest.
    shore_manifest_bytes = canonical_bytes(
        build_manifest(shore, key)
    )

    # 2. Simulate the manifest crossing the network.
    shore_manifest = json.loads(shore_manifest_bytes)

    # 3. Ship calculates its own fingerprints locally.
    ship_manifest = build_manifest(ship, key)

    shore_ids = set(shore_manifest)
    ship_ids = set(ship_manifest)

    exceptions = []
    matched = 0
    different_ids = []

    # 4. Detect missing records.
    for record_id in sorted(shore_ids - ship_ids):
        exceptions.append({
            "record_id": record_id,
            "domain": shore_manifest[record_id]["domain"],
            "type": "MISSING_ON_SHIP",
            "changed_fields": [],
        })

    # 5. Detect unexpected shipboard records.
    for record_id in sorted(ship_ids - shore_ids):
        exceptions.append({
            "record_id": record_id,
            "domain": ship_manifest[record_id]["domain"],
            "type": "UNEXPECTED_ON_SHIP",
            "changed_fields": [],
        })

    # 6. Compare fingerprints of common records.
    for record_id in sorted(shore_ids & ship_ids):
        source = shore_manifest[record_id]
        target = ship_manifest[record_id]

        if source["fingerprint"] == target["fingerprint"]:
            matched += 1
        else:
            different_ids.append(record_id)

    # 7. Ship requests detailed field fingerprints
    # only for records that failed comparison.
    request_bytes = b""
    response_bytes = b""
    source_fields = {}

    if different_ids:
        request_bytes = canonical_bytes(different_ids)

        # Simulated request to the shore system.
        requested_ids = json.loads(request_bytes)

        # Shore returns field fingerprints, not values.
        response_bytes = canonical_bytes({
            record_id: field_fingerprints(
                shore[record_id], key
            )
            for record_id in requested_ids
        })

        source_fields = json.loads(response_bytes)

    # 8. Classify each inconsistent common record.
    for record_id in different_ids:
        source = shore_manifest[record_id]
        target = ship_manifest[record_id]

        source_version = source["version"]
        target_version = target["version"]

        if source_version > target_version:
            exception_type = "STALE_SHIP"
        elif source_version < target_version:
            exception_type = "SHIP_AHEAD"
        else:
            exception_type = "FIELD_MISMATCH"

        a = source_fields[record_id]
        b = field_fingerprints(ship[record_id], key)

        changed_fields = [
            field
            for field in sorted(set(a) | set(b))
            if a.get(field) != b.get(field)
        ]

        exceptions.append({
            "record_id": record_id,
            "domain": source["domain"],
            "type": exception_type,
            "shore_version": source_version,
            "ship_version": target_version,
            "changed_fields": changed_fields,
        })

    # 9. Calculate actual serialized payload sizes.
    raw_bytes = len(
        canonical_bytes(list(shore.values()))
    )

    manifest_bytes = len(shore_manifest_bytes)

    exchange_bytes = (
        manifest_bytes
        + len(request_bytes)
        + len(response_bytes)
    )

    reduction = (
        (1 - exchange_bytes / raw_bytes) * 100
        if raw_bytes else 0
    )

    counts = Counter(
        item["type"] for item in exceptions
    )

    duration = time.perf_counter() - started

    return {
        "generated_at": datetime.now(
            timezone.utc
        ).isoformat(),

        "scope": "FULL_SNAPSHOT_SIMULATION",
        "shore_records": len(shore),
        "ship_records": len(ship),
        "matched_records": matched,
        "exception_count": len(exceptions),
        "exception_counts": dict(counts),

        "raw_source_bytes": raw_bytes,
        "manifest_bytes": manifest_bytes,
        "field_request_bytes": len(request_bytes),
        "field_response_bytes": len(response_bytes),
        "simulated_exchange_bytes": exchange_bytes,

        "payload_reduction_percent": round(reduction, 2),
        "comparison_seconds": round(duration, 4),

        "exceptions": exceptions,
    }


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--output",
        default="/app/data/generated/reconciliation.json",
    )

    args = parser.parse_args()

    # The application reads the protected HMAC key.
    key = bytes.fromhex(
        os.environ["RECONCILIATION_HMAC_KEY"]
    )

    if len(key) != 32:
        raise ValueError("Expected a 256-bit HMAC key")

    started = time.perf_counter()

    print("VOYAGE 360 - Reconciliation engine")
    print("Reading shore-side records...")

    shore = read_mongodb()

    print("Reading shipboard records...")

    ship = read_postgresql()

    read_seconds = time.perf_counter() - started

    report = reconcile(shore, ship, key)

    report["database_read_seconds"] = round(
        read_seconds, 4
    )

    report["local_processing_seconds"] = round(
        time.perf_counter() - started, 4
    )

    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)

    output.write_text(
        json.dumps(report, indent=2),
        encoding="utf-8",
    )

    print("\n--- RECONCILIATION SUMMARY ---")
    print("Shore records:", report["shore_records"])
    print("Ship records:", report["ship_records"])
    print("Matched:", report["matched_records"])
    print("Exceptions:", report["exception_count"])

    for name, count in sorted(
        report["exception_counts"].items()
    ):
        print(f"  {name}: {count}")

    print("\n--- NETWORK PAYLOAD MODEL ---")
    print("Raw source bytes:", report["raw_source_bytes"])
    print("Manifest bytes:", report["manifest_bytes"])
    print(
        "Simulated exchange bytes:",
        report["simulated_exchange_bytes"],
    )
    print(
        "Payload reduction:",
        report["payload_reduction_percent"],
        "%",
    )

    print("\n--- PROCESSING PERFORMANCE ---")
    print(
        "Database reads:",
        report["database_read_seconds"],
        "seconds",
    )
    print(
        "Comparison:",
        report["comparison_seconds"],
        "seconds",
    )
    print(
        "Total local processing:",
        report["local_processing_seconds"],
        "seconds",
    )

    print("\nReport saved:", output)


if __name__ == "__main__":
    main()