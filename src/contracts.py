
DOMAINS = {
    "voyage": {
        "ship_id": str,
        "departure_port": str,
        "departure_at": str,
        "status": str,
    },
    "guest": {
        "voyage_id": str,
        "cabin": str,
        "boarding_status": str,
    },
    "financial": {
        "voyage_id": str,
        "guest_id": str,
        "amount_minor": int,
        "currency": str,
        "settlement_status": str,
    },
    "kyc": {
        "voyage_id": str,
        "guest_id": str,
        "document_type": str,
        "document_status": str,
        "photo_hash": str,
    },
}


def validate_record(record):
    required = {
        "record_id",
        "domain",
        "version",
        "updated_at",
        "payload",
    }

    if set(record) != required:
        raise ValueError("Invalid record structure")

    if not isinstance(record["record_id"], str):
        raise ValueError("Invalid record identifier")

    if record["domain"] not in DOMAINS:
        raise ValueError("Unknown domain")

    if type(record["version"]) is not int or record["version"] < 1:
        raise ValueError("Invalid record version")

    if not isinstance(record["updated_at"], str):
        raise ValueError("Invalid timestamp type")

    payload = record["payload"]
    schema = DOMAINS[record["domain"]]

    if not isinstance(payload, dict) or set(payload) != set(schema):
        raise ValueError("Invalid payload structure")

    for field, expected_type in schema.items():
        if type(payload[field]) is not expected_type:
            raise ValueError(f"Invalid type for {field}")

    if record["domain"] == "financial":
        if payload["amount_minor"] < 0:
            raise ValueError("Negative settlement amount")

        if payload["currency"] != "USD":
            raise ValueError("Unexpected demo currency")

    return True