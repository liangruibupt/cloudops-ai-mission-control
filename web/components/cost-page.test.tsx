import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactElement } from "react";
import { describe, expect, it, vi } from "vitest";
import Page from "@/app/cost/page";

vi.mock("recharts", async () => {
  const charts = await vi.importActual<typeof import("recharts")>("recharts");
  const { cloneElement } = await import("react");
  return {
    ...charts,
    ResponsiveContainer: ({ children }: { children: ReactElement<{ width: number; height: number }> }) =>
      cloneElement(children, { width: 640, height: 256 }),
  };
});

const label = "Simulated data, not actual billing";
const responses = {
  overview: { start_date: "2026-12-01", end_date: "2026-12-31", totals: [{ currency: "USD", amount: "123.45" }, { currency: "EUR", amount: "40.00" }] },
  "by-provider": { items: [{ provider: "aws", currency: "USD", amount: "100.00" }, { provider: "azure", currency: "USD", amount: "23.45" }] },
  "by-group": { items: [
    { cloud_account_id: 7, resource_group_id: 4, currency: "USD", amount: "100.00" },
    { cloud_account_id: 8, resource_group_id: null, currency: "USD", amount: "23.45" },
  ] },
  trends: { items: [
    { date: "2026-12-21", currency: "USD", amount: "20.00" },
    { date: "2026-12-22", currency: "USD", amount: "80.00" },
    { date: "2026-12-22", currency: "EUR", amount: "10.00" },
  ] },
  anomalies: { items: [{ date: "2026-12-22", currency: "USD", amount: "80.00", baseline: 20 }] },
  "idle-resources": { items: [{ resource_id: 42, average_cpu_percent: 1.25, days: 7 }] },
  recommendations: { items: [{
    resource_id: 42,
    evidence: "Average CPU 1.25% over 7 days",
    estimated_savings: { currency: "USD", amount: "30.00" },
    assumptions: "Assumes all resource costs are avoidable if safely stopped.",
    confidence: "low",
  }] },
};

function mockData(empty: string[] = []) {
  return vi.fn(async (url: string) => {
    const endpoint = new URL(url).pathname.split("/").pop() as keyof typeof responses;
    const body = empty.includes(endpoint)
      ? endpoint === "overview" ? { ...responses.overview, totals: [] } : { items: [] }
      : responses[endpoint];
    return { ok: true, json: async () => ({ simulated: true, label, ...body }) };
  });
}

function renderPage() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  return render(<QueryClientProvider client={client}><Page /></QueryClientProvider>);
}

function card(heading: string) {
  return within(screen.getByRole("heading", { name: heading }).parentElement!);
}

