
import json
import urllib.request
import urllib.error


def test_invalid_snapshot():

    url = "http://shore:8080/fields"

    payload = {
        "snapshot_id": "invalid-test-snapshot",
        "record_ids": ["FIN-000002"]
    }

    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json"
        },
        method="POST"
    )

    print("AT-11: Invalid snapshot rejection")

    try:

        with urllib.request.urlopen(
            request,
            timeout=10
        ) as response:

            raise AssertionError(
                f"Invalid snapshot accepted: "
                f"HTTP {response.status}"
            )

    except urllib.error.HTTPError as error:

        body = json.loads(
            error.read().decode("utf-8")
        )

        print("HTTP status:", error.code)
        print("Response:", json.dumps(body))

        assert error.code == 409, (
            f"Expected HTTP 409, got {error.code}"
        )

        assert body.get("error") == "Snapshot unavailable", (
            "Unexpected error response"
        )

        print("AT-11: PASSED")


if __name__ == "__main__":

    test_invalid_snapshot()