# VOYAGE360 Simulation Operator Guide

**Version:** 1.2 (integrated demonstrator)  
**Audience:** operator running the synthetic local demonstrator.  
**Goal:** start, verify, demonstrate and gracefully stop the existing live Option C laboratory; separately demonstrate A, B and D.

## Table of contents

1. [Quick start and safety](#1-quick-start-and-safety)
2. [First-time preparation](#2-first-time-preparation)
3. [Live Option C scenarios](#3-live-option-c-scenarios)
4. [Architecture companion A B C D](#4-architecture-companion-a-b-c-d)
5. [Automated acceptance evidence](#5-automated-acceptance-evidence)
6. [Troubleshoot and stop](#6-troubleshoot-and-stop)
7. [Support and handover](#7-support-and-handover)

## 1. Quick start and safety

This guide assumes Windows, Docker Desktop's Linux engine, approved local images, the original private .env configuration and a prepared 20,000-record synthetic failure fixture. If your current lab is already running, do not stop or reseed it just to rehearse. The architecture companion is integrated into dashboard navigation without modifying the database or network simulation engines.

From the actual repository root, in PowerShell:

```powershell
.\Start-VOYAGE360-EndToEnd.ps1 -OpenOptionsLab
```

If script execution is blocked, use a process-specific execution policy only for the reviewed trusted script:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\Start-VOYAGE360-EndToEnd.ps1 -OpenOptionsLab
```

Expected: both databases healthy, authenticated connectivity checks pass, 20,000 records on each side, network available/READY, proxy enabled, proxied shore HTTP UP. The launcher opens the live dashboard and optional companion. It leaves started services intact for diagnosis if a check fails.

**Safety:** do not use Docker system prune, volume prune, compose down -v, database reset, or regenerate the fixture as a diagnostic. Do not expose .env contents or publish private evidence. Commands use the default project names, network, and port 8092. If you customized the deployment, review paths, context and port before running.

> **Screenshot placeholder S01 — Successful startup:** paste the terminal with PASS messages and six services running. Redact any private values.

## 2. First-time preparation

Skip this section on the already working environment. A fresh host needs approved source, MongoDB 7, PostgreSQL 16 Alpine, the approved voyage360-worker:local image, and Toxiproxy 2.9.0. The original launcher never pulls or builds.

Confirm local configuration:

```powershell
docker context show
docker info --format '{{.OSType}}'
docker compose version
Test-Path .env
docker network ls
docker ps -a
```

If the images or private configuration are unavailable, obtain approved copies. For a new synthetic environment only, supply private values using the names in .env.example, privately. Use the identical reconciliation key on both sides. Never overwrite existing credentials to fix a demo. Build an approved worker only from an allowlisted sanitized context containing reviewed source, Dockerfile and requirements; do not build from an unknown full workspace. Consult the existing Phase 5 release guide for provisioning details.

Start the base services explicitly:

```powershell
docker compose -f compose.yaml -f compose.resilience.yaml up -d --no-build --no-recreate --pull never mongo postgres shore
```

Wait until both DBs are healthy. **Only on an authorized new empty synthetic database**, verify the target and load the baseline. The loader upserts records; it does not remove unexpected rows. The injector requires a clean baseline, so never rerun it blindly on an existing six-exception fixture.

```powershell
docker compose -f compose.yaml -f compose.worker.yaml run --rm --no-deps --pull never worker python -m src.load_data
docker compose -f compose.yaml -f compose.worker.yaml run --rm --no-deps --pull never worker python -m src.verify_data
docker compose -f compose.yaml -f compose.worker.yaml run --rm --no-deps --pull never worker python -m src.inject_failures
```

Stop if a step fails. Do not perform destructive cleanup or write to existing databases. On a clean fixture after injection, each side contains 20,000 records but six discrepancies are present. Start the new launcher only after the prepared fixture and images are available; the old startup is .\Start-NetworkDemo.ps1 -Port 8092 -ExistingNetwork 'voyage360-dev_voyage_network'.

## 3. Live Option C scenarios

Open [Live Simulation Laboratory](http://127.0.0.1:8092/#laboratory). Use the exact loopback URL (127.0.0.1, not an alternate host name). Wait for connected session. Run one scenario at a time.

### 3.1 Local sandbox scenarios

In Scenario control, choose a dataset size (32 is suitable for fast rehearsals), then Run scenario. Observe the timeline and evidence. Reset selection once idle.

| Scenario | Expected result |
|---|---|
| Healthy baseline | All records match, zero exceptions |
| Financial failure | Missing and mismatched settlement |
| KYC mismatch | Altered KYC fingerprint |
| Multiple failures | Six injected discrepancies |

The sandbox runs in-memory synthetic stores; it is not a real network benchmark. The Download evidence button is for completed sandbox runs, not a live network-run export.

> **Screenshot placeholder S02 — Sandbox:** paste a healthy or multiple-failure run with dataset size, timeline and exception evidence.

### 3.2 Full constrained comparison (C)

1. Confirm the Restricted-network resilience panel shows READY and proxy enabled. Reset an earlier selected network run only when idle.
2. Click **Run full comparison**. This uses the existing ship and shore failure fixture.
3. Observe COMPARING; a prior full run completed in 160.1186 seconds. Allow up to 420 seconds for the worker deadline.
4. When COMPLETED, check 20,000 records on each side, 19,995 matched records and six exceptions. Record actual processing seconds and application-body bytes. The full comparison is processing-only.
5. Capture results and reset after completion. Reset retains archived evidence.

> **Screenshot placeholder S03 — Live full comparison:** show scope, counts, exceptions, duration and app-body exchange values.

### 3.3 Satellite outage and recovery (C)

| Step | Exact action | Expected result |
|---|---|---|
| 1 | Initialize outage scenario | CONNECTED; proxy and shore ready |
| 2 | Disconnect satellite | DISCONNECTED; dedicated listener disabled |
| 3 | Submit six-record comparison | COMPARING, then PENDING; attempt 1 |
| 4 | Restore satellite | RESTORED; same pending message |
| 5 | Wait for eligibility | Countdown reaches zero |
| 6 | Retry eligible message | COMPARING, GENERATING_ALERTS, COMPLETED |
| 7 | Inspect results | Same message ID; ACKED on attempt 2; six exceptions; four critical and two high alerts; following dispatch IDLE |
| 8 | Reset network run | READY and proxy enabled; evidence retained |

Do not disconnect actual laptop Wi-Fi or stop the proxy to simulate an outage. Use the dedicated controls. The archived outage-to-ACK duration of 76.6605 seconds includes operator wait and is not guaranteed on each run.

> **Screenshot placeholder S04 — PENDING:** show disabled listener, durable message and first attempt.

> **Screenshot placeholder S05 — ACKED:** show the same message, second attempt and persisted alerts.

### 3.4 Investigation

Open [Investigation](http://127.0.0.1:8092/#investigation). Select an observed network case or synthetic fixture and distinguish observed events, potential causal hypotheses, evidence gaps and runbook owner. Do not infer a settlement mismatch was caused by the outage without ledger/source-change evidence. Human approval remains required.

## 4. Architecture companion A B C D

Open http://127.0.0.1:8092/#architecture to inspect the seven architecture diagrams. Select Architecture Options from the main navigation to open the executable companion. The direct URL is http://127.0.0.1:8092/architecture-options.html. Use a current Edge or Chrome browser. Alternatively, to provide a secure localhost origin, from the repository root:

```powershell
py -3.12 -m http.server 8093 --bind 127.0.0.1 --directory web
```

Then browse http://127.0.0.1:8093/architecture-options.html. Stop that separate terminal with Ctrl+C when finished. The production-style network runner remains at its existing port. This companion neither talks to nor writes to the live database.

### 4.1 Option B – integrated read-back

Select B and run each toy scenario. Actual browser HMAC-SHA256 checks the synthetic committed state after application of changed values and a delete. Every scenario starts with a fresh fixture. Run comparison displays the run number, measured browser processing time and local completion time. These timings are not network benchmarks or production SLA measurements.

| Scenario | Touched-key result | Full sweep result |
|---|---|---|
| Healthy sync | No difference | No difference |
| Apply error with ACK | One mismatch | One mismatch |
| Post-ACK drift | No difference | One mismatch |
| Missing touched record | One missing | One missing |
| Unexpected ship record | No difference | One unexpected |
| Shared invalid value | No hash difference | Domain-rule violation |
| Replication lag | PENDING | PENDING |

For an executive walkthrough show apply error, then post-ACK drift: B can work if it recomputes committed data and has equivalent coverage to C. It is a toy change-batch model rather than native CDC or actual customer sync integration. Use the C tab to open the live laboratory. C's prior metrics in the companion are labeled archived.

> **Screenshot placeholder S06 — Option B:** capture the apply error and later drift results side-by-side or as two approved images.

### 4.2 Option A and D dry demos

A models ideal raw transfer; set 20 MB, 128 kbps and 190-second budget to see 1,250 seconds, 3.04 MB and 84.8% minimum reduction. These are calculations, not run measurements. D models five migration gates; mark simulated gates to show HOLD or eligible for human review. No replacement, migration, cutover or data writes occur.

> **Screenshot placeholder S07 — A/D:** capture dry transfer calculation and migration gate checklist; preserve dry-model labels.

## 5. Automated acceptance evidence

Run tests sequentially when live runner READY, no active sandbox and no selected network run. The two distributed tests reset on success.

```powershell
node tests/test_architecture_options.js
py -3.12 -B tests/integration_network_demo.py --port 8092
py -3.12 -B tests/integration_network_demo.py --port 8092 --full
```

Node tests verify seven B scenarios, including deferred watermark, plus raw model and invalid input guards. For regression, run the documented unit suite and JS syntax check (subject to approved host driver dependencies):

```powershell
py -3.12 -B -m unittest discover -s tests -p 'test_*.py'
node --check web/app.js
```

If a test fails, do not run concurrently or blindly continue. Inspect timeline and logs. Capture pass/fail, date, version, counts, measurement scope and limitations in local evidence. Historical 78 unit tests passed; current full Docker verification must run locally. The new JS functional test was executed in the development environment; Windows start/stop scripts require local smoke testing.

## 6. Troubleshoot and stop

If both network scenarios fail although the dashboard opens, the runner can be READY while MongoDB, PostgreSQL and shore are stopped. First inspect exact status.

```powershell
docker ps -a --format "table {{.Names}}\t{{.Status}}\t{{.Ports}}"
Invoke-RestMethod http://127.0.0.1:8092/api/demo/network | Select-Object available,state,busy,proxy_enabled,actions
```

| Symptom | Safe action |
|---|---|
| Base services stopped | Use new launcher or start existing mongo/postgres then shore |
| Proxy unavailable | Inspect demo logs; check shared namespace; only recreate dedicated demo when idle and explicitly approved |
| Runner READY but run fails | Verify shore HTTP and private database configuration |
| Unexpected counts | Restore approved fixture; never overwrite existing DB |
| Stale browser session | Hard refresh or Reconnect at exact loopback URL |
| Retry disabled | Restore and wait for eligibility |
| Browser Web Crypto unavailable | Open the integrated localhost URL; use the fallback server in section 4 if necessary |

Manual read-only route test, when dedicated proxy should be enabled:

```powershell
docker compose -f compose.network-demo.yaml exec -T phase4-runner python -c "from src.network_runner import Route; r=Route(); print('Proxy:', r.inspect()); r.check_shore(); print('Shore HTTP: UP')"
```

To stop, finish or reset selected runs, verify network READY and proxy enabled, and ensure the sandbox or separate base worker is not active. Close the extra local HTTP server if used. Then:

```powershell
.\Stop-VOYAGE360-EndToEnd.ps1
```

The script refuses active/unfinished network or sandbox execution. When status is unavailable, -ConfirmIdle requires independent operator verification of idleness. It stops only the named VOYAGE360 Compose services; it does not remove containers, volumes, images, networks, or runtime evidence. Other Docker projects remain untouched. It is not a database backup; preserve approved archives separately.

> **Screenshot placeholder S08 — Shutdown:** show VOYAGE360 services stopped and unrelated services unaffected.

## 7. Support and handover

Publish only sanitized source/docs, not runtime data or private credentials. Preserve approved local archives. For support supply checkout commit/branch, Docker context, sanitized service status, selected scenario/step, exact error and expected/actual counts. Do not share raw tokens or .env. The operator guide is supplementary to [Phase 5 release guide](https://github.com/ckumar119587/voyage360/blob/main/docs/phase5-demonstrator.md).

For a short demonstration, complete the full C benchmark before the meeting, run B's apply-error and post-ACK drift, demonstrate C's satellite recovery live if time permits, and use A/D only to explain trade-offs. A dry or toy simulation is different from Docker prototype evidence; none establishes production SLA or customer outcomes.
