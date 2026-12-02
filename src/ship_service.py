
import os
import json
import time
import argparse
import urllib.request
import urllib.parse

from collections import Counter

from src.verify_data import read_postgresql
from src.fingerprints import (
    build_manifest,
    canonical_bytes,
    field_fingerprints,
)


# ============================================================
# 1. CONFIGURATION
# ============================================================

KEY = bytes.fromhex(
    os.environ["RECONCILIATION_HMAC_KEY"]
)

if len(KEY) != 32:
    raise ValueError("Expected a 256-bit HMAC key")


SHORE_URL = os.environ.get(
    "SHORE_URL",
    "http://shore:8080"
).rstrip("/")


# ============================================================
# 2. FETCH FULL OR SELECTIVE MANIFEST
# ============================================================

def fetch_manifest(selected_ids=None):

    url = SHORE_URL + "/manifest"

    if selected_ids is not None:

        query = urllib.parse.urlencode(
            {"record_id": selected_ids},
            doseq=True
        )

        url += "?" + query

    started = time.perf_counter()

    with urllib.request.urlopen(
        url,
        timeout=300
    ) as response:

        data = response.read()

        snapshot_id = response.headers.get(
            "X-Snapshot-ID"
        )

    if not snapshot_id:

        raise ValueError(
            "Missing shore snapshot ID"
        )

    manifest = json.loads(data)

    if not isinstance(manifest, dict):

        raise ValueError(
            "Invalid manifest response"
        )

    # Reject records outside the requested scope.

    if selected_ids is not None:

        if not set(manifest).issubset(selected_ids):

            raise ValueError(
                "Manifest contains out-of-scope records"
            )

    elapsed = time.perf_counter() - started

    return (
        manifest,
        snapshot_id,
        len(data),
        elapsed
    )


# ============================================================
# 3. FETCH SELECTIVE FIELD FINGERPRINTS
# ============================================================

def fetch_fields(snapshot_id, record_ids):

    fields = {}

    request_bytes = 0
    response_bytes = 0

    # Request fields in bounded batches.

    for start in range(0, len(record_ids), 500):

        batch = record_ids[start:start + 500]

        body = canonical_bytes({
            "snapshot_id": snapshot_id,
            "record_ids": batch
        })

        request = urllib.request.Request(
            SHORE_URL + "/fields",
            data=body,
            headers={
                "Content-Type": "application/json"
            },
            method="POST"
        )

        with urllib.request.urlopen(
            request,
            timeout=300
        ) as response:

            data = response.read()

            returned_snapshot = response.headers.get(
                "X-Snapshot-ID"
            )

        if returned_snapshot != snapshot_id:

            raise ValueError(
                "Snapshot ID mismatch"
            )

        result = json.loads(data)

        if not isinstance(result, dict):

            raise ValueError(
                "Invalid field response"
            )

        if set(result) != set(batch):

            raise ValueError(
                "Incomplete field response"
            )

        fields.update(result)

        request_bytes += len(body)
        response_bytes += len(data)

    return (
        fields,
        request_bytes,
        response_bytes
    )


# ============================================================
# 4. COMPARE SHORE AND SHIP MANIFESTS
# ============================================================

def compare_manifests(
    shore,
    ship,
    ship_records,
    snapshot_id
):

    shore_ids = set(shore)
    ship_ids = set(ship)

    missing = sorted(
        shore_ids - ship_ids
    )

    unexpected = sorted(
        ship_ids - shore_ids
    )

    common = shore_ids & ship_ids

    different = sorted(
        i for i in common
        if shore[i]["fingerprint"]
        != ship[i]["fingerprint"]
    )

    exceptions = []

    # --------------------------------------------------------
    # Missing records
    # --------------------------------------------------------

    for i in missing:

        exceptions.append({
            "record_id": i,
            "domain": shore[i]["domain"],
            "type": "MISSING_ON_SHIP",
            "changed_fields": []
        })

    # --------------------------------------------------------
    # Unexpected records
    # --------------------------------------------------------

    for i in unexpected:

        exceptions.append({
            "record_id": i,
            "domain": ship[i]["domain"],
            "type": "UNEXPECTED_ON_SHIP",
            "changed_fields": []
        })

    # --------------------------------------------------------
    # Retrieve field fingerprints for mismatched records
    # --------------------------------------------------------

    source_fields, req_bytes, resp_bytes = fetch_fields(
        snapshot_id,
        different
    )

    # --------------------------------------------------------
    # Investigate individual field discrepancies
    # --------------------------------------------------------

    for i in different:

        source_version = shore[i]["version"]
        target_version = ship[i]["version"]

        if source_version > target_version:

            exception_type = "STALE_SHIP"

        elif source_version < target_version:

            exception_type = "SHIP_AHEAD"

        else:

            exception_type = "FIELD_MISMATCH"

        a = source_fields[i]

        b = field_fingerprints(
            ship_records[i],
            KEY
        )

        changed = sorted(
            field
            for field in set(a) | set(b)
            if a.get(field) != b.get(field)
        )

        exceptions.append({
            "record_id": i,
            "domain": shore[i]["domain"],
            "type": exception_type,
            "shore_version": source_version,
            "ship_version": target_version,
            "changed_fields": changed
        })

    # --------------------------------------------------------
    # Reconciliation summary
    # --------------------------------------------------------

    return {
        "shore_records": len(shore),
        "ship_records": len(ship),

        "matched_records": (
            len(common) - len(different)
        ),

        "exception_count": len(exceptions),

        "exception_counts": dict(
            Counter(
                e["type"] for e in exceptions
            )
        ),

        "field_request_bytes": req_bytes,
        "field_response_bytes": resp_bytes,

        "exceptions": exceptions
    }


