
import os
import json
import argparse

from pathlib import Path
from datetime import datetime, timezone

from src.fingerprints import build_manifest


# ============================================================
# 1. IDENTIFY CHANGED RECORDS
# ============================================================

def identify_delta(previous, current):

    previous_ids = set(previous)
    current_ids = set(current)

    added = sorted(
        current_ids - previous_ids
    )

    deleted = sorted(
        previous_ids - current_ids
    )

    common = previous_ids & current_ids

    modified = sorted(
        i for i in common
        if previous[i]["fingerprint"]
        != current[i]["fingerprint"]
    )

    unchanged = sorted(
        common - set(modified)
    )

    selected_ids = sorted(
        set(added)
        | set(deleted)
        | set(modified)
    )

    return {
        "previous_records": len(previous),
        "current_records": len(current),

        "added_count": len(added),
        "deleted_count": len(deleted),
        "modified_count": len(modified),
        "unchanged_count": len(unchanged),

        "delta_count": len(selected_ids),

        "added": added,
        "deleted": deleted,
        "modified": modified,

        "selected_record_ids": selected_ids
    }


# ============================================================
# 2. READ LOCAL DATABASE
# ============================================================

def read_local_manifest(side):

    key = bytes.fromhex(
        os.environ["RECONCILIATION_HMAC_KEY"]
    )

    if len(key) != 32:
        raise ValueError(
            "Expected a 256-bit HMAC key"
        )

    if side == "shore":

        from src.verify_data import read_mongodb

        records = read_mongodb()

    elif side == "ship":

        from src.verify_data import read_postgresql

        records = read_postgresql()

    else:

        raise ValueError(
            "Invalid database side"
        )

    return build_manifest(records, key)


# ============================================================
# 3. INITIALIZE CHECKPOINT
# ============================================================

def initialize_checkpoint(path, side, manifest):

    path.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    checkpoint = {
        "schema_version": 1,
        "side": side,

        "created_at": datetime.now(
            timezone.utc
        ).isoformat(),

        "manifest": manifest
    }

    # Exclusive creation prevents accidental overwrite.

    with path.open(
        "x",
        encoding="utf-8"
    ) as file:

        json.dump(
            checkpoint,
            file,
            separators=(",", ":"),
            sort_keys=True
        )

    print("Checkpoint created:", path)
    print("Database side:", side)
    print("Records:", len(manifest))


# ============================================================
# 4. READ EXISTING CHECKPOINT
# ============================================================

def load_checkpoint(path, side):

    with path.open(
        "r",
        encoding="utf-8"
    ) as file:

        checkpoint = json.load(file)

    if checkpoint["schema_version"] != 1:

        raise ValueError(
            "Unsupported checkpoint schema"
        )

    if checkpoint["side"] != side:

        raise ValueError(
            "Checkpoint database side mismatch"
        )

    manifest = checkpoint["manifest"]

    if not isinstance(manifest, dict):

        raise ValueError(
            "Invalid checkpoint manifest"
        )

    return manifest


# ============================================================
# 5. IN-MEMORY DELTA VALIDATION
# ============================================================

def self_test():

    previous = {
        "REC-001": {
            "version": 1,
            "fingerprint": "hash-a1"
        },
        "REC-002": {
            "version": 1,
            "fingerprint": "hash-b1"
        },
        "REC-003": {
            "version": 1,
            "fingerprint": "hash-c1"
        }
    }

    current = {
        "REC-001": {
            "version": 1,
            "fingerprint": "hash-a1"
        },
        "REC-002": {
            "version": 1,
            "fingerprint": "hash-b2"
        },
        "REC-004": {
            "version": 1,
            "fingerprint": "hash-d1"
        }
    }

    result = identify_delta(
        previous,
        current
    )

    assert result["added"] == ["REC-004"]

    assert result["deleted"] == ["REC-003"]

    assert result["modified"] == ["REC-002"]

    assert result["unchanged_count"] == 1

    assert result["delta_count"] == 3

    assert identify_delta(
        previous,
        previous
    )["delta_count"] == 0

    print("Delta identification self-test: PASSED")

    print(
        json.dumps(
            result,
            indent=2
        )
    )


# ============================================================
# 6. COMMAND-LINE INTERFACE
# ============================================================

def main():

    parser = argparse.ArgumentParser(
        description="VOYAGE 360 Delta Identification"
    )

    parser.add_argument(
        "--side",
        choices=["shore", "ship"]
    )

    parser.add_argument(
        "--initialize",
        action="store_true"
    )

    parser.add_argument(
        "--self-test",
        action="store_true"
    )

    args = parser.parse_args()

    if args.self_test:

        self_test()
        return

    if args.side is None:

        parser.error(
            "--side is required"
        )

    path = Path(
        "/app/data/generated"
    ) / f"{args.side}_checkpoint.json"

    current = read_local_manifest(
        args.side
    )

    if args.initialize:

        initialize_checkpoint(
            path,
            args.side,
            current
        )

        return

    previous = load_checkpoint(
        path,
        args.side
    )

    result = identify_delta(
        previous,
        current
    )

    result["side"] = args.side

    result["checkpoint"] = str(path)

    print(
        json.dumps(
            result,
            indent=2
        )
    )


if __name__ == "__main__":

    main()