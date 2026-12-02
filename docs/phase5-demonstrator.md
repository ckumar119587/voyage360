# VOYAGE 360 operator and release guide

## Start the demonstrator

Run from the repository root in PowerShell. The existing shore HTTP service, MongoDB and PostgreSQL surrogate must already be running on the selected Docker network for restricted-network scenarios. The local worker image and Toxiproxy 2.9.0 image must already be available. Use the operator's existing credential configuration.

```powershell
.\Start-NetworkDemo.ps1 -Port 8092 -ExistingNetwork 'voyage360-dev_voyage_network'
```

Open `http://127.0.0.1:8092/#investigation` for investigation or `http://127.0.0.1:8092/#laboratory` for scenarios. The script checks the network, local images and Compose configuration. It starts the separate demo project with pulling, building and recreation disabled.

**Upgrading an existing Phase 4 dashboard.** The dashboard needs the new read-only network evidence mount and a fresh Python process. Schedule the following dashboard-only update between runs, after checking that the sandbox and network runner are idle. From the same repository root, use the same port and external network selected at startup. A dashboard recreation clears browser sessions and in-memory sandbox selection.

```powershell
$env:PHASE4_PORT = '8092'
$env:VOYAGE_EXISTING_NETWORK = 'voyage360-dev_voyage_network'
docker compose -f compose.network-demo.yaml up -d --no-deps --no-build --pull never --force-recreate phase4-dashboard
```

## Clean-checkout prerequisites

The source release comprises 21 existing tracked files and the 35 additions listed below. It can reproduce the offline tests. A working network demonstration also needs the following operator-supplied inputs.

| Supplied by | Required for deployment | Operator check |
|---|---|---|
| Local images | The worker image provides Python 3.11 and the MongoDB and PostgreSQL drivers pinned in `requirements.txt`. The Dockerfile copies `src/`. Toxiproxy uses the existing 2.9.0 image. | Provision the two image tags checked by the startup script. If rebuilding the worker, use the tracked Dockerfile, requirements and release source in a sanitized build context. Record approved image digests for repeatable handoff. The local tag, base image tag and transitive dependencies can drift. |
| Source bind mounts | The runner and dashboard execute the checkout's `src/` over the image copy. The dashboard also mounts `web/`; both services mount `config/`. Unit tests come from `tests/`. | Preserve the repository layout and run from the release checkout. A worker image on its own cannot serve this UI or supply its rules and tests. |
| Existing infrastructure | Docker Engine, Compose v2, PowerShell, an available host loopback port and the external Docker network. The network must resolve the shore HTTP service and the PostgreSQL surrogate. Shore needs its MongoDB source. | Provision the base infrastructure described by `compose.yaml` and `compose.resilience.yaml` on the selected network. Supply deployment-specific credentials privately using the public template's variable names. Shore and ship must use the same HMAC key. For the six-exception demonstration, restore the approved synthetic fixture on both sides. |
| Historical evidence | The full report and historical outbox at the dashboard defaults, the benchmark JSON selected in Compose and the existing historical SQLite alerts store. | Restore approved evidence under the host's `data/generated/` tree. Keep a consistent SQLite snapshot, including necessary journal state. Missing sources produce partial or unavailable historical views. |
| Demo volumes | Dedicated run evidence, sandbox runs and the private runner authentication volume are managed by the demo Compose project. | Fresh volumes start without previous runs. Restore authorized run evidence separately when a walkthrough needs earlier observed network cases. |

The startup script checks network existence, local image presence and Compose configuration. Its success message does not test the fixture, evidence schema, service health or image identity. It uses `--no-build --no-recreate --pull never`. Supply the prerequisites before starting a clean checkout and use the existing dashboard-only upgrade procedure above when applying mount or environment changes to an installed dashboard.

**Historical alerts correction.** The dashboard service explicitly sets `ALERT_DB_PATH` to the existing `reconciliation_alerts.db` in a particular historical alert-run subdirectory. The read-only bind maps host `./data/generated/` to container `/app/data/generated/`. Both the alerts API and investigation reader use this setting. The path is fixed in the service definition. Restore the verified SQLite file at the exact relative location named there, or have the release operator approve a corresponding deployment configuration change. A new checkout, a new network run, or a new empty SQLite file does not supply that historical evidence. This review confirmed that the configured host file exists and is nonempty using metadata only. The release operator supplied the browser and API acceptance results.

