
import os

def mongo_connection():
    from pymongo import MongoClient

    return MongoClient(
        host=os.environ["MONGO_HOST"],
        port=int(os.environ["MONGO_PORT"]),
        username=os.environ["MONGO_ROOT_USERNAME"],
        password=os.environ["MONGO_ROOT_PASSWORD"],
        authSource="admin",
        serverSelectionTimeoutMS=5000,
    )


def postgres_connection():
    import psycopg2

    return psycopg2.connect(
        host=os.environ["POSTGRES_HOST"],
        port=int(os.environ["POSTGRES_PORT"]),
        user=os.environ["POSTGRES_USER"],
        password=os.environ["POSTGRES_PASSWORD"],
        dbname=os.environ["POSTGRES_DB"],
        connect_timeout=5,
    )


def main():
    print("VOYAGE 360 - Connectivity check")

    with mongo_connection() as client:
        client.admin.command("ping")
        print("[PASS] MongoDB connection")

    connection = postgres_connection()

    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT current_database()")
            database = cursor.fetchone()[0]
            print(f"[PASS] PostgreSQL connection: {database}")
    finally:
        connection.close()

    print("All database connections validated.")


if __name__ == "__main__":
    main()
