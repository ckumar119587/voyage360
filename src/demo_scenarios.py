"""Synthetic fixture transformations for the local simulation laboratory."""
from copy import deepcopy

from src.generate_data import generate_records

AVAILABLE = ("HEALTHY_BASELINE", "FINANCIAL_FAILURE", "KYC_MISMATCH", "MULTIPLE_FAILURES")
NETWORK_ONLY = ("SATELLITE_OUTAGE_RECOVERY", "FULL_CONSTRAINED_RECONCILIATION")
# generate_records emits one voyage, three records per guest and one extra settlement.
SIZES = {32: 10, 2000: 666, 20000: 6666}


def catalog():
    return {"dataset_sizes": list(SIZES), "scenarios": [
        {"scenario_id": name, "available": name in AVAILABLE}
        for name in (*AVAILABLE, *NETWORK_ONLY)
    ]}


def baseline(size):
    shore = {row["record_id"]: row for row in generate_records(SIZES[size])}
    return shore, deepcopy(shore)


def inject(name, shore, ship):
    if name not in AVAILABLE:
        raise ValueError("Unsupported scenario")
    if name in ("FINANCIAL_FAILURE", "MULTIPLE_FAILURES"):
        del ship["FIN-000001"]
        ship["FIN-000002"]["payload"]["amount_minor"] += 1000
    if name in ("KYC_MISMATCH", "MULTIPLE_FAILURES"):
        ship["KYC-000003"]["payload"]["photo_hash"] = "0" * 64
    if name == "MULTIPLE_FAILURES":
        extra = deepcopy(ship["GST-000005"])
        extra["record_id"] = "GST-EXTRA-DEMO"
        ship[extra["record_id"]] = extra
        guest = shore["GST-000004"]
        guest["version"] += 1
        guest["updated_at"] = "2026-12-01T02:05:00Z"
        guest["payload"]["boarding_status"] = "BOARDING"
        ship["VYG-0001"]["payload"]["status"] = "CANCELLED"

