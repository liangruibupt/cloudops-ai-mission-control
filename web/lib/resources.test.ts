import { afterEach, describe, expect, it, vi } from "vitest";
import { fetchResources, readResourceFilters, resourceFilterParams, type ResourceFilters } from "./resources";

const filters: ResourceFilters = {
  q: "test", cloud: "aws", type: "vm", region: "east", status: "running",
  page: 2, page_size: 20, sort: "name", tag: ["team:platform", "env:test"],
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
    expect(new URL(url).searchParams.toString()).toBe(resourceFilterParams(filters).toString());
    expect(new URL(url).searchParams.getAll("tag")).toEqual(filters.tag);
    expect(options.headers).toEqual({ Authorization: "Bearer " + "test-token" });
  });

  it("round trips all filters and normalizes invalid pagination and sort", () => {
    expect(readResourceFilters(resourceFilterParams(filters))).toEqual(filters);
    expect(readResourceFilters(new URLSearchParams("page=-1&page_size=101&sort=unknown&cloud=unknown"))).toMatchObject({
      page: 1, page_size: 20, sort: "id", cloud: "",
    });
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
