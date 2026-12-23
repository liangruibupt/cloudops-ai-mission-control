import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { InvestigationPanel } from "./investigation-panel";

class MockEventSource {
  static instances: MockEventSource[] = [];
  listeners: Record<string, ((event: MessageEvent) => void)[]> = {};
  onerror: (() => void) | null = null;
  close = vi.fn();
  constructor(public url: string) { MockEventSource.instances.push(this); }
  addEventListener(name: string, callback: (event: MessageEvent) => void) {
    (this.listeners[name] ||= []).push(callback);
  }
  emit(name: string, data: unknown) {
    this.listeners[name]?.forEach((callback) => callback({ data: JSON.stringify(data) } as MessageEvent));
  }
}

const initial = {
  id: 7, question: "Why did it stop?", incident_id: 3, status: "running", progress: 20,
  provider: "mock", is_mock: true, error: null, cancel_requested: false, result: null, steps: [],
};
const ok = (data: unknown) => ({ ok: true, json: async () => data });
function renderPanel(incidentId?: number) {
  return render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><InvestigationPanel incidentId={incidentId} /></QueryClientProvider>);
}

describe("AI investigation panel", () => {
  beforeEach(() => {
    MockEventSource.instances = [];
    vi.stubGlobal("EventSource", MockEventSource);
  });

  it("shows loading, empty and viewer permission states", async () => {
    vi.stubGlobal("fetch", vi.fn(() => new Promise(() => {})));
    const view = renderPanel();
    expect(screen.getByText("Loading investigations...")).toBeInTheDocument();
    view.unmount();
    vi.stubGlobal("fetch", vi.fn((url: string) => Promise.resolve(ok(url.endsWith("/me") ? { role: "viewer" } : []))));
    renderPanel();
    expect(await screen.findByText("No investigations yet.")).toBeInTheDocument();
    expect(await screen.findByText(/Viewers cannot start/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Start investigation" })).not.toBeInTheDocument();
  });

  it.each([[403, "Permission denied."], [503, "Could not load investigations"]])("shows error %s with a retry", async (status, text) => {
    vi.stubGlobal("fetch", vi.fn((url: string) => Promise.resolve(url.endsWith("/me") ? ok({ role: "operator" }) : { ok: false, status })));
    renderPanel();
    expect(await screen.findByText(new RegExp(text))).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Retry" })).toBeInTheDocument();
  });

  it("starts an incident investigation, renders streamed evidence and cancels", async () => {
    let detail: unknown = initial;
    const fetchMock = vi.fn((url: string, init?: RequestInit) => {
      if (url.endsWith("/me")) return Promise.resolve(ok({ role: "operator" }));
      if (url.endsWith("/cancel")) return Promise.resolve(ok({ ...initial, cancel_requested: true }));
      if (init?.method === "POST") return Promise.resolve(ok(initial));
      if (url.endsWith("/7")) return Promise.resolve(ok(detail));
      return Promise.resolve(ok([]));
    });
    vi.stubGlobal("fetch", fetchMock);
    const user = userEvent.setup();
    renderPanel(3);
    await user.type(await screen.findByLabelText("Ask a question"), "Why did it stop?");
    await user.click(screen.getByRole("button", { name: "Start investigation" }));
    expect(await screen.findByText(/Mock AI provider/)).toBeInTheDocument();
    expect(JSON.parse(String(fetchMock.mock.calls.find(([, init]) => init?.method === "POST")?.[1]?.body))).toEqual({ question: "Why did it stop?", incident_id: 3 });
    await waitFor(() => expect(MockEventSource.instances.length).toBeGreaterThan(0));
    detail = {
      ...initial, status: "completed", progress: 100,
      steps: [{ id: 11, sequence: 1, kind: "tool_call", tool_name: "query_activity_logs", arguments: {}, result_summary: "Evidence result", cited_evidence_ids: ["activity:2"] }],
      result: { timeline: [], observations: [{ text: "VM stopped", evidence_ids: ["activity:2"] }], hypotheses: [{ text: "A request may be responsible", evidence_ids: ["activity:2"] }], root_cause_hypothesis: null, confidence: "low", missing_evidence: ["Missing caller"], next_steps: ["Check logs"] },
    };
    act(() => MockEventSource.instances.at(-1)?.emit("step", { sequence: 1 }));
    expect(await screen.findByText(/query_activity_logs/)).toBeInTheDocument();
    expect(screen.getByText("VM stopped")).toBeInTheDocument();
    expect(screen.getByText("A request may be responsible")).toBeInTheDocument();
    expect(screen.getByText("Missing caller")).toBeInTheDocument();
    expect(screen.getByText("Check logs")).toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: "activity:2" })[0]).toHaveAttribute("href", expect.stringContaining("-step-11"));
    expect(screen.getByText("Confidence: low")).toBeInTheDocument();
  });

  it("cancels a running investigation", async () => {
    const fetchMock = vi.fn((url: string) => Promise.resolve(ok(url.endsWith("/me") ? { role: "operator" } : url.endsWith("/cancel") ? initial : url.endsWith("/7") ? initial : [initial])));
    vi.stubGlobal("fetch", fetchMock);
    const user = userEvent.setup();
    renderPanel();
    await user.click(await screen.findByRole("button", { name: /Why did it stop/ }));
    await user.click(await screen.findByRole("button", { name: "Cancel investigation" }));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledWith(expect.stringMatching(/\/7\/cancel$/), expect.objectContaining({ method: "POST" })));
    expect(within(screen.getByText("Live steps and tool calls").parentElement!).getByText("No steps yet.")).toBeInTheDocument();
    act(() => MockEventSource.instances.at(-1)?.onerror?.());
    expect(screen.getByText(/Live updates disconnected/)).toBeInTheDocument();
  });
});
