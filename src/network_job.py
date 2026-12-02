"""Fixed worker entry points; the parent enforces a wall-clock deadline."""
import json
import sys
import time
from contextlib import closing

from src import dispatcher, outbox


def full_comparison():
    from src.ship_service import KEY, build_manifest, compare_manifests, fetch_manifest, read_postgresql

    start = time.perf_counter()
    shore, snapshot, size, elapsed = fetch_manifest()
    records = read_postgresql()
    result = compare_manifests(shore, build_manifest(records, KEY), records, snapshot)
    result.update(scope="DISTRIBUTED_FULL_PROCESSING_ONLY", snapshot_id=snapshot,
                  manifest_bytes_received=size, manifest_request_seconds=elapsed,
                  total_exchange_bytes=size + result["field_request_bytes"] + result["field_response_bytes"],
                  total_processing_seconds=time.perf_counter()-start)
    return result


if __name__ == "__main__":
    if sys.argv[1:] == ["full"]:
        result = full_comparison()
    elif sys.argv[1:] == ["dispatch"]:
        with closing(outbox.connect()) as db:
            result = dispatcher.dispatch_once(db)
    else:
        raise SystemExit(2)
    print(json.dumps(result, allow_nan=False))

