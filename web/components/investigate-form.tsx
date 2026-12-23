"use client";

import { useState } from "react";
import Link from "next/link";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { runInvestigation, type InvestigationResult } from "@/lib/incidents";
import { ResourceApiError } from "@/lib/resources";

export function InvestigateForm({ incidentId, resourceId, defaultResourceId, onResult }: {
  incidentId?: string; resourceId?: string; defaultResourceId?: string; onResult?: (result: InvestigationResult) => void;
}) {
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const [resultId, setResultId] = useState("");
  return (
    <form className="space-y-3" onSubmit={async (event) => {
      event.preventDefault();
      const form = new FormData(event.currentTarget);
      const id = incidentId || String(form.get("incident_id"));
      const resource = resourceId || String(form.get("resource_id"));
      const when = String(form.get("when"));
      setError("");
      setResultId("");
      setPending(true);
      try {
        const result = await runInvestigation(id, Number(resource), new Date(`${when}Z`).toISOString());
        setResultId(id);
        onResult?.(result);
      } catch (err) {
        setError(err instanceof ResourceApiError && [401, 403].includes(err.status) ? "Permission denied." : err instanceof Error ? err.message : "Investigation failed.");
      } finally {
        setPending(false);
      }
    }}>
      {!incidentId && <label className="block">Incident ID<Input name="incident_id" type="number" min="1" step="1" required /></label>}
      {!resourceId && <label className="block">Resource ID<Input name="resource_id" type="number" min="1" step="1" defaultValue={defaultResourceId} required /></label>}
      <label className="block">Investigation time (UTC)<Input name="when" type="datetime-local" required /></label>
      <Button type="submit" disabled={pending}>{pending ? "Investigating..." : "Investigate"}</Button>
      {error && <p role="alert">{error}</p>}
      {resultId && !onResult && <p>Investigation complete. <Link className="underline" href={`/incidents/${encodeURIComponent(resultId)}`}>View incident</Link></p>}
    </form>
  );
}