## Architecture and operating boundary

The browser talks to the loopback-published dashboard. Sandbox jobs use isolated synthetic data. For restricted-network jobs the dashboard calls the private authenticated runner. The runner compares ship PostgreSQL with the shore MongoDB manifest through its dedicated Toxiproxy listener. The proxy models 128 kbps downstream and 300 ms latency in each direction. Each selective run has its own durable outbox, alert store and execution journal.

Investigation adds a separate read path. On **Investigate**, `GET /api/investigations` reads historical SQLite alerts via `ALERT_DB_PATH` in read-only mode and archived `network.json` files via `NETWORK_EVIDENCE_DIR` (default `/app/network-evidence`). The dashboard receives the network run volume read-only. The adapter reads the runner's saved timeline and copies of persisted alerts, projecting identifiers, timestamps and classification metadata. It ignores raw result payloads and free-text messages. One allowlisted dispatcher diagnostic identifies a network retry. SQLite timestamps for alerts represent alert creation. Timeline timestamps represent runner observations. Source-change time is generally unknown.

The same GET returns cases, source warnings and the correlation window. The browser selects among returned cases locally. This path has no request parameters, write operations, outbound vendor calls or remediation commands. Historical files remain the system of record. A retry or a completed investigation never closes an alert.

## Demonstration sequence

| Scenario | Operator action and evidence |
|---|---|
| Healthy embarkation | Run the local healthy baseline. Review matched records and zero exceptions for the aligned fixture. |
| Financial settlement failure | Run the local financial scenario. Inspect the missing settlement and field mismatch in the run alerts. |
| KYC mismatch | Run the local KYC scenario. Inspect the changed photo-hash field and compliance recommendation. |
| Multiple business failures | Run the local combined scenario. Review the six injected discrepancies across the four domains. |
| Satellite outage and recovery | Initialize, disconnect, submit, observe PENDING, restore, wait for eligibility and retry. Check the same message ID, acknowledgment and persisted alerts. Reset after completion. |
| Full constrained reconciliation | Start a full comparison, navigate while it runs, then inspect counts, processing time and application-body bytes. This scenario measures processing only. |

The four sandbox scenarios offer 32, 2,000 or 20,000 synthetic records. The two network scenarios use the existing ship and shore fixture. An unavailable runner disables network execution. The network fixture must already contain the known exceptions to reproduce the historical failure result.

**Interview walkthrough**

1. Open Operations Command Center and click **Investigate**. If historical evidence is missing, review the source warning. The synthetic case is available independently.
2. Select the synthetic case. Follow the Grafana-shaped threshold alert, Splunk-shaped timeout and Couchbase-shaped mutation. A common correlation ID connects them. The events alone leave the cause open.
3. After an outage run, click **Investigate** again. Select the observed case with the corresponding run ID. Follow the disabled listener and the dispatcher's network-unavailable retry to their separate evidence references. Compare those with the persisted business alerts.
4. Read the hypothesis and its limits. The outage can explain a failed comparison attempt. The source of a settlement discrepancy requires ledger or source-change evidence.
5. Follow the dependency arrows to discuss potential embarkation and revenue impact. Review the runbook owner and human approval requirement. Operational verification, commercial opportunities and engineering reuse each need separate evidence.

## Evidence and reasoning

The canonical event contains a stable event ID, source, UTC timestamp, nullable run/correlation/record/voyage IDs, domain, component, type, severity, evidence reference, sanitized description and provenance. Run IDs originate in archived run evidence. The alert's durable message ID supplies correlation. A voyage-domain record can identify its own voyage. Other records have no assumed voyage.

Cases are deterministic views over the available evidence. Replay of a source reference deduplicates the observation. Matching message IDs can associate historical alerts with one known run. Run and correlation IDs take priority. Fallback keys are record with voyage context, then voyage with component. An observation lacking a shared key stands alone. Each group spans at most ten minutes from its first event. Synthetic examples have a separate provenance namespace. An ambiguous run mapping, conflicting replay or incompatible classifications for the same comparison and record routes to human triage.

