from datetime import UTC, datetime, timedelta

import pytest

from app.domain.correlation import correlate_events
from app.simulation import generate

START = datetime(2025, 1, 1, 4, 30, tzinfo=UTC)


def event(
    event_id: int | None,
    *,
    resource_id: int = 1,
    tenant_id: int = 1,
    correlation_id: str = "",
    caller: str = "",
    operation: str = "",
    timestamp: datetime = START,
) -> dict:
    return {
        "id": event_id,
        "tenant_id": tenant_id,
        "resource_id": resource_id,
        "correlation_id": correlation_id,
        "caller": caller,
        "operation": operation,
        "timestamp": timestamp,
    }


def group_ids(groups: list) -> list[tuple[int | None, ...]]:
    return [tuple(item["id"] for item in group.events) for group in groups]


def test_shared_correlation_id_groups_events():
    events = [
        event(1, correlation_id="request-1"),
        event(
            2,
            correlation_id="request-1",
            timestamp=START + timedelta(hours=1),
            caller="different-caller",
            operation="different-operation",
        ),
    ]

    groups = correlate_events(events, {})

    assert group_ids(groups) == [(1, 2)]
    assert groups[0].score_breakdown == {"correlation_id": 100}
    assert "shared correlation_id" in groups[0].reasons


def test_time_proximity_groups_events():
    events = [
        event(1),
        event(2, resource_id=2, timestamp=START + timedelta(minutes=2)),
    ]

    groups = correlate_events(events, {})

    assert group_ids(groups) == [(1, 2)]
    assert groups[0].score_breakdown == {"time_proximity": 30}


def test_resource_relationship_groups_events():
    events = [
        event(1, resource_id=10),
        event(2, resource_id=20, timestamp=START + timedelta(hours=1)),
    ]

    groups = correlate_events(events, {10: {20}})

    assert group_ids(groups) == [(1, 2)]
    assert groups[0].score_breakdown == {"resource_relationship": 40}


def test_relationship_record_from_another_tenant_does_not_correlate():
    events = [
        event(1, resource_id=10, tenant_id=1),
        event(2, resource_id=20, tenant_id=1, timestamp=START + timedelta(hours=1)),
    ]
    relationships = [
        {"tenant_id": 2, "resource_id": 10, "related_resource_id": 20}
    ]

    groups = correlate_events(events, relationships)

    assert group_ids(groups) == [(1,), (2,)]


def test_operation_and_caller_add_supporting_score():
    events = [
        event(1, resource_id=10, caller="Operator", operation="deallocate"),
        event(
            2,
            resource_id=20,
            caller="operator",
            operation="DEALLOCATE",
            timestamp=START + timedelta(minutes=2),
        ),
    ]

    groups = correlate_events(
        events,
        [{"tenant_id": 1, "resource_id": 10, "related_resource_id": 20}],
    )

    assert group_ids(groups) == [(1, 2)]
    assert groups[0].score == 90
    assert groups[0].score_breakdown == {
        "resource_relationship": 40,
        "time_proximity": 30,
        "operation": 10,
        "caller": 10,
    }


def test_unrelated_events_remain_separate():
    events = [
        event(1, resource_id=10, caller="alpha", operation="read"),
        event(
            2,
            resource_id=20,
            caller="beta",
            operation="delete",
            timestamp=START + timedelta(hours=1),
        ),
    ]

    groups = correlate_events(events, {})

    assert group_ids(groups) == [(1,), (2,)]
    assert all(group.score == 0 for group in groups)


def test_output_is_deterministic_for_permuted_input():
    events = [
        event(None, correlation_id="shared") | {"status": "z"},
        event(None, correlation_id="shared") | {"status": "a"},
        event(3, timestamp=START + timedelta(minutes=11)),
    ]

    assert correlate_events(events, {}) == correlate_events(list(reversed(events)), {})


def test_events_from_different_tenants_never_correlate():
    events = [
        event(1, correlation_id="shared", tenant_id=1),
        event(2, correlation_id="shared", tenant_id=2),
    ]

    assert group_ids(correlate_events(events, {})) == [(1,), (2,)]


def test_adjacency_map_cannot_be_used_for_mixed_tenants():
    events = [
        event(1, tenant_id=1),
        event(2, tenant_id=2, timestamp=START + timedelta(hours=1)),
    ]

    with pytest.raises(ValueError, match="tenant-scoped"):
        correlate_events(events, {1: {2}})


def test_missing_tenant_id_is_rejected():
    missing_tenant = event(1)
    del missing_tenant["tenant_id"]

    with pytest.raises(ValueError, match="tenant_id"):
        correlate_events([missing_tenant], {})


