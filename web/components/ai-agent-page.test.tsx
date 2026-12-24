import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { InvestigationDetail } from "@/lib/investigations";
import { AiAgentPage } from "./ai-agent-page";

class MockEventSource {
  static instances: MockEventSource[] = [];
  listeners: Record<string, () => void> = {};
  onerror = null;
  close = vi.fn();
  constructor() { MockEventSource.instances.push(this); }
  addEventListener(name: string, callback: () => void) { this.listeners[name] = callback; }
}

const initial = {
  id: 7, question: "Why did the VM stop?", incident_id: null, status: "running", progress: 20,
  provider: "mock", is_mock: true, error: null, cancel_requested: false, result: null, steps: [],
};
const completed = {
  ...initial, status: "completed", progress: 100,
  steps: [{ id: 11, sequence: 1, kind: "tool_call", tool_name: "query_activity_logs", arguments: {}, result_summary: "VM stopped", cited_evidence_ids: ["activity:2"] }],
  result: { timeline: [], observations: [{ text: "VM stopped", evidence_ids: ["activity:2"] }], hypotheses: [], root_cause_hypothesis: null, confidence: "low", missing_evidence: [], next_steps: ["Restart the VM"] },
};
const ok = (data: unknown) => ({ ok: true, json: async () => data });

function renderPage() {
  return render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><AiAgentPage /></QueryClientProvider>);
}

describe("AI Agent page", () => {
  beforeEach(() => {
    MockEventSource.instances = [];
    vi.stubGlobal("EventSource", MockEventSource);
  });

  it("submits a question and displays streamed progress, evidence, results and approval guidance", async () => {
    let detail: InvestigationDetail = initial;
    const fetchMock = vi.fn((url: string, init?: RequestInit) => {
      if (url.endsWith("/me")) return Promise.resolve(ok({ role: "operator" }));
      if (init?.method === "POST") return Promise.resolve(ok(initial));
      if (url.endsWith("/7")) return Promise.resolve(ok(detail));
      return Promise.resolve(ok([]));
    });
    vi.stubGlobal("fetch", fetchMock);
    const user = userEvent.setup();
    renderPage();
    expect(await screen.findByText("No investigations yet.")).toBeInTheDocument();
    const question = await screen.findByLabelText("Ask a question");
    await user.type(question, "Why did the VM stop?");
    await user.tab();
    await user.keyboard("{Enter}");
    expect(await screen.findByText("Status: running · Progress: 20%")).toHaveAttribute("aria-live", "polite");
    expect(JSON.parse(String(fetchMock.mock.calls.find(([, init]) => init?.method === "POST")?.[1]?.body))).toEqual({ question: "Why did the VM stop?" });
    await waitFor(() => expect(MockEventSource.instances.length).toBeGreaterThan(0));
    detail = completed;
    act(() => MockEventSource.instances.at(-1)?.listeners.step());
    expect(await screen.findByText("Status: completed · Progress: 100%")).toBeInTheDocument();
    expect(screen.getByText(/query_activity_logs/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "activity:2" })).toHaveAttribute("href", expect.stringContaining("-step-11"));
    expect(screen.getByText("Restart the VM")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "approval workflow" })).toHaveAttribute("href", "/approvals");
    expect(fetchMock.mock.calls.filter(([, init]) => init?.method === "POST")).toHaveLength(1);
  });

  it("rejects whitespace-only questions without submitting", async () => {
    const fetchMock = vi.fn((url: string) => Promise.resolve(ok(url.endsWith("/me") ? { role: "operator" } : [])));
    vi.stubGlobal("fetch", fetchMock);
    const user = userEvent.setup();
    renderPage();
    await user.type(await screen.findByLabelText("Ask a question"), "   ");
    await user.click(screen.getByRole("button", { name: "Start investigation" }));
    expect(screen.getByRole("alert")).toHaveTextContent("Enter a question");
    expect(fetchMock.mock.calls).toHaveLength(2);
  });

  it.each([
    [401, "Session expired. Enter a new token."],
    [403, "Permission denied."],
    [422, "Invalid investigation request."],
    [429, "Too many requests."],
    [503, "Could not load investigations (503)"],
  ])("shows a meaningful submission error for %s", async (status, expected) => {
    vi.stubGlobal("fetch", vi.fn((url: string, init?: RequestInit) => Promise.resolve(
      init?.method === "POST" ? { ok: false, status } : ok(url.endsWith("/me") ? { role: "operator" } : []),
    )));
    const user = userEvent.setup();
    renderPage();
    await user.type(await screen.findByLabelText("Ask a question"), "Why did it stop?");
    await user.click(screen.getByRole("button", { name: "Start investigation" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(expected);
  });
});
