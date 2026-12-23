# Cost intelligence

All endpoints require authentication, use the caller's tenant, and return
`simulated: true` and a label. Only simulated cost records are used; these are
estimates, not billing data. Monetary values are separated by currency, with no
currency conversion. Records referencing another tenant's account or resource
are excluded.

`overview`, `by-provider`, and `by-group` cover the calendar month containing
the optional `month` date (YYYY-MM-DD, default current UTC month). Grouping
uses the local account and resource-group IDs; a null group represents costs
attributed to the account without a group. `trends` covers the 30 calendar days
ending on `end_date`; `anomalies` covers 90 days. Both default to today in UTC.
Missing dates are not treated as zero spend.

Anomalies are detected independently per currency on daily tenant-wide totals.
Each day is compared with the preceding seven **consecutive observed** days:
it is flagged if its spend exceeds the prior mean by more than the greater of
three population standard deviations or 50% of the mean. This floor avoids
flagging tiny deviations in stable series. A zero baseline flags any positive
spend; insufficient or missing baseline days produce no result.

`idle-resources` examines `cpu_percent` samples for the seven UTC calendar days
ending on `end_date` (default today). Each day must have at least one sample.
It averages samples per day, then averages those seven daily means, and flags
values below 5%. The current day may be incomplete, and sparse sampling can
miss peaks; idle does not mean safe to stop.

`recommendations` combines these idle results with the last 30 days of
simulated resource-level costs, separately per currency. The estimated monthly
savings extrapolate the mean spend per observed cost day to 30 days and assume
all those costs are avoidable if the resource can safely be stopped. Resources
without cost observations have no savings recommendation. Confidence is low:
the estimate ignores pricing changes, committed spend, dependencies, other
utilization metrics and costs that continue while stopped. Investigate before
acting; the API takes no action.
