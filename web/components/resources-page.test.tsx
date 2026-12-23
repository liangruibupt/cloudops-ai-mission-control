import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { ResourcesPage } from "./resources-page";

vi.mock("next/navigation", async () => {
  const { useSyncExternalStore } = await import("react");
  return {
    usePathname: () => "/resources",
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

const resource = {
  id: 1, name: "Server A", provider: "aws", cloud_account_id: 7,
  resource_type: "vm", region: "east", state: "running", tags: { team: "platform" },
  last_synced_at: null,
};

function renderPage(query = "") {
  window.history.replaceState(null, "", `/resources${query}`);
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
      .mockResolvedValueOnce(response([resource], 1, 21))
      .mockResolvedValueOnce(response([{ ...resource, id: 2, name: "Server B" }], 2, 21))
      .mockResolvedValue(response([], 1, 0));
    vi.stubGlobal("fetch", fetchMock);
    const user = userEvent.setup();
    renderPage();
    expect(await screen.findByText("Server A")).toBeInTheDocument();
    expect(screen.getByText("aws")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Server A" })).toHaveAttribute("href", "/resources/1");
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
    expect(window.location.search).toContain("q=x");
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

  it.each([401, 403])("shows the appropriate auth error for %s", async (status) => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: false, status }));
    renderPage();
    expect(await screen.findByRole("alert")).toHaveTextContent(status === 401 ? "Session expired" : "Permission denied");
  });

  it("restores URL filters, sort and pagination, including browser navigation", async () => {
    const fetchMock = vi.fn().mockResolvedValue(response([resource], 3, 100));
    vi.stubGlobal("fetch", fetchMock);
    renderPage("?q=server&cloud=aws&type=vm&region=east&status=running&tag=team:platform&tag=env:test&sort=-name&page=3&page_size=10");
    expect(await screen.findByRole("link", { name: "Server A" })).toBeInTheDocument();
    expect(screen.getByLabelText("Search")).toHaveValue("server");
    expect(screen.getByLabelText("Provider")).toHaveValue("aws");
    expect(screen.getByLabelText("Type")).toHaveValue("vm");
    expect(screen.getByLabelText("Region")).toHaveValue("east");
    expect(screen.getByLabelText("State")).toHaveValue("running");
    expect(screen.getByLabelText("Rows per page")).toHaveValue("10");
    expect(screen.getByRole("columnheader", { name: "Name" })).toHaveAttribute("aria-sort", "descending");
    expect(new URL(fetchMock.mock.calls[0][0]).searchParams.getAll("tag")).toEqual(["team:platform", "env:test"]);
    act(() => {
      window.history.replaceState(null, "", "/resources?q=restored&page=2");
      window.dispatchEvent(new PopStateEvent("popstate"));
    });
    expect(screen.getByLabelText("Search")).toHaveValue("restored");
    await waitFor(() => expect(new URL(fetchMock.mock.lastCall![0]).searchParams.get("page")).toBe("2"));
  });

  it("changes every filter, tag, page size and column sort in the URL", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(response([resource], 1, 100)));
    const user = userEvent.setup();
    renderPage("?page=3&keep=value");
    await screen.findByText("Server A");
    await user.selectOptions(screen.getByLabelText("Provider"), "azure");
    for (const [label, value, key] of [["Type", "vm", "type"], ["Region", "east", "region"], ["State", "running", "status"]]) {
      await user.type(screen.getByLabelText(label), value);
      expect(new URLSearchParams(window.location.search).get(key)).toBe(value);
    }
    await user.type(screen.getByLabelText("Tags (key:value)"), "team:platform");
    await user.click(screen.getByRole("button", { name: "Add tag filter" }));
    expect(new URLSearchParams(window.location.search).getAll("tag")).toEqual(["team:platform"]);
    await user.type(screen.getByLabelText("Tags (key:value)"), "env:test");
    await user.click(screen.getByRole("button", { name: "Add tag filter" }));
    expect(new URLSearchParams(window.location.search).getAll("tag")).toEqual(["team:platform", "env:test"]);
    await user.click(screen.getByRole("button", { name: "Remove tag team:platform" }));
    await user.selectOptions(screen.getByLabelText("Rows per page"), "50");
    await screen.findByText("Server A");
    await user.click(screen.getByRole("button", { name: "Name" }));
    await screen.findByText("Server A");
    await user.click(screen.getByRole("button", { name: "Name" }));
    const params = new URLSearchParams(window.location.search);
    expect(params.get("cloud")).toBe("azure");
    expect(params.get("sort")).toBe("-name");
    expect(params.get("page")).toBe("1");
    expect(params.get("page_size")).toBe("50");
    expect(params.getAll("tag")).toEqual(["env:test"]);
    expect(params.get("keep")).toBe("value");
  });
});
