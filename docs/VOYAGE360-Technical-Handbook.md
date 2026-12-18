# VOYAGE360 Technical Handbook

**Version:** 1.2 (integrated demonstrator)  
**Purpose:** end-to-end technical design, implementation, verification and operations.  
**Baseline:** released local demonstrator at main commit `d3945b56`; documentation branch baseline `aa734376`. The repository owner reports that both live network scenarios now run without error. This handbook distinguishes that working baseline, the implemented enhancement files, archived measurements and production gaps.

## Table of contents

1. [Executive overview and scope](#1-executive-overview-and-scope)
2. [Business process and requirements](#2-business-process-and-requirements)
3. [Architecture and alternatives](#3-architecture-and-alternatives)
4. [Technical components and data contracts](#4-technical-components-and-data-contracts)
5. [Reconciliation, delta and resilience](#5-reconciliation-delta-and-resilience)
6. [Alerting and investigation](#6-alerting-and-investigation)
7. [Security and operating boundaries](#7-security-and-operating-boundaries)
8. [Environment and deployment](#8-environment-and-deployment)
9. [Test and measurement strategy](#9-test-and-measurement-strategy)
10. [Delivery and governance](#10-delivery-and-governance)
11. [Support, recovery and handover](#11-support-recovery-and-handover)
12. [Roadmap and source index](#12-roadmap-and-source-index)

## 1. Executive overview and scope

VOYAGE360 is a synthetic-data engineering demonstrator for validating consistency between shore and shipboard business records when connectivity is constrained. The business problem is not simply data movement: it is late discovery of settlement, identity, guest and voyage-state discrepancies, which may delay embarkation and require manual intervention.

The preferred pilot strategy is to retain the current synchronization while independently verifying committed state, unless discovery shows that integrated verification can achieve equivalent coverage with acceptable change risk and lower lifecycle cost. The local prototype does not move production data, modify a customer replication engine, or automatically remediate a business exception.

| Evidence level | Meaning |
|---|---|
| Executed local prototype | Option C uses actual local containers, synthetic MongoDB/PostgreSQL and an emulated network |
| Executable toy challenger | Option B models a change batch, apply, ACK and committed-state HMAC verification in the browser |
| Dry model | Option A estimates raw transfer; Option D rehearses migration decision gates |
| Proposed production | Oracle, real satellite, native CDC, deployment at fleet scale, production security and SLA |

> **Screenshot placeholder F01 — Operations command center:** insert an approved capture showing the dashboard and its historical/source-warning labels. Do not include secrets or private data.

## 2. Business process and requirements

### 2.1 Customer journey

| Stage | Business question | Desired control |
|---|---|---|
| Preparation | Has guest, itinerary and settlement information been captured? | Establish source ownership and baseline |
| Pre-boarding | Are identity and financial records consistent? | Detect discrepancies before the gangway |
| Gangway | Can the passenger board without avoidable referral? | Present validated exceptions to authorized owners |
| Onboard | Is voyage and guest state trustworthy? | Monitor freshness and reconcile changes |

Illustrative pilot targets are a 30% reduction in boarding wait, 40% fewer document referrals, and connected p95 source-change-to-durable-alert latency at or below 300 seconds. They are requirements and hypotheses, not demonstrated business outcomes. The pilot should validate owners, baselines, denominators and measurement windows before any performance commitment.

### 2.2 Functional and non-functional requirements

| ID | Requirement | Acceptance evidence |
|---|---|---|
| FR-01 | Full and selective comparison | Expected IDs, fields, versions and exceptions |
| FR-02 | Detect missing, unexpected and stale state | Known synthetic injected faults |
| FR-03 | Persist request and retry when link recovers | Same message ID, attempts, ACK |
| FR-04 | Classify and persist alerts | Six known alerts and severity breakdown |
| FR-05 | Read-only investigation | Provenance, hypotheses, evidence gaps |
| NFR-01 | Constrained network feasibility | Bytes, duration, link profile |
| NFR-02 | Isolate demo and preserve local state | Dedicated network, volumes, access controls |
| NFR-03 | Safe operator control | No automatic remediation; guarded startup/shutdown |
| NFR-04 | Reproducibility | Versioned source, images, fixture and validation |

Detailed BRD, PRD and SRS are retained in the existing repository documentation.

## 3. Architecture and alternatives

### 3.1 Current topology (Option C)

The existing synchronization is represented conceptually by the case. The prototype does not replace or reproduce it. Independent assurance reads local data, compares canonical fingerprints and exchanges field-level fingerprints when required. PostgreSQL substitutes for Oracle.

```text
Browser / dashboard :8092 (host loopback)
           | private authenticated runner RPC
           v
Phase 4 runner :8091 ----> Ship PostgreSQL
           |
Dedicated Toxiproxy :8666 -> Shore HTTP :8080 -> MongoDB
           |
Dedicated run evidence, SQLite queue and alerts
           +---- read-only investigation by dashboard
```

| Service | Implementation | Boundary |
|---|---|---|
| Shore system | MongoDB 7 plus Python HTTP service | Reads synthetic source records |
| Ship system | PostgreSQL 16 surrogate | No native Oracle validation |
| Comparison | Python runner, canonical HMAC, manifests | Reads committed state |
| Restricted route | Toxiproxy 2.9.0 | 128 kbps downstream, 300 ms latency each direction |
| Dashboard | Python HTTP and web UI | Port 8092 on 127.0.0.1 |
| Durable evidence | SQLite and dedicated volumes | Retained across ordinary stop/start |

The private runner and proxy share a container network namespace; the dashboard uses a private authenticated control subnetwork. The base project is voyage360-dev; the demo project is voyage360-phase4.

> **Screenshot placeholder F02 — Context and component diagram:** insert the approved architecture image or a screenshot of the application architecture view.

### 3.2 Compare deployment models

| Option | Design | State / limitation |
|---|---|---|
| A | Central raw comparison | Dry transfer model; not actual full replication |
| B | Optimize existing sync: actual changes, apply, read-back and periodic coverage | Browser toy model; customer's engine and native CDC unverified |
| C | Independent edge assurance with fingerprints and durable retries | Existing local Docker prototype; production unverified |
| D | Replace synchronization platform | Dry migration readiness model only |

B applies changed values and deletes before separately reading the committed target and recomputing HMAC. Comparing a copied source digest is not proof of application success. Changed-key coverage misses later or unrelated drift; a scheduled complete inventory or equivalent coverage control is required. With aligned boundaries and equivalent coverage, B and C can detect the same discrepancies. C is not intrinsically superior; selection depends on existing engine access, rollback, operating burden, privacy and independent failure detection.

A constrained link imposes a hard capacity limit. For 20 MB at 128 kbps, ideal transfer is 20 × 8,000 ÷ 128 = 1,250 seconds, before overhead. A 190-second exchange budget has theoretical capacity 3.04 MB, requiring at least 84.8% reduction versus 20 MB. The archived 44.46% application-body reduction has a different measured sample and cannot be treated as proof of this target.

### 3.3 Decision governance

First apply mandatory privacy, authority, security and safe-change gates. Then score feasible options using weighted multi-criteria decision analysis (MCDA): bandwidth/SLA, integrity, brownfield risk, time to pilot and lifecycle cost/reuse. Scores are hypotheses until tests and discovery supply evidence. Analytic Hierarchy Process (AHP) or Best-Worst Method (BWM) can elicit criterion weights if stakeholders disagree; they are alternatives to ad-hoc weight assignment, not extra scores. A sensitivity test should show whether the recommendation reverses if B's integration and rollback risk improves.

> **Screenshot placeholder F03 — Architecture options:** capture A dry model, B challenged apply and C live-link label; capture D cutover gates separately.


### 3.4 Integrated architecture visualization

The Architecture Transformation view contains seven diagrams: As-is, Target enterprise, Implemented prototype, A Full comparison, B Optimize sync, C Edge assurance and D Migration.

The original three diagrams remain unchanged. Option B is an executable synthetic browser simulation. Option C retains the existing live Docker prototype. Options A and D are conceptual dry demonstrations.

> **Screenshot placeholder F08:** insert the seven-tab architecture view and approved screenshots of Options B and C.

## 4. Technical components and data contracts

### 4.1 Repository map

| Path | Responsibility |
|---|---|
| src/contracts.py, generate_data.py, load_data.py | Data contract, generator, baseline fixture |
| src/fingerprints.py, reconciliation.py, delta.py | Canonical digests, comparison, checkpoint delta |
| src/shore_service.py, ship_service.py | HTTP manifest and field-fingerprint retrieval |
| src/outbox.py, dispatcher.py | SQLite requests, claims, retry, acknowledgment |
| src/network_runner.py, network_job.py | Dedicated impairment, state machine and worker |
| src/alerts.py, config/alert_rules.json | Alert rules, severity, persistence |
| src/operational_events.py, investigation.py | Normalized observations, correlation, routing |
| src/dashboard.py, web/ | Operator display and controls |
| tests/ | Unit and opt-in integration checks |
| compose*.yaml | Local infrastructure and separated demo |
| web/architecture-options.html | Integrated architecture options interface |
| web/architecture-options.css | Dedicated stylesheet |
| web/architecture-options.js | Scenario engine and execution feedback |
| web/index.html | Main navigation and seven architecture diagrams |
| src/dashboard.py | Allowlisted HTTP routes for companion assets |
| tests/test_architecture_options.js | Companion functional tests |
| Start-/Stop-VOYAGE360-EndToEnd.ps1 | New guarded lifecycle scripts |

### 4.2 Canonical record contract

Each record has record_id, domain, version (positive integer), updated_at (string in prototype) and payload. Domain payload keys and types are validated; the financial amount uses integer minor currency units, not floating point.

| Domain | Example fields |
|---|---|
| Voyage | ship_id, departure_port, departure_at, status |
| Guest | voyage_id, cabin, boarding_status |
| Financial | voyage_id, guest_id, amount_minor, currency, settlement_status |
| KYC | voyage_id, guest_id, document_type, document_status, photo_hash |

The generated baseline uses one voyage, three records for each generated guest and one extra settlement. At 6,666 synthetic guests it yields 20,000 records per side. No actual passport image, passenger information or bank record is required.

### 4.3 Key interfaces and state

| Interface | Purpose |
|---|---|
| Shore GET /health | HTTP process readiness; not a fixture check |
| Shore GET /manifest | Full or selected record inventory; snapshot identifier |
| Shore field retrieval POST | Field fingerprints tied to captured snapshot |
| GET /api/demo/status | Sandbox activity and state; session setup |
| GET /api/demo/network | Runner availability, busy state, proxy and actions |
| GET /api/overview, /api/queue, /api/alerts | Historical read views |
| GET /api/investigations | Bounded investigation projection |

Operator mutations follow the recognized Host/Origin/session/CSRF request boundary. The browser is the intended operator interface; do not manually call internal runner control or proxy endpoints.

## 5. Reconciliation, delta and resilience

### 5.1 Comparison algorithm

1. Validate and canonically serialize records: sorted JSON keys, consistent separators and UTF-8.
2. Generate a keyed SHA-256 HMAC over the canonical record; build a manifest by record ID with domain, version and fingerprint.
3. Compare identifier sets to identify missing and unexpected records. Compare shared record fingerprints and versions.
4. For mismatches, retrieve field-level fingerprints against the captured shore snapshot to distinguish stale or differing state.
5. Return comparison scope, counts, exception types, bytes and processing time.

HMAC is verification, not encryption and not change transport. A digest match cannot establish the underlying business truth. A shared incorrect value can match on both sides; validate business rules and authoritative sources separately. The shore service holds a single captured snapshot in memory; concurrency and retention need production design.

### 5.2 Delta and durable delivery

The delta module compares a previous local manifest checkpoint with a current manifest: added, deleted, modified and unchanged IDs. Candidate selection is the union of shore changes, ship changes and outstanding exceptions. This is checkpoint-based delta detection, not native database change-data capture.

The SQLite outbox persists a request. The dispatcher claims eligible work with a token and lease, increments attempts, applies bounded backoff and conditionally acknowledges only the owned claim. Invalid jobs fail, retryable network errors schedule retry, and attempt limits prevent unbounded retries. The local pilot does not guarantee exactly-once effects across external systems; a failed/crashed process can cause repeated comparison. The alert implementation uses deterministic identifiers to avoid duplicate observations.

### 5.3 Network state machine

```text
READY -> CONNECTED -> DISCONNECTED -> COMPARING
      -> PENDING -> RESTORED -> COMPARING
      -> GENERATING_ALERTS -> COMPLETED -> RESET -> READY
```

The full comparison instead goes from READY through COMPARING to COMPLETED, measuring distributed processing only. The worker deadline is 420 seconds for full execution; this is a local guard, not a customer SLA. During the outage, data confidence is STALE, and the original message remains pending. Restoring connectivity is separate from retry eligibility.

> **Screenshot placeholder F04 — Network state:** capture PENDING (attempt 1) and ACKED (attempt 2) with the same synthetic message ID. Redact unnecessary identifiers before external publication.

## 6. Alerting and investigation

Six seeded discrepancies are expected on the distributed failure fixture.

| Fault | Domain | Expected severity |
|---|---|---|
| Missing payment record | Financial | Critical |
| Incorrect payment amount | Financial | Critical |
| Altered KYC photo fingerprint | KYC | Critical |
| Incorrect voyage status | Voyage | Critical |
| Stale guest version | Guest | High |
| Unexpected ship guest | Guest | High |

Alerts are persisted by the alert processor for the selective durable network run. The full benchmark is comparison-only; do not assume it creates alerts. Investigation reads historical and network-run evidence, normalizes events with timestamps and source references, correlates evidence with shared identifiers in a bounded window, follows configured service dependencies, identifies hypotheses and gaps, and recommends a human-owned runbook. Synthetic Grafana/Splunk/Couchbase-shaped events are illustrative fixtures, not real vendor telemetry.

Link failure can explain failed comparison attempts; it does not prove the cause of a payment mismatch. No automatic business remediation is implemented. Operational owners must verify source truth and authorize intervention.

> **Screenshot placeholder F05 — Investigation:** show a selected observed case, provenance, missing evidence, recommended owner and approval boundary.

## 7. Security and operating boundaries

| Area | Current demonstration | Production work |
|---|---|---|
| Data | Synthetic fixture | Classification, minimization, residency and retention |
| Network | Local loopback; private control | Encrypted transport, segmentation, threat modeling |
| Secrets | Local private configuration and runner token volume | Vault, rotation, scoped identities |
| Access | Demo session guards and read-only evidence | Enterprise authentication, RBAC and audit |
| Change | Read-only comparison; operator action | Formal segregation, approval and auditable runbooks |
| Integrity | HMAC and version checks | Key lifecycle, source authority and watermark alignment |

Do not publish the private .env, credentials, keys, tokens, runtime databases, logs, customer-specific details, or interview-only commercial materials. Use only authorized sanitized screenshots. A feature branch in a public repository is also public. Do not claim production security certification or verified production SLA.

## 8. Environment and deployment

Prerequisites: Windows PowerShell, Docker Desktop Linux engine, Compose, approved images, original private .env and synthetic fixture. The default host network is voyage360-dev_voyage_network. Python 3.12 and Node.js 18 or newer are optional host acceptance-test tools; the container image uses Python 3.11.

The six required running services are mongo, postgres, shore, phase4-runner, phase4-toxiproxy and phase4-dashboard. Worker is ephemeral. The earlier legacy base proxy is not required for the dedicated Phase 4 scenario. Do not start duplicate stacks or change existing volumes.

```powershell
.\Start-VOYAGE360-EndToEnd.ps1 -OpenOptionsLab
```

The validated startup launcher checks images, starts databases and waits for health, starts shore, checks connectivity and fixture counts, starts the dedicated demo and validates the proxied shore health. It does not build, pull, recreate, reseed or delete. The Architecture Options page is accessible from the main dashboard and opens in a separate browser tab. HTML, CSS and JavaScript are served through explicit routes on port 8092. The existing Content Security Policy is retained. Use the separate operator guide for the complete fresh-environment preparation and first-run acceptance.

> **Screenshot placeholder F06 — Healthy infrastructure:** capture six running services and network READY, omitting sensitive configuration.

## 9. Test and measurement strategy

### 9.1 Acceptance matrix

| Test | Expected evidence |
|---|---|
| Healthy sandbox | Aligned synthetic records, no exception |
| Financial failure sandbox | Missing settlement and incorrect amount |
| KYC mismatch sandbox | Changed document fingerprint |
| Multiple failures sandbox | Six injected exceptions |
| Constrained full comparison | 20,000 per side, 19,995 matches, six exceptions |
| Satellite outage | Same message ID, PENDING then ACKED on attempt two |
| Selective alerts | Six persisted: four critical, two high |
| B challenger | Seven scenarios; equal full-coverage result for integrated sweep and sidecar toy observation |
| A/D companion | Dry capacity and readiness outcomes only |

The previous release guide reports 78 passing unit tests. The new companion JavaScript tests independently exercise the seven B scenarios and raw capacity model; rerun on the target branch. The owner reported the restored live simulation works, but new timestamps/results were not supplied here.

### 9.2 Historical measurements

| Metric | Archived result | Interpretation |
|---|---:|---|
| Full distributed processing | 160.1186 seconds | Prior observed result; excludes alerts |
| Raw reference application body | 4,529,940 bytes | Reference size, not measured entire wire traffic |
| Fingerprint application body | 2,515,951 bytes | Prior benchmark sample |
| Body reduction | 44.46% | (reference - exchange) / reference × 100 |
| Controlled disconnection | 33.474 seconds | Prior separate selective run |
| Outage start to ACK | 76.6605 seconds | Includes operator wait; excludes full source-to-alert clock |

Different historic runs have different processing times. Do not combine timings as a new measurement. For production test source-change time, watermark, capture, serialization, queue, retries, comparison, durable alert creation, competing traffic and p95 over representative samples. Native Oracle and genuine satellite behavior are not validated.

> **Screenshot placeholder F07 — Full run:** show counts, measured execution, scope and body bytes. Record run identifier and actual timestamp in private acceptance evidence.

## 10. Delivery and governance

A proposed gated one-vessel pilot can run over six weeks: discovery and architecture decision in week 1; design/integration in weeks 2–3; resilience and security in week 4; representative UAT in week 5; runbook, ownership, baseline and scale gate in week 6. Scope and funding require sponsor approval. Engineering acceptance alone is not a business value commitment.

Maintain a RAID log, traceability from requirements to tests, definition of done, dependency owner, weekly forecast and explicit change control. Compare B and C against equivalent fault sets, committed-state boundary, byte and timing measurement, deployment impact, licensing and rollback. If B meets mandatory gates and is less costly or disruptive, choose B; otherwise retain C. Avoid mixing historical technical evidence with economic estimates.

Enhancement milestones are proposed source-only commits: lifecycle automation, architecture companion/test, project documentation. Each requires local tests, inspection of staged paths and a normal push to the enhancement branch. No merge to main is planned before review.

## 11. Support, recovery and handover

The observed outage of both network scenarios was caused by stopped mongo, postgres and shore containers even though runner and dashboard reported READY. A route readiness status does not prove database readiness. The operator restarted the existing base services and reported successful simulation.

| Symptom | First check / safe action |
|---|---|
| Page unavailable | Docker context, dashboard state and loopback port |
| Both network scenarios unavailable | Runner status, base database/shore services, private proxy |
| READY but action fails | Proxied shore health, database credentials and fixture |
| Long full run | Allow 420-second worker guard; examine timeline |
| Retry disabled | Wait for eligible backoff; restore link first |
| Fixture discrepancy | Count stores and compare known reference; never reseed blindly |
| Stop refused | Complete or reset the selected network run; verify sandbox idle |

Use the operator guide rather than deleting containers or volumes. Stop with the guarded stop script; preserve all evidence and other projects. No destructive Docker prune or reset is required.

## 12. Roadmap and source index

Next work: actual engine capability and licensing discovery; native connector/CDC spike; equivalent B/C coverage, watermarks, deletion and replay; production secrets and authorization; representative latency/bandwidth testing; validated operational KPIs and cost. Only consider D if B/C fail mandatory requirements and a migration business case, shadow test, cutover rehearsal and rollback are approved.

**Repository references:** [VOYAGE360 source](https://github.com/ckumar119587/voyage360), [Phase 5 operator and release guide](https://github.com/ckumar119587/voyage360/blob/main/docs/phase5-demonstrator.md). Existing enhancement branch docs/01–12 and architecture decision records remain in place. This handbook consolidates them without replacing their original content. See the companion Simulation Operator Guide for commands and the Release Milestones file for the local Git workflow.

**Document control:** replace screenshot placeholders only with approved synthetic screenshots. Refresh measured evidence and the commit/version when accepting the enhancement. Startup passed local Windows/Docker runtime validation. Shutdown passed syntax validation; shutdown runtime testing remains pending. Production SLA and actual customer outcomes remain unverified.
