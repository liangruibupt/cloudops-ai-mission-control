"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useEffect, useId, useState } from "react";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { fetchRole } from "@/lib/incidents";
import { cancelInvestigation, getInvestigation, investigationEventsUrl, isTerminal, listInvestigations, startInvestigation, type Citation, type InvestigationDetail } from "@/lib/investigations";
import { ResourceApiError } from "@/lib/resources";
import { subscribeAuth } from "@/lib/auth";
import { useAuth } from "./providers";

function message(error: Error) {
  if (error instanceof ResourceApiError) {
    if (error.status === 401) return "Session expired. Enter a new token.";
    if (error.status === 403) return "Permission denied.";
    if (error.status === 400 || error.status === 422) return "Invalid investigation request. Check your question and try again.";
    if (error.status === 429) return "Too many requests. Please try again later.";
  }
  return error.message;
}

function Citations({ item, investigation, prefix }: { item: Citation; investigation: InvestigationDetail; prefix: string }) {
  return <li>{item.text} {item.evidence_ids.map((id) => {
    const step = investigation.steps.find((entry) => entry.cited_evidence_ids.includes(id));
    return step ? <a className="underline" key={id} href={`#${prefix}-step-${step.id}`}>{id}</a> : <span key={id}>{id}</span>;
  })}</li>;
}

