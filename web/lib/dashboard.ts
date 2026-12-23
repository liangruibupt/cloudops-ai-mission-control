import { ResourceApiError } from "@/lib/resources";

export type DashboardFilters = { provider: string; type: string; region: string };
export type DashboardSummary = {
  total_resources: number;
  running_vms: number;
  stopped_vms: number;
  active_incidents: number;
  critical_alerts: number;
  estimated_monthly_spend: { by_currency: Record<string, string | number>; simulated: boolean };
  distribution_by_provider: Record<string, number>;
  health_score: number;
};
export type DashboardTimeSeries = {
  range: string;
  points: { timestamp: string; metric_name: string; average: number; sample_count: number }[];
};

async function request<T>(endpoint: string, filters: DashboardFilters, signal?: AbortSignal, range?: string): Promise<T> {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(filters)) {
    if (value.trim()) params.set(key, value.trim());
  }
  if (range) params.set("range", range);
  const base = (process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8000").replace(/\/+$/, "");
  const token = process.env.NODE_ENV === "development" ? process.env.NEXT_PUBLIC_DEV_TOKEN : undefined;
  const response = await fetch(`${base}/api/v1/dashboard/${endpoint}?${params}`, {
    signal,
    headers: token ? { Authorization: "Bearer " + token } : undefined,
  });
  if (!response.ok) throw new ResourceApiError(response.status, `dashboard ${endpoint}`);
  return response.json() as Promise<T>;
}

export function fetchDashboardSummary(filters: DashboardFilters, signal?: AbortSignal) {
  return request<DashboardSummary>("summary", filters, signal);
}

export function fetchDashboardTimeSeries(filters: DashboardFilters, range: string, signal?: AbortSignal) {
  return request<DashboardTimeSeries>("timeseries", filters, signal, range);
}

export function explorerHref(filters: DashboardFilters, provider = filters.provider) {
  const params = new URLSearchParams();
  if (provider) params.set("cloud", provider);
  if (filters.type.trim()) params.set("type", filters.type.trim());
  if (filters.region.trim()) params.set("region", filters.region.trim());
  const query = params.toString();
  return `/resources${query ? `?${query}` : ""}`;
}
