import { describe, expect, it, vi } from "vitest";
import { CostApiError, fetchCost } from "./cost";

describe("cost requests", () => {
  it("uses the configured API base, development auth and abort signal for every endpoint", async () => {
    vi.stubEnv("NODE_ENV", "development");
    vi.stubEnv("NEXT_PUBLIC_API_BASE_URL", "https://api.example.test/");
    vi.stubEnv("NEXT_PUBLIC_DEV_TOKEN", "test-token");
    const fetchMock = vi.fn().mockResolvedValue({ ok: true, json: async () => ({ items: [] }) });
    vi.stubGlobal("fetch", fetchMock);
    const controller = new AbortController();
    await fetchCost(controller.signal);
    expect(fetchMock).toHaveBeenCalledTimes(7);
    for (const [url, options] of fetchMock.mock.calls) {
      expect(url).toMatch(/^https:\/\/api\.example\.test\/api\/v1\/cost\//);
      expect(options).toEqual({ signal: controller.signal, headers: { Authorization: "Bearer " + "test-token" } });
    }
  });

  it("never sends the development token in production", async () => {
    vi.stubEnv("NODE_ENV", "production");
    vi.stubEnv("NEXT_PUBLIC_DEV_TOKEN", "test-token");
    const fetchMock = vi.fn().mockResolvedValue({ ok: true, json: async () => ({ items: [] }) });
    vi.stubGlobal("fetch", fetchMock);
    await fetchCost();
    for (const [, options] of fetchMock.mock.calls) expect(options.headers).toBeUndefined();
  });

  it("preserves HTTP status codes for permission and error states", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: false, status: 403 }));
    await expect(fetchCost()).rejects.toEqual(new CostApiError(403));
  });
});
