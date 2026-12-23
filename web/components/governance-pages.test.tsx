import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { ApprovalsPage } from "./approvals-page";
import { AutomationPage } from "./automation-page";
import { AuditLogsPage } from "./audit-logs-page";

const approval = {
  id: 7, requester_user_id: 3, operation: "add_tag", status: "pending",
  expires_at: "2027-01-01T00:00:00Z", decision_comment: null,
  change_preview: { target: { id: 42, name: "test" }, operation: "add_tag", change: { before: { team: "old" }, after: { team: "new" } } },
};
const execution = {
  id: 9, approval_request_id: 7, attempt: 2, status: "failed", started_at: "2026-01-01",
  finished_at: "2026-01-02", error: "Example failure", result: null,
  compensation_status: "succeeded", compensation_result: { restored: true },
};
const audit = {
  id: 1, actor_user_id: 3, event_type: "approval.decision", action: "approved",
  resource_type: "approval_request", resource_id: "7", outcome: "success",
  details: { comment: "Reviewed" }, ip: null, created_at: "2026-01-01",
};

function renderPage(page: React.ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  return render(<QueryClientProvider client={client}>{page}</QueryClientProvider>);
}

function ok(data: unknown) {
  return { ok: true, json: async () => data };
}

function mockApprovals(data: unknown, role = "admin") {
  return vi.fn((url: string, options?: RequestInit) => {
    if (url.includes("/api/v1/me")) return Promise.resolve(ok({ role }));
    if (options?.method === "POST") return Promise.resolve(ok({ ...approval, status: "approved" }));
    return Promise.resolve(ok(data));
  });
}

describe("approvals inbox", () => {
  it("shows loading", () => {
    vi.stubGlobal("fetch", vi.fn(() => new Promise(() => {})));
    renderPage(<ApprovalsPage />);
    expect(screen.getByRole("status")).toHaveTextContent("Loading approvals");
  });

  it("shows the exact preview and filters by status", async () => {
    const fetchMock = mockApprovals([approval]);
    vi.stubGlobal("fetch", fetchMock);
    const user = userEvent.setup();
    renderPage(<ApprovalsPage />);
    await user.click(await screen.findByRole("button", { name: /Approval 7:/ }));
    expect(screen.getByText(/Requester: 3/)).toHaveTextContent("2027-01-01");
    const preview = screen.getByText(/"target"/);
    expect(preview).toHaveTextContent('"before"');
    expect(preview).toHaveTextContent('"after"');
    expect(preview).toHaveTextContent('"old"');
    expect(preview).toHaveTextContent('"new"');
    await user.selectOptions(screen.getByLabelText("Status"), "pending");
    await waitFor(() => expect(fetchMock.mock.calls.some(([url]) => url.includes("status=pending"))).toBe(true));
  });

  it.each(["approve", "reject"] as const)("%s sends a comment to the decision API and refreshes", async (action) => {
    const fetchMock = mockApprovals([approval]);
    vi.stubGlobal("fetch", fetchMock);
    const user = userEvent.setup();
    renderPage(<ApprovalsPage />);
    await user.click(await screen.findByRole("button", { name: /Approval 7:/ }));
    const button = await screen.findByRole("button", { name: new RegExp(`^${action}$`, "i") });
    expect(button).toBeDisabled();
    await user.type(screen.getByLabelText("Decision comment"), "  Reviewed  ");
    await user.click(button);
    await waitFor(() => expect(fetchMock.mock.calls.some(([url, options]) =>
      url.endsWith(`/api/approvals/7/${action}`) && options?.method === "POST" && options.body === JSON.stringify({ comment: "Reviewed" }),
    )).toBe(true));
    await waitFor(() => expect(fetchMock.mock.calls.filter(([url, options]) => url.includes("/api/approvals?") && !options?.method).length).toBeGreaterThan(1));
  });

  it("hides decision actions from non-admins", async () => {
    vi.stubGlobal("fetch", mockApprovals([approval], "operator"));
    const user = userEvent.setup();
    renderPage(<ApprovalsPage />);
    await user.click(await screen.findByRole("button", { name: /Approval 7:/ }));
    await waitFor(() => expect(screen.getByText("Exact change preview")).toBeInTheDocument());
    expect(screen.queryByRole("button", { name: "Approve" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Reject" })).not.toBeInTheDocument();
  });

  it("shows empty", async () => {
    vi.stubGlobal("fetch", mockApprovals([]));
    renderPage(<ApprovalsPage />);
    expect(await screen.findByText("No approvals found.")).toBeInTheDocument();
  });

  it.each([403, 503])("shows the %s error", async (status) => {
    vi.stubGlobal("fetch", vi.fn((url: string) => Promise.resolve(url.includes("/api/v1/me") ? ok({ role: "admin" }) : { ok: false, status })));
    renderPage(<ApprovalsPage />);
    expect(await screen.findByRole("alert")).toHaveTextContent(status === 403 ? "Permission denied" : "Could not load approvals (503)");
  });

  it("shows permission denied when a decision is refused", async () => {
    vi.stubGlobal("fetch", vi.fn((url: string, options?: RequestInit) => Promise.resolve(
      url.includes("/api/v1/me") ? ok({ role: "admin" }) : options?.method === "POST" ? { ok: false, status: 403 } : ok([approval]),
    )));
    const user = userEvent.setup();
    renderPage(<ApprovalsPage />);
    await user.click(await screen.findByRole("button", { name: /Approval 7:/ }));
    await user.type(screen.getByLabelText("Decision comment"), "Reviewed");
    await user.click(await screen.findByRole("button", { name: "Approve" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Permission denied");
  });
});

describe("automation executions", () => {
  it("shows loading", () => {
    vi.stubGlobal("fetch", vi.fn(() => new Promise(() => {})));
    renderPage(<AutomationPage />);
    expect(screen.getByRole("status")).toHaveTextContent("Loading executions");
  });

  it("shows history, attempts, errors and compensation", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(ok([execution])));
    renderPage(<AutomationPage />);
    expect(await screen.findByText("Execution 9 · failed")).toBeInTheDocument();
    expect(screen.getByText(/Attempt: 2/)).toBeInTheDocument();
    expect(screen.getByText("Error: Example failure")).toBeInTheDocument();
    expect(screen.getByText("Compensation status: succeeded")).toBeInTheDocument();
    expect(screen.getByText(/"restored": true/)).toBeInTheDocument();
  });

  it("shows empty", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(ok([])));
    renderPage(<AutomationPage />);
    expect(await screen.findByText("No executions found.")).toBeInTheDocument();
  });

  it.each([403, 503])("shows the %s error", async (status) => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: false, status }));
    renderPage(<AutomationPage />);
    expect(await screen.findByRole("alert")).toHaveTextContent(status === 403 ? "Permission denied" : "Could not load executions (503)");
  });
});

