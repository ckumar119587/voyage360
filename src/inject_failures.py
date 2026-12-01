
import os

from src.check_connections import (
    mongo_connection,
    postgres_connection,
)

from src.verify_data import main as verify_baseline


def require_one(cursor, label):
    """Ensure each scenario affected exactly one record."""

    if cursor.rowcount != 1:
        raise RuntimeError(
            f"{label}: expected one affected record"
        )


def inject_ship_failures():
    connection = postgres_connection()

    try:
        with connection:
            with connection.cursor() as cursor:

                # F01: Missing financial settlement.
                cursor.execute("""
                    DELETE FROM business_records
                    WHERE record_id = 'FIN-000001'
                """)

                require_one(cursor, "F01")
                print("[F01] Missing financial record")

                # F02: Incorrect settlement amount.
                cursor.execute("""
                    UPDATE business_records
                    SET payload = jsonb_set(
                        payload,
                        '{amount_minor}',
                        to_jsonb(
                            (payload->>'amount_minor')::int
                            + 1000
                        )
                    )
                    WHERE record_id = 'FIN-000002'
                """)

                require_one(cursor, "F02")
                print("[F02] Financial amount mismatch")

                # F03: Incorrect KYC fingerprint.
                cursor.execute("""
                    UPDATE business_records
                    SET payload = jsonb_set(
                        payload,
                        '{photo_hash}',
                        to_jsonb(repeat('0', 64))
                    )
                    WHERE record_id = 'KYC-000003'
                """)

                require_one(cursor, "F03")
                print("[F03] KYC fingerprint mismatch")

                # F05: Unexpected shipboard guest.
                cursor.execute("""
                    INSERT INTO business_records (
                        record_id,
                        domain,
                        version,
                        updated_at,
                        payload
                    )
                    SELECT
                        'GST-EXTRA-DEMO',
                        domain,
                        version,
                        updated_at,
                        payload
                    FROM business_records
                    WHERE record_id = 'GST-000005'
                """)

                require_one(cursor, "F05")
                print("[F05] Unexpected guest record")

                # F06: Incorrect voyage status.
                cursor.execute("""
                    UPDATE business_records
                    SET payload = jsonb_set(
                        payload,
                        '{status}',
                        to_jsonb('CANCELLED'::text)
                    )
                    WHERE record_id = 'VYG-0001'
                """)

                require_one(cursor, "F06")
                print("[F06] Voyage status mismatch")

    finally:
        connection.close()


def inject_shore_failure():
    with mongo_connection() as client:
        collection = client[
            os.environ["MONGO_DB"]
        ]["business_records"]

        # F04: New version not synchronized to ship.
        result = collection.update_one(
            {
                "_id": "GST-000004",
                "version": 1,
            },
            {
                "$set": {
                    "payload.boarding_status": "BOARDING",
                    "updated_at": "2026-12-01T02:05:00Z",
                },
                "$inc": {
                    "version": 1,
                },
            },
        )

        if result.modified_count != 1:
            raise RuntimeError(
                "F04: Expected one updated guest"
            )

        print("[F04] Shipboard guest version is stale")


def main():
    print("Checking clean synthetic baseline...")

    verify_baseline()

    print("\nInjecting controlled failures...")

    inject_ship_failures()
    inject_shore_failure()

    print("\nSix failure scenarios injected.")


if __name__ == "__main__":
    main()