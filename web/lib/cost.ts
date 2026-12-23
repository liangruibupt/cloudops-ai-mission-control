export type Amount = { currency: string; amount: string | number };
type Simulated = { simulated: true; label: string };
type Items<T> = Simulated & { items: T[] };

export type CostData = {
  overview: Simulated & { start_date: string; end_date: string; totals: Amount[] };
  providers: Items<Amount & { provider: string }>;
  groups: Items<Amount & { cloud_account_id: number; resource_group_id: number | null }>;
  trends: Items<Amount & { date: string }>;
  anomalies: Items<Amount & { date: string; baseline: number }>;
  idle: Items<{ resource_id: number; average_cpu_percent: number; days: number }>;
  recommendations: Items<{
    resource_id: number;
    evidence: string;
    estimated_savings: Amount;
    assumptions: string;
    confidence: "low" | "medium" | "high";
  }>;
};

export class CostApiError extends Error {
  constructor(public status: number) {
    super(`Could not load cost intelligence (${status})`);
  }
}

async function request<T>(path: string, signal?: AbortSignal): Promise<T> {
  const base = (process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8000").replace(/\/+$/, "");
  const token = process.env.NODE_ENV === "development" ? process.env.NEXT_PUBLIC_DEV_TOKEN : undefined;
  const response = await fetch(`${base}/api/v1/cost/${path}`, {
    signal,
    headers: token ? { Authorization: "Bearer " + token } : undefined,
  });
  if (!response.ok) throw new CostApiError(response.status);
  return response.json() as Promise<T>;
}

export async function fetchCost(signal?: AbortSignal): Promise<CostData> {
  const [overview, providers, groups, trends, anomalies, idle, recommendations] = await Promise.all([
    request<CostData["overview"]>("overview", signal),
    request<CostData["providers"]>("by-provider", signal),
    request<CostData["groups"]>("by-group", signal),
    request<CostData["trends"]>("trends", signal),
    request<CostData["anomalies"]>("anomalies", signal),
    request<CostData["idle"]>("idle-resources", signal),
    request<CostData["recommendations"]>("recommendations", signal),
  ]);
  return { overview, providers, groups, trends, anomalies, idle, recommendations };
}
