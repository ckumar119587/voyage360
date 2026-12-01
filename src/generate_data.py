
import hashlib
import random

from src.contracts import validate_record


VOYAGE_ID = "VYG-0001"
UPDATED_AT = "2026-12-01T02:00:00Z"


def make_record(domain, record_id, payload):
    record = {
        "record_id": record_id,
        "domain": domain,
        "version": 1,
        "updated_at": UPDATED_AT,
        "payload": payload,
    }

    validate_record(record)
    return record


def generate_records(guest_count=6666):
    if type(guest_count) is not int or guest_count < 1:
        raise ValueError("guest_count must be a positive integer")

    rng = random.Random(42)

    records = []

    records.append(
        make_record(
            "voyage",
            VOYAGE_ID,
            {
                "ship_id": "SHIP-001",
                "departure_port": "Synthetic Port",
                "departure_at": "2026-12-01T18:00:00Z",
                "status": "SCHEDULED",
            },
        )
    )

    for i in range(1, guest_count + 1):
        guest_id = f"GST-{i:06d}"

        # Guest record
        records.append(
            make_record(
                "guest",
                guest_id,
                {
                    "voyage_id": VOYAGE_ID,
                    "cabin": f"C-{rng.randint(1000, 9999)}",
                    "boarding_status": "READY",
                },
            )
        )

        # Financial settlement
        records.append(
            make_record(
                "financial",
                f"FIN-{i:06d}",
                {
                    "voyage_id": VOYAGE_ID,
                    "guest_id": guest_id,
                    "amount_minor": rng.randint(5000, 200000),
                    "currency": "USD",
                    "settlement_status": "SETTLED",
                },
            )
        )

        # Synthetic KYC fingerprint
        photo_hash = hashlib.sha256(
            f"synthetic-photo-{i}".encode()
        ).hexdigest()

        records.append(
            make_record(
                "kyc",
                f"KYC-{i:06d}",
                {
                    "voyage_id": VOYAGE_ID,
                    "guest_id": guest_id,
                    "document_type": "SYNTHETIC",
                    "document_status": "VERIFIED",
                    "photo_hash": photo_hash,
                },
            )
        )

    # Additional financial transaction for first guest
    records.append(
        make_record(
            "financial",
            "FIN-EXTRA-000001",
            {
                "voyage_id": VOYAGE_ID,
                "guest_id": "GST-000001",
                "amount_minor": 12500,
                "currency": "USD",
                "settlement_status": "SETTLED",
            },
        )
    )

    return records
