import { ResourceApiError, type ResourceActivity } from "@/lib/resources";

export type Incident = {
  id: number;
  severity: string;
  status: string;
  detected_at: string;
  summary: string;
  synthetic: boolean;
};

export type IncidentPage = {
  items: Incident[];
  total: number;
  page: number;
  page_size: number;
};

export type TimelineEntry = { timestamp: string; kind: string; source_id: number; description: string };
export type IncidentNote = { id: number; author: string; timestamp: string; text: string };
export type IncidentDetail = Incident & {
  resource_ids: number[];
  timeline: TimelineEntry[];
  related_events: ResourceActivity[];
  evidence: { id: number; kind: string; description: string; activity_event_id: number | null; metric_sample_id: number | null }[];
  root_cause_hypothesis: string | null;
  hypothesis_confidence: string | null;
  recommended_remediation: string | null;
  notes: IncidentNote[];
};
export type InvestigationResult = {
  timeline: TimelineEntry[];
  caller: string | null;
  hypothesis: string | null;
  missing_evidence: string[];
  next_steps: string[];
  confidence: string;
  synthetic: boolean;
};

async function request<T>(path: string, subject: string, options: RequestInit = {}): Promise<T> {
  const base = (process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8000").replace(/\/+$/, "");
  const token = process.env.NODE_ENV === "development" ? process.env.NEXT_PUBLIC_DEV_TOKEN : undefined;
  const response = await fetch(`${base}/api/v1${path}`, {
    ...options,
    headers: {
      ...(token ? { Authorization: "Bearer " + token } : {}),
      ...(options.body ? { "Content-Type": "application/json" } : {}),
    },
  });
  if (!response.ok) throw new ResourceApiError(response.status, subject);
  return response.json() as Promise<T>;
}

export function fetchIncident(id: string, signal?: AbortSignal): Promise<IncidentDetail> {
  return request(`/incidents/${encodeURIComponent(id)}`, "incident", { signal });
}

export function fetchRole(signal?: AbortSignal): Promise<{ role: string }> {
  return request("/me", "permissions", { signal });
}

export function runInvestigation(id: string, resourceId: number, when: string): Promise<InvestigationResult> {
  return request(`/incidents/${encodeURIComponent(id)}/investigate`, "investigation", {
    method: "POST", body: JSON.stringify({ resource_id: resourceId, when }),
  });
}

export function addIncidentNote(id: string, text: string): Promise<IncidentNote> {
  return request(`/incidents/${encodeURIComponent(id)}/notes`, "note", {
    method: "POST", body: JSON.stringify({ text }),
  });
}

export function changeIncidentStatus(id: string, status: string): Promise<Incident> {
  return request(`/incidents/${encodeURIComponent(id)}/status`, "status", {
    method: "PATCH", body: JSON.stringify({ status }),
  });
}

export type IncidentFilters = {
  severity: string;
  status: string;
  resource_id: string;
  start: string;
  end: string;
  sort: string;
  page: number;
  page_size: number;
};

const sortFields = ["id", "severity", "status", "detected_at"];

export function readIncidentFilters(params: URLSearchParams): IncidentFilters {
  function integer(key: string, fallback: number, max: number) {
    const value = Number(params.get(key));
    return Number.isInteger(value) && value >= 1 && value <= max ? value : fallback;
  }
  const sort = params.get("sort") || "-detected_at";
  const resourceId = params.get("resource_id") || "";
  return {
    severity: params.get("severity") || "",
    status: params.get("status") || "",
    resource_id: /^[1-9]\d*$/.test(resourceId) ? resourceId : "",
    start: params.get("start") || "",
    end: params.get("end") || "",
    sort: sortFields.includes(sort.replace(/^-/, "")) ? sort : "-detected_at",
    page: integer("page", 1, 2147483647),
    page_size: integer("page_size", 20, 100),
  };
}

export function incidentFilterParams(filters: IncidentFilters): URLSearchParams {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(filters)) {
    if (value !== "") params.set(key, String(value));
  }
  return params;
}

export async function fetchIncidents(filters: IncidentFilters, signal?: AbortSignal): Promise<IncidentPage> {
  const base = (process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8000").replace(/\/+$/, "");
  const token = process.env.NODE_ENV === "development" ? process.env.NEXT_PUBLIC_DEV_TOKEN : undefined;
  const response = await fetch(`${base}/api/v1/incidents?${incidentFilterParams(filters)}`, {
    signal,
    headers: token ? { Authorization: "Bearer " + token } : undefined,
  });
  if (!response.ok) throw new ResourceApiError(response.status, "incidents");
  return response.json() as Promise<IncidentPage>;
}
