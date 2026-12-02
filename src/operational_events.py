"""Canonical event contract and deterministic, bounded case correlation."""
from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import re


WINDOW = timedelta(minutes=10)
IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,95}")


def identifier(value):
    if not isinstance(value, str) or not IDENTIFIER.fullmatch(value):
        raise ValueError("Invalid evidence identifier")
    return value


def digest(*parts):
    return sha256(json.dumps(parts, separators=(",", ":")).encode()).hexdigest()[:32]


def utc(value):
    instant = datetime.fromisoformat(value)
    if instant.utcoffset() is None:
        raise ValueError("Evidence timestamp requires a timezone")
    return instant.astimezone(timezone.utc).isoformat(timespec="microseconds")


@dataclass(frozen=True)
class Event:
    event_id: str
    source: str
    timestamp: str
    run_id: str | None
    correlation_id: str | None
    record_id: str | None
    voyage_id: str | None
    domain: str | None
    component: str
    event_type: str
    severity: str
    evidence_ref: str
    description: str
    provenance: str


def event(source, ref, at, component, kind, severity, description, provenance, **context):
    ids = [identifier(context[k]) if context.get(k) is not None else None
           for k in ("run_id", "correlation_id", "record_id", "voyage_id", "domain")]
    return Event(digest(source, ref), source, utc(at), *ids, component, kind, severity,
                 ref, description, provenance)


def synthetic(source, raw):
    """Adapters for the three bundled vendor-shaped fixtures. Ignore free text."""
    if source == "Grafana":
        labels = raw["labels"]
        at, identity = raw["startsAt"], raw["fingerprint"]
        if labels["alertname"] != "LinkLatencyHigh":
            raise ValueError("Unsupported fixture")
        signal = ("network", "HIGH_LATENCY", "HIGH", "Link latency crossed the fixture threshold.")
    elif source == "Splunk":
        labels = raw["event"]
        at, identity = raw["time"], labels["event_id"]
        if labels["code"] != "COMPARE_TIMEOUT":
            raise ValueError("Unsupported fixture")
        signal = ("sync", "COMPARE_TIMEOUT", "HIGH", "Application reported a comparison timeout.")
    elif source == "Couchbase":
        labels = raw["context"]
        at, identity = raw["timestamp"], raw["mutation_id"]
        if raw["op"] != "mutation":
            raise ValueError("Unsupported fixture")
        signal = ("database", "DOCUMENT_CHANGE", "INFO", "A document mutation was recorded.")
    else:
        raise ValueError("Unsupported fixture source")
    context = {k: labels.get(k) for k in ("run_id", "correlation_id", "record_id", "voyage_id")}
    return event(source, "fixture/" + source + "/" + identifier(identity), at, *signal, "synthetic", **context)


@dataclass
class Case:
    case_id: str
    basis: str
    events: list[Event]
    conflicts: list[str]


def correlate(events):
    # A source reference identifies one observation. Conflicting replays are
    # retained as a warning; ordering makes the representative deterministic.
    unique, conflicts = {}, set()
    for item in sorted(events, key=lambda e: (e.event_id, repr(e))):
        previous = unique.get(item.event_id)
        if previous and not (previous.run_id and item.run_id) and replace(previous, run_id=item.run_id) == item:
            unique[item.event_id] = item if item.run_id else previous
        elif previous and previous != item:
            conflicts.add(item.event_id)
        else:
            unique[item.event_id] = item
    runs = defaultdict(set)
    for item in unique.values():
        if item.correlation_id and item.run_id:
            runs[item.provenance, item.correlation_id].add(item.run_id)
    groups = defaultdict(list)
    for item in sorted(unique.values(), key=lambda e: (e.timestamp, e.event_id)):
        linked = runs[item.provenance, item.correlation_id]
        run = item.run_id or (next(iter(linked)) if len(linked) == 1 else None)
        if run:
            key = ("run", run)
        elif item.correlation_id:
            key = ("correlation", item.correlation_id)
        elif item.record_id:
            key = ("record", item.record_id, item.voyage_id)
        elif item.voyage_id:
            key = ("voyage and component", item.voyage_id, item.component)
        else:
            key = ("single observation", item.event_id)
        bucket = groups[item.provenance, key]
        if not bucket or (datetime.fromisoformat(item.timestamp) -
                          datetime.fromisoformat(bucket[-1].events[0].timestamp)) > WINDOW:
            bucket.append(Case(digest(item.provenance, key, item.event_id), key[0], [], []))
        case = bucket[-1]
        case.events.append(item)
        if item.event_id in conflicts:
            case.conflicts.append("Conflicting content for " + item.evidence_ref)
        if len(linked) > 1 and "Correlation ID maps to multiple runs." not in case.conflicts:
            case.conflicts.append("Correlation ID maps to multiple runs.")
    return sorted((c for group in groups.values() for c in group),
                  key=lambda c: (c.events[0].provenance != "observed", -datetime.fromisoformat(
                      c.events[-1].timestamp).timestamp(), c.case_id))