export function InvestigationPanel({ incidentId }: { incidentId?: number }) {
  const prefix = useId();
  const { revision } = useAuth();
  const client = useQueryClient();
  const [selected, setSelected] = useState<number | null>(null);
  const [question, setQuestion] = useState("");
  const [validationError, setValidationError] = useState("");
  const [streamError, setStreamError] = useState(false);
  const role = useQuery({ queryKey: ["role"], queryFn: ({ signal }) => fetchRole(signal), retry: false });
  const history = useQuery({ queryKey: ["investigations"], queryFn: ({ signal }) => listInvestigations(signal), retry: false });
  const detail = useQuery({ queryKey: ["investigation", selected], queryFn: ({ signal }) => getInvestigation(selected!, signal), enabled: selected !== null, retry: false });
  const start = useMutation({
    mutationFn: (text: string) => startInvestigation(text, incidentId),
    onSuccess: (item) => { setSelected(item.id); setQuestion(""); void client.invalidateQueries({ queryKey: ["investigations"] }); },
  });
  const cancel = useMutation({
    mutationFn: cancelInvestigation,
    onSuccess: () => { void client.invalidateQueries({ queryKey: ["investigation", selected] }); void client.invalidateQueries({ queryKey: ["investigations"] }); },
  });
  const status = detail.data?.status;

  useEffect(() => {
    if (selected === null || (status && isTerminal(status))) return;
    if (typeof EventSource === "undefined") return;
    const source = new EventSource(investigationEventsUrl(selected));
    const unsubscribe = subscribeAuth(() => source.close());
    const refresh = () => {
      setStreamError(false);
      void client.invalidateQueries({ queryKey: ["investigation", selected] });
      void client.invalidateQueries({ queryKey: ["investigations"] });
    };
    source.addEventListener("status", refresh);
    source.addEventListener("step", refresh);
    source.addEventListener("terminal", () => { refresh(); source.close(); });
    source.onerror = () => setStreamError(true);
    return () => { unsubscribe(); source.close(); };
  }, [selected, status, client, revision]);

  const writable = role.data?.role === "operator" || role.data?.role === "admin";
  const entries = history.data?.filter((item) => incidentId === undefined || item.incident_id === incidentId);
  const item = detail.data;
  const result = item?.result;

  return <Card className="space-y-4">
    <h2 className="text-lg font-semibold">AI investigation</h2>
    {role.isPending ? <p role="status">Loading permissions...</p> : role.isError ? <p role="alert">{message(role.error)}</p> : !writable ? <p>Permission denied. Viewers cannot start investigations.</p> : (
      <form className="space-y-2" onSubmit={(event) => {
        event.preventDefault();
        if (!question.trim()) {
          setValidationError("Enter a question to start an investigation.");
          return;
        }
        setValidationError("");
        start.mutate(question.trim());
      }}>
        <label className="block">Ask a question
          <textarea className="block w-full rounded border p-2" value={question} onChange={(event) => { setQuestion(event.target.value); setValidationError(""); }} maxLength={10000} required aria-invalid={!!validationError} placeholder="Why was my Azure VM unexpectedly deallocated at 04:30?" />
        </label>
        <Button disabled={start.isPending}>Start investigation</Button>
        {validationError && <p role="alert">{validationError}</p>}
        {start.isPending && <p role="status">Starting investigation...</p>}
      </form>
    )}
    {start.isError && <p role="alert">{message(start.error)}</p>}
    {history.isPending ? <p role="status">Loading investigations...</p> : history.isError ? <p role="alert">{message(history.error)} <button className="underline" onClick={() => history.refetch()}>Retry</button></p> : entries?.length === 0 ? <p>No investigations yet.</p> : (
      <div><h3 className="font-semibold">Investigations</h3><ul>{entries?.map((entry) => <li key={entry.id}><button className="underline" onClick={() => { setStreamError(false); setSelected(entry.id); }}>{entry.question} · {entry.status}</button></li>)}</ul></div>
    )}
    {selected !== null && (detail.isPending ? <p role="status">Loading investigation...</p> : detail.isError ? <p role="alert">{message(detail.error)} <button className="underline" onClick={() => detail.refetch()}>Retry</button></p> : item && <div className="space-y-3">
      <h3 className="font-semibold">{item.question}</h3>
      <p>Provider: {item.provider}{item.is_mock && <strong> · Mock AI provider</strong>}</p>
      <p role="status" aria-live="polite">Status: {item.status} · Progress: {item.progress}%</p>
      {item.error && <p role="alert">{item.error}</p>}
      {streamError && <p role="alert">Live updates disconnected. Reconnecting...</p>}
      {writable && !isTerminal(item.status) && <Button variant="outline" disabled={cancel.isPending || item.cancel_requested} onClick={() => cancel.mutate(item.id)}>{item.cancel_requested ? "Cancellation requested" : "Cancel investigation"}</Button>}
      {cancel.isError && <p role="alert">{message(cancel.error)}</p>}
      <section><h4 className="font-semibold">Live steps and tool calls</h4>
        {item.steps.length === 0 ? <p>No steps yet.</p> : <ol>{item.steps.map((step) => <li id={`${prefix}-step-${step.id}`} key={step.id} className="my-2">
          <p>Step {step.sequence}: {step.kind} · {step.tool_name}</p>
          <details><summary>Tool evidence</summary><pre className="overflow-auto whitespace-pre-wrap">{JSON.stringify(step.arguments, null, 2)}{"\n"}{step.result_summary}</pre></details>
        </li>)}</ol>}
      </section>
      {result && <>
        {(["timeline", "observations", "hypotheses"] as const).map((key) => <section key={key}><h4 className="font-semibold capitalize">{key}{key === "hypotheses" ? " (unconfirmed)" : ""}</h4>
          {result[key].length ? <ul>{result[key].map((entry, index) => <Citations key={index} item={entry} investigation={item} prefix={prefix} />)}</ul> : <p>None reported.</p>}
        </section>)}
        <section><h4 className="font-semibold">Root cause hypothesis (unconfirmed)</h4>{result.root_cause_hypothesis ? <ul><Citations item={result.root_cause_hypothesis} investigation={item} prefix={prefix} /></ul> : <p>None reported.</p>}</section>
        <p>Confidence: {result.confidence}</p>
        {(["missing_evidence", "next_steps"] as const).map((key) => <section key={key}><h4 className="font-semibold">{key === "missing_evidence" ? "Missing evidence" : "Next steps"}</h4>{result[key].length ? <ul>{result[key].map((text, index) => <li key={index}>{text}</li>)}</ul> : <p>None reported.</p>}</section>)}
        <p>Changes to cloud resources require review through the <Link className="underline" href="/approvals">approval workflow</Link>; this investigation does not perform them.</p>
      </>}
    </div>)}
  </Card>;
}
