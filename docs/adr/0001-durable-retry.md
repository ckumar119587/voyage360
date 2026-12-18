# ADR-001 — Durable retry
Status: proposed retrospective record.

Context: constrained network can interrupt comparison. Alternatives: in-memory retry; durable outbox with bounded retry. Documented approach: persisted message, claim/expiry and conditional acknowledgment. Consequences: recovery evidence and replay handling, plus storage and concurrency complexity. Validate crash recovery and duplicate handling before deployment.