Dependency configuration represents embarkation's reliance on manifest, identity, settlement and voyage information. Those services depend on synchronization, which depends on network and database services. Particular boarding policies vary by operator. Arrows express dependency direction. Outlined service nodes identify components represented in the selected evidence. Unknown components have an explicit unknown relationship.

The workflow retrieves evidence, groups observations, inspects dependencies, checks the evidence for a supported hypothesis or conflict, lists gaps and selects a runbook from the prototype allowlist. Without direct outage evidence, the highest-severity observed domain selects the review owner. For ties a stable event ID breaks the tie. Cases without an observed alert or supported hypothesis go to general triage. An operator must obtain human approval through their operating process before intervention.

## Final demonstration acceptance

The release operator supplied the following results for the validated Docker environment. The release review inspected the source package separately.

| Scope | Verified result |
|---|---|
| Docker unit suite | 78 tests passed. Six interactive scenarios are implemented. |
| Full distributed comparison | 160.1186 s processing time. 20,000 records on each side, 19,995 matched records and six exceptions. |
| Satellite outage | 33.474 s disconnected. Elapsed time from outage start to acknowledgment was 76.6605 s. The dispatcher recovered the original durable message on attempt two. |
| Persisted observations | Six alerts, comprising four critical and two high. |
| Investigation | The operator validated the API and browser and corrected the historical alerts database mapping. |

The earlier benchmark below retains its original timing and byte measurements. The latest full comparison has a separately reported processing time. Neither the full comparison clock nor outage-to-acknowledgment measures source change through durable alert persistence. Production SLA acceptance requires that complete interval.

## Historical engineering evidence

The operator-supplied `data/generated/benchmark_report.json` records the following measurements. Preserve the distinction between these earlier runs and a new investigation.

| Historical run | Scope | Processing | Application-body bytes |
|---|---|---:|---:|
| Full comparison | 20,000 records per side, 19,995 matches, six exceptions | 160.2453 s | 2,515,951 |
| Selective comparison | Seven requested, one match, six exceptions | 1.7857 s | 3,369 |
| Successful durable retry | ACKED on attempt two, six exceptions | 1.5986 s | 3,240 |

The benchmark records 44.46% application-body reduction for the full run and six alert observations (four critical, two high). The retry timing excludes the previous outage and wait. The 180–300 second production objective requires a known source change and durable alert timestamp including queueing, outages, retries and rule processing.

## Commercial assumptions

The illustrative MVP assumes six weeks, five average FTE and a 40-hour week, totaling 1,200 hours. At an estimated cost of $80,000 and indicative price of $114,300, target gross margin is approximately 30%. The calculators expose assumptions for boarding improvements, settlement protection and follow-on Factspan work. Validate the client baseline and actual outcomes before using these projections. Land with one voyage workflow, expand to more vessels and qualify cross-sell opportunities in observability and reliability services.

## Reliability, security and production gaps

- Existing simulation mutations require a recognized Host, matching Origin, session cookie and CSRF token. The runner accepts predefined actions, enforces one active job and bounds comparison duration. The dashboard receives neither proxy management access nor business database credentials.
- SQLite claims use owner tokens, expiry, backoff, maximum attempts and conditional acknowledgment. Duplicate alert observations use deterministic identifiers. Queue durability permits repeated comparison after a crash. The runner's live selection is in memory.
- Investigation looks at the latest 120 historical alerts and eight most recently updated archived runs, up to 64 events and 32 alerts per run. Each file is capped at one megabyte. The inventory scan caps at 128 entries and reports an unavailable archive above that limit. Source warnings identify omissions. A run crossing the correlation window can produce multiple cases. Cases are rebuilt on demand and can change as evidence enters or leaves these bounds.
- This local prototype uses synthetic business data, a PostgreSQL substitute for Oracle and simulated satellite impairment. Vendor telemetry is bundled fixture data. Establish production source contracts, identity mapping, retention, evidence integrity, clock synchronization and fleet-scale indexes before rollout.
- Production needs authenticated users, role-based evidence access, encrypted transport and storage, managed secrets, approved enterprise runbooks and auditable approval records. Any future LLM or agentic layer needs grounding in admissible evidence, evaluation for false causal claims and independently enforced tool permissions.

