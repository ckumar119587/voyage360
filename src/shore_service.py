
import os
import json
import threading
import uuid

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, parse_qs

from src.verify_data import read_mongodb
from src.fingerprints import (
    build_manifest,
    canonical_bytes,
    field_fingerprints,
)


# ============================================================
# 1. HMAC KEY CONFIGURATION
# ============================================================

KEY = bytes.fromhex(
    os.environ["RECONCILIATION_HMAC_KEY"]
)

if len(KEY) != 32:
    raise ValueError("Expected a 256-bit HMAC key")


# ============================================================
# 2. SNAPSHOT STORAGE
# ============================================================

SNAPSHOT = None
SNAPSHOT_LOCK = threading.Lock()


# ============================================================
# 3. HTTP REQUEST HANDLER
# ============================================================

class ShoreHandler(BaseHTTPRequestHandler):

    # --------------------------------------------------------
    # Send JSON response
    # --------------------------------------------------------

    def send_json(self, status, payload, snapshot_id=None):

        body = canonical_bytes(payload)

        self.send_response(status)

        self.send_header(
            "Content-Type",
            "application/json"
        )

        self.send_header(
            "Content-Length",
            str(len(body))
        )

        if snapshot_id is not None:
            self.send_header(
                "X-Snapshot-ID",
                snapshot_id
            )

        self.end_headers()
        self.wfile.write(body)

    # --------------------------------------------------------
    # Handle GET requests
    # --------------------------------------------------------

    def do_GET(self):

        global SNAPSHOT

        url = urlsplit(self.path)

        # ====================================================
        # HEALTH ENDPOINT
        # ====================================================

        if url.path == "/health":

            self.send_json(200, {
                "service": "shore",
                "status": "UP"
            })

        # ====================================================
        # FULL AND SELECTIVE MANIFEST ENDPOINT
        # ====================================================

        elif url.path == "/manifest":

            # Validate incoming query parameters.

            try:

                params = parse_qs(
                    url.query,
                    keep_blank_values=True,
                    strict_parsing=True,
                    max_num_fields=1000
                )

                selected_ids = params.get("record_id")

                if set(params) - {"record_id"}:
                    raise ValueError(
                        "Unknown query parameter"
                    )

                if selected_ids is not None:

                    if not all(
                        i.strip() for i in selected_ids
                    ):
                        raise ValueError(
                            "Empty record identifier"
                        )

            except ValueError:

                self.send_json(400, {
                    "error": "Invalid manifest query"
                })

                return

            # Read MongoDB and generate manifest.

            try:

                records = read_mongodb()

                original_count = len(records)

                # Selective manifest generation.

                if selected_ids is not None:

                    records = {
                        i: records[i]
                        for i in selected_ids
                        if i in records
                    }

                    scope = "SELECTIVE"

                else:

                    scope = "FULL"

                # Generate record-level fingerprints.

                manifest = build_manifest(records, KEY)

                # Create snapshot identifier.

                snapshot_id = uuid.uuid4().hex

                # Store captured records for subsequent
                # field-level reconciliation.

                with SNAPSHOT_LOCK:

                    SNAPSHOT = (
                        snapshot_id,
                        records
                    )

                # Operational logging.

                print(
                    "Manifest generated:",
                    len(manifest),
                    "records",
                    flush=True
                )

                print(
                    "Scope:",
                    scope,
                    "| Source records:",
                    original_count,
                    "| Snapshot:",
                    snapshot_id,
                    flush=True
                )

            except Exception:

                self.log_error(
                    "Manifest generation failed"
                )

                self.send_json(500, {
                    "error": "Manifest generation failed"
                })

                return

            # Return manifest and snapshot identifier.

            self.send_json(
                200,
                manifest,
                snapshot_id
            )

        # ====================================================
        # UNKNOWN GET ENDPOINT
        # ====================================================

        else:

            self.send_json(404, {
                "error": "Endpoint not found"
            })

    # --------------------------------------------------------
    # Handle POST requests
    # --------------------------------------------------------

    def do_POST(self):

        # ====================================================
        # FIELD FINGERPRINT ENDPOINT
        # ====================================================

        if self.path != "/fields":

            self.send_json(404, {
                "error": "Endpoint not found"
            })

            return

        # Validate incoming request.

        try:

            length = int(
                self.headers.get(
                    "Content-Length",
                    "0"
                )
            )

            if not 0 < length <= 65536:

                raise ValueError(
                    "Invalid request size"
                )

            request = json.loads(
                self.rfile.read(length)
            )

            if not isinstance(request, dict):

                raise ValueError(
                    "Invalid request"
                )

            snapshot_id = request.get("snapshot_id")
            ids = request.get("record_ids")

            if (
                not isinstance(snapshot_id, str)
                or not snapshot_id
            ):

                raise ValueError(
                    "Invalid snapshot identifier"
                )

            if (
                not isinstance(ids, list)
                or len(ids) > 1000
                or not all(
                    isinstance(i, str) and i.strip()
                    for i in ids
                )
            ):

                raise ValueError(
                    "Invalid record identifiers"
                )

        except (ValueError, TypeError):

            self.send_json(400, {
                "error": "Invalid request"
            })

            return

        # Retrieve the captured snapshot.

        with SNAPSHOT_LOCK:

            snapshot = SNAPSHOT

        # Validate snapshot availability.

        if (
            snapshot is None
            or snapshot[0] != snapshot_id
        ):

            self.send_json(409, {
                "error": "Snapshot unavailable"
            })

            return

        records = snapshot[1]

        # Validate requested records.

        if any(i not in records for i in ids):

            self.send_json(400, {
                "error": "Unknown record identifier"
            })

            return

        # Generate selective field fingerprints.

        result = {
            i: field_fingerprints(records[i], KEY)
            for i in ids
        }

        # Operational logging.

        print(
            "Field fingerprints generated:",
            len(result),
            "records",
            "| Snapshot:",
            snapshot_id,
            flush=True
        )

        # Return field fingerprints.

        self.send_json(
            200,
            result,
            snapshot_id
        )


# ============================================================
# 4. START SHORE HTTP SERVICE
# ============================================================

def main():

    server = ThreadingHTTPServer(
        ("0.0.0.0", 8080),
        ShoreHandler
    )

    print(
        "VOYAGE 360 Shore Service running on port 8080",
        flush=True
    )

    server.serve_forever()


# ============================================================
# 5. APPLICATION ENTRY POINT
# ============================================================

if __name__ == "__main__":

    main()