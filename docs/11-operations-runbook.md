# Operations and investigation runbook

| Condition | Operator response | Verification |
|---|---|---|
| Healthy baseline | Run a synthetic aligned fixture | Expected match and zero exceptions |
| Financial or identity discrepancy | Inspect alert evidence and source references | Distinguish missing/mismatched records from a transport issue |
| Network outage | Run approved simulator scenario and observe pending state | Same message ID, retry and acknowledgment |
| Full comparison | Review counts, duration and bytes | Label processing-only measurement |
| Missing historical source | Review source warning and restore approved evidence if needed | Do not invent an observation |
| Ambiguous correlation | Escalate for human triage | Record evidence gaps and review owner |

The documented investigation endpoint is read-only. It groups evidence, separates hypotheses and observations, and selects runbook recommendations; it cannot close alerts or authorize an intervention. Avoid real customer records and secrets in screenshots. Reset only after the run completes, following the local operator guide.

Source: [Phase 5 operator and release guide](https://github.com/ckumar119587/voyage360/blob/main/docs/phase5-demonstrator.md), [repository source](https://github.com/ckumar119587/voyage360). Historical results are reported by the repository, not reproduced in this review.