## Proposed DRIO reuse boundaries

| Candidate | What can transfer | What an adopter must supply |
|---|---|---|
| Event contract and normalization | Typed evidence envelope, stable reference identity, UTC conversion and provenance | Source-specific field mapping, identity rules and redaction policy |
| Correlation | Ordered windows, key priority, replay handling and conflict detection | Entity keys, correlation window and evaluation against labeled incidents |
| Evidence retrieval | Read-only adapter boundary returning canonical events and availability warnings | Authorized stores, indexes, retention and source ownership |
| Investigation | Evidence citations, separate technical observations and hypotheses, missing-evidence output | Dependency graph, admissible causal rules, business impact mapping |
| Runbook and approval | Deterministic selection from a configured catalog, recommendation-only boundary | Approved runbooks, owner mapping, escalation policy and external approvals |

NEXUS OBSERVE and other customers are candidate adopters. Independent reuse validation remains outstanding.

## Offline and deployment validation

```powershell
py -3.12 -B -m unittest discover -s tests -p 'test_*.py'
node --check web/app.js
```

The deployment image targets Python 3.11. Unit tests use disposable fixtures. For a subsequent Docker acceptance run with the dedicated runner available and idle:

```powershell
py -3.12 -B tests/integration_network_demo.py --port 8092
py -3.12 -B tests/integration_network_demo.py --port 8092 --full
```

Afterwards use the browser walkthrough to check archived evidence after reset, narrow-viewport metric wrapping, runbook selection and both provenance labels.

## Final release review

**Disposition.** The frozen demonstrator meets the supplied functional acceptance in the validated environment. An explicit source-only handoff is appropriate with the listed image, infrastructure and evidence prerequisites. Hold unrestricted staging or transfer of the whole workspace as a Docker build context until the packaging exclusions are hardened or an isolated allowlisted context is used.

The review found no tracked worktree changes or staged changes. The 35 unique manifest entries exactly matched the 35 untracked paths. The 21 tracked files already supply the base Compose files, Dockerfile, pinned driver requirements, reconciliation engine, original tests and public environment template. All statically named local Python imports were present. No historical evidence is proposed for staging.

**Secret review.** A local, value-redacted scan covered all 35 candidates and the 21 tracked files. Checks included credential-shaped assignments, literals, authorization headers, credential-bearing URLs, provider tokens, private keys, high-entropy strings and workstation paths. No confirmed embedded operational credential was identified. Representative categories are listed below. This scope covers current files, excluding private environment contents, Git history, existing images and runtime volumes.

| Filenames | Category |
|---|---|
| `compose.network-demo.yaml`, `compose.resilience.yaml`, `compose.worker.yaml`, `compose.yaml` | External credential references |
| `compose.network-demo.yaml` | Deployment-specific historical evidence locator |
| `src/network_runner.py`, `src/dashboard.py`, `src/demo_orchestrator.py` | Runtime credential generation or lookup |
| `tests/test_network_demo.py`, `tests/test_investigation.py`, `tests/test_dispatcher.py`, `tests/test_outbox.py`, `tests/test_reconciliation.py` | Synthetic security fixtures and negative tests |
| `.env.example` | Public template placeholders |

**Packaging controls.** Git results include hypothetical-path checks with `git check-ignore --no-index`. Docker results are from the actual root-context ignore rules and Dockerfile copy instructions.

| Material | Git working tree | Docker build context |
|---|---|---|
| Private environment files | Common `.env` and `.env.*` names ignored; public example excepted. Alternative names such as `private.env` remain eligible. | Root `.env` and `.env.*` excluded. Alternate names and nested private env files lack general coverage. |
| SQLite databases and sidecars | The generated directory is covered. Arbitrary database files, WAL and SHM sidecars elsewhere lack general rules. | The root data tree is covered. Database copies elsewhere remain eligible. |
| Generated data and simulation evidence | `data/generated/` covered. Exported sandbox data under `data/simulation/` and network archives outside the generated tree lack coverage. | Root `data/` covered, including simulation data there. Exports elsewhere lack coverage. Named volumes are outside the build context unless exported into it. |
| Credentials | No general exclusion for secret directories, credential JSON, key files or token exports. | Same gap. A runtime secret stored under `src/` could also be copied into an image. |
| Logs and caches | Log files and common Python and test caches covered. | Root logs and Python bytecode caches covered; arbitrary log paths and test/tool caches have incomplete coverage. |
| Private interview material | No general private-material exclusion. | No general private-material or IDE-directory exclusion. |

