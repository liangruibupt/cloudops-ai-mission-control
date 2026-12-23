# Event correlation

`app.domain.correlation.correlate_events(events, resource_relationships)` is a
pure, deterministic grouping function. It accepts ActivityEvent-like objects or
mappings and a resource adjacency map (`resource_id -> related resource IDs`)
or an iterable of `ResourceRelationship`-like records. It does not access the
database. Resource relationships are treated as undirected. An adjacency map
must already be scoped to one tenant; relationship records carry their own
`tenant_id`.
Every event must have a non-empty `tenant_id`, or the function raises
`ValueError`. Events with different tenant IDs are never paired, even if other
signals match. Mapped event and relationship fields must be loaded already;
unloaded ORM columns are rejected rather than triggering database reads.

## Pair scoring

Each event pair receives the sum of every matching signal below. Empty
correlation IDs, callers, and operations do not match.

| Signal | Weight | Match rule |
| --- | ---: | --- |
| Shared correlation ID | 100 | Same non-empty `correlation_id` |
| Resource relationship | 40 | The two resource IDs are linked in the supplied map |
| Time proximity | 30 | Absolute timestamp difference is at most 10 minutes |
| Same operation | 10 | Same non-empty `operation`, case-insensitively |
| Same caller | 10 | Same non-empty `caller`, case-insensitively |

These values are `CORRELATION_ID_WEIGHT`, `RESOURCE_RELATIONSHIP_WEIGHT`,
`TIME_PROXIMITY_WEIGHT`, `OPERATION_WEIGHT`, and `CALLER_WEIGHT` in the
implementation. The time limit is `TIME_WINDOW` and the inclusive pair join
threshold is `GROUP_JOIN_THRESHOLD` (30). Thus either a shared correlation ID,
a resource link, or time proximity independently joins a pair; operation and
caller identity contribute supporting evidence but do not independently meet
the threshold. Matching resource IDs alone do not add a resource-relationship
signal; the supplied map must contain a relationship (including a self-link).

## Grouping and output

Every event is returned exactly once. Pairs scoring at least the threshold form
edges in an undirected graph, and each connected component is one group.
Consequently, a chain of qualifying pairs can connect two events whose direct
pair score is below threshold or whose timestamps are more than 10 minutes
apart. Input events are ordered by normalized UTC timestamp, then event ID,
then a canonical JSON representation of all mapping fields or declared
ActivityEvent columns. Mapping inputs should use string keys and
JSON-compatible values. ORM relationship attributes are excluded. Naive
timestamps are treated as UTC. Mapping inputs must use string keys and JSON
values; fields deeper than 256 levels are rejected. Groups follow that same
ordering, so ties do not depend on input order.

Each `CorrelationGroup` exposes:

- `events`: member event records, in deterministic order;
- `score`: sum of qualifying pair scores in the group;
- `score_breakdown`: per-signal sum of weights across those pairs;
- `reasons`: sorted signal descriptions present in the group.

Unmatched events are retained as singleton groups with a zero score and empty
breakdown and reasons. For example, two events one minute apart on linked
resources with the same operation score `30 + 40 + 10 = 80`; their breakdown
is `{"resource_relationship": 40, "time_proximity": 30, "operation": 10}`.
The synthetic VM deallocation events at 04:30 and 04:31 UTC share a correlation
ID and therefore form a group even without using their other matching signals.
