# System requirements specification (SRS)

| ID | Technical requirement | Component / verification |
|---|---|---|
| FR-01 | Compare full and selective synthetic record sets | `src/reconciliation.py`, `src/delta.py`, reconciliation tests |
| FR-02 | Persist message state and recover eligible retries | `src/outbox.py`, `src/dispatcher.py`, recovery tests |
| FR-03 | Simulate restricted-network cases | `src/network_runner.py`, Toxiproxy, network tests |
| FR-04 | Persist and read exception alerts | `src/alerts.py`, alert tests |
| FR-05 | Normalize evidence and correlate observations | `src/operational_events.py`, `src/investigation.py`, investigation tests |
| FR-06 | Provide browser access and provenance labels | `src/dashboard.py`, `web/`, dashboard tests |
| NFR-01 | Keep runner private and enforce recognized request boundaries | Documented Host/Origin/session/CSRF and runner authentication; verify locally |
| NFR-02 | Bound evidence retrieval and disclose unavailable sources | Investigation tests and operator acceptance |
| NFR-03 | Exclude private material from source and build context | Security review and allowlisted build |
| NFR-04 | Preserve human intervention approval | Recommendation-only boundary; verify no write path |
| NFR-05 | Measure latency and bytes with explicit boundaries | Historical and new benchmark records; production SLA TBD |

This is a draft traceability specification based on repository structure and release guide, not a certification that each requirement passes.

Source: [Phase 5 operator and release guide](https://github.com/ckumar119587/voyage360/blob/main/docs/phase5-demonstrator.md), [repository source](https://github.com/ckumar119587/voyage360). Historical results are reported by the repository, not reproduced in this review.
