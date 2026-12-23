import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { DashboardPage } from "./dashboard-page";

vi.mock("recharts", () => {
  const Container = ({ children }: { children?: React.ReactNode }) => <div>{children}</div>;
  const Empty = () => null;
  return { ResponsiveContainer: Container, BarChart: Container, LineChart: Container, Bar: Empty, Line: Empty, CartesianGrid: Empty, Tooltip: Empty, XAxis: Empty, YAxis: Empty };
});

const summary = {
  total_resources: 12, running_vms: 5, stopped_vms: 2, active_incidents: 3, critical_alerts: 1,
  health_score: 65, estimated_monthly_spend: { by_currency: { USD: "42.50", EUR: "10.00" }, simulated: true },
  distribution_by_provider: { aws: 8, azure: 4 },
};
const timeseries = {
  range: "24h",
  points: [{ timestamp: "2026-01-01T00:00:00Z", metric_name: "cpu", average: 40, sample_count: 2 }],
};

function renderPage() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  return render(<QueryClientProvider client={client}><DashboardPage /></QueryClientProvider>);
}

function ok(data: object) {
  return { ok: true, json: async () => data };
}

describe("dashboard", () => {
  it("shows loading states while requests are pending", () => {
    vi.stubGlobal("fetch", vi.fn(() => new Promise(() => {})));
    renderPage();
    expect(screen.getByText("Loading dashboard summary...")).toBeInTheDocument();
    expect(screen.getByText("Loading time series...")).toBeInTheDocument();
  });

  it("renders API values, charts, and matching explorer links", async () => {
    vi.stubGlobal("fetch", vi.fn((url: string) => Promise.resolve(ok(url.includes("/summary") ? summary : timeseries))));
    const user = userEvent.setup();
    renderPage();
    expect(await screen.findByText("12")).toBeInTheDocument();
    expect(screen.getByText("Running VMs").nextSibling).toHaveTextContent("5");
    expect(screen.getByText("Critical alerts").nextSibling).toHaveTextContent("1");
    expect(screen.getByText("Health score").nextSibling).toHaveTextContent("65");
    expect(screen.getByText("Estimated monthly spend (simulated)").nextSibling).toHaveTextContent("USD 42.50, EUR 10.00");
    expect(await screen.findByText("cpu")).toBeInTheDocument();
    await user.click(screen.getByText("View cpu data"));
    expect(screen.getByRole("table", { name: "cpu time series data" })).toHaveTextContent("2026-01-01T00:00:00Z");
    expect(screen.getByRole("table", { name: "cpu time series data" })).toHaveTextContent("40");
    expect(screen.getByRole("link", { name: "View aws resources (8)" })).toHaveAttribute("href", "/resources?cloud=aws");
    await user.selectOptions(screen.getByLabelText("Provider"), "aws");
    await user.type(screen.getByLabelText("Type"), "vm");
    await user.type(screen.getByLabelText("Region"), "east");
    await waitFor(() => expect(screen.getByRole("link", { name: "View aws resources (8)" })).toHaveAttribute("href", "/resources?cloud=aws&type=vm&region=east"));
    expect(screen.getByRole("link", { name: "View matching resources" })).toHaveAttribute("href", "/resources?cloud=aws&type=vm&region=east");
  });

  it("refetches the time series for range and resource filter changes", async () => {
    const fetchMock = vi.fn((url: string) => Promise.resolve(ok(url.includes("/summary") ? summary : timeseries)));
    vi.stubGlobal("fetch", fetchMock);
    const user = userEvent.setup();
    renderPage();
    await screen.findByText("cpu");
    await user.selectOptions(screen.getByLabelText("Time range"), "7d");
    await waitFor(() => expect(fetchMock.mock.calls.some(([url]) => url.includes("/timeseries") && new URL(url).searchParams.get("range") === "7d")).toBe(true));
    await user.selectOptions(screen.getByLabelText("Provider"), "azure");
    await waitFor(() => {
      const urls = fetchMock.mock.calls.map(([url]) => new URL(url));
      expect(urls.some((url) => url.pathname.endsWith("/summary") && url.searchParams.get("provider") === "azure")).toBe(true);
      expect(urls.some((url) => url.pathname.endsWith("/timeseries") && url.searchParams.get("provider") === "azure" && url.searchParams.get("range") === "7d")).toBe(true);
    });
  });

  it("shows empty data without inventing values", async () => {
    vi.stubGlobal("fetch", vi.fn((url: string) => Promise.resolve(ok(url.includes("/summary")
      ? { ...summary, total_resources: 0, distribution_by_provider: {}, estimated_monthly_spend: { by_currency: {}, simulated: true } }
      : { range: "24h", points: [] }))));
    renderPage();
    expect(await screen.findByText("No resources found.")).toBeInTheDocument();
    expect(screen.getByText("No spend data")).toBeInTheDocument();
    expect(await screen.findByText("No metric data for this time range.")).toBeInTheDocument();
  });

  it("shows errors and retries each failed request", async () => {
    let failed = true;
    vi.stubGlobal("fetch", vi.fn((url: string) => Promise.resolve(failed ? { ok: false, status: 503 } : ok(url.includes("/summary") ? summary : timeseries))));
    const user = userEvent.setup();
    renderPage();
    expect(await screen.findAllByRole("alert")).toHaveLength(2);
    expect(screen.getByText("Could not load dashboard summary (503)")).toBeInTheDocument();
    failed = false;
    const buttons = screen.getAllByRole("button", { name: "Retry" });
    await user.click(buttons[0]);
    await user.click(buttons[1]);
    expect(await screen.findByText("12")).toBeInTheDocument();
    expect(await screen.findByText("cpu")).toBeInTheDocument();
  });

  it.each([401, 403])("shows the appropriate auth error for %s", async (status) => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: false, status }));
    renderPage();
    expect(await screen.findAllByText(status === 401 ? /Session expired/ : /Permission denied/)).toHaveLength(2);
  });
});