Use the explicit staging list below. Build in a clean allowlisted context containing only the Dockerfile, driver requirements and reviewed source. The Dockerfile copies selected paths, but the build context is a separate disclosure boundary. For future broad staging or full-directory builds, add and test exclusions for private material, credential formats, database sidecars, exported evidence and caches. File naming alone cannot detect every private document. Retain authorized originals outside the source package.

The review independently ran 78 tests on host Python 3.12 from a disposable copy containing only the 56 release files. JavaScript syntax and PowerShell startup parsing passed. Docker CLI was unavailable to this review process, so Compose and container behavior were checked against source and operator-supplied acceptance. A fresh-host deployment remains unverified. Production authorization, secret rotation, immutable images, Oracle and fleet integration, end-to-end SLA measurement and audited intervention remain outstanding.

## Proposed explicit release file list

Git status on `fix/data-quality-validation` showed the following paths as untracked. The first group contains this phase's files, including edits to earlier untracked files. The second group supplies earlier prototype functionality required for the cumulative release. Existing tracked baseline files are already present. Keep local state, credentials and generated evidence outside the source release.

**Phase 5**

```text
compose.network-demo.yaml
config/investigation.json
docs/phase5-demonstrator.md
src/dashboard.py
src/investigation.py
src/operational_events.py
tests/test_investigation.py
web/app.js
web/index.html
web/styles.css
```

**Earlier prototype dependencies and their validation files**

```text
Start-NetworkDemo.ps1
compose.resilience.yaml
config/alert_rules.json
src/alerts.py
src/delta.py
src/demo_orchestrator.py
src/demo_scenarios.py
src/dispatcher.py
src/network_job.py
src/network_runner.py
src/outbox.py
src/ship_service.py
src/shore_service.py
tests/integration_crash_recovery.py
tests/integration_legacy_migration.py
tests/integration_live_lease.py
tests/integration_network_demo.py
tests/integration_snapshot.py
tests/integration_volume_recovery.py
tests/test_alerts.py
tests/test_dashboard.py
tests/test_demo_orchestrator.py
tests/test_dispatcher.py
tests/test_network_demo.py
tests/test_outbox.py
```

## Proposed staging and inspection commands

Run in PowerShell from the repository root after approving the source handoff. The first two commands inspect state. The explicit add command is reserved for the authorized release operator.

```powershell
git status --short --branch --untracked-files=all
git diff --cached --name-status
$releasePaths = @(
    'compose.network-demo.yaml'
    'config/investigation.json'
    'docs/phase5-demonstrator.md'
    'src/dashboard.py'
    'src/investigation.py'
    'src/operational_events.py'
    'tests/test_investigation.py'
    'web/app.js'
    'web/index.html'
    'web/styles.css'
    'Start-NetworkDemo.ps1'
    'compose.resilience.yaml'
    'config/alert_rules.json'
    'src/alerts.py'
    'src/delta.py'
    'src/demo_orchestrator.py'
    'src/demo_scenarios.py'
    'src/dispatcher.py'
    'src/network_job.py'
    'src/network_runner.py'
    'src/outbox.py'
    'src/ship_service.py'
    'src/shore_service.py'
    'tests/integration_crash_recovery.py'
    'tests/integration_legacy_migration.py'
    'tests/integration_live_lease.py'
    'tests/integration_network_demo.py'
    'tests/integration_snapshot.py'
    'tests/integration_volume_recovery.py'
    'tests/test_alerts.py'
    'tests/test_dashboard.py'
    'tests/test_demo_orchestrator.py'
    'tests/test_dispatcher.py'
    'tests/test_network_demo.py'
    'tests/test_outbox.py'
)
git add -- @releasePaths
git diff --cached --name-status
git diff --cached --stat
git diff --cached --check
```

Confirm the index contains precisely these 35 additions before the next release decision.
