export type Resource = {
  id: string | number;
  name: string | null;
  provider: string;
  cloud_account_id: number;
  resource_type: string;
  region: string;
  state: string;
  tags: Record<string, unknown>;
  last_synced_at: string | null;
};

export type ResourcePage = {
  items: Resource[];
  total: number;
  page: number;
  page_size: number;
};

export type ResourceFilters = {
  q: string;
  cloud: string;
  type: string;
  region: string;
  status: string;
  sort: string;
  tag?: string[];
  page: number;
  page_size: number;
};

const sortFields = ["id", "name", "provider", "cloud_account_id", "region", "resource_type", "state", "last_synced_at"];

export function readResourceFilters(params: URLSearchParams): ResourceFilters & { tag: string[] } {
  function integer(key: string, fallback: number, max: number) {
    const value = Number(params.get(key));
    return Number.isInteger(value) && value >= 1 && value <= max ? value : fallback;
  }
  const sort = params.get("sort") || "id";
  return {
    q: params.get("q") || "",
    cloud: ["aws", "azure"].includes(params.get("cloud") || "") ? params.get("cloud")! : "",
    type: params.get("type") || "",
    region: params.get("region") || "",
    status: params.get("status") || "",
    tag: params.getAll("tag"),
    sort: sortFields.includes(sort.replace(/^-/, "")) ? sort : "id",
    page: integer("page", 1, 2147483647),
    page_size: integer("page_size", 20, 100),
  };
}

export function resourceFilterParams(filters: ResourceFilters): URLSearchParams {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(filters)) {
    if (key === "tag") {
      filters.tag?.forEach((tag) => params.append("tag", tag));
    } else if (value !== "") params.set(key, String(value));
  }
  return params;
}

export class ResourceApiError extends Error {
  constructor(public status: number, subject: string) {
    super(`Could not load ${subject} (${status})`);
  }
}

async function request<T>(path: string, subject: string, signal?: AbortSignal): Promise<T> {
  const base = (process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8000").replace(/\/+$/, "");
  const token = process.env.NODE_ENV === "development" ? process.env.NEXT_PUBLIC_DEV_TOKEN : undefined;
  const response = await fetch(`${base}/api/v1/resources${path}`, {
    signal,
    headers: token ? { Authorization: "Bearer " + token } : undefined,
  });
  if (!response.ok) throw new ResourceApiError(response.status, subject);
  return response.json() as Promise<T>;
}

export function fetchResources(filters: ResourceFilters, signal?: AbortSignal): Promise<ResourcePage> {
  return request(`?${resourceFilterParams(filters)}`, "resources", signal);
}

export type ResourceRelationship = { relationship_type: string; resource: Resource };
export type ResourceActivity = {
  id: number;
  caller: string;
  operation: string;
  timestamp: string;
  correlation_id: string;
};

export function fetchResource(id: string, signal?: AbortSignal): Promise<Resource> {
  return request(`/${encodeURIComponent(id)}`, "resource", signal);
}

export function fetchRelationships(id: string, signal?: AbortSignal): Promise<ResourceRelationship[]> {
  return request(`/${encodeURIComponent(id)}/relationships`, "relationships", signal);
}

export function fetchActivity(id: string, signal?: AbortSignal): Promise<ResourceActivity[]> {
  return request(`/${encodeURIComponent(id)}/activity`, "recent activity", signal);
}
