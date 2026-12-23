import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { ResourcesPage } from "./resources-page";

function renderPage() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  return render(<QueryClientProvider client={client}><ResourcesPage /></QueryClientProvider>);
}

function response(items: object[], page = 1, total = items.length) {
  return { ok: true, json: async () => ({ items, page, total, page_size: 20 }) };
}

describe("resources page", () => {
  it("shows loading while the request is pending", () => {
    vi.stubGlobal("fetch", vi.fn(() => new Promise(() => {})));
    renderPage();
    expect(screen.getByRole("status")).toHaveTextContent("Loading resources");
  });

  it("renders API data, sends filters, and paginates", async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(response([{ id: "1", name: "Server A", cloud: "AWS", type: "VM", region: "east", status: "running" }], 1, 21))
      .mockResolvedValueOnce(response([{ id: "2", name: "Server B", cloud: "Azure", type: "VM", region: "west", status: "stopped" }], 2, 21))
      .mockResolvedValue(response([], 1, 0));
    vi.stubGlobal("fetch", fetchMock);
    const user = userEvent.setup();
    renderPage();
    expect(await screen.findByText("Server A")).toBeInTheDocument();
    expect(screen.getByText("AWS")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Previous" })).toBeDisabled();
    await user.click(screen.getByRole("button", { name: "Next" }));
    expect(await screen.findByText("Server B")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Next" })).toBeDisabled();
    expect(new URL(fetchMock.mock.calls[1][0]).searchParams.get("page")).toBe("2");
    await user.type(screen.getByLabelText("Search"), "x");
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(3));
    const params = new URL(fetchMock.mock.calls[2][0]).searchParams;
    expect(params.get("q")).toBe("x");
    expect(params.get("page")).toBe("1");
    expect(params.get("page_size")).toBe("20");
  });

  it("shows an empty state", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(response([])));
    renderPage();
    expect(await screen.findByText("No resources found.")).toBeInTheDocument();
  });

  it("shows an error and allows retry", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce({ ok: false, status: 503 }).mockResolvedValueOnce(response([])));
    const user = userEvent.setup();
    renderPage();
    expect(await screen.findByRole("alert")).toHaveTextContent("Could not load resources (503)");
    await user.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("No resources found.")).toBeInTheDocument();
  });
});
