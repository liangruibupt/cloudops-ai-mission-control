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

EVENT_FIELDS = (
    "id",
    "tenant_id",
    "resource_id",
    "correlation_id",
    "caller",
    "operation",
    "timestamp",
    "payload",
)
MAX_EVENT_JSON_DEPTH = 256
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

    tenant_ids = [_tenant_id(event) for event in ordered_events]
    timestamps = [_timestamp(_value(event, "timestamp")) for event in ordered_events]
    related_pairs = _relationship_pairs(resource_relationships)
    if any(scope is None for scope, _, _ in related_pairs) and len(set(tenant_ids)) > 1:
        raise ValueError("Resource relationship maps must be tenant-scoped")
    adjacency = [set() for _ in ordered_events]
    pair_scores = []

    for left_index, left in enumerate(ordered_events):
        for right_index in range(left_index + 1, len(ordered_events)):
            breakdown = _score_pair(
                left,
                ordered_events[right_index],
                related_pairs,
                tenant_ids[left_index],
                tenant_ids[right_index],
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
    for left_index, _, score, pair_breakdown in pair_scores:
        group_index = component_for[left_index]
        scores[group_index] += score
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
    related_pairs: set[tuple[str | None, str, str]],
    left_tenant: str,
    right_tenant: str,
    left_timestamp: datetime,
    right_timestamp: datetime,
) -> dict[str, int]:
    if left_tenant != right_tenant:
        return {}

    breakdown = {}
    left_correlation = _text(_value(left, "correlation_id"))
    right_correlation = _text(_value(right, "correlation_id"))
    if left_correlation and left_correlation == right_correlation:
        breakdown["correlation_id"] = CORRELATION_ID_WEIGHT

    left_resource = _identifier(_value(left, "resource_id"))
    right_resource = _identifier(_value(right, "resource_id"))
    if left_resource and right_resource and (
        (left_tenant, left_resource, right_resource) in related_pairs
        or (None, left_resource, right_resource) in related_pairs
    ):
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
) -> set[tuple[str | None, str, str]]:
    if isinstance(relationships, Mapping):
        rows = (
            (None, resource_id, related_id)
            for resource_id, related_ids in relationships.items()
            for related_id in _as_iterable(related_ids)
        )
    else:
        rows = (
            (
                _relationship_value(relationship, "tenant_id"),
                _relationship_value(relationship, "resource_id"),
                _relationship_value(relationship, "related_resource_id"),
            )
            for relationship in relationships
        )
    pairs = set()
    for tenant_id, resource_id, related_id in rows:
        tenant_key = None if tenant_id is None else _identifier(tenant_id)
        resource_key = _identifier(resource_id)
        related_key = _identifier(related_id)
        if not resource_key or not related_key or (tenant_id is not None and not tenant_key):
            raise ValueError("Resource relationships require tenant and resource IDs")
        pairs.add((tenant_key, resource_key, related_key))
        pairs.add((tenant_key, related_key, resource_key))
    return pairs


def _event_fields(event: object) -> Mapping:
    if isinstance(event, Mapping):
        return event
    mapper = getattr(type(event), "__mapper__", None)
    if mapper is not None:
        state = vars(event).get("_sa_instance_state")
        loaded = state.dict if state is not None else vars(event)
        names = [column.key for column in mapper.column_attrs]
        missing = [name for name in names if name not in loaded]
        if missing:
            raise ValueError(f"Mapped event columns must be loaded: {', '.join(missing)}")
        return {name: loaded[name] for name in names}
    return {name: _value(event, name) for name in EVENT_FIELDS}


def _event_sort_key(event: object) -> tuple:
    fields = _event_fields(event)
    tenant_id = _tenant_id(event)
    timestamp = _timestamp(_value(event, "timestamp")).isoformat()
    event_id = _value(event, "id")
    if isinstance(event_id, int):
        id_key = (0, event_id)
    elif event_id is None:
        id_key = (2, "")
    else:
        id_key = (1, str(event_id))
    canonical = json.dumps(
        _json_value(fields), sort_keys=True, separators=(",", ":"), allow_nan=False
    )
    return timestamp, id_key, tenant_id, canonical


def _json_value(value: object, depth: int = 0) -> object:
    if depth > MAX_EVENT_JSON_DEPTH:
        raise ValueError(f"Event fields exceed maximum JSON depth of {MAX_EVENT_JSON_DEPTH}")
    if isinstance(value, datetime):
        return value.isoformat()
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, Mapping):
        if not all(isinstance(key, str) for key in value):
            raise TypeError("Event mappings must use string keys")
        return {key: _json_value(item, depth + 1) for key, item in value.items()}
    if isinstance(value, list):
        return [_json_value(item, depth + 1) for item in value]
    raise TypeError("Event fields must contain JSON-compatible values")


def _relationship_value(record: object, name: str) -> object:
    if isinstance(record, Mapping):
        if name not in record:
            raise ValueError(f"Resource relationship is missing {name}")
    else:
        state = getattr(record, "__dict__", {}).get("_sa_instance_state")
        if state is not None and name not in state.dict:
            raise ValueError(f"Mapped relationship column must be loaded: {name}")
    value = _value(record, name)
    if value is None:
        raise ValueError(f"Resource relationship requires {name}")
    return value


def _value(record: object, name: str) -> object:
    if isinstance(record, Mapping):
        return record.get(name)
    state = getattr(record, "__dict__", {}).get("_sa_instance_state")
    if state is not None:
        return state.dict.get(name)
    return getattr(record, name, None)


def _tenant_id(event: object) -> str:
    value = _value(event, "tenant_id")
    tenant_id = _identifier(value)
    if not tenant_id:
        raise ValueError("Events must include a non-empty tenant_id")
    return tenant_id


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


def _as_iterable(value: object) -> Iterable[object]:
    if isinstance(value, Iterable) and not isinstance(value, (str, bytes)):
        return value
    return (value,)
