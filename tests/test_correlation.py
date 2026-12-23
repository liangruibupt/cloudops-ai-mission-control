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
        event(2, timestamp=START + timedelta(minutes=2), resource_id=2),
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
    assert groups_as_ids(groups) == [(target["id"], target["id"] + 1)]
    assert groups[0].score_breakdown["correlation_id"] > 0
