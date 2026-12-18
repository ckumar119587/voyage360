# Architecture — local demonstrator

## Context and containers
```mermaid
flowchart LR
  O[Operator] --> D[Dashboard / local browser]
  D --> L[Isolated sandbox]
  D -->|private authenticated call| R[Network runner]
  R --> T[Toxiproxy]
  T --> H[Shore HTTP / MongoDB]
  R --> P[Ship PostgreSQL surrogate]
  R --> V[Durable run state / SQLite alerts / archive]
  V -->|read-only| D
```

## Components
| Layer | Repository evidence |
|---|---|
| Presentation | `web/`, `src/dashboard.py` |
| Data services | `src/shore_service.py`, `src/ship_service.py` |
| Comparison | `src/reconciliation.py`, `src/delta.py`, `src/fingerprints.py` |
| Delivery durability | `src/outbox.py`, `src/dispatcher.py` |
| Network demonstrator | `src/network_runner.py`, `src/network_job.py`, Compose files |
| Evidence | `src/alerts.py`, `src/operational_events.py`, `src/investigation.py` |

## Design boundaries
The documented dashboard is loopback-published; the runner is private and authenticated. Network evidence is mounted read-only for investigations. Synthetic cases use separate provenance; missing evidence must be reported. Do not infer that an outage caused a settlement mismatch without source evidence.

## Production gaps
Managed identity/RBAC, encrypted transport and storage, managed secrets, source contracts, retention, clock synchronization, approved runbooks and audit records, scale testing, Oracle/fleet integration and source-to-alert SLA validation. The PostgreSQL surrogate and network simulator are not production systems.

Source: [Phase 5 operator and release guide](https://github.com/ckumar119587/voyage360/blob/main/docs/phase5-demonstrator.md), [repository source](https://github.com/ckumar119587/voyage360). Historical results are reported by the repository, not reproduced in this review.