# ============================================================
# 5. COMMAND-LINE CONFIGURATION
# ============================================================

def parse_arguments():

    parser = argparse.ArgumentParser(
        description=(
            "VOYAGE 360 Distributed Reconciliation"
        )
    )

    parser.add_argument(
        "--record-id",
        nargs="+",
        help=(
            "Reconcile only the supplied record IDs. "
            "Omit this argument for full reconciliation."
        )
    )

    args = parser.parse_args()

    if args.record_id is not None:

        if not all(
            i.strip() for i in args.record_id
        ):

            parser.error(
                "Record identifiers cannot be empty"
            )

        # Remove duplicate identifiers.

        args.record_id = sorted(
            set(args.record_id)
        )

        if len(args.record_id) > 1000:

            parser.error(
                "Maximum 1000 record IDs per request"
            )

    return args


# ============================================================
# 6. MAIN RECONCILIATION WORKFLOW
# ============================================================

def main():

    started = time.perf_counter()

    args = parse_arguments()

    selected_ids = args.record_id

    print(
        "VOYAGE 360 Distributed Reconciliation"
    )

    if selected_ids is None:

        print("Mode: FULL")

    else:

        print("Mode: SELECTIVE")

        print(
            "Requested records:",
            len(selected_ids)
        )

    # --------------------------------------------------------
    # Fetch shore manifest
    # --------------------------------------------------------

    print("Fetching shore manifest...")

    shore, snapshot_id, size, elapsed = fetch_manifest(
        selected_ids
    )

    print("Snapshot:", snapshot_id)

    # --------------------------------------------------------
    # Retrieve shipboard records
    # --------------------------------------------------------

    print("Reading shipboard PostgreSQL...")

    records = read_postgresql()

    original_ship_count = len(records)

    # IMPORTANT:
    # Apply exactly the same scope to shipboard records.

    if selected_ids is not None:

        records = {
            i: records[i]
            for i in selected_ids
            if i in records
        }

    ship = build_manifest(
        records,
        KEY
    )

    # --------------------------------------------------------
    # Perform reconciliation
    # --------------------------------------------------------

    print(
        "Comparing manifests and investigating fields..."
    )

    result = compare_manifests(
        shore,
        ship,
        records,
        snapshot_id
    )

    # --------------------------------------------------------
    # Record reconciliation scope
    # --------------------------------------------------------

    if selected_ids is None:

        result["scope"] = (
            "DISTRIBUTED_FIELD_RECONCILIATION"
        )

        result["mode"] = "FULL"

    else:

        result["scope"] = (
            "SELECTIVE_DISTRIBUTED_RECONCILIATION"
        )

        result["mode"] = "SELECTIVE"

        result["requested_records"] = len(
            selected_ids
        )

        result["requested_record_ids"] = (
            selected_ids
        )

        result["absent_on_both"] = sorted(
            set(selected_ids)
            - set(shore)
            - set(ship)
        )

    result["ship_database_records"] = (
        original_ship_count
    )

    result["snapshot_id"] = snapshot_id

    # --------------------------------------------------------
    # Communication metrics
    # --------------------------------------------------------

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

    # --------------------------------------------------------
    # Display final report
    # --------------------------------------------------------

    print(
        json.dumps(
            result,
            indent=2
        )
    )


# ============================================================
# 7. APPLICATION ENTRY POINT
# ============================================================

if __name__ == "__main__":

    main()