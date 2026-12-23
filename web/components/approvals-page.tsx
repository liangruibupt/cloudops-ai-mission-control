"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { GovernanceError, JsonValue } from "@/components/governance-state";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { fetchRole } from "@/lib/incidents";
import { decideApproval, fetchApprovals, type Approval } from "@/lib/governance";

const statuses = ["pending", "approved", "rejected", "expired", "executing", "succeeded", "failed", "compensated"];

function ApprovalDetail({ item, canDecide }: { item: Approval; canDecide: boolean }) {
  const client = useQueryClient();
  const [comment, setComment] = useState("");
  const decision = useMutation({
    mutationFn: (action: "approve" | "reject") => decideApproval(item.id, action, comment.trim()),
    onSuccess: () => { setComment(""); void client.invalidateQueries({ queryKey: ["approvals"] }); },
  });
  return <Card>
    <h2 className="text-lg font-semibold">Approval {item.id}</h2>
    <p>Status: {item.status} · Requester: {item.requester_user_id} · Expires: {item.expires_at}</p>
    <p>Operation: {item.operation}</p>
    <h3 className="font-semibold">Exact change preview</h3>
    <JsonValue value={item.change_preview} />
    {item.decision_comment && <p>Decision comment: {item.decision_comment}</p>}
    {canDecide && item.status === "pending" && <div className="space-y-2">
      <label className="block">Decision comment
        <textarea className="block w-full rounded-md border p-2" value={comment} onChange={(event) => setComment(event.target.value)} />
      </label>
      <div className="flex gap-2">
        <Button disabled={!comment.trim() || decision.isPending} onClick={() => decision.mutate("approve")}>Approve</Button>
        <Button variant="outline" disabled={!comment.trim() || decision.isPending} onClick={() => decision.mutate("reject")}>Reject</Button>
      </div>
      {decision.isError && <GovernanceError error={decision.error} />}
    </div>}
  </Card>;
}

export function ApprovalsPage() {
  const [status, setStatus] = useState("");
  const [offset, setOffset] = useState(0);
  const [selected, setSelected] = useState<number | null>(null);
  const role = useQuery({ queryKey: ["role"], queryFn: ({ signal }) => fetchRole(signal), retry: false });
  const approvals = useQuery({ queryKey: ["approvals", status, offset], queryFn: ({ signal }) => fetchApprovals(status, offset, signal), retry: false });
  const item = approvals.data?.find((approval) => approval.id === selected);
  return <section className="space-y-4">
    <h1 className="text-2xl font-bold">Approvals inbox</h1>
    <label>Status
      <select className="ml-2 rounded-md border p-1" value={status} onChange={(event) => { setStatus(event.target.value); setOffset(0); setSelected(null); }}>
        <option value="">All statuses</option>
        {statuses.map((value) => <option key={value} value={value}>{value}</option>)}
      </select>
    </label>
    {role.isError && <GovernanceError error={role.error} retry={() => void role.refetch()} />}
    {approvals.isPending ? <p role="status">Loading approvals...</p> : approvals.isError ?
      <GovernanceError error={approvals.error} retry={() => void approvals.refetch()} /> :
      <>
        {approvals.data.length === 0 ? <p>No approvals found.</p> : <ul className="space-y-2">
          {approvals.data.map((approval) => <li key={approval.id}>
            <button type="button" className="underline" onClick={() => setSelected(approval.id)}>
              Approval {approval.id}: {approval.operation} · {approval.status}
            </button>
          </li>)}
        </ul>}
        <div className="flex items-center gap-3">
          <Button variant="outline" disabled={offset === 0} onClick={() => { setOffset(Math.max(0, offset - 100)); setSelected(null); }}>Previous</Button>
          <span>Page {offset / 100 + 1}</span>
          <Button variant="outline" disabled={approvals.data.length < 100} onClick={() => { setOffset(offset + 100); setSelected(null); }}>Next</Button>
        </div>
        {item && <ApprovalDetail key={item.id} item={item} canDecide={role.data?.role === "admin"} />}
      </>}
  </section>;
}
