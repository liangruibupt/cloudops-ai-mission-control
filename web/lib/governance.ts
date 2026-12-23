import { ResourceApiError } from "@/lib/resources";

export type Approval = {
  id: number;
  requester_user_id: number;
  operation: string;
  change_preview: Record<string, unknown>;
  status: string;
  expires_at: string;
  decision_comment: string | null;
};

export type Execution = {
  id: number;
  approval_request_id: number;
  attempt: number;
  status: string;
  started_at: string;
  finished_at: string | null;
  error: string | null;
  result: Record<string, unknown> | null;
  compensation_status: string | null;
  compensation_result: Record<string, unknown> | null;
};

export type AuditLog = {
  id: number;
  actor_user_id: number | null;
  event_type: string;
  action: string;
  resource_type: string | null;
  resource_id: string | null;
  outcome: string;
  details: Record<string, unknown>;
  ip: string | null;
  created_at: string;
};

export type AuditPage = { items: AuditLog[]; total: number; page: number; page_size: number };
export type AuditFilters = { event_type: string; actor: string; start: string; end: string; page: number };

async function request<T>(path: string, subject: string, options: RequestInit = {}): Promise<T> {
  const base = (process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8000").replace(/\/+$/, "");
  const token = process.env.NODE_ENV === "development" ? process.env.NEXT_PUBLIC_DEV_TOKEN : undefined;
  const response = await fetch(`${base}/api${path}`, {
    ...options,
    headers: {
      ...(token ? { Authorization: "Bearer " + token } : {}),
      ...(options.body ? { "Content-Type": "application/json" } : {}),
    },
  });
  if (!response.ok) throw new ResourceApiError(response.status, subject);
  return response.json() as Promise<T>;
}

export function fetchApprovals(status: string, offset: number, signal?: AbortSignal): Promise<Approval[]> {
  const params = new URLSearchParams({ limit: "100", offset: String(offset) });
  if (status) params.set("status", status);
  return request(`/approvals?${params}`, "approvals", { signal });
}

export function decideApproval(id: number, decision: "approve" | "reject", comment: string): Promise<Approval> {
  return request(`/approvals/${id}/${decision}`, "approval decision", {
    method: "POST", body: JSON.stringify({ comment }),
  });
}

export function fetchExecutions(offset: number, signal?: AbortSignal): Promise<Execution[]> {
  return request(`/automation/executions?${new URLSearchParams({ limit: "100", offset: String(offset) })}`, "executions", { signal });
}

export function fetchAuditLogs(filters: AuditFilters, signal?: AbortSignal): Promise<AuditPage> {
  const params = new URLSearchParams({ page: String(filters.page), page_size: "20" });
  for (const key of ["event_type", "actor", "start", "end"] as const) {
    if (filters[key]) params.set(key, filters[key]);
  }
  return request(`/audit-logs?${params}`, "audit logs", { signal });
}
