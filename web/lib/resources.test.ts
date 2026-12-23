import { afterEach, describe, expect, it, vi } from "vitest";
import { fetchResources, type ResourceFilters } from "./resources";

const filters: ResourceFilters = {
  q: "test", cloud: "aws", type: "vm", region: "east", status: "running",
  page: 2, page_size: 20, sort: "name",
};

describe("resource requests", () => {
  afterEach(() => vi.unstubAllEnvs());

  it("sends all configured parameters and the development token", async () => {
    vi.stubEnv("NODE_ENV", "development");
    vi.stubEnv("NEXT_PUBLIC_API_BASE_URL", "https://api.example.test/");
    vi.stubEnv("NEXT_PUBLIC_DEV_TOKEN", "test-token");
    const fetchMock = vi.fn().mockResolvedValue({ ok: true, json: async () => ({ items: [], total: 0, page: 2, page_size: 20 }) });
    vi.stubGlobal("fetch", fetchMock);
    await fetchResources(filters);
    const [url, options] = fetchMock.mock.calls[0];
    expect(new URL(url).pathname).toBe("/api/v1/resources");
    expect(Object.fromEntries(new URL(url).searchParams)).toEqual(Object.fromEntries(Object.entries(filters).map(([key, value]) => [key, String(value)])));
    expect(options.headers).toEqual({ Authorization: "Bearer " + "test-token" });
  });

  it("does not send the development token in production", async () => {
    vi.stubEnv("NODE_ENV", "production");
    vi.stubEnv("NEXT_PUBLIC_DEV_TOKEN", "test-token");
    const fetchMock = vi.fn().mockResolvedValue({ ok: true, json: async () => ({}) });
    vi.stubGlobal("fetch", fetchMock);
    await fetchResources(filters);
    expect(fetchMock.mock.calls[0][1].headers).toBeUndefined();
  });
});
