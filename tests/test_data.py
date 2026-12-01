
import unittest
from collections import Counter

from src.contracts import validate_record
from src.generate_data import generate_records
from src.verify_data import baseline_index, index_documents, verify_store


class TestSyntheticData(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.records = generate_records()

    def test_total_record_count(self):
        self.assertEqual(len(self.records), 20000)
        self.assertEqual(len(baseline_index(self.records)), 20000)
        with self.assertRaises(ValueError):
            baseline_index(self.records[:-1])
        for count in (0, -1):
            with self.subTest(count=count), self.assertRaises(ValueError):
                generate_records(count)

    def test_unique_record_ids(self):
        identifiers = [
            r["record_id"] for r in self.records
        ]
        self.assertEqual(
            len(identifiers), len(set(identifiers))
        )

        record = self.records[0]
        doc = dict(record, _id=record["record_id"])
        self.assertEqual(index_documents([doc.copy()]), {doc["_id"]: record})
        for documents in ([doc.copy(), doc.copy()], [dict(doc, _id="other")]):
            with self.assertRaises(ValueError):
                index_documents(documents)

    def test_domain_counts(self):
        counts = Counter(
            r["domain"] for r in self.records
        )

        self.assertEqual(counts["voyage"], 1)
        self.assertEqual(counts["guest"], 6666)
        self.assertEqual(counts["financial"], 6667)
        self.assertEqual(counts["kyc"], 6666)

    def test_contract_validation(self):
        for record in self.records:
            self.assertTrue(validate_record(record))

    def test_guest_references(self):
        guests = {
            r["record_id"]
            for r in self.records
            if r["domain"] == "guest"
        }

        for record in self.records:
            if record["domain"] in ("financial", "kyc"):
                self.assertIn(
                    record["payload"]["guest_id"],
                    guests,
                )

    def test_voyage_references(self):
        voyages = {
            r["record_id"]
            for r in self.records
            if r["domain"] == "voyage"
        }

        for record in self.records:
            if record["domain"] != "voyage":
                self.assertIn(
                    record["payload"]["voyage_id"],
                    voyages,
                )

    def test_reproducibility(self):
        self.assertEqual(
            self.records, generate_records()
        )

    def test_invalid_version_is_rejected(self):
        bad_record = dict(self.records[0])
        bad_record["version"] = 0

        with self.assertRaises(ValueError):
            validate_record(bad_record)

        expected = {self.records[0]["record_id"]: self.records[0]}
        for invalid in (True, 1.0):
            with self.subTest(version=invalid), self.assertRaises(ValueError):
                verify_store("fixture", {bad_record["record_id"]: dict(bad_record, version=invalid)}, expected)


if __name__ == "__main__":
    unittest.main()