# Testing strategy

## Offline baseline (documented commands)
```powershell
py -3.12 -B -m unittest discover -s tests -p 'test_*.py'
node --check web/app.js
```
The repository guide reports 78 historical passing unit tests. Record fresh output and commit SHA before asserting current pass status.

## Test matrix
| Scope | Existing test evidence | Required result |
|---|---|---|
| Fingerprints and reconciliation | `test_reconciliation.py` | Baseline, missing/unexpected records, mismatches and selective exchange |
| Durable processing | `test_outbox.py`, `test_dispatcher.py` | Retry, claims and acknowledgment |
| Dashboard / investigation | `test_dashboard.py`, `test_investigation.py` | Request guards, evidence and provenance |
| Network simulation | `test_network_demo.py` | Outage, backoff, recovery and boundaries |
| Local integration | `integration_*.py` | Execute only in prepared disposable environment |

## Prepared Docker acceptance
Only with the dedicated runner available and idle, synthetic fixtures restored, and authorization to run:
```powershell
py -3.12 -B tests/integration_network_demo.py --port 8092
py -3.12 -B tests/integration_network_demo.py --port 8092 --full
```
Record environment, commit, test count, failures, duration and sanitized evidence. Do not publish raw runtime logs or private data. CI starter runs only offline checks and a container build, not network integration or production deployment.

Source: [Phase 5 operator and release guide](https://github.com/ckumar119587/voyage360/blob/main/docs/phase5-demonstrator.md), [repository source](https://github.com/ckumar119587/voyage360). Historical results are reported by the repository, not reproduced in this review.
