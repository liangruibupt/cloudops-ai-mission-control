"use client";

import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { GovernanceError, JsonValue } from "@/components/governance-state";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { fetchAuditLogs, type AuditFilters } from "@/lib/governance";

export function AuditLogsPage() {
  const [filters, setFilters] = useState<AuditFilters>({ event_type: "", actor: "", start: "", end: "", page: 1 });
  const [filterError, setFilterError] = useState("");
  const logs = useQuery({ queryKey: ["audit-logs", filters], queryFn: ({ signal }) => fetchAuditLogs(filters, signal), retry: false });
  return <section className="space-y-4">
    <h1 className="text-2xl font-bold">Audit logs</h1>
    <Card>
      <form className="space-y-3" onSubmit={(event) => {
        event.preventDefault();
        const form = new FormData(event.currentTarget);
        const start = String(form.get("start"));
        const end = String(form.get("end"));
        if (start && end && start > end) { setFilterError("Start time must be before or equal to end time."); return; }
        setFilterError("");
        setFilters({ event_type: String(form.get("event_type")).trim(), actor: String(form.get("actor")).trim(), start, end, page: 1 });
      }}>
        <div className="grid gap-3 sm:grid-cols-2">
          <label>Event type<Input name="event_type" /></label>
          <label>Actor ID<Input name="actor" type="number" min="1" step="1" /></label>
          <label>Start time (UTC)<Input name="start" type="datetime-local" /></label>
          <label>End time (UTC)<Input name="end" type="datetime-local" /></label>
        </div>
        {filterError && <p role="alert">{filterError}</p>}
        <Button type="submit">Apply filters</Button>
      </form>
    </Card>
    {logs.isPending ? <p role="status">Loading audit logs...</p> : logs.isError ?
      <GovernanceError error={logs.error} retry={() => void logs.refetch()} /> :
      <>
        {logs.data.items.length === 0 ? <p>No audit logs found.</p> : logs.data.items.map((item) => <Card key={item.id}>
          <h2 className="text-lg font-semibold">{item.event_type} · {item.outcome}</h2>
          <p>Actor: {item.actor_user_id ?? "System"} · Action: {item.action} · Time: {item.created_at}</p>
          <p>Resource: {item.resource_type || "None"} {item.resource_id || ""} · IP: {item.ip || "None"}</p>
          <JsonValue value={item.details} />
        </Card>)}
        <div className="flex items-center gap-3">
          <Button variant="outline" disabled={filters.page <= 1} onClick={() => setFilters({ ...filters, page: filters.page - 1 })}>Previous</Button>
          <span>Page {logs.data.page} · {logs.data.total} audit logs</span>
          <Button variant="outline" disabled={logs.data.page * logs.data.page_size >= logs.data.total} onClick={() => setFilters({ ...filters, page: filters.page + 1 })}>Next</Button>
        </div>
      </>}
  </section>;
}
