"use client";

import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Table, TableCell, TableHead } from "@/components/ui/table";
import { fetchResources, type ResourceFilters } from "@/lib/resources";

const initialFilters: ResourceFilters = {
  q: "", cloud: "", type: "", region: "", status: "", sort: "", page: 1, page_size: 20,
};

export function ResourcesPage() {
  const [filters, setFilters] = useState(initialFilters);
  const { data, isPending, isError, error, refetch } = useQuery({
    queryKey: ["resources", filters],
    queryFn: ({ signal }) => fetchResources(filters, signal),
    retry: false,
  });

  function setFilter(key: keyof Pick<ResourceFilters, "q" | "cloud" | "type" | "region" | "status" | "sort">, value: string) {
    setFilters((current) => ({ ...current, [key]: value, page: 1 }));
  }

  return (
    <section>
      <h1 className="mb-5 text-2xl font-bold">Resources</h1>
      <Card>
        <div className="mb-5 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {(["q", "cloud", "type", "region", "status", "sort"] as const).map((key) => (
            <label key={key} className="text-sm font-medium">
              {key === "q" ? "Search" : key[0].toUpperCase() + key.slice(1)}
              <Input className="mt-1" value={filters[key]} onChange={(event) => setFilter(key, event.target.value)} />
            </label>
          ))}
        </div>
        {isPending ? (
          <p role="status">Loading resources...</p>
        ) : isError ? (
          <div role="alert">
            <p>{error.message}</p>
            <Button className="mt-3" variant="outline" onClick={() => refetch()}>Retry</Button>
          </div>
        ) : data.items.length === 0 ? (
          <p>No resources found.</p>
        ) : (
          <div className="overflow-x-auto">
            <Table>
              <thead><tr>{["Name", "Cloud", "Type", "Region", "Status"].map((heading) => <TableHead key={heading} scope="col">{heading}</TableHead>)}</tr></thead>
              <tbody>
                {data.items.map((resource) => (
                  <tr key={resource.id}>
                    <TableCell>{resource.name}</TableCell><TableCell>{resource.cloud}</TableCell>
                    <TableCell>{resource.type}</TableCell><TableCell>{resource.region}</TableCell>
                    <TableCell>{resource.status}</TableCell>
                  </tr>
                ))}
              </tbody>
            </Table>
          </div>
        )}
        {data && (
          <div className="mt-5 flex flex-wrap items-center gap-3">
            <Button variant="outline" disabled={filters.page <= 1} onClick={() => setFilters((current) => ({ ...current, page: current.page - 1 }))}>Previous</Button>
            <span>Page {data.page} · {data.total} resources</span>
            <Button variant="outline" disabled={data.page * data.page_size >= data.total} onClick={() => setFilters((current) => ({ ...current, page: current.page + 1 }))}>Next</Button>
          </div>
        )}
      </Card>
    </section>
  );
}
