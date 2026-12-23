import { ResourceApiError } from "@/lib/resources";

export type Citation = { text: string; evidence_ids: string[] };
export type InvestigationResult = {
  timeline: Citation[];
  observations: Citation[];
  hypotheses: Citation[];
  root_cause_hypothesis: Citation | null;
  confidence: string;
  missing_evidence: string[];
  next_steps: string[];
};
export type Investigation = {
  id: number;
  question: string;
  incident_id: number | null;
  status: string;
  progress: number;
  provider: string;
  is_mock: boolean;
  error: string | null;
  cancel_requested: boolean;
  result: InvestigationResult | null;
};
export type InvestigationDetail = Investigation & {
  steps: {
    id: number;
    sequence: number;
    kind: string;
    tool_name: string;
    arguments: Record<string, unknown>;
    result_summary: string;
    cited_evidence_ids: string[];
  }[];
};
export type InvestigationEvent = { investigation_id: number; status: string; progress: number };

const base = () => (process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8000").replace(/\/+$/, "");
const token = () => process.env.NODE_ENV === "development" ? process.env.NEXT_PUBLIC_DEV_TOKEN : undefined;

async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const auth = token();
  const response = await fetch(`${base()}/api/investigations${path}`, {
    ...options,
    headers: {
      ...(auth ? { Authorization: "Bearer " + auth } : {}),
      ...(options.body ? { "Content-Type": "application/json" } : {}),
    },
  });
  if (!response.ok) throw new ResourceApiError(response.status, "investigations");
  return response.json() as Promise<T>;
}

export function listInvestigations(signal?: AbortSignal) {
  return request<Investigation[]>("", { signal });
}

export function getInvestigation(id: number, signal?: AbortSignal) {
  return request<InvestigationDetail>(`/${id}`, { signal });
}

export function startInvestigation(question: string, incidentId?: number) {
  return request<Investigation>("", {
    method: "POST",
    body: JSON.stringify({ question, ...(incidentId ? { incident_id: incidentId } : {}) }),
  });
}

export function cancelInvestigation(id: number) {
  return request<Investigation>(`/${id}/cancel`, { method: "POST" });
}

export function investigationEventsUrl(id?: number) {
  const auth = token();
  const query = auth ? `?${new URLSearchParams({ token: auth })}` : "";
  return `${base()}/api/investigations${id === undefined ? "" : `/${id}`}/events${query}`;
}

export const isTerminal = (status: string) =>
  ["completed", "failed", "cancelled", "timed_out", "interrupted"].includes(status);
