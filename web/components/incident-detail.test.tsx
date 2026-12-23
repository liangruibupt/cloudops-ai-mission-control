import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { IncidentDetail } from "./incident-detail";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));
vi.mock("./investigation-panel", () => ({ InvestigationPanel: ({ incidentId }: { incidentId: number }) => <div>AI panel for incident {incidentId}</div> }));

const detail = {
  id: 1, severity: "high", status: "open", detected_at: "2026-01-01T12:00:00Z",
  summary: "VM deallocated", synthetic: true, resource_ids: [2],
  timeline: [
    { timestamp: "2026-01-01T12:02:00Z", kind: "metric", source_id: 2, description: "CPU after" },
    { timestamp: "2026-01-01T12:00:00Z", kind: "observation", source_id: 1, description: "Deallocate" },
  ],
  related_events: [{ id: 1, operation: "Deallocate", caller: "operator", correlation_id: "corr-test", timestamp: "2026-01-01T12:00:00Z" }],
  evidence: [{ id: 1, kind: "observation", description: "Deallocate", activity_event_id: 1, metric_sample_id: null }],
  root_cause_hypothesis: "A request may have contributed", hypothesis_confidence: "medium",
  recommended_remediation: "Verify authorization", notes: [
    { id: 1, author: "investigation-engine", timestamp: "2026-01-01T12:00:00Z", text: JSON.stringify({ missing_evidence: ["Missing metrics"], next_steps: ["Verify authorization"] }) },
  ],
};
const ok = (data: unknown) => ({ ok: true, json: async () => data });
function renderDetail() {
  return render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><IncidentDetail id="1" /></QueryClientProvider>);
}

describe("incident workspace", () => {
  it("renders evidence separately from an unconfirmed hypothesis and shows engine details", async () => {
    vi.stubGlobal("fetch", vi.fn((url: string) => Promise.resolve(ok(url.endsWith("/me") ? { role: "operator" } : detail))));
    renderDetail();
    expect(await screen.findByText("VM deallocated")).toBeInTheDocument();
    expect(screen.getByText("AI panel for incident 1")).toBeInTheDocument();
    expect(screen.getByText("Synthetic")).toBeInTheDocument();
    const timeline = screen.getByRole("region", { name: "Timeline" });
    expect(within(timeline).getAllByRole("listitem")[0]).toHaveTextContent("Deallocate");
    expect(screen.getByText(/Caller: operator/)).toBeInTheDocument();
    expect(screen.getByText(/Correlation ID: corr-test/)).toBeInTheDocument();
    expect(within(screen.getByRole("region", { name: "Evidence" })).getByText("Deallocate")).toBeInTheDocument();
    expect(within(screen.getByRole("region", { name: "Hypothesis (unconfirmed)" })).getByText("A request may have contributed")).toBeInTheDocument();
    expect(screen.getByText("Missing metrics")).toBeInTheDocument();
    expect(screen.getByText(/started.*succeeded/i)).toBeInTheDocument();
    expect(screen.getAllByText("Verify authorization").length).toBeGreaterThan(0);
    expect(await screen.findByLabelText("Add note")).toBeInTheDocument();
  });

  it("hides write controls for viewers", async () => {
    vi.stubGlobal("fetch", vi.fn((url: string) => Promise.resolve(ok(url.endsWith("/me") ? { role: "viewer" } : detail))));
    renderDetail();
    await screen.findByText("VM deallocated");
    expect(screen.queryByLabelText("Add note")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Investigate" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Change status" })).not.toBeInTheDocument();
  });

  it("shows loading and empty sections", async () => {
    vi.stubGlobal("fetch", vi.fn(() => new Promise(() => {})));
    const view = renderDetail();
    expect(screen.getByText("Loading incident...")).toBeInTheDocument();
    view.unmount();
    vi.stubGlobal("fetch", vi.fn((url: string) => Promise.resolve(ok(url.endsWith("/me") ? { role: "viewer" } : { ...detail, timeline: [], related_events: [], evidence: [], notes: [], root_cause_hypothesis: null, hypothesis_confidence: null, recommended_remediation: null }))));
    renderDetail();
    expect(await screen.findByText("No timeline entries.")).toBeInTheDocument();
    expect(screen.getByText("No evidence.")).toBeInTheDocument();
    expect(screen.getByText("No investigation results available.")).toBeInTheDocument();
  });

  it.each([403, 503])("shows error state for %s", async (status) => {
    vi.stubGlobal("fetch", vi.fn((url: string) => Promise.resolve(url.endsWith("/me") ? ok({ role: "viewer" }) : { ok: false, status })));
    renderDetail();
    expect(await screen.findByRole("alert")).toHaveTextContent(status === 403 ? "Permission denied" : "Could not load incident (503)");
  });

  it("runs an investigation and updates status and notes", async () => {
    const fetchMock = vi.fn((url: string, init?: RequestInit) => {
      if (url.endsWith("/me")) return Promise.resolve(ok({ role: "operator" }));
      if (init?.method === "POST" && url.endsWith("/investigate")) return Promise.resolve(ok({ ...detail, missing_evidence: ["Missing caller"], next_steps: ["Review logs"], confidence: "low" }));
      return Promise.resolve(ok(detail));
    });
    vi.stubGlobal("fetch", fetchMock);
    const user = userEvent.setup();
    renderDetail();
    await screen.findByLabelText("Add note");
    fireEvent.change(screen.getByLabelText("Investigation time (UTC)"), { target: { value: "2026-01-01T12:00" } });
    await user.click(screen.getByRole("button", { name: "Investigate" }));
    expect(await screen.findByText("Missing caller")).toBeInTheDocument();
    expect(fetchMock.mock.calls.some(([url, init]) => url.endsWith("/investigate") && JSON.parse(String(init?.body)).resource_id === 2)).toBe(true);
    await user.type(screen.getByLabelText("Add note"), "Review this");
    await user.click(screen.getByRole("button", { name: "Save note" }));
    await user.clear(screen.getByLabelText("Status"));
    await user.type(screen.getByLabelText("Status"), "resolved");
    await user.click(screen.getByRole("button", { name: "Change status" }));
    expect(fetchMock.mock.calls.some(([url, init]) => url.endsWith("/notes") && init?.method === "POST")).toBe(true);
    expect(fetchMock.mock.calls.some(([url, init]) => url.endsWith("/status") && init?.method === "PATCH")).toBe(true);
  });
});
