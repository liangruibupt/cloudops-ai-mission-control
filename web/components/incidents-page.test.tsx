import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { IncidentsPage } from "./incidents-page";

vi.mock("next/navigation", async () => {
  const { useSyncExternalStore } = await import("react");
  return {
    usePathname: () => "/incidents",
    useSearchParams: () => new URLSearchParams(useSyncExternalStore(
      (callback) => {
        window.addEventListener("popstate", callback);
        return () => window.removeEventListener("popstate", callback);
      },
      () => window.location.search,
    )),
    useRouter: () => ({
      push: (url: string) => {
        window.history.pushState(null, "", url);
        window.dispatchEvent(new PopStateEvent("popstate"));
      },
    }),
  };
});

const incident = {
  id: 1, severity: "critical", status: "open", detected_at: "2026-01-01T12:00:00Z",
  summary: "Service unavailable", synthetic: true,
};

function renderPage(query = "") {
  window.history.replaceState(null, "", `/incidents${query}`);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  return render(<QueryClientProvider client={client}><IncidentsPage /></QueryClientProvider>);
}

function response(items: object[], page = 1, total = items.length, pageSize = 20) {
  return { ok: true, json: async () => ({ items, page, total, page_size: pageSize }) };
}

describe("incidents page", () => {
  it("shows loading", () => {
    vi.stubGlobal("fetch", vi.fn(() => new Promise(() => {})));
    renderPage();
    expect(screen.getByRole("status")).toHaveTextContent("Loading incidents");
  });

  it("renders badges and paginates", async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(response([incident], 1, 21))
      .mockResolvedValueOnce(response([{ ...incident, id: 2, summary: "Recovered", status: "resolved", synthetic: false }], 2, 21));
    vi.stubGlobal("fetch", fetchMock);
    const user = userEvent.setup();
    renderPage();
    expect(await screen.findByText("Service unavailable")).toBeInTheDocument();
    expect(screen.getByText("critical")).toHaveClass("rounded-full");
    expect(screen.getByText("open")).toHaveClass("rounded-full");
    expect(screen.getByText("Synthetic")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Previous" })).toBeDisabled();
    await user.click(screen.getByRole("button", { name: "Next" }));
    expect(await screen.findByText("Recovered")).toBeInTheDocument();
    expect(screen.getByText("resolved")).toHaveClass("rounded-full");
    expect(screen.getByText("Real")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Next" })).toBeDisabled();
    expect(new URL(fetchMock.mock.calls[1][0]).searchParams.get("page")).toBe("2");
  });

  it("applies all filters, sorting and page size, preserving unrelated parameters", async () => {
    const fetchMock = vi.fn().mockResolvedValue(response([incident], 1, 100));
    vi.stubGlobal("fetch", fetchMock);
    const user = userEvent.setup();
    renderPage("?page=3&keep=value");
    await screen.findByText("Service unavailable");
    await user.type(screen.getByLabelText("Severity"), "critical");
    await user.type(screen.getByLabelText("Status"), "open");
    await user.type(screen.getByLabelText("Resource ID"), "42");
    fireEvent.change(screen.getByLabelText("Start time (UTC)"), { target: { value: "2026-01-01T00:00" } });
    fireEvent.change(screen.getByLabelText("End time (UTC)"), { target: { value: "2026-01-02T00:00" } });
    await user.click(screen.getByRole("button", { name: "Apply filters" }));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2));
    let params = new URL(fetchMock.mock.lastCall![0]).searchParams;
    expect(Object.fromEntries(params)).toMatchObject({
      severity: "critical", status: "open", resource_id: "42", start: "2026-01-01T00:00",
      end: "2026-01-02T00:00", page: "1", page_size: "20", sort: "-detected_at",
    });
    expect(new URLSearchParams(window.location.search).get("keep")).toBe("value");
    await screen.findByText("Service unavailable");
    await user.click(screen.getByRole("button", { name: "Severity" }));
    await screen.findByText("Service unavailable");
    await user.click(screen.getByRole("button", { name: "Severity" }));
    await screen.findByText("Service unavailable");
    expect(screen.getByRole("columnheader", { name: "Severity" })).toHaveAttribute("aria-sort", "descending");
    await user.selectOptions(screen.getByLabelText("Rows per page"), "50");
    await waitFor(() => {
      params = new URL(fetchMock.mock.lastCall![0]).searchParams;
      expect(params.get("page_size")).toBe("50");
      expect(params.get("sort")).toBe("-severity");
    });
  });

  it("rejects a reversed time range and restores filters from navigation", async () => {
    const fetchMock = vi.fn().mockResolvedValue(response([incident]));
    vi.stubGlobal("fetch", fetchMock);
    const user = userEvent.setup();
    renderPage();
    await screen.findByText("Service unavailable");
    fireEvent.change(screen.getByLabelText("Start time (UTC)"), { target: { value: "2026-01-02T00:00" } });
    fireEvent.change(screen.getByLabelText("End time (UTC)"), { target: { value: "2026-01-01T00:00" } });
    await user.click(screen.getByRole("button", { name: "Apply filters" }));
    expect(screen.getByRole("alert")).toHaveTextContent("Start time must be before");
    expect(fetchMock).toHaveBeenCalledTimes(1);
    act(() => {
      window.history.replaceState(null, "", "/incidents?status=closed&page=2");
      window.dispatchEvent(new PopStateEvent("popstate"));
    });
    expect(screen.getByLabelText("Status")).toHaveValue("closed");
    await waitFor(() => expect(new URL(fetchMock.mock.lastCall![0]).searchParams.get("page")).toBe("2"));
  });

  it("shows an empty state", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(response([])));
    renderPage();
    expect(await screen.findByText("No incidents found.")).toBeInTheDocument();
  });

  it("shows an error and retries", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce({ ok: false, status: 503 }).mockResolvedValueOnce(response([])));
    const user = userEvent.setup();
    renderPage();
    expect(await screen.findByRole("alert")).toHaveTextContent("Could not load incidents (503)");
    await user.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("No incidents found.")).toBeInTheDocument();
  });

  it.each([401, 403])("shows the appropriate auth error for %s", async (status) => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: false, status }));
    renderPage();
    expect(await screen.findByRole("alert")).toHaveTextContent(status === 401 ? "Session expired" : "Permission denied");
  });
});
