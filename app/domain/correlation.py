import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

CORRELATION_ID_WEIGHT = 100
RESOURCE_RELATIONSHIP_WEIGHT = 40
TIME_PROXIMITY_WEIGHT = 30
OPERATION_WEIGHT = 10
CALLER_WEIGHT = 10
GROUP_JOIN_THRESHOLD = 30
TIME_WINDOW = timedelta(minutes=10)

SIGNAL_REASONS = {
    "correlation_id": "shared correlation_id",
    "resource_relationship": "resources are related",
    "time_proximity": "events within time window",
    "operation": "same operation",
    "caller": "same caller",
}


@dataclass(frozen=True)
class CorrelationGroup:
    events: tuple[object, ...]
    score: int
    score_breakdown: dict[str, int]
    reasons: tuple[str, ...]


def correlate_events(
    events: Iterable[object],
    resource_relationships: Mapping[object, Iterable[object]] | Iterable[object],
) -> list[CorrelationGroup]:
    """Group events connected by pairwise scores at or above the join threshold."""
    ordered_events = sorted(events, key=_event_sort_key)
    if not ordered_events:
        return []

    related_pairs = _relationship_pairs(resource_relationships)
    adjacency = [set() for _ in ordered_events]
    pair_scores = []

    for left_index, left in enumerate(ordered_events):
        for right_index in range(left_index + 1, len(ordered_events)):
            right = ordered_events[right_index]
            breakdown = _score_pair(left, right, related_pairs)
            score = sum(breakdown.values())
            if score >= GROUP_JOIN_THRESHOLD:
                adjacency[left_index].add(right_index)
                adjacency[right_index].add(left_index)
                pair_scores.append((left_index, right_index, score, breakdown))

    groups = []
    unseen = set(range(len(ordered_events)))
    while unseen:
        first = min(unseen)
        members = {first}
        pending = [first]
        unseen.remove(first)
        while pending:
            current = pending.pop()
            for neighbor in sorted(adjacency[current]):
                if neighbor in unseen:
                    unseen.remove(neighbor)
                    members.add(neighbor)
                    pending.append(neighbor)

        breakdown: dict[str, int] = {}
        reasons = set()
        score = 0
        for left_index, right_index, pair_score, pair_breakdown in pair_scores:
            if left_index in members and right_index in members:
                score += pair_score
                for signal, weight in pair_breakdown.items():
                    breakdown[signal] = breakdown.get(signal, 0) + weight
                    reasons.add(SIGNAL_REASONS[signal])

        groups.append(
            CorrelationGroup(
                events=tuple(ordered_events[index] for index in sorted(members)),
                score=score,
                score_breakdown=breakdown,
                reasons=tuple(sorted(reasons)),
            )
        )
    return groups


def _score_pair(
    left: object, right: object, related_pairs: set[tuple[str, str]]
) -> dict[str, int]:
    breakdown = {}
    left_correlation = _text(_value(left, "correlation_id"))
    right_correlation = _text(_value(right, "correlation_id"))
    if left_correlation and left_correlation == right_correlation:
        breakdown["correlation_id"] = CORRELATION_ID_WEIGHT

    left_resource = _identifier(_value(left, "resource_id"))
    right_resource = _identifier(_value(right, "resource_id"))
    if left_resource and right_resource and (left_resource, right_resource) in related_pairs:
        breakdown["resource_relationship"] = RESOURCE_RELATIONSHIP_WEIGHT

    if abs(_timestamp(_value(left, "timestamp")) - _timestamp(_value(right, "timestamp"))) <= TIME_WINDOW:
        breakdown["time_proximity"] = TIME_PROXIMITY_WEIGHT

    left_operation = _text(_value(left, "operation")).casefold()
    right_operation = _text(_value(right, "operation")).casefold()
    if left_operation and left_operation == right_operation:
        breakdown["operation"] = OPERATION_WEIGHT

    left_caller = _text(_value(left, "caller")).casefold()
    right_caller = _text(_value(right, "caller")).casefold()
    if left_caller and left_caller == right_caller:
        breakdown["caller"] = CALLER_WEIGHT
    return breakdown


def _relationship_pairs(
    relationships: Mapping[object, Iterable[object]] | Iterable[object],
) -> set[tuple[str, str]]:
    pairs = set()
    if isinstance(relationships, Mapping):
        rows = (
            (resource_id, related_id)
            for resource_id, related_ids in relationships.items()
            for related_id in _as_iterable(related_ids)
        )
    else:
        rows = (
            (_value(relationship, "resource_id"), _value(relationship, "related_resource_id"))
            for relationship in relationships
        )

    for resource_id, related_id in rows:
        resource_key = _identifier(resource_id)
        related_key = _identifier(related_id)
        if resource_key and related_key:
            pairs.add((resource_key, related_key))
            pairs.add((related_key, resource_key))
    return pairs


def _as_iterable(value: object) -> Iterable[object]:
    if isinstance(value, Iterable) and not isinstance(value, (str, bytes)):
        return value
    return (value,)


def _value(record: object, name: str) -> object:
    if isinstance(record, Mapping):
        return record.get(name)
    return getattr(record, name, None)


def _identifier(value: object) -> str:
    return "" if value is None else str(value)


def _text(value: object) -> str:
    return "" if value is None else str(value).strip()


def _timestamp(value: object) -> datetime:
    if isinstance(value, str):
        value = datetime.fromisoformat(value)
    if not isinstance(value, datetime):
        raise TypeError("Events must have a datetime timestamp")
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _event_sort_key(event: object) -> tuple:
    timestamp = _timestamp(_value(event, "timestamp")).isoformat()
    event_id = _value(event, "id")
    if isinstance(event_id, int):
        id_key = (0, event_id)
    elif event_id is None:
        id_key = (2, "")
    else:
        id_key = (1, str(event_id))
    stable_fields = {
        name: _value(event, name)
        for name in (
            "tenant_id",
            "resource_id",
            "correlation_id",
            "caller",
            "operation",
            "payload",
        )
    }
    stable_fields["id"] = event_id
    stable_fields["timestamp"] = timestamp
    canonical_fields = json.dumps(stable_fields, sort_keys=True, default=str)
    return timestamp, id_key, canonical_fields
