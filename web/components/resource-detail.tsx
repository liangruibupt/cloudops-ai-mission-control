"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { ResourceError } from "@/components/resource-error";
import { Card } from "@/components/ui/card";
import { InvestigateForm } from "@/components/investigate-form";
import { fetchRole } from "@/lib/incidents";
import { fetchActivity, fetchRelationships, fetchResource } from "@/lib/resources";

export function ResourceDetail({ id }: { id: string }) {
  const resource = useQuery({
    queryKey: ["resource", id],
    queryFn: ({ signal }) => fetchResource(id, signal),
    retry: false,
  });
  const role = useQuery({ queryKey: ["role"], queryFn: ({ signal }) => fetchRole(signal), enabled: resource.isSuccess, retry: false });
  const relationships = useQuery({
    queryKey: ["resource", id, "relationships"],
    queryFn: ({ signal }) => fetchRelationships(id, signal),
    enabled: resource.isSuccess,
    retry: false,
  });
  const activity = useQuery({
    queryKey: ["resource", id, "activity"],
    queryFn: ({ signal }) => fetchActivity(id, signal),
    enabled: resource.isSuccess,
    retry: false,
  });

  return (
    <section className="space-y-5">
      <Link href="/resources" className="underline">Back to resources</Link>
      <h1 className="text-2xl font-bold">{resource.data?.name || `Resource ${id}`}</h1>
      {resource.isPending ? <p role="status">Loading resource...</p> : resource.isError ? (
        <ResourceError error={resource.error} retry={() => resource.refetch()} />
      ) : (
        <>
          {(role.data?.role === "operator" || role.data?.role === "admin") && <Card>
            <h2 className="mb-3 text-lg font-semibold">Investigate</h2>
            <InvestigateForm resourceId={id} />
          </Card>}
          <Card>
            <h2 className="mb-3 text-lg font-semibold">Properties</h2>
            <dl className="grid gap-3 sm:grid-cols-2">
              {[
                ["ID", resource.data.id], ["Provider", resource.data.provider],
                ["Account", resource.data.cloud_account_id], ["Type", resource.data.resource_type],
                ["Region", resource.data.region], ["State", resource.data.state],
                ["Last synced", resource.data.last_synced_at || "Never"],
              ].map(([label, value]) => <div key={label}><dt className="font-medium">{label}</dt><dd>{value}</dd></div>)}
            </dl>
            <h2 className="mb-3 mt-5 text-lg font-semibold">Tags</h2>
            {Object.keys(resource.data.tags).length === 0 ? <p>No tags.</p> : (
              <dl>{Object.entries(resource.data.tags).map(([key, value]) => (
                <div key={key} className="flex gap-2"><dt className="font-medium">{key}</dt><dd>{JSON.stringify(value)}</dd></div>
              ))}</dl>
            )}
          </Card>
          <Card>
            <h2 className="mb-3 text-lg font-semibold">Recent activity</h2>
            {activity.isPending ? <p role="status">Loading recent activity...</p> : activity.isError ? (
              <ResourceError error={activity.error} retry={() => activity.refetch()} />
            ) : activity.data.length === 0 ? <p>No recent activity.</p> : (
              <ul className="space-y-3">{activity.data.map((event) => (
                <li key={event.id}>
                  <p className="font-medium">{event.operation}</p>
                  <p>Caller: {event.caller} · <time dateTime={event.timestamp}>{event.timestamp}</time></p>
                  <p>Correlation ID: {event.correlation_id}</p>
                </li>
              ))}</ul>
            )}
          </Card>
          <Card>
            <h2 className="mb-3 text-lg font-semibold">Relationships</h2>
            {relationships.isPending ? <p role="status">Loading relationships...</p> : relationships.isError ? (
              <ResourceError error={relationships.error} retry={() => relationships.refetch()} />
            ) : relationships.data.length === 0 ? <p>No related resources.</p> : (
              <ul className="space-y-3">{relationships.data.map(({ relationship_type, resource: related }) => (
                <li key={`${relationship_type}-${related.id}`}>
                  <span>{relationship_type} → </span>
                  <Link className="underline" href={`/resources/${encodeURIComponent(related.id)}`}>{related.name || `Resource ${related.id}`}</Link>
                  <span> · {related.provider} · {related.resource_type} · {related.state}</span>
                </li>
              ))}</ul>
            )}
          </Card>
        </>
      )}
    </section>
  );
}
