"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { Bar, BarChart, CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { explorerHref, fetchDashboardSummary, fetchDashboardTimeSeries, type DashboardFilters } from "@/lib/dashboard";
import { ResourceApiError } from "@/lib/resources";

const pollingInterval = 30_000;

function QueryError({ error, retry }: { error: Error; retry: () => void }) {
  const denied = error instanceof ResourceApiError && [401, 403].includes(error.status);
  return <div role="alert">
    <p>{denied ? "Permission denied. Sign in with an account that can view the dashboard." : error.message}</p>
    <Button className="mt-3" variant="outline" onClick={retry}>Retry</Button>
  </div>;
}

export function DashboardPage() {
  const [filters, setFilters] = useState<DashboardFilters>({ provider: "", type: "", region: "" });
  const [range, setRange] = useState("24h");
  const summary = useQuery({
    queryKey: ["dashboard", "summary", filters],
    queryFn: ({ signal }) => fetchDashboardSummary(filters, signal),
    refetchInterval: pollingInterval,
    retry: false,
  });
  const series = useQuery({
    queryKey: ["dashboard", "timeseries", filters, range],
    queryFn: ({ signal }) => fetchDashboardTimeSeries(filters, range, signal),
    refetchInterval: pollingInterval,
    retry: false,
  });
  const distribution = Object.entries(summary.data?.distribution_by_provider ?? {}).map(([provider, count]) => ({ provider, count }));
  const metrics = [...new Set(series.data?.points.map((point) => point.metric_name) ?? [])];

  return <section>
    <h1 className="mb-5 text-2xl font-bold">Dashboard</h1>
    <Card>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <label className="text-sm font-medium">Provider
          <select className="mt-1 h-9 w-full rounded-md border px-3" value={filters.provider} onChange={(event) => setFilters({ ...filters, provider: event.target.value })}>
            <option value="">All providers</option><option value="aws">AWS</option><option value="azure">Azure</option>
          </select>
        </label>
        {(["type", "region"] as const).map((key) => <label key={key} className="text-sm font-medium">
          {key === "type" ? "Type" : "Region"}
          <Input className="mt-1" value={filters[key]} onChange={(event) => setFilters({ ...filters, [key]: event.target.value })} />
        </label>)}
        <label className="text-sm font-medium">Time range
          <select className="mt-1 h-9 w-full rounded-md border px-3" value={range} onChange={(event) => setRange(event.target.value)}>
            <option value="24h">Last 24 hours</option><option value="7d">Last 7 days</option><option value="30d">Last 30 days</option><option value="90d">Last 90 days</option>
          </select>
        </label>
      </div>
    </Card>

    <div className="mt-5">
      {summary.isPending ? <p role="status">Loading dashboard summary...</p> : summary.isError ? <QueryError error={summary.error} retry={() => summary.refetch()} /> : <>
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          {[
            ["Total resources", summary.data.total_resources],
            ["Running VMs", summary.data.running_vms],
            ["Stopped VMs", summary.data.stopped_vms],
            ["Active incidents", summary.data.active_incidents],
            ["Critical alerts", summary.data.critical_alerts],
            ["Health score", summary.data.health_score],
          ].map(([label, value]) => <Card key={label}><h2 className="text-sm font-medium">{label}</h2><p className="mt-2 text-2xl font-bold">{value}</p></Card>)}
          <Card><h2 className="text-sm font-medium">Estimated monthly spend (simulated)</h2>
            <p className="mt-2 text-xl font-bold">{Object.entries(summary.data.estimated_monthly_spend.by_currency).map(([currency, amount]) => `${currency} ${amount}`).join(", ") || "No spend data"}</p>
          </Card>
        </div>
        <Card className="mt-5">
          <h2 className="text-lg font-semibold">Resources by provider</h2>
          <Link className="underline" href={explorerHref(filters)}>View matching resources</Link>
          {distribution.length === 0 ? <p className="mt-3">No resources found.</p> : <>
            <div className="mt-3 h-64" role="img" aria-label="Provider distribution chart; values listed below">
              <ResponsiveContainer width="100%" height="100%"><BarChart data={distribution}>
                <CartesianGrid strokeDasharray="3 3" /><XAxis dataKey="provider" /><YAxis allowDecimals={false} /><Tooltip /><Bar dataKey="count" fill="#2563eb" />
              </BarChart></ResponsiveContainer>
            </div>
            <ul>{distribution.map(({ provider, count }) => <li key={provider}><Link className="underline" href={explorerHref(filters, provider)}>View {provider} resources ({count})</Link></li>)}</ul>
          </>}
        </Card>
      </>}
    </div>

    <Card className="mt-5">
      <h2 className="text-lg font-semibold">Metrics over time</h2>
      {series.isPending ? <p role="status">Loading time series...</p> : series.isError ? <QueryError error={series.error} retry={() => series.refetch()} /> : metrics.length === 0 ? <p>No metric data for this time range.</p> :
        metrics.map((metric) => <div key={metric} className="mt-4">
          <h3 className="font-medium">{metric}</h3>
          <div className="h-64" role="img" aria-label={`${metric} time series chart; values in the table below`}>
            <ResponsiveContainer width="100%" height="100%"><LineChart data={series.data.points.filter((point) => point.metric_name === metric)}>
              <CartesianGrid strokeDasharray="3 3" /><XAxis dataKey="timestamp" /><YAxis /><Tooltip /><Line type="monotone" dataKey="average" stroke="#2563eb" />
            </LineChart></ResponsiveContainer>
          </div>
          <details>
            <summary>View {metric} data</summary>
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <caption className="sr-only">{metric} time series data</caption>
                <thead><tr><th scope="col">Time</th><th scope="col">Average</th><th scope="col">Samples</th></tr></thead>
                <tbody>{series.data.points.filter((point) => point.metric_name === metric).map((point, index) =>
                  <tr key={`${point.timestamp}-${index}`}><td>{point.timestamp}</td><td>{point.average}</td><td>{point.sample_count}</td></tr>,
                )}</tbody>
              </table>
            </div>
          </details>
        </div>)}
    </Card>
  </section>;
}
