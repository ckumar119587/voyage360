# Local deployment runbook

**Scope:** documented network demonstrator; not a one-click production installation.

1. Prepare an isolated host with Docker Engine, Compose v2 and PowerShell. Use Python 3.12 for the documented host checks; container targets 3.11.
2. Confirm reviewed local worker and Toxiproxy images; record image digests. Review `compose.yaml`, `compose.resilience.yaml`, `compose.worker.yaml` and `compose.network-demo.yaml` before provisioning. Do not use production infrastructure.
3. Provision authorized local shore HTTP, MongoDB and PostgreSQL surrogate on the selected Docker network. Supply private configuration outside Git, including the shared HMAC configuration. Restore synthetic fixtures. Restore approved historical evidence separately only if needed.
4. Verify the selected network and image availability. Use the startup command from the existing operator guide, substituting your approved local network name:
```powershell
$network = 'REPLACE_WITH_YOUR_LOCAL_NETWORK'
.\Start-NetworkDemo.ps1 -Port 8092 -ExistingNetwork $network
```
5. Open `http://127.0.0.1:8092/#laboratory` or `http://127.0.0.1:8092/#investigation`. Verify source warnings, health, fixture and available scenarios. The startup script alone does not prove these checks.
6. Run the approved local acceptance tests from [testing](09-testing-strategy.md). Preserve synthetic evidence outside the repository.
7. For stop or rollback, first ensure the runner is idle, preserve needed evidence, identify the actual Compose project and follow the validated operator procedure. Do not delete volumes or recreate a running dashboard without approval.

A fresh-host deployment remains unverified. The existing detailed operator guide must be retained in a safe workspace and reviewed before public redistribution.

Source: [Phase 5 operator and release guide](https://github.com/ckumar119587/voyage360/blob/main/docs/phase5-demonstrator.md), [repository source](https://github.com/ckumar119587/voyage360). Historical results are reported by the repository, not reproduced in this review.
