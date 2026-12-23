# Dashboard API

Both dashboard endpoints require authentication and use the authenticated tenant.
They accept optional `provider` (`aws` or `azure`), `type`, and `region` filters.
Filtered incidents must be linked to a matching resource, and filtered costs must
belong to a matching resource; unlinked records are included only without filters.
Incident links and resources must belong to the authenticated tenant.

`GET /api/v1/dashboard/summary` counts `vm` and `ec2` resources as VMs;
VM states `running`, `stopped`, and `deallocated` are case-sensitive, and
`deallocated` VMs count as stopped. Incidents are active unless their status is
`resolved` or `closed` (case-insensitive). Since there is no alert model, critical
alerts are active incidents with severity `critical` (case-insensitive).
The health score is `max(0, 100 - 10 * active incidents - 5 * critical alerts)`.
Thus a critical incident incurs both penalties, and an empty tenant scores 100.

Estimated monthly spend is the sum of simulated cost records from the current UTC
date and preceding 29 UTC dates, inclusive. It is not extrapolated. Amounts are
separated by currency rather than adding incompatible currencies, and the result
is labelled `simulated: true`.

`GET /api/v1/dashboard/timeseries?range=24h|7d|30d|90d` defaults to `24h`.
It returns averages and sample counts for each metric name in the rolling window
ending now, grouped into UTC hours for `24h` and UTC days otherwise. Only buckets
with samples are returned; partial boundary buckets are possible.
