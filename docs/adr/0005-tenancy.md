# 0005: Scope data by authenticated tenant

## Decision

Resolve a principal and tenant from authentication, scope tenant-owned queries,
and check ownership on writes. Entra tenant IDs map to distinct local tenants.
Some sensitive references also use tenant-composite foreign keys.

## Consequences

Application queries must explicitly preserve tenant scope, including joins and
writes; `scoped_select` is not a global database policy. Not all foreign keys
are tenant-composite. Cross-tenant lookups are treated as missing. See
[development authentication](../auth-dev.md), [ERD](../erd.md), and
[API](../api.md).
