"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Table, TableCell, TableHead } from "@/components/ui/table";
import { CostApiError, fetchCost, type Amount, type CostData } from "@/lib/cost";
import { ExpiredSessionError } from "@/lib/auth";

function money({ currency, amount }: Amount) {
  return `${currency} ${Number(amount).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

function ResourceLink({ id }: { id: number }) {
  return <Link className="underline" href={`/resources/${id}`}>Resource {id}</Link>;
}

function Trend({ items }: { items: CostData["trends"]["items"] }) {
  const currencies = [...new Set(items.map((item) => item.currency))];
  return (
    <Card>
      <h2 className="mb-3 text-lg font-semibold">Spending trend</h2>
      <p className="mb-3 text-sm text-slate-600">Daily simulated spend over the last 30 days, separated by currency.</p>
      {items.length === 0 ? <p>No trend data available.</p> : currencies.map((currency) => {
        const points = items.filter((item) => item.currency === currency)
          .map((item) => ({ date: item.date, amount: Number(item.amount) }))
          .sort((a, b) => a.date.localeCompare(b.date));
        return (
          <div key={currency}>
            <h3 className="font-semibold">{currency}</h3>
            <div className="h-64 min-w-0" role="img" aria-label={`${currency} daily spending trend; values in the table below`}>
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={points} margin={{ top: 16, right: 20, bottom: 8, left: 16 }} accessibilityLayer>
                  <CartesianGrid strokeDasharray="3 3" />
                  <XAxis dataKey="date" tick={{ fill: "currentColor" }} />
                  <YAxis tick={{ fill: "currentColor" }} />
                  <Tooltip contentStyle={{ backgroundColor: "#fff", color: "#0f172a" }} formatter={(value) => money({ currency, amount: Number(value) })} />
                  <Line type="linear" dataKey="amount" name={currency} stroke="#3b82f6" strokeWidth={2} isAnimationActive={false} />
                </LineChart>
              </ResponsiveContainer>
            </div>
          </div>
        );
      })}
      {items.length > 0 && (
        <details className="mt-3">
          <summary className="cursor-pointer">View daily spending data</summary>
          <div className="overflow-x-auto">
            <Table>
              <caption className="sr-only">Daily simulated spending</caption>
              <thead><tr><TableHead scope="col">Date</TableHead><TableHead scope="col">Amount</TableHead></tr></thead>
              <tbody>{items.map((item) => (
                <tr key={`${item.date}-${item.currency}`}><TableCell>{item.date}</TableCell><TableCell>{money(item)}</TableCell></tr>
              ))}</tbody>
            </Table>
          </div>
        </details>
      )}
    </Card>
  );
}

function Dashboard({ data }: { data: CostData }) {
  return (
    <div className="space-y-6">
      <Card>
        <h2 className="mb-3 text-lg font-semibold">Monthly overview</h2>
        <p className="mb-3 text-sm text-slate-600">{data.overview.start_date} – {data.overview.end_date}</p>
        {data.overview.totals.length === 0 ? <p>No cost data available for this month.</p> : (
          <ul className="flex flex-wrap gap-6">{data.overview.totals.map((total) => (
            <li key={total.currency}><span className="text-2xl font-bold">{money(total)}</span><span className="block text-sm text-slate-600">Simulated monthly spend</span></li>
          ))}</ul>
        )}
      </Card>
      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <h2 className="mb-3 text-lg font-semibold">Spending by provider</h2>
          {data.providers.items.length === 0 ? <p>No provider spending available.</p> : (
            <ul className="space-y-2">{data.providers.items.map((item) => (
              <li key={`${item.provider}-${item.currency}`} className="flex flex-wrap justify-between gap-2"><span>{item.provider.toUpperCase()}</span><span>{money(item)}</span></li>
            ))}</ul>
          )}
        </Card>
        <Card>
          <h2 className="mb-3 text-lg font-semibold">Spending by group / account</h2>
          {data.groups.items.length === 0 ? <p>No group or account spending available.</p> : (
            <div className="overflow-x-auto">
              <Table>
                <caption className="sr-only">Group and account spending</caption>
                <thead><tr><TableHead scope="col">Account</TableHead><TableHead scope="col">Group</TableHead><TableHead scope="col">Amount</TableHead></tr></thead>
                <tbody>{data.groups.items.map((item) => (
                  <tr key={`${item.cloud_account_id}-${item.resource_group_id}-${item.currency}`}>
                    <TableCell>{item.cloud_account_id}</TableCell><TableCell>{item.resource_group_id ?? "Ungrouped"}</TableCell><TableCell>{money(item)}</TableCell>
                  </tr>
                ))}</tbody>
              </Table>
            </div>
          )}
        </Card>
      </div>
      <Trend items={data.trends.items} />
      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <h2 className="mb-3 text-lg font-semibold">Cost anomalies</h2>
          <p className="mb-3 text-sm text-slate-600">Detected over the last 90 days.</p>
          {data.anomalies.items.length === 0 ? <p>No cost anomalies detected.</p> : (
            <ul className="space-y-3">{data.anomalies.items.map((item) => (
              <li key={`${item.date}-${item.currency}`}><p className="font-medium">{item.date}: {money(item)}</p><p>Baseline: {money({ currency: item.currency, amount: item.baseline })}</p></li>
            ))}</ul>
          )}
        </Card>
        <Card>
          <h2 className="mb-3 text-lg font-semibold">Potentially idle resources</h2>
          {data.idle.items.length === 0 ? <p>No idle resources detected.</p> : (
            <ul className="space-y-3">{data.idle.items.map((item) => (
              <li key={item.resource_id}><ResourceLink id={item.resource_id} /><p>Average CPU: {item.average_cpu_percent.toFixed(2)}% over {item.days} days</p></li>
            ))}</ul>
          )}
        </Card>
      </div>
      <Card>
        <h2 className="mb-3 text-lg font-semibold">Optimization recommendations</h2>
        <p className="mb-3 text-sm text-slate-600">Read-only suggestions. Review evidence and assumptions before taking action.</p>
        {data.recommendations.items.length === 0 ? <p>No recommendations available.</p> : (
          <ul className="space-y-5">{data.recommendations.items.map((item) => (
            <li key={`${item.resource_id}-${item.estimated_savings.currency}`} className="rounded-md border p-4">
              <h3 className="mb-2 font-semibold"><ResourceLink id={item.resource_id} /></h3>
              <dl className="grid gap-2 break-words">
                <div><dt className="font-medium">Evidence</dt><dd>{item.evidence}</dd></div>
                <div><dt className="font-medium">Estimated monthly savings</dt><dd>{money(item.estimated_savings)}</dd></div>
                <div><dt className="font-medium">Assumptions</dt><dd>{item.assumptions}</dd></div>
                <div><dt className="font-medium">Confidence</dt><dd>{item.confidence}</dd></div>
              </dl>
            </li>
          ))}</ul>
        )}
      </Card>
    </div>
  );
}

export function CostPage() {
  const { data, isPending, isError, error, refetch } = useQuery({
    queryKey: ["cost"],
    queryFn: ({ signal }) => fetchCost(signal),
    retry: false,
  });
  const denied = error instanceof CostApiError && [401, 403].includes(error.status);

  return (
    <section>
      <h1 className="mb-4 text-2xl font-bold">Cost intelligence</h1>
      <p className="sticky top-0 z-10 mb-6 rounded-md border border-amber-400 bg-amber-100 p-3 font-semibold text-amber-950">
        Simulated data, not actual billing
      </p>
      {isPending ? <Card><p role="status">Loading cost intelligence...</p></Card> : isError ? (
        <Card role="alert">
          <p>{error instanceof ExpiredSessionError ? error.message : denied ? "Permission denied. Sign in with an account that can view cost intelligence." : "Could not load cost intelligence. Please try again."}</p>
          <Button className="mt-3" variant="outline" onClick={() => refetch()}>Retry</Button>
        </Card>
      ) : <Dashboard data={data} />}
    </section>
  );
}