describe("audit logs", () => {
  it("shows loading", () => {
    vi.stubGlobal("fetch", vi.fn(() => new Promise(() => {})));
    renderPage(<AuditLogsPage />);
    expect(screen.getByRole("status")).toHaveTextContent("Loading audit logs");
  });

  it("shows entries, applies filters and paginates", async () => {
    const fetchMock = vi.fn().mockResolvedValue(ok({ items: [audit], total: 21, page: 1, page_size: 20 }));
    vi.stubGlobal("fetch", fetchMock);
    const user = userEvent.setup();
    renderPage(<AuditLogsPage />);
    expect(await screen.findByText("approval.decision · success")).toBeInTheDocument();
    expect(screen.getByText(/"comment": "Reviewed"/)).toBeInTheDocument();
    await user.type(screen.getByLabelText("Event type"), "approval.decision");
    await user.type(screen.getByLabelText("Actor ID"), "3");
    fireEvent.change(screen.getByLabelText("Start time (UTC)"), { target: { value: "2026-01-01T00:00" } });
    fireEvent.change(screen.getByLabelText("End time (UTC)"), { target: { value: "2026-01-02T00:00" } });
    await user.click(screen.getByRole("button", { name: "Apply filters" }));
    await waitFor(() => {
      const params = new URL(fetchMock.mock.lastCall![0]).searchParams;
      expect(Object.fromEntries(params)).toMatchObject({ event_type: "approval.decision", actor: "3", start: "2026-01-01T00:00", end: "2026-01-02T00:00", page: "1" });
    });
    fetchMock.mockResolvedValue(ok({ items: [audit], total: 21, page: 2, page_size: 20 }));
    await user.click(await screen.findByRole("button", { name: "Next" }));
    await waitFor(() => expect(new URL(fetchMock.mock.lastCall![0]).searchParams.get("page")).toBe("2"));
    expect(await screen.findByText("Page 2 · 21 audit logs")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Next" })).toBeDisabled();
  });

  it("rejects reversed date ranges", async () => {
    const fetchMock = vi.fn().mockResolvedValue(ok({ items: [], total: 0, page: 1, page_size: 20 }));
    vi.stubGlobal("fetch", fetchMock);
    const user = userEvent.setup();
    renderPage(<AuditLogsPage />);
    await screen.findByText("No audit logs found.");
    fireEvent.change(screen.getByLabelText("Start time (UTC)"), { target: { value: "2026-01-02T00:00" } });
    fireEvent.change(screen.getByLabelText("End time (UTC)"), { target: { value: "2026-01-01T00:00" } });
    await user.click(screen.getByRole("button", { name: "Apply filters" }));
    expect(within(screen.getByRole("alert")).getByText(/Start time must be before/)).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("shows empty", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(ok({ items: [], total: 0, page: 1, page_size: 20 })));
    renderPage(<AuditLogsPage />);
    expect(await screen.findByText("No audit logs found.")).toBeInTheDocument();
  });

  it.each([403, 503])("shows the %s error", async (status) => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: false, status }));
    renderPage(<AuditLogsPage />);
    expect(await screen.findByRole("alert")).toHaveTextContent(status === 403 ? "Permission denied" : "Could not load audit logs (503)");
  });
});
