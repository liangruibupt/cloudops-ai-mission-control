export type Resource = {
  id: string | number;
  name: string | null;
  cloud: string;
  type: string;
  region: string;
  status: string;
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
  page: number;
  page_size: number;
};

export async function fetchResources(filters: ResourceFilters, signal?: AbortSignal): Promise<ResourcePage> {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(filters)) {
    if (value !== "") params.set(key, String(value));
  }
  const base = (process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8000").replace(/\/+$/, "");
  const token = process.env.NODE_ENV === "development" ? process.env.NEXT_PUBLIC_DEV_TOKEN : undefined;
  const response = await fetch(`${base}/api/v1/resources?${params}`, {
    signal,
    headers: token ? { Authorization: "Bearer " + token } : undefined,
  });
  if (!response.ok) throw new Error(`Could not load resources (${response.status})`);
  return response.json() as Promise<ResourcePage>;
}
