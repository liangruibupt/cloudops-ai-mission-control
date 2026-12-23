"use client";

import { useEffect, useState } from "react";
import { investigationEventsUrl, type InvestigationEvent } from "@/lib/investigations";
import { subscribeAuth } from "@/lib/auth";
import { useAuth } from "./providers";

export function NotificationCenter() {
  const [open, setOpen] = useState(false);
  const [events, setEvents] = useState<InvestigationEvent[]>([]);
  const [disconnected, setDisconnected] = useState(false);
  const { revision } = useAuth();

  useEffect(() => {
    if (typeof EventSource === "undefined") return;
    const source = new EventSource(investigationEventsUrl());
    const unsubscribe = subscribeAuth(() => source.close());
    source.addEventListener("status", (event) => {
      try {
        const data = JSON.parse((event as MessageEvent).data) as InvestigationEvent;
        if (typeof data.investigation_id !== "number" || typeof data.status !== "string") return;
        setDisconnected(false);
        setEvents((previous) => {
          const rest = previous.filter((item) => item.investigation_id !== data.investigation_id);
          return ["completed", "failed"].includes(data.status) ? [data, ...rest] : rest;
        });
      } catch {
        setDisconnected(true);
      }
    });
    source.onopen = () => setDisconnected(false);
    source.onerror = () => setDisconnected(true);
    return () => { unsubscribe(); source.close(); };
  }, [revision]);

  return <div>
    <button type="button" aria-expanded={open} aria-controls="investigation-notifications" aria-label="Notifications" className="rounded border px-3 py-2 text-sm" onClick={() => setOpen(!open)}>
      <span aria-hidden="true">🔔</span> Notifications {events.length > 0 && `(${events.length})`}
    </button>
    {open && <div id="investigation-notifications" className="absolute z-10 rounded border bg-white p-4 shadow-lg">
      <h2 className="font-semibold">Investigation notifications</h2>
      {disconnected && <p role="alert">Notification stream disconnected. Reconnecting...</p>}
      {events.length === 0 ? <p>No investigation notifications.</p> : <ul>{events.map((event) => <li key={event.investigation_id}>Investigation {event.investigation_id} {event.status}</li>)}</ul>}
    </div>}
  </div>;
}
