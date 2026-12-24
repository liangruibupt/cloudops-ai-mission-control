import { afterEach, describe, expect, it, vi } from "vitest";
import { CostApiError, fetchCost } from "./cost";
import { clearToken, setToken } from "./auth";

describe("cost requests", () => {
  afterEach(clearToken);

  it("uses the configured API base, session auth and abort signal for every endpoint", async () => {
    vi.stubEnv("NEXT_PUBLIC_API_BASE_URL", "https://api.example.test/");
    setToken("test-token");
    const fetchMock = vi.fn().mockResolvedValue({ ok: true, json: async () => ({ items: [] }) });
    vi.stubGlobal("fetch", fetchMock);
    const controller = new AbortController();
    await fetchCost(controller.signal);
    expect(fetchMock).toHaveBeenCalledTimes(7);
    for (const [url, options] of fetchMock.mock.calls) {
      expect(url).toMatch(/^https:\/\/api\.example\.test\/api\/v1\/cost\//);
      expect(options.headers).toEqual({ Authorization: "Bearer " + "test-token" });
      expect(options.signal.aborted).toBe(false);
    }
    controller.abort();
    for (const [, options] of fetchMock.mock.calls) expect(options.signal.aborted).toBe(true);
  });

  it("does not send a cleared token", async () => {
    setToken("test-token");
    clearToken();
    const fetchMock = vi.fn().mockResolvedValue({ ok: true, json: async () => ({ items: [] }) });
    vi.stubGlobal("fetch", fetchMock);
    await fetchCost();
    for (const [, options] of fetchMock.mock.calls) expect(options.headers).toEqual({});
  });

  it("preserves HTTP status codes for permission and error states", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: false, status: 403 }));
    await expect(fetchCost()).rejects.toEqual(new CostApiError(403));
  });
});
