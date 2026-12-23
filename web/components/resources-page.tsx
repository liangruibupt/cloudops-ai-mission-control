"use client";

import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { ResourceError } from "@/components/resource-error";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Table, TableCell, TableHead } from "@/components/ui/table";
import { fetchResources, readResourceFilters, resourceFilterParams, type ResourceFilters } from "@/lib/resources";

const columns = [
  ["id", "ID"], ["name", "Name"], ["provider", "Provider"], ["cloud_account_id", "Account"],
  ["resource_type", "Type"], ["region", "Region"], ["state", "State"], ["last_synced_at", "Last synced"],
] as const;

export function ResourcesPage() {
  const router = useRouter();
  const pathname = usePathname();
  const searchParams = useSearchParams();
  const filters = readResourceFilters(new URLSearchParams(searchParams.toString()));
  const [tag, setTag] = useState("");
  const { data, isPending, isError, error, refetch } = useQuery({
    queryKey: ["resources", filters],
    queryFn: ({ signal }) => fetchResources(filters, signal),
    retry: false,
  });

  function updateFilters(update: Partial<ResourceFilters>) {
    const params = new URLSearchParams(searchParams.toString());
    const next = resourceFilterParams({ ...filters, page: 1, ...update });
    for (const key of Object.keys(filters)) params.delete(key);
    next.forEach((value, key) => params.append(key, value));
    router.push(`${pathname}?${params}`, { scroll: false });
  }

  return (
    <section>
      <h1 className="mb-5 text-2xl font-bold">Resources</h1>
      <Card>
        <div className="mb-5 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {(["q", "type", "region", "status"] as const).map((key) => (
            <label key={key} className="text-sm font-medium">
              {key === "q" ? "Search" : key === "status" ? "State" : key[0].toUpperCase() + key.slice(1)}
              <Input className="mt-1" value={filters[key]} onChange={(event) => updateFilters({ [key]: event.target.value })} />
            </label>
          ))}
          <label className="text-sm font-medium">
            Provider
            <select className="mt-1 h-9 w-full rounded-md border px-3" value={filters.cloud} onChange={(event) => updateFilters({ cloud: event.target.value })}>
              <option value="">All providers</option><option value="aws">AWS</option><option value="azure">Azure</option>
            </select>
          </label>
        </div>
        <form className="mb-5 flex flex-wrap items-end gap-3" onSubmit={(event) => {
          event.preventDefault();
          if (tag.trim()) {
            updateFilters({ tag: [...filters.tag, tag.trim()] });
            setTag("");
          }
        }}>
          <label className="text-sm font-medium">Tags (key:value)
            <Input className="mt-1" value={tag} required pattern="[^:]+:.+" onChange={(event) => setTag(event.target.value)} />
          </label>
          <Button variant="outline" type="submit">Add tag filter</Button>
          {filters.tag.map((value, index) => (
            <Button key={`${index}-${value}`} variant="outline" type="button" onClick={() => updateFilters({ tag: filters.tag.filter((_, i) => i !== index) })}>
              Remove tag {value}
            </Button>
          ))}
        </form>
        {isPending ? (
          <p role="status">Loading resources...</p>
        ) : isError ? (
          <ResourceError error={error} retry={() => refetch()} />
        ) : data.items.length === 0 ? (
          <p>No resources found.</p>
        ) : (
          <div className="overflow-x-auto">
            <Table>
              <thead><tr>{columns.map(([key, heading]) => (
                <TableHead key={key} scope="col" aria-sort={filters.sort === key ? "ascending" : filters.sort === `-${key}` ? "descending" : "none"}>
                  <button className="whitespace-nowrap" onClick={() => updateFilters({ sort: filters.sort === key ? `-${key}` : key })}>{heading}</button>
                </TableHead>
              ))}<TableHead scope="col">Tags</TableHead></tr></thead>
              <tbody>
                {data.items.map((resource) => (
                  <tr key={resource.id}>
                    <TableCell>{resource.id}</TableCell>
                    <TableCell><Link className="underline" href={`/resources/${encodeURIComponent(resource.id)}`}>{resource.name || `Resource ${resource.id}`}</Link></TableCell>
                    <TableCell>{resource.provider}</TableCell><TableCell>{resource.cloud_account_id}</TableCell>
                    <TableCell>{resource.resource_type}</TableCell><TableCell>{resource.region}</TableCell>
                    <TableCell>{resource.state}</TableCell><TableCell>{resource.last_synced_at || "Never"}</TableCell>
                    <TableCell>{Object.entries(resource.tags).map(([key, value]) => `${key}: ${JSON.stringify(value)}`).join(", ") || "No tags"}</TableCell>
                  </tr>
                ))}
              </tbody>
            </Table>
          </div>
        )}
        <div className="mt-5 flex flex-wrap items-center gap-3">
          <label>Rows per page
            <select className="ml-2 rounded-md border p-1" value={filters.page_size} onChange={(event) => updateFilters({ page_size: Number(event.target.value) })}>
              {[...new Set([10, 20, 50, 100, filters.page_size])].sort((a, b) => a - b).map((size) => <option key={size} value={size}>{size}</option>)}
            </select>
          </label>
        {!isError && (
          <div className="mt-5 flex flex-wrap items-center gap-3">
            <Button variant="outline" disabled={filters.page <= 1 || isPending} onClick={() => updateFilters({ page: filters.page - 1 })}>Previous</Button>
            <span>Page {filters.page}{data ? ` · ${data.total} resources` : ""}</span>
            <Button variant="outline" disabled={!data || data.page * data.page_size >= data.total} onClick={() => updateFilters({ page: filters.page + 1 })}>Next</Button>
          </div>
        )}
        </div>
      </Card>
    </section>
  );
}
