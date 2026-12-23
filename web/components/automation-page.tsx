"use client";

import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { GovernanceError, JsonValue } from "@/components/governance-state";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { fetchExecutions } from "@/lib/governance";

export function AutomationPage() {
  const [offset, setOffset] = useState(0);
  const executions = useQuery({ queryKey: ["executions", offset], queryFn: ({ signal }) => fetchExecutions(offset, signal), retry: false });
  return <section className="space-y-4">
    <h1 className="text-2xl font-bold">Automation executions</h1>
    {executions.isPending ? <p role="status">Loading executions...</p> : executions.isError ?
      <GovernanceError error={executions.error} retry={() => void executions.refetch()} /> :
      <>
        {executions.data.length === 0 ? <p>No executions found.</p> : executions.data.map((item) => <Card key={item.id}>
          <h2 className="text-lg font-semibold">Execution {item.id} · {item.status}</h2>
          <p>Approval: {item.approval_request_id} · Attempt: {item.attempt}</p>
          <p>Started: {item.started_at} · Finished: {item.finished_at || "Not finished"}</p>
          <p>Error: {item.error || "None"}</p>
          <p>Compensation status: {item.compensation_status || "None"}</p>
          {item.result && <><h3>Result</h3><JsonValue value={item.result} /></>}
          {item.compensation_result && <><h3>Compensation result</h3><JsonValue value={item.compensation_result} /></>}
        </Card>)}
        <div className="flex items-center gap-3">
          <Button variant="outline" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - 100))}>Previous</Button>
          <span>Page {offset / 100 + 1}</span>
          <Button variant="outline" disabled={executions.data.length < 100} onClick={() => setOffset(offset + 100)}>Next</Button>
        </div>
      </>}
  </section>;
}
