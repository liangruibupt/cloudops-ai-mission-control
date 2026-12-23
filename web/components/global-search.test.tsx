import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { GlobalSearch } from "./global-search";

const push = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));

function renderSearch() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  return render(<QueryClientProvider client={client}><GlobalSearch /></QueryClientProvider>);
}

function response(items: object[]) {
  return { ok: true, json: async () => ({ items, page: 1, total: items.length, page_size: 10 }) };
}

describe("global resource search", () => {
  it("debounces requests, supports the shortcut, arrows, Enter and Escape", async () => {
    const fetchMock = vi.fn().mockResolvedValue(response([
      { id: 1, name: "First server" }, { id: 2, name: "Second server" },
    ]));
    vi.stubGlobal("fetch", fetchMock);
    const user = userEvent.setup();
    renderSearch();
    const input = screen.getByRole("combobox", { name: "Search resources" });
    await user.keyboard("{Control>}k{/Control}");
    expect(input).toHaveFocus();
    await user.type(input, "serv");
    expect(fetchMock).not.toHaveBeenCalled();
    expect(await screen.findByRole("option", { name: "First server" })).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(new URL(fetchMock.mock.calls[0][0]).searchParams.get("q")).toBe("serv");
    await user.keyboard("{ArrowDown}{ArrowDown}");
    expect(input).toHaveAttribute("aria-activedescendant", "search-result-1");
    await user.keyboard("{Enter}");
    expect(push).toHaveBeenCalledWith("/resources/2");
    expect(input).toHaveAttribute("aria-expanded", "false");
    fireEvent.focus(input);
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
  });

  it("opens a result selected with a pointer", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(response([{ id: 1, name: "First server" }])));
    const user = userEvent.setup();
    renderSearch();
    await user.type(screen.getByRole("combobox"), "server");
    await user.click(await screen.findByRole("option", { name: "First server" }));
    expect(push).toHaveBeenCalledWith("/resources/1");
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
  });

  it("shows an empty result and does not search for blank input", async () => {
    const fetchMock = vi.fn().mockResolvedValue(response([]));
    vi.stubGlobal("fetch", fetchMock);
    const user = userEvent.setup();
    renderSearch();
    const input = screen.getByRole("combobox");
    await user.type(input, "missing");
    expect(await screen.findByText("No resources found.")).toBeInTheDocument();
    await user.clear(input);
    await waitFor(() => expect(screen.queryByRole("listbox")).not.toBeInTheDocument());
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("shows an error when the API fails", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: false, status: 503 }));
    const user = userEvent.setup();
    renderSearch();
    await user.type(screen.getByRole("combobox"), "error");
    expect(await screen.findByRole("alert")).toHaveTextContent("Could not search resources.");
  });
});
