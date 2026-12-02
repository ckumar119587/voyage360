"""Opt-in live fixture acceptance. Run after Start-NetworkDemo.ps1, outside discovery."""
import argparse
import http.client
import json
import time
from contextlib import closing


def validate(port, full):
    origin = f"http://127.0.0.1:{port}"
    headers = {"Origin": origin, "Content-Type": "application/json"}

    def request(path, action=False):
        with closing(http.client.HTTPConnection("127.0.0.1", port, timeout=20)) as client:
            client.request("POST" if action else "GET", "/api/demo/"+path,
                           "{}" if action else None, headers)
            response = client.getresponse()
            if response.status != (202 if action else 200):
                raise RuntimeError(f"Unexpected HTTP {response.status} for {path}")
            data = json.loads(response.read())
            if path == "status":
                if not data.get("csrf_token"):
                    raise RuntimeError("Dashboard mutation session unavailable")
                headers["X-CSRF-Token"] = data["csrf_token"]
                headers["Cookie"] = response.getheader("Set-Cookie").split(";")[0]
            return data

    def act(name):
        return request("network/"+name, True)

    def wait_for(state, timeout):
        deadline = time.monotonic()+timeout
        while time.monotonic()<deadline:
            status = request("network")
            if status.get("state") == "FAILED":
                raise RuntimeError("Network job failed; inspect the browser timeline")
            if status.get("state") == state and not status["busy"]:
                return status
            time.sleep(.5)
        raise RuntimeError(f"Timed out waiting for {state}")

    session = request("status")
    if session["active"] or request("network").get("state") != "READY":
        raise RuntimeError("Requires an available, idle runner with no selected network run")
    if full:
        act("full")
        run = wait_for("COMPLETED", 440)["run"]
        result = run["result"]
        if (result["shore_records"], result["ship_records"], result["matched_records"],
                result["exception_count"]) != (20000, 20000, 19995, 6):
            raise RuntimeError("Full comparison differs from expected failure fixture")
        print("Full comparison processing seconds:", result["total_processing_seconds"])
    else:
        act("initialize")
        act("disconnect")
        act("submit")
        pending = wait_for("PENDING", 90)
        mid = pending["queue"]["message_id"]
        if pending["proxy_enabled"] or pending["queue"]["attempts"] != 1 or pending["queue"]["status"] != "PENDING":
            raise RuntimeError("Disconnected request was not durably scheduled")
        act("restore")
        time.sleep(request("network")["retry_in_seconds"]+.1)
        act("retry")
        status = wait_for("COMPLETED", 100)
        run = status["run"]
        if (status["queue"]["message_id"] != mid or status["queue"]["attempts"] != 2
                or status["queue"]["status"] != "ACKED" or run["subsequent_dispatch"] != "IDLE"
                or run["result"]["exception_count"] != 6
                or run["alert_counts"]["severity_counts"] != {"CRITICAL": 4, "HIGH": 2}):
            raise RuntimeError("Recovery result differs from known six-exception fixture")
        print("Verified original message, second attempt, six exceptions and six alerts.")
        print(json.dumps(run["timings"], indent=2))
    act("reset")
    final = request("network")
    if final["state"] != "READY" or final["proxy_enabled"] is not True:
        raise RuntimeError("Dedicated route did not reset")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8092)
    parser.add_argument("--full", action="store_true")
    args = parser.parse_args()
    validate(args.port, args.full)

