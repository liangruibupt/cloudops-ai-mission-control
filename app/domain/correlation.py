import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, fields, is_dataclass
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
    timestamps = [_timestamp(_value(event, "timestamp")) for event in ordered_events]
    adjacency = [set() for _ in ordered_events]
    pair_scores = []

    for left_index, left in enumerate(ordered_events):
        for right_index in range(left_index + 1, len(ordered_events)):
            right = ordered_events[right_index]
            breakdown = _score_pair(
                left,
                right,
                related_pairs,
                timestamps[left_index],
                timestamps[right_index],
            )
            score = sum(breakdown.values())
            if score >= GROUP_JOIN_THRESHOLD:
                adjacency[left_index].add(right_index)
                adjacency[right_index].add(left_index)
                pair_scores.append((left_index, right_index, score, breakdown))

    member_groups = []
    component_for = [-1] * len(ordered_events)
    unseen = set(range(len(ordered_events)))
    for first in range(len(ordered_events)):
        if first not in unseen:
            continue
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

        group_index = len(member_groups)
        member_groups.append(tuple(ordered_events[index] for index in sorted(members)))
        for index in members:
            component_for[index] = group_index

    scores = [0] * len(member_groups)
    breakdowns: list[dict[str, int]] = [{} for _ in member_groups]
    reasons_by_group: list[set[str]] = [set() for _ in member_groups]
    for left_index, _, pair_score, pair_breakdown in pair_scores:
        group_index = component_for[left_index]
        scores[group_index] += pair_score
        for signal, weight in pair_breakdown.items():
            breakdown = breakdowns[group_index]
            breakdown[signal] = breakdown.get(signal, 0) + weight
            reasons_by_group[group_index].add(SIGNAL_REASONS[signal])

    return [
        CorrelationGroup(
            events=members,
            score=score,
            score_breakdown=breakdown,
            reasons=tuple(sorted(reasons)),
        )
        for members, score, breakdown, reasons in zip(
            member_groups, scores, breakdowns, reasons_by_group, strict=True
        )
    ]


def _score_pair(
    left: object,
    right: object,
    related_pairs: set[tuple[str, str]],
    left_timestamp: datetime,
    right_timestamp: datetime,
) -> dict[str, int]:
    left_tenant = _identifier(_value(left, "tenant_id"))
    right_tenant = _identifier(_value(right, "tenant_id"))
    if left_tenant != right_tenant and (left_tenant or right_tenant):
        return {}

    breakdown = {}
    left_correlation = _text(_value(left, "correlation_id"))
    right_correlation = _text(_value(right, "correlation_id"))
    if left_correlation and left_correlation == right_correlation:
        breakdown["correlation_id"] = CORRELATION_ID_WEIGHT

    left_resource = _identifier(_value(left, "resource_id"))
    right_resource = _identifier(_value(right, "resource_id"))
    if left_resource and right_resource and (left_resource, right_resource) in related_pairs:
        breakdown["resource_relationship"] = RESOURCE_RELATIONSHIP_WEIGHT

    if abs(left_timestamp - right_timestamp) <= TIME_WINDOW:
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
    return "" if value is None else str(value).strip()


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
    canonical_fields = json.dumps(_canonical_value(event), sort_keys=True, default=str)
    return timestamp, id_key, canonical_fields


def _canonical_value(value: object) -> object:
    if isinstance(value, Mapping):
        entries = [
            (_canonical_value(key), _canonical_value(item))
            for key, item in value.items()
        ]
        entries.sort(key=lambda pair: json.dumps(pair[0], sort_keys=True, default=str))
        return {"mapping": entries}
    if isinstance(value, (list, tuple)):
        return [_canonical_value(item) for item in value]
    if isinstance(value, (set, frozenset)):
        items = [_canonical_value(item) for item in value]
        return sorted(items, key=lambda item: json.dumps(item, sort_keys=True, default=str))
    if isinstance(value, datetime):
        return _timestamp(value).isoformat()
    if is_dataclass(value) and not isinstance(value, type):
        return {
            field.name: _canonical_value(getattr(value, field.name))
            for field in fields(value)
        }
    if hasattr(value, "__dict__"):
        return {
            name: _canonical_value(item)
            for name, item in vars(value).items()
            if not name.startswith("_")
        }
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)
