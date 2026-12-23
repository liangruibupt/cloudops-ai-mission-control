"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Table, TableCell, TableHead } from "@/components/ui/table";
import { fetchIncidents, incidentFilterParams, readIncidentFilters, type IncidentFilters } from "@/lib/incidents";
import { ResourceApiError } from "@/lib/resources";

const columns = [["id", "ID"], ["severity", "Severity"], ["status", "Status"], ["detected_at", "Detected at"]] as const;

function badgeClass(value: string, kind: "severity" | "status") {
  const normalized = value.toLowerCase();
  if (kind === "severity" && ["critical", "high"].includes(normalized)) return "bg-red-100 text-red-900";
  if (kind === "severity" && ["medium", "warning"].includes(normalized)) return "bg-amber-100 text-amber-900";
  if (kind === "status" && ["resolved", "closed"].includes(normalized)) return "bg-green-100 text-green-900";
  return "bg-slate-100 text-slate-900";
}

export function IncidentsPage() {
  const router = useRouter();
  const pathname = usePathname();
  const searchParams = useSearchParams();
  const filters = readIncidentFilters(new URLSearchParams(searchParams.toString()));
  const [filterError, setFilterError] = useState("");
  const { data, isPending, isError, error, refetch } = useQuery({
    queryKey: ["incidents", filters],
    queryFn: ({ signal }) => fetchIncidents(filters, signal),
    retry: false,
  });

  function updateFilters(update: Partial<IncidentFilters>) {
    const params = new URLSearchParams(searchParams.toString());
    const next = incidentFilterParams({ ...filters, page: 1, ...update });
    for (const key of Object.keys(filters)) params.delete(key);
    next.forEach((value, key) => params.append(key, value));
    router.push(`${pathname}?${params}`, { scroll: false });
  }

  return (
    <section>
      <h1 className="mb-5 text-2xl font-bold">Incidents</h1>
      <Card>
        <form key={searchParams.toString()} className="mb-5" onSubmit={(event) => {
          event.preventDefault();
          const form = new FormData(event.currentTarget);
          const start = String(form.get("start"));
          const end = String(form.get("end"));
          if (start && end && start > end) {
            setFilterError("Start time must be before or equal to end time.");
            return;
          }
          setFilterError("");
          updateFilters({
            severity: String(form.get("severity")).trim(), status: String(form.get("status")).trim(),
            resource_id: String(form.get("resource_id")), start, end,
          });
        }}>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            <label className="text-sm font-medium">Severity<Input className="mt-1" name="severity" defaultValue={filters.severity} /></label>
            <label className="text-sm font-medium">Status<Input className="mt-1" name="status" defaultValue={filters.status} /></label>
            <label className="text-sm font-medium">Resource ID<Input className="mt-1" name="resource_id" type="number" min="1" step="1" defaultValue={filters.resource_id} /></label>
            <label className="text-sm font-medium">Start time (UTC)<Input className="mt-1" name="start" type="datetime-local" defaultValue={filters.start} /></label>
            <label className="text-sm font-medium">End time (UTC)<Input className="mt-1" name="end" type="datetime-local" defaultValue={filters.end} /></label>
          </div>
          {filterError && <p role="alert" className="mt-3">{filterError}</p>}
          <Button className="mt-3" type="submit">Apply filters</Button>
        </form>
        {isPending ? <p role="status">Loading incidents...</p> : isError ? (
          <div role="alert">
            <p>{error instanceof ResourceApiError && [401, 403].includes(error.status) ? "Permission denied. Sign in with an account that can view incidents." : error.message}</p>
            <Button className="mt-3" variant="outline" onClick={() => refetch()}>Retry</Button>
          </div>
        ) : data.items.length === 0 ? <p>No incidents found.</p> : (
          <div className="overflow-x-auto">
            <Table>
              <thead><tr>{columns.map(([key, heading]) => (
                <TableHead key={key} scope="col" aria-sort={filters.sort === key ? "ascending" : filters.sort === `-${key}` ? "descending" : "none"}>
                  <button type="button" className="whitespace-nowrap" onClick={() => updateFilters({ sort: filters.sort === key ? `-${key}` : key })}>{heading}</button>
                </TableHead>
              ))}<TableHead scope="col">Summary</TableHead><TableHead scope="col">Source</TableHead></tr></thead>
              <tbody>{data.items.map((incident) => (
                <tr key={incident.id}>
                  <TableCell><Link className="underline" href={`/incidents/${incident.id}`}>{incident.id}</Link></TableCell>
                  <TableCell><span className={`rounded-full px-2 py-1 text-xs font-medium ${badgeClass(incident.severity, "severity")}`}>{incident.severity}</span></TableCell>
                  <TableCell><span className={`rounded-full px-2 py-1 text-xs font-medium ${badgeClass(incident.status, "status")}`}>{incident.status}</span></TableCell>
                  <TableCell>{incident.detected_at}</TableCell><TableCell>{incident.summary}</TableCell>
                  <TableCell>{incident.synthetic ? "Synthetic" : "Real"}</TableCell>
                </tr>
              ))}</tbody>
            </Table>
          </div>
        )}
        {!isError && (
          <div className="mt-5 flex flex-wrap items-center gap-3">
            <label>Rows per page
              <select className="ml-2 rounded-md border p-1" value={filters.page_size} onChange={(event) => updateFilters({ page_size: Number(event.target.value) })}>
                {[...new Set([10, 20, 50, 100, filters.page_size])].sort((a, b) => a - b).map((size) => <option key={size} value={size}>{size}</option>)}
              </select>
            </label>
            <Button variant="outline" disabled={filters.page <= 1 || isPending} onClick={() => updateFilters({ page: filters.page - 1 })}>Previous</Button>
            <span>Page {filters.page}{data ? ` · ${data.total} incidents` : ""}</span>
            <Button variant="outline" disabled={!data || data.page * data.page_size >= data.total} onClick={() => updateFilters({ page: filters.page + 1 })}>Next</Button>
          </div>
        )}
      </Card>
    </section>
  );
}
