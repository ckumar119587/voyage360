
import copy
import unittest

from src.fingerprints import fingerprint
from src.generate_data import generate_records
from src.reconciliation import reconcile


class TestReconciliation(unittest.TestCase):

    def setUp(self):
        self.key = b"unit-test-key"

        self.shore = {
            record["record_id"]: record
            for record in generate_records(guest_count=2)
        }

        self.ship = copy.deepcopy(self.shore)

    def test_canonical_field_order(self):
        a = {"amount": 25000, "currency": "USD"}
        b = {"currency": "USD", "amount": 25000}

        self.assertEqual(
            fingerprint(a, self.key),
            fingerprint(b, self.key),
        )

    def test_changed_value_changes_fingerprint(self):
        a = {"amount": 25000}
        b = {"amount": 26000}

        self.assertNotEqual(
            fingerprint(a, self.key),
            fingerprint(b, self.key),
        )

    def test_clean_baseline(self):
        result = reconcile(
            self.shore, self.ship, self.key
        )

        self.assertEqual(
            result["matched_records"],
            len(self.shore),
        )

        self.assertEqual(result["exception_count"], 0)

    def test_missing_and_unexpected_records(self):
        del self.ship["FIN-000001"]

        extra = copy.deepcopy(
            self.ship["GST-000001"]
        )

        extra["record_id"] = "GST-EXTRA"
        self.ship["GST-EXTRA"] = extra

        result = reconcile(
            self.shore, self.ship, self.key
        )

        self.assertEqual(
            result["exception_counts"]["MISSING_ON_SHIP"],
            1,
        )

        self.assertEqual(
            result["exception_counts"]["UNEXPECTED_ON_SHIP"],
            1,
        )

    def test_financial_field_mismatch(self):
        self.ship["FIN-000002"]["payload"][
            "amount_minor"
        ] += 1000

        result = reconcile(
            self.shore, self.ship, self.key
        )

        exception = result["exceptions"][0]

        self.assertEqual(
            exception["type"],
            "FIELD_MISMATCH",
        )

        self.assertEqual(
            exception["changed_fields"],
            ["payload.amount_minor"],
        )

    def test_version_classification(self):
        self.shore["GST-000001"]["version"] = 2
        self.ship["GST-000002"]["version"] = 2

        result = reconcile(
            self.shore, self.ship, self.key
        )

        self.assertEqual(
            result["exception_counts"]["STALE_SHIP"],
            1,
        )

        self.assertEqual(
            result["exception_counts"]["SHIP_AHEAD"],
            1,
        )

    def test_selective_field_exchange(self):
        clean = reconcile(
            self.shore, self.ship, self.key
        )

        self.assertEqual(
            clean["field_response_bytes"],
            0,
        )

        self.ship["KYC-000001"]["payload"][
            "photo_hash"
        ] = "0" * 64

        changed = reconcile(
            self.shore, self.ship, self.key
        )

        self.assertGreater(
            changed["field_response_bytes"],
            0,
        )

        self.assertEqual(
            changed["exception_count"],
            1,
        )

        self.assertEqual(
            changed["exceptions"][0]["changed_fields"],
            ["payload.photo_hash"],
        )


if __name__ == "__main__":
    unittest.main()