from datetime import UTC, datetime, timedelta

from app.domain.correlation import correlate_events
from app.simulation import generate

START = datetime(2025, 1, 1, 4, 30, tzinfo=UTC)


def event(
    event_id: int,
    *,
    resource_id: int = 1,
    correlation_id: str = "",
    caller: str = "",
    operation: str = "",
    timestamp: datetime = START,
) -> dict:
    return {
        "id": event_id,
        "resource_id": resource_id,
        "correlation_id": correlation_id,
        "caller": caller,
        "operation": operation,
        "timestamp": timestamp,
    }


def groups_as_ids(groups: list) -> list[tuple[int, ...]]:
    return [tuple(item["id"] for item in group.events) for group in groups]


def test_shared_correlation_id_groups_events():
    events = [
        event(1, correlation_id="request-1", timestamp=START),
        event(
            2,
            correlation_id="request-1",
            timestamp=START + timedelta(hours=1),
            caller="different-caller",
            operation="different-operation",
        ),
    ]

    groups = correlate_events(events, {})

    assert groups_as_ids(groups) == [(1, 2)]
    assert groups[0].score_breakdown["correlation_id"] > 0
    assert "shared correlation_id" in groups[0].reasons


def test_time_proximity_groups_events():
    events = [
        event(1, timestamp=START),
        event(
            2,
            timestamp=datetime.fromisoformat("2025-01-01T06:32:00+02:00"),
            resource_id=2,
        ),
    ]

    groups = correlate_events(events, {})

    assert groups_as_ids(groups) == [(1, 2)]
    assert groups[0].score_breakdown["time_proximity"] > 0


def test_resource_relationship_groups_events():
    events = [
        event(1, resource_id=10, timestamp=START),
        event(2, resource_id=20, timestamp=START + timedelta(hours=1)),
    ]

    groups = correlate_events(events, {10: {20}})

    assert groups_as_ids(groups) == [(1, 2)]
    assert groups[0].score_breakdown["resource_relationship"] > 0


def test_pair_score_includes_operation_and_caller_signals():
    events = [
        event(
            1,
            resource_id=10,
            caller="Operator",
            operation="deallocate",
            timestamp=START,
        ),
        event(
            2,
            resource_id=20,
            caller="operator",
            operation="DEALLOCATE",
            timestamp=START + timedelta(minutes=2),
        ),
    ]

    groups = correlate_events(events, [{"resource_id": 10, "related_resource_id": 20}])

    assert groups_as_ids(groups) == [(1, 2)]
    assert groups[0].score == 90
    assert groups[0].score_breakdown == {
        "resource_relationship": 40,
        "time_proximity": 30,
        "operation": 10,
        "caller": 10,
    }


def test_unrelated_events_remain_separate():
    events = [
        event(1, resource_id=10, timestamp=START, caller="alpha", operation="read"),
        event(
            2,
            resource_id=20,
            timestamp=START + timedelta(hours=1),
            caller="beta",
            operation="delete",
        ),
    ]

    groups = correlate_events(events, {})

    assert groups_as_ids(groups) == [(1,), (2,)]
    assert all(group.score == 0 for group in groups)


def test_output_is_deterministic_for_permuted_input():
    events = [
        event(3, correlation_id="request-1", timestamp=START + timedelta(minutes=2)),
        event(1, correlation_id="request-1", timestamp=START),
        event(2, timestamp=START + timedelta(minutes=1)),
    ]

    forward = correlate_events(events, {})
    reverse = correlate_events(list(reversed(events)), {})

    assert forward == reverse


def test_events_from_different_tenants_never_correlate():
    first = event(1, correlation_id="shared")
    first["tenant_id"] = 1
    second = event(2, correlation_id="shared")
    second["tenant_id"] = 2

    groups = correlate_events([first, second], {})

    assert groups_as_ids(groups) == [(1,), (2,)]


def test_tied_events_with_missing_ids_have_deterministic_order():
    first = event(None, correlation_id="shared")
    first["status"] = "z-last"
    second = event(None, correlation_id="shared")
    second["status"] = "a-first"

    forward = correlate_events([first, second], {})
    reverse = correlate_events([second, first], {})

    assert forward == reverse
    assert [item["status"] for item in forward[0].events] == ["a-first", "z-last"]


def test_mixed_type_payload_keys_do_not_break_deterministic_ordering():
    first = event(1, correlation_id="shared")
    first["payload"] = {1: "integer key", "key": "string key"}
    second = event(2, correlation_id="shared")
    second["payload"] = {"key": "string key", 1: "integer key"}

    groups = correlate_events([first, second], {})

    assert groups_as_ids(groups) == [(1, 2)]


def test_time_window_is_inclusive_and_pair_chains_are_transitive():
    at_boundary = [
        event(1, timestamp=START),
        event(2, timestamp=START + timedelta(minutes=10), resource_id=2),
    ]
    beyond_boundary = [
        event(1, timestamp=START),
        event(2, timestamp=START + timedelta(minutes=10, microseconds=1), resource_id=2),
    ]
    chain = [
        event(1, timestamp=START),
        event(2, timestamp=START + timedelta(minutes=5), resource_id=2),
        event(3, timestamp=START + timedelta(minutes=11), resource_id=3),
    ]

    assert groups_as_ids(correlate_events(at_boundary, {})) == [(1, 2)]
    assert groups_as_ids(correlate_events(beyond_boundary, {})) == [(1,), (2,)]
    chain_groups = correlate_events(chain, {})
    assert groups_as_ids(chain_groups) == [(1, 2, 3)]
    assert chain_groups[0].score_breakdown == {"time_proximity": 60}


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
