import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.cloud.adapters import ActivityLogFilters, MetricFilters
from app.cloud.queries import query_activity_logs, query_metrics
from app.domain.correlation import correlate_events
from app.persistence.models import (
    EvidenceItem,
    Incident,
    IncidentEvent,
    IncidentResource,
    InvestigationNote,
    Provider,
    Resource,
    ResourceRelationship,
)

WINDOW = timedelta(minutes=30)
PAGE_SIZE = 200
DEALLOCATE = "microsoft.compute/virtualmachines/deallocate/action"


@dataclass(frozen=True)
class TimelineEntry:
    timestamp: datetime
    kind: str
    source_id: int
    description: str


@dataclass(frozen=True)
class InvestigationResult:
    timeline: tuple[TimelineEntry, ...]
    caller: str | None
    hypothesis: str | None
    missing_evidence: tuple[str, ...]
    next_steps: tuple[str, ...]
    confidence: str


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.utcoffset() is None else value.astimezone(UTC)


def _all_pages(query, session, tenant_id, filters):
    results = []
    page = 1
    while True:
        rows, total = query(
            session, tenant_id, filters, page=page, page_size=PAGE_SIZE, provider=Provider.azure
        )
        results.extend(rows)
        if len(results) >= total or not rows:
            return results
        page += 1


def investigate_vm_deallocation(
    session: Session, tenant_id: int, resource_id: int, incident_id: int, when: datetime,
    *, persist: bool = True,
) -> InvestigationResult:
    """Investigate, optionally persisting in the caller's transaction without committing."""
    resource = session.scalar(select(Resource).where(
        Resource.id == resource_id, Resource.tenant_id == tenant_id,
        Resource.provider == Provider.azure,
    ))
    incident = session.scalar(select(Incident).where(
        Incident.id == incident_id, Incident.tenant_id == tenant_id,
    ))
    if resource is None or resource.resource_type.casefold() not in (
        "vm", "microsoft.compute/virtualmachines",
    ):
        raise ValueError("Azure VM not found")
    if incident is None:
        raise ValueError("Incident not found")

    when = _utc(when)
    start, end = when - WINDOW, when + WINDOW
    events = _all_pages(
        query_activity_logs, session, tenant_id,
        ActivityLogFilters(resource_id=resource_id, start=start, end=end),
    )
    metrics = _all_pages(
        query_metrics, session, tenant_id,
        MetricFilters(resource_id=resource_id, start=start, end=end),
    )
    deallocations = [event for event in events if event.operation.casefold() == DEALLOCATE]
    deallocations.sort(key=lambda event: (abs(_utc(event.timestamp) - when), event.id))
    target = deallocations[0] if deallocations else None
    correlation_id = target.correlation_id.strip() if target else ""
    if correlation_id:
        related = _all_pages(
            query_activity_logs, session, tenant_id,
            ActivityLogFilters(start=start, end=end, correlation_id=target.correlation_id),
        )
        events = list({event.id: event for event in [*events, *related]}.values())

    relationships = list(session.scalars(select(ResourceRelationship).where(
        ResourceRelationship.tenant_id == tenant_id,
    )))
    groups = correlate_events(events, relationships)
    chain = []
    if target and correlation_id:
        group = next(group for group in groups if any(e.id == target.id for e in group.events))
        chain = [e for e in group.events if e.correlation_id == target.correlation_id]
    chain_deallocations = [
        e for e in chain if e.resource_id == resource_id and e.operation.casefold() == DEALLOCATE
    ]
    statuses = {
        str(e.payload.get("status", "")).strip().casefold()
        for e in chain_deallocations if isinstance(e.payload, dict)
    }
    target_status = (
        str(target.payload.get("status", "")).strip().casefold()
        if target and isinstance(target.payload, dict) else ""
    )
    callers = {e.caller.strip().casefold() for e in chain_deallocations if e.caller.strip()}
    caller = target.caller.strip() or None if target else None
    contradictory = bool(
        (statuses | {target_status}) & {"failed", "failure", "canceled", "cancelled"}
        or len(callers) > 1
        or len({e.correlation_id for e in deallocations}) > 1
    )
    complete_chain = {"started", "succeeded"} <= statuses
    before = any(_utc(sample.timestamp) < when for sample in metrics)
    after = any(_utc(sample.timestamp) > when for sample in metrics)

    gaps = []
    if not target:
        gaps.append("No VM deallocation operation found in the time window.")
    if not caller:
        gaps.append("Deallocation caller not identified.")
    if not complete_chain:
        gaps.append("A matching started and succeeded deallocation chain was not observed.")
    if not (before and after):
        gaps.append("VM metrics are not available both before and after the requested time.")
    if contradictory:
        gaps.append("Conflicting deallocation statuses, callers, or correlation IDs require review.")
    if target and caller and complete_chain and before and after and not contradictory:
        confidence = "high"
    elif target and caller and "succeeded" in statuses and not contradictory:
        confidence = "medium"
    else:
        confidence = "low"
    hypothesis = (
        "The observed deallocation request may have contributed to the VM deallocation; "
        "the reason and authorization remain unconfirmed."
        if target and not contradictory else None
    )
    steps = (
        "Verify the caller identity and authorization.",
        "Review the complete activity log and automation or scheduling records.",
        "Inspect VM metrics and state around the requested time.",
    )
    timeline = [
        TimelineEntry(
            _utc(e.timestamp), "observation", e.id,
            f"Resource {e.resource_id}: {e.operation}",
        )
        for e in events
    ] + [
        TimelineEntry(
            _utc(m.timestamp), "metric", m.id, f"Metric: {m.metric_name} = {m.value}"
        )
        for m in metrics
    ]
    timeline.sort(key=lambda entry: (entry.timestamp, entry.kind, entry.source_id))
    result = InvestigationResult(tuple(timeline), caller, hypothesis, tuple(gaps), steps, confidence)

    if not persist:
        return result

    existing_evidence = {(e.kind, e.activity_event_id or e.metric_sample_id) for e in incident.evidence}
    existing_events = {link.event_id for link in incident.event_links}
    if not any(link.resource_id == resource_id for link in incident.resource_links):
        session.add(IncidentResource(tenant_id=tenant_id, incident=incident,
                                     resource_id=resource_id))
    for entry in timeline:
        if (entry.kind, entry.source_id) not in existing_evidence:
            session.add(EvidenceItem(
                tenant_id=tenant_id, incident=incident, kind=entry.kind,
                activity_event_id=entry.source_id if entry.kind == "observation" else None,
                metric_sample_id=entry.source_id if entry.kind == "metric" else None,
                description=entry.description,
            ))
        if entry.kind == "observation" and entry.source_id not in existing_events:
            session.add(IncidentEvent(
                tenant_id=tenant_id, incident=incident, event_id=entry.source_id,
            ))
    incident.root_cause_hypothesis = hypothesis
    incident.hypothesis_confidence = confidence
    incident.recommended_remediation = "\n".join(steps)
    session.add(InvestigationNote(
        tenant_id=tenant_id, incident=incident, author="investigation-engine",
        timestamp=when, text=json.dumps({
            "caller": caller, "missing_evidence": gaps, "next_steps": steps,
            "window_start": start.isoformat(), "window_end": end.isoformat(),
        }, sort_keys=True),
    ))
    session.flush()
    return result
