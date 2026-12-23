import { afterEach, describe, expect, it, vi } from "vitest";
import { authFetch, authHeaders, clearToken, ExpiredSessionError, getToken, restoreToken, setToken, subscribeAuth, tokenExpiry } from "./auth";
import { fetchResources, type ResourceFilters } from "./resources";
import { fetchDashboardSummary } from "./dashboard";
import { fetchCost } from "./cost";
import { decideApproval } from "./governance";
import { fetchIncident, fetchIncidents, type IncidentFilters } from "./incidents";
import { investigationEventsUrl, listInvestigations } from "./investigations";

const resourceFilters: ResourceFilters = { q: "", cloud: "", type: "", region: "", status: "", sort: "id", page: 1, page_size: 20 };
const incidentFilters: IncidentFilters = { severity: "", status: "", resource_id: "", start: "", end: "", sort: "id", page: 1, page_size: 20 };
const requests = [
  () => fetchResources(resourceFilters),
  () => fetchDashboardSummary({ provider: "", type: "", region: "" }),
  () => fetchCost(),
  () => decideApproval(1, "approve", "ok"),
  () => fetchIncident("1"),
  () => fetchIncidents(incidentFilters),
  () => listInvestigations(),
];

afterEach(() => {
  clearToken();
  sessionStorage.clear();
  vi.useRealTimers();
});

describe("demo session", () => {
  it("uses the current token in every client and removes it when cleared", async () => {
    const fetchMock = vi.fn().mockResolvedValue({ ok: true, json: async () => ({}) });
    vi.stubGlobal("fetch", fetchMock);
    setToken("example token");
    for (const request of requests) await request();
    for (const [, options] of fetchMock.mock.calls) expect(options.headers.Authorization).toBe("Bearer " + "example token");
    expect(new URL(investigationEventsUrl(2)).searchParams.get("token")).toBe("example token");
    clearToken();
    fetchMock.mockClear();
    for (const request of requests) await request();
    for (const [, options] of fetchMock.mock.calls) expect(options.headers.Authorization).toBeUndefined();
    expect(new URL(investigationEventsUrl()).searchParams.has("token")).toBe(false);
  });

  it("maps 401 consistently without changing other errors", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: false, status: 401 }));
    for (const request of requests) await expect(request()).rejects.toBeInstanceOf(ExpiredSessionError);
  });

  it("clears a rejected session without clearing a newer session on a late 401", async () => {
    let respond!: (response: Response) => void;
    vi.stubGlobal("fetch", vi.fn().mockImplementation(() => new Promise<Response>((resolve) => { respond = resolve; })));
    setToken("first", true);
    const oldRequest = authFetch("/test");
    setToken("second", true);
    respond({ status: 401 } as Response);
    await oldRequest;
    expect(getToken()).toBe("second");
    const currentRequest = authFetch("/test");
    respond({ status: 401 } as Response);
    await currentRequest;
    expect(getToken()).toBeNull();
    expect(sessionStorage.length).toBe(0);
  });

  it("only persists when requested and notifies and aborts on changes", async () => {
    const listener = vi.fn();
    const unsubscribe = subscribeAuth(listener);
    const fetchMock = vi.fn().mockResolvedValue({ ok: true });
    vi.stubGlobal("fetch", fetchMock);
    setToken("first");
    expect(sessionStorage.length).toBe(0);
    await authFetch("/test");
    const signal = fetchMock.mock.calls[0][1].signal as AbortSignal;
    setToken("second", true);
    expect(signal.aborted).toBe(true);
    expect(sessionStorage.length).toBe(1);
    restoreToken();
    expect(getToken()).toBe("second");
    clearToken();
    expect(authHeaders()).toEqual({});
    expect(sessionStorage.length).toBe(0);
    expect(listener).toHaveBeenCalledTimes(4);
    unsubscribe();
  });

  it("reads expiry without trusting malformed tokens and clears expired sessions", () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2025-01-01T00:00:00Z"));
    const exp = Date.now() / 1000 + 10;
    const value = `header.${btoa(JSON.stringify({ exp }))}.signature`;
    const devToken = `1.${exp}.${"a".repeat(64)}`;
    expect(tokenExpiry(value)).toBe(exp * 1000);
    expect(tokenExpiry(devToken)).toBe(exp * 1000);
    expect(tokenExpiry("not-a-jwt")).toBeNull();
    setToken(devToken, true);
    vi.advanceTimersByTime(10000);
    expect(getToken()).toBeNull();
    expect(sessionStorage.length).toBe(0);
    setToken(value);
    expect(getToken()).toBeNull();
  });
});