def test_time_window_is_inclusive_and_groups_are_transitive():
    at_boundary = [
        event(1),
        event(2, resource_id=2, timestamp=START + timedelta(minutes=10)),
    ]
    beyond_boundary = [
        event(1),
        event(
            2,
            resource_id=2,
            timestamp=START + timedelta(minutes=10, microseconds=1),
        ),
    ]
    chain = [
        event(1),
        event(2, resource_id=2, timestamp=START + timedelta(minutes=5)),
        event(3, resource_id=3, timestamp=START + timedelta(minutes=11)),
    ]

    assert group_ids(correlate_events(at_boundary, {})) == [(1, 2)]
    assert group_ids(correlate_events(beyond_boundary, {})) == [(1,), (2,)]
    groups = correlate_events(chain, {})
    assert group_ids(groups) == [(1, 2, 3)]
    assert groups[0].score_breakdown == {"time_proximity": 60}


def test_0430_deallocation_scenario_is_correlated():
    data = generate(42)
    target = next(
        item
        for item in data["activity_events"]
        if item["operation"].endswith("/deallocate/action")
    )
    related_events = [
        item
        for item in data["activity_events"]
        if item["correlation_id"] == target["correlation_id"]
    ]
    relationships: dict[int, set[int]] = {}
    for relationship in data["resource_relationships"]:
        relationships.setdefault(relationship["resource_id"], set()).add(
            relationship["related_resource_id"]
        )

    groups = correlate_events(related_events, relationships)

    assert len(groups) == 1
    assert {item["id"] for item in groups[0].events} == {
        item["id"] for item in related_events
    }
    timestamps = [datetime.fromisoformat(item["timestamp"]) for item in groups[0].events]
    assert [(item.hour, item.minute) for item in timestamps] == [(4, 30), (4, 31)]
    assert groups[0].score_breakdown == {
        "correlation_id": 100,
        "time_proximity": 30,
        "operation": 10,
        "caller": 10,
    }


def test_mapped_event_and_relationship_fields_are_read_without_loading():
    class State:
        def __init__(self, values: dict):
            self.dict = values

    class Column:
        def __init__(self, key: str):
            self.key = key

    class EventMapper:
        column_attrs = tuple(Column(name) for name in (
            "id", "tenant_id", "resource_id", "correlation_id",
            "caller", "operation", "timestamp", "payload",
        ))

    class EventRecord:
        __mapper__ = EventMapper()

        def __init__(self, event_id: int):
            self._sa_instance_state = State({
                "id": event_id,
                "tenant_id": 1,
                "resource_id": event_id,
                "correlation_id": "shared",
                "caller": "operator",
                "operation": "update",
                "timestamp": START,
                "payload": {},
            })

        @property
        def tenant_id(self):
            raise AssertionError("deferred attribute was loaded")

    class RelationshipRecord:
        def __init__(self):
            self._sa_instance_state = State({
                "tenant_id": 1,
                "resource_id": 1,
                "related_resource_id": 2,
            })

    events = [EventRecord(1), EventRecord(2)]
    groups = correlate_events(events, [RelationshipRecord()])

    assert len(groups) == 1
    assert groups[0].score_breakdown["resource_relationship"] == 40


def test_unloaded_mapped_event_or_relationship_fields_are_rejected():
    class State:
        def __init__(self, values: dict):
            self.dict = values

    class Column:
        def __init__(self, key: str):
            self.key = key

    class EventMapper:
        column_attrs = tuple(Column(name) for name in (
            "id", "tenant_id", "resource_id", "correlation_id",
            "caller", "operation", "timestamp", "payload",
        ))

    class EventRecord:
        __mapper__ = EventMapper()

        def __init__(self, missing: str):
            values = {
                "id": 1, "tenant_id": 1, "resource_id": 1,
                "correlation_id": "shared", "caller": "caller",
                "operation": "update", "timestamp": START, "payload": {},
            }
            del values[missing]
            self._sa_instance_state = State(values)

    for missing in ("tenant_id", "timestamp", "payload"):
        with pytest.raises(ValueError, match=f"columns must be loaded: {missing}"):
            correlate_events([EventRecord(missing)], {})

    class RelationshipRecord:
        def __init__(self):
            self._sa_instance_state = State({"tenant_id": 1, "resource_id": 1})

    with pytest.raises(ValueError, match="related_resource_id"):
        correlate_events([event(1)], [RelationshipRecord()])


def test_non_json_event_fields_are_rejected():
    item = event(1)
    item["payload"] = {"tags": {"not", "json"}}

    with pytest.raises(TypeError, match="JSON-compatible"):
        correlate_events([item], {})


def test_event_fields_cannot_exceed_json_depth_limit():
    payload: object = "leaf"
    for _ in range(300):
        payload = [payload]
    item = event(1)
    item["payload"] = payload

    with pytest.raises(ValueError, match="maximum JSON depth"):
        correlate_events([item], {})
