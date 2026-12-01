
import hashlib
import hmac
import json


def canonical_bytes(value):
    """Convert JSON-compatible data into stable bytes."""

    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")


def fingerprint(value, key):
    """Calculate a keyed SHA-256 fingerprint."""

    return hmac.new(
        key,
        canonical_bytes(value),
        hashlib.sha256,
    ).hexdigest()


def record_fingerprint(record, key):
    """Fingerprint the entire canonical record."""

    return fingerprint(record, key)


def field_fingerprints(record, key):
    """Fingerprint individual metadata and payload fields."""

    fields = {
        "domain": record["domain"],
        "version": record["version"],
        "updated_at": record["updated_at"],
    }

    for name, value in record["payload"].items():
        fields[f"payload.{name}"] = value

    return {
        name: fingerprint(value, key)
        for name, value in fields.items()
    }


def build_manifest(records, key):
    """Build a compact record-level inventory."""

    return {
        record_id: {
            "domain": record["domain"],
            "version": record["version"],
            "fingerprint": record_fingerprint(record, key),
        }
        for record_id, record in records.items()
    }