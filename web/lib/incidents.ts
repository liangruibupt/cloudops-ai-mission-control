import { ResourceApiError } from "@/lib/resources";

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
