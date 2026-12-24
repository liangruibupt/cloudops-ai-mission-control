import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { axe } from "jest-axe";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AppShell } from "./app-shell";
import { AiAgentPage } from "./ai-agent-page";
import { ApprovalsPage } from "./approvals-page";
import { AutomationPage } from "./automation-page";
import { AuditLogsPage } from "./audit-logs-page";
import { CostPage } from "./cost-page";
import { DashboardPage } from "./dashboard-page";
import { IncidentDetail } from "./incident-detail";
import { IncidentsPage } from "./incidents-page";
import { ResourceDetail } from "./resource-detail";
import { ResourcesPage } from "./resources-page";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn() }),
  usePathname: () => "/resources",
  useSearchParams: () => new URLSearchParams(),
}));

vi.mock("recharts", () => {
  const Container = ({ children }: { children?: React.ReactNode }) => <div>{children}</div>;
  const Empty = () => null;
  return { ResponsiveContainer: Container, BarChart: Container, LineChart: Container, Bar: Empty, Line: Empty, CartesianGrid: Empty, Tooltip: Empty, XAxis: Empty, YAxis: Empty };
});

const resource = { id: 1, name: "Server A", provider: "aws", cloud_account_id: 1, resource_type: "vm", region: "east", state: "running", tags: {}, last_synced_at: null };
const incident = {
  id: 1, severity: "high", status: "open", detected_at: "2026-01-01", summary: "Example incident", synthetic: true,
  resource_ids: [1], timeline: [], related_events: [], evidence: [], notes: [],
  root_cause_hypothesis: null, hypothesis_confidence: null, recommended_remediation: null,
};
const approval = { id: 1, requester_user_id: 1, operation: "add_tag", status: "pending", expires_at: "2027-01-01", decision_comment: null, change_preview: {} };

function mockApi() {
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    const path = new URL(url).pathname;
    let data: unknown;
    if (path.endsWith("/me")) data = { role: "admin" };
    else if (path.endsWith("/dashboard/summary")) data = { total_resources: 1, running_vms: 1, stopped_vms: 0, active_incidents: 1, critical_alerts: 0, health_score: 100, estimated_monthly_spend: { by_currency: {}, simulated: true }, distribution_by_provider: { aws: 1 } };
    else if (path.endsWith("/dashboard/timeseries")) data = { range: "24h", points: [{ timestamp: "2026-01-01", metric_name: "cpu", average: 40, sample_count: 1 }] };
    else if (path.endsWith("/resources/1")) data = resource;
    else if (path.endsWith("/relationships") || path.endsWith("/activity") || path.endsWith("/investigations")) data = [];
    else if (path.endsWith("/resources")) data = { items: [resource], total: 1, page: 1, page_size: 20 };
    else if (path.endsWith("/incidents/1")) data = incident;
    else if (path.endsWith("/incidents")) data = { items: [incident], total: 1, page: 1, page_size: 20 };
    else if (path.endsWith("/approvals")) data = [approval];
    else if (path.endsWith("/executions")) data = [];
    else if (path.endsWith("/audit-logs")) data = { items: [], total: 0, page: 1, page_size: 20 };
    else if (path.endsWith("/cost/overview")) data = { start_date: "2026-01-01", end_date: "2026-01-31", totals: [] };
    else if (path.includes("/cost/")) data = { items: [] };
    else throw new Error(`Unexpected request: ${path}`);
    return { ok: true, json: async () => data };
  }));
}

const views = [
  ["dashboard", () => <DashboardPage />, "View cpu data"],
  ["resources", () => <ResourcesPage />, "Server A"],
  ["resource detail", () => <ResourceDetail id="1" />, "No related resources."],
  ["incidents", () => <IncidentsPage />, "Example incident"],
  ["incident workspace", () => <IncidentDetail id="1" />, "No timeline entries."],
  ["AI agent", () => <AiAgentPage />, "No investigations yet."],
  ["approvals", () => <ApprovalsPage />, /Approval 1:/],
  ["automation", () => <AutomationPage />, "No executions found."],
  ["audit logs", () => <AuditLogsPage />, "No audit logs found."],
  ["cost", () => <CostPage />, "No trend data available."],
] as const;

describe.each(["light", "dark"])("accessibility in %s theme", (theme) => {
  afterEach(() => {
    localStorage.clear();
    document.documentElement.classList.remove("dark");
  });

  it.each(views)("%s view", async (_name, page, ready) => {
    localStorage.setItem("theme", theme);
    mockApi();
    const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
    const { container } = render(<QueryClientProvider client={client}><AppShell>{page()}</AppShell></QueryClientProvider>);
    await screen.findByText(ready);
    expect(document.documentElement.classList.contains("dark")).toBe(theme === "dark");
    expect((await axe(container)).violations).toEqual([]);
  });

  it("checks the open investigation panel and notification center", async () => {
    localStorage.setItem("theme", theme);
    mockApi();
    const user = userEvent.setup();
    const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
    const { container } = render(<QueryClientProvider client={client}><AppShell><h1>Home</h1></AppShell></QueryClientProvider>);
    await user.click(screen.getByRole("button", { name: "AI investigation" }));
    await user.click(screen.getByRole("button", { name: "Notifications" }));
    await screen.findByLabelText("Ask a question");
    expect(await screen.findByText("No investigations yet.")).toBeInTheDocument();
    expect((await axe(container)).violations).toEqual([]);
  });

  it("checks search results and an approval decision", async () => {
    localStorage.setItem("theme", theme);
    mockApi();
    const user = userEvent.setup();
    const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
    const { container } = render(<QueryClientProvider client={client}><AppShell><ApprovalsPage /></AppShell></QueryClientProvider>);
    await user.click(await screen.findByRole("button", { name: /Approval 1:/ }));
    await screen.findByLabelText("Decision comment");
    await user.type(screen.getByRole("combobox", { name: "Search resources" }), "server");
    await screen.findByRole("option", { name: "Server A" });
    expect((await axe(container)).violations).toEqual([]);
  });
});
