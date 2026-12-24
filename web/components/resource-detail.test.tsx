import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { ResourceDetail } from "./resource-detail";

const push = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));

const resource = {
  id: 1, name: "Server A", provider: "aws", cloud_account_id: 7,
  resource_type: "vm", region: "east", state: "running",
  tags: { team: "platform" }, last_synced_at: null,
};
const ok = (data: unknown) => ({ ok: true, json: async () => data });

function renderDetail() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  return render(<QueryClientProvider client={client}><ResourceDetail id="1" /></QueryClientProvider>);
}

function mockSections(relationships: unknown, activity: unknown) {
  vi.stubGlobal("fetch", vi.fn((url: string) => {
    if (url.endsWith("/relationships")) return Promise.resolve(relationships);
    if (url.endsWith("/activity")) return Promise.resolve(activity);
    return Promise.resolve(ok(resource));
  }));
}

describe("resource detail", () => {
  it("shows resource loading", () => {
    vi.stubGlobal("fetch", vi.fn(() => new Promise(() => {})));
    renderDetail();
    expect(screen.getByRole("status")).toHaveTextContent("Loading resource");
  });

  it("renders properties, tags, recent activity and linked relationships", async () => {
    mockSections(ok([{ relationship_type: "attached", resource: { ...resource, id: 2, name: "Disk B", resource_type: "ebs" } }]), ok([{
      id: 9, caller: "simulator", operation: "Start VM", timestamp: "2026-01-01T00:00:00Z", correlation_id: "event-test",
    }]));
    renderDetail();
    expect(await screen.findByRole("heading", { name: "Server A" })).toBeInTheDocument();
    expect(screen.getByText('"platform"')).toBeInTheDocument();
    expect(screen.getByText("Never")).toBeInTheDocument();
    expect(await screen.findByText("Start VM")).toBeInTheDocument();
    expect(screen.getByText(/Caller: simulator/)).toBeInTheDocument();
    expect(await screen.findByRole("link", { name: "Disk B" })).toHaveAttribute("href", "/resources/2");
    expect(screen.getByText(/attached →/)).toBeInTheDocument();
  });

  it("shows empty tags, activity and relationships", async () => {
    vi.stubGlobal("fetch", vi.fn((url: string) => Promise.resolve(ok(url.endsWith("/1") ? { ...resource, tags: {}, name: null } : []))));
    renderDetail();
    expect(await screen.findByText("No tags.")).toBeInTheDocument();
    expect(await screen.findByText("No recent activity.")).toBeInTheDocument();
    expect(await screen.findByText("No related resources.")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Resource 1" })).toBeInTheDocument();
  });

  it("shows independent section loading states", async () => {
    vi.stubGlobal("fetch", vi.fn((url: string) => url.endsWith("/1") ? Promise.resolve(ok(resource)) : new Promise(() => {})));
    renderDetail();
    expect(await screen.findByText("Loading recent activity...")).toBeInTheDocument();
    expect(screen.getByText("Loading relationships...")).toBeInTheDocument();
  });

  it.each([401, 403, 404, 503])("handles detail failure %s without fetching child views", async (status) => {
    const fetchMock = vi.fn().mockResolvedValue({ ok: false, status });
    vi.stubGlobal("fetch", fetchMock);
    renderDetail();
    expect(await screen.findByRole("alert")).toHaveTextContent(status === 401 ? "Session expired" : status === 403 ? "Permission denied" : `Could not load resource (${status})`);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole("heading", { name: "Relationships" })).not.toBeInTheDocument();
  });

  it.each([401, 403, 503])("handles independent section failure %s", async (status) => {
    mockSections({ ok: false, status }, { ok: false, status });
    renderDetail();
    const alerts = await screen.findAllByRole("alert");
    expect(alerts).toHaveLength(2);
    for (const alert of alerts) {
      expect(alert).toHaveTextContent(status === 401 ? "Session expired" : status === 403 ? "Permission denied" : "Could not load");
    }
  });

  it("retries a failed relationship view", async () => {
    let failed = true;
    vi.stubGlobal("fetch", vi.fn((url: string) => {
      if (url.endsWith("/1")) return Promise.resolve(ok(resource));
      if (url.endsWith("/relationships") && failed) return Promise.resolve({ ok: false, status: 503 });
      return Promise.resolve(ok([]));
    }));
    const user = userEvent.setup();
    renderDetail();
    const alert = await screen.findByRole("alert");
    failed = false;
    await user.click(within(alert).getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("No related resources.")).toBeInTheDocument();
  });

  it("runs an investigation for the resource and navigates to the incident", async () => {
    const fetchMock = vi.fn((url: string, init?: RequestInit) => {
      if (url.endsWith("/me")) return Promise.resolve(ok({ role: "operator" }));
      if (url.endsWith("/investigate")) return Promise.resolve(ok({ synthetic: true }));
      if (url.endsWith("/1") && !init?.method) return Promise.resolve(ok(resource));
      return Promise.resolve(ok([]));
    });
    vi.stubGlobal("fetch", fetchMock);
    const user = userEvent.setup();
    renderDetail();
    await user.type(await screen.findByLabelText("Incident ID"), "5");
    fireEvent.change(screen.getByLabelText("Investigation time (UTC)"), { target: { value: "2026-01-01T12:00" } });
    await user.click(screen.getByRole("button", { name: "Investigate" }));
    await vi.waitFor(() => expect(push).toHaveBeenCalledWith("/incidents/5"));
    const call = fetchMock.mock.calls.find(([url]) => url.endsWith("/investigate"));
    expect(call?.[0]).toContain("/incidents/5/investigate");
    expect(JSON.parse(String(call?.[1]?.body))).toEqual({ resource_id: 1, when: "2026-01-01T12:00:00.000Z" });
  });

  it("hides the investigation action for viewers", async () => {
    vi.stubGlobal("fetch", vi.fn((url: string) => Promise.resolve(ok(
      url.endsWith("/me") ? { role: "viewer" } : url.endsWith("/1") ? resource : [],
    ))));
    renderDetail();
    await screen.findByText("No related resources.");
    expect(screen.queryByRole("button", { name: "Investigate" })).not.toBeInTheDocument();
  });
});
