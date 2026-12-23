# VM deallocation investigation

`investigate_vm_deallocation(session, tenant_id, resource_id, incident_id, when)`
investigates an existing tenant-owned Azure VM and incident. It raises `ValueError`
if either is unavailable, treats naive timestamps as UTC, and uses an inclusive
30-minute window on either side of `when`. The caller owns the transaction and
must commit or roll it back.

The engine retrieves all pages of the VM's activity and metrics, plus activity
on tenant-owned Azure resources with the selected deallocation's correlation ID
in the same window. It runs the correlation engine but only treats events with
that exact ID as the correlation chain; proximity alone does not establish a
chain. The selected deallocation is closest to `when`, with event ID breaking
ties. The timeline contains only stored event and sample IDs, sorted by UTC
timestamp, kind and ID. Observations are separate from the tentative hypothesis,
evidence gaps, and next steps. Metrics are reported without inferring their cause.

## Confidence

The following are evidence criteria, not a probability or a root-cause finding:

* **High:** a VM deallocation event and its caller are present; the same
  nonempty correlation ID has both `started` and `succeeded` deallocation
  statuses for the VM; at least one VM metric sample occurs strictly before and
  one strictly after `when`; and no contradiction below is observed.
* **Medium:** a deallocation and caller are present, the matching chain has a
  `succeeded` status, and no contradiction is observed, but high criteria are
  not all met.
* **Low:** all other cases.

Contradictions are failed/canceled statuses in the selected deallocation or its
chain, different nonempty callers in that chain, or different raw correlation ID
values (including missing values) among VM deallocations in the window. An
observed started/succeeded pair is only a
bounded, operational definition of chain completeness: the engine cannot prove
the upstream logs themselves are complete. Missing criteria and contradictions
are reported as gaps. A deallocation request is a hypothesis, never a definitive
root cause; absent a deallocation event or when there is a contradiction there
is no hypothesis. Any metric sample on the VM counts toward metric availability.

Each timeline item is persisted as an incident evidence item and activity
events are also linked to the incident. Existing links and evidence are retained
and not duplicated on repeat runs. The hypothesis, confidence and remediation
fields are updated; an engine-authored JSON note records the window, caller,
gaps and next steps for each run. Existing notes and other evidence are retained.