describe("cost intelligence", () => {
  it("keeps the simulation warning visible while loading", () => {
    vi.stubGlobal("fetch", vi.fn(() => new Promise(() => {})));
    renderPage();
    expect(screen.getByRole("status")).toHaveTextContent("Loading cost intelligence");
    expect(screen.getByText(label)).toBeVisible();
    expect(screen.getByText(label)).toHaveClass("sticky");
  });

  it("renders overview, breakdowns, real chart series, anomalies, idle resources, and every recommendation field", async () => {
    const fetchMock = mockData();
    vi.stubGlobal("fetch", fetchMock);
    const user = userEvent.setup();
    const { container } = renderPage();
    await screen.findByRole("heading", { name: "Monthly overview" });
    expect(screen.getByText(label)).toBeVisible();
    const overview = card("Monthly overview");
    expect(overview.getByText("2026-12-01 – 2026-12-31")).toBeVisible();
    expect(overview.getByText("USD 123.45")).toBeVisible();
    expect(overview.getByText("EUR 40.00")).toBeVisible();
    const providers = card("Spending by provider");
    expect(providers.getByText("AWS")).toBeVisible();
    expect(providers.getByText("AZURE")).toBeVisible();
    const groups = card("Spending by group / account");
    expect(groups.getByRole("cell", { name: "7" })).toBeVisible();
    expect(groups.getByRole("cell", { name: "4" })).toBeVisible();
    expect(groups.getByText("Ungrouped")).toBeVisible();
    expect(screen.getByRole("img", { name: "USD daily spending trend; values in the table below" })).toBeVisible();
    expect(screen.getByRole("img", { name: "EUR daily spending trend; values in the table below" })).toBeVisible();
    expect(container.querySelectorAll(".recharts-line")).toHaveLength(2);
    await user.click(screen.getByText("View daily spending data"));
    expect(card("Spending trend").getByRole("table", { name: "Daily simulated spending" })).toBeVisible();
    const anomalies = card("Cost anomalies");
    expect(anomalies.getByText("2026-12-22: USD 80.00")).toBeVisible();
    expect(anomalies.getByText("Baseline: USD 20.00")).toBeVisible();
    const idle = card("Potentially idle resources");
    expect(idle.getByRole("link", { name: "Resource 42" })).toHaveAttribute("href", "/resources/42");
    expect(idle.getByText("Average CPU: 1.25% over 7 days")).toBeVisible();
    const recommendations = card("Optimization recommendations");
    for (const field of ["Evidence", "Estimated monthly savings", "Assumptions", "Confidence"]) {
      expect(recommendations.getByText(field)).toBeVisible();
    }
    for (const value of ["Average CPU 1.25% over 7 days", "USD 30.00", responses.recommendations.items[0].assumptions, "low"]) {
      expect(recommendations.getByText(value)).toBeVisible();
    }
    expect(screen.queryByRole("button", { name: /apply/i })).not.toBeInTheDocument();
    expect(fetchMock.mock.calls.map(([url]) => new URL(url).pathname).sort())
      .toEqual(Object.keys(responses).map((endpoint) => `/api/v1/cost/${endpoint}`).sort());
  });

  it("shows meaningful empty states for every section without hiding the label", async () => {
    vi.stubGlobal("fetch", mockData(Object.keys(responses)));
    renderPage();
    await screen.findByText("No cost data available for this month.");
    for (const message of [
      "No provider spending available.", "No group or account spending available.",
      "No trend data available.", "No cost anomalies detected.", "No idle resources detected.",
      "No recommendations available.",
    ]) expect(screen.getByText(message)).toBeVisible();
    expect(screen.getByText(label)).toBeVisible();
  });

  it("keeps available sections when the monthly overview is empty", async () => {
    vi.stubGlobal("fetch", mockData(["overview"]));
    renderPage();
    expect(await screen.findByText("No cost data available for this month.")).toBeVisible();
    expect(card("Optimization recommendations").getByText("USD 30.00")).toBeVisible();
  });

  it("shows an error when one endpoint fails and allows retry", async () => {
    const success = mockData();
    let failed = true;
    vi.stubGlobal("fetch", vi.fn((url: string) => {
      if (failed && url.endsWith("/recommendations")) return Promise.resolve({ ok: false, status: 503 });
      return success(url);
    }));
    const user = userEvent.setup();
    renderPage();
    expect(await screen.findByRole("alert")).toHaveTextContent("Could not load cost intelligence");
    expect(screen.getByText(label)).toBeVisible();
    failed = false;
    await user.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByRole("heading", { name: "Monthly overview" })).toBeVisible();
  });

  it("handles a network failure", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("Failed to fetch")));
    renderPage();
    expect(await screen.findByRole("alert")).toHaveTextContent("Could not load cost intelligence");
    expect(screen.getByText(label)).toBeVisible();
  });

  it.each([401, 403])("shows the appropriate auth error for %s without displaying cost data", async (status) => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: false, status }));
    renderPage();
    expect(await screen.findByRole("alert")).toHaveTextContent(status === 401 ? "Session expired" : "Permission denied");
    expect(screen.getByText(label)).toBeVisible();
    expect(screen.queryByRole("heading", { name: "Monthly overview" })).not.toBeInTheDocument();
  });
});
