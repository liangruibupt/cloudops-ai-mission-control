"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { InvestigateForm } from "@/components/investigate-form";
import { InvestigationPanel } from "@/components/investigation-panel";
import { Card } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { addIncidentNote, changeIncidentStatus, fetchIncident, fetchRole, type IncidentNote, type InvestigationResult } from "@/lib/incidents";
import { ResourceApiError } from "@/lib/resources";

function engineDetails(notes: IncidentNote[]): { missing_evidence: string[]; next_steps: string[] } | null {
  const note = notes.filter((item) => item.author === "investigation-engine").sort((a, b) => b.id - a.id)[0];
  if (!note) return null;
  try {
    const data = JSON.parse(note.text);
    if (!Array.isArray(data.missing_evidence) || !Array.isArray(data.next_steps) ||
      !data.missing_evidence.every((item: unknown) => typeof item === "string") ||
      !data.next_steps.every((item: unknown) => typeof item === "string")) return null;
    return data;
  } catch {
    return null;
  }
}

function ErrorMessage({ error }: { error: Error }) {
  return <p role="alert">{error instanceof ResourceApiError && [401, 403].includes(error.status) ? "Permission denied." : error.message}</p>;
}

export function IncidentDetail({ id }: { id: string }) {
  const client = useQueryClient();
  const [result, setResult] = useState<InvestigationResult | null>(null);
  const incident = useQuery({ queryKey: ["incident", id], queryFn: ({ signal }) => fetchIncident(id, signal), retry: false });
  const role = useQuery({ queryKey: ["role"], queryFn: ({ signal }) => fetchRole(signal), retry: false });
  const refresh = () => client.invalidateQueries({ queryKey: ["incident", id] });
  const note = useMutation({ mutationFn: (text: string) => addIncidentNote(id, text), onSuccess: refresh });
  const status = useMutation({ mutationFn: (value: string) => changeIncidentStatus(id, value), onSuccess: refresh });
  const writable = role.data?.role === "operator" || role.data?.role === "admin";
  const data = incident.data;
  const details = result || (data && engineDetails(data.notes));

  return (
    <section className="space-y-5">
      <Link href="/incidents" className="underline">Back to incidents</Link>
      <h1 className="text-2xl font-bold">Incident {id}</h1>
      {incident.isPending ? <p role="status">Loading incident...</p> : incident.isError ? (
        <div><ErrorMessage error={incident.error} /><Button variant="outline" onClick={() => incident.refetch()}>Retry</Button></div>
      ) : data && <>
        <InvestigationPanel incidentId={Number(id)} />
        <Card>
          <h2 className="text-lg font-semibold">{data.summary}</h2>
          <p>Severity: {data.severity} · Status: {data.status} · <span>{data.synthetic ? "Synthetic" : "Real"}</span></p>
          {role.isError && <ErrorMessage error={role.error} />}
          {writable && <form key={data.status} className="mt-3 space-y-2" onSubmit={(event) => {
            event.preventDefault();
            status.mutate(String(new FormData(event.currentTarget).get("status")).trim());
          }}>
            <label className="block">Status<Input name="status" defaultValue={data.status} required maxLength={255} /></label>
            <Button disabled={status.isPending}>Change status</Button>
            {status.isError && <ErrorMessage error={status.error} />}
          </form>}
        </Card>
        <Card><section aria-labelledby="timeline"><h2 id="timeline" className="text-lg font-semibold">Timeline</h2>
          {data.timeline.length === 0 ? <p>No timeline entries.</p> : <ol>{[...data.timeline].sort((a, b) => Date.parse(a.timestamp) - Date.parse(b.timestamp)).map((item) => <li key={`${item.kind}-${item.source_id}`}><time dateTime={item.timestamp}>{item.timestamp}</time> · {item.description}</li>)}</ol>}
        </section></Card>
        <Card><section aria-labelledby="events"><h2 id="events" className="text-lg font-semibold">Related events</h2>
          {data.related_events.length === 0 ? <p>No related events.</p> : <ul>{data.related_events.map((event) => <li key={event.id}><p>{event.operation} · <time dateTime={event.timestamp}>{event.timestamp}</time></p><p>Caller: {event.caller || "Unknown"} · Correlation ID: {event.correlation_id || "None"}</p></li>)}</ul>}
        </section></Card>
        <Card><section aria-labelledby="evidence"><h2 id="evidence" className="text-lg font-semibold">Evidence</h2>
          {data.evidence.length === 0 ? <p>No evidence.</p> : <ul>{data.evidence.map((item) => <li key={item.id}>{item.description}</li>)}</ul>}
        </section></Card>
        <Card><section aria-labelledby="hypothesis"><h2 id="hypothesis" className="text-lg font-semibold">Hypothesis (unconfirmed)</h2><p>{data.root_cause_hypothesis || "No hypothesis available."}</p></section></Card>
        <Card><section aria-labelledby="gaps"><h2 id="gaps" className="text-lg font-semibold">Missing evidence</h2>
          {!details ? <p>No investigation results available.</p> : details.missing_evidence.length === 0 ? <p>No missing evidence reported.</p> : <ul>{details.missing_evidence.map((item, index) => <li key={index}>{item}</li>)}</ul>}
        </section></Card>
        <Card><h2 className="text-lg font-semibold">Confidence: {result?.confidence || data.hypothesis_confidence || "Not available"}</h2>
          <p>High: a deallocation and caller, a nonempty matching correlation ID with started and succeeded VM deallocation events, metrics strictly before and after the requested time, and no contradictions. Medium: a deallocation and caller, a matching succeeded VM deallocation event, and no contradictions, but not all high criteria. Low: all other cases. Contradictions include failed or canceled statuses, differing callers, or differing correlation IDs. This is not a probability or confirmed root cause.</p>
        </Card>
        <Card><h2 className="text-lg font-semibold">Remediation and next steps</h2>
          {data.recommended_remediation ? <p className="whitespace-pre-line">{data.recommended_remediation}</p> : <p>No remediation available.</p>}
          {details && details.next_steps.length > 0 && <ul>{details.next_steps.map((item, index) => <li key={index}>{item}</li>)}</ul>}
        </Card>
        <Card><h2 className="text-lg font-semibold">Notes</h2>
          {data.notes.length === 0 ? <p>No notes.</p> : <ul>{data.notes.map((item) => <li key={item.id}><p>{item.author} · <time dateTime={item.timestamp}>{item.timestamp}</time></p><p className="whitespace-pre-line">{item.text}</p></li>)}</ul>}
          {writable && <form className="mt-3 space-y-2" onSubmit={(event) => {
            event.preventDefault();
            const form = event.currentTarget;
            const text = String(new FormData(form).get("text")).trim();
            if (text) note.mutate(text, { onSuccess: () => form.reset() });
          }}>
            <label className="block">Add note<Input name="text" required /></label>
            <Button disabled={note.isPending}>Save note</Button>
            {note.isError && <ErrorMessage error={note.error} />}
          </form>}
        </Card>
        {writable && <Card><h2 className="text-lg font-semibold">Investigate</h2>
          <InvestigateForm incidentId={id} defaultResourceId={data.resource_ids.length === 1 ? String(data.resource_ids[0]) : undefined} onResult={(value) => { setResult(value); void refresh(); }} />
        </Card>}
      </>}
    </section>
  );
}
