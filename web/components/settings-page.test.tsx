import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useQueryClient } from "@tanstack/react-query";
import { axe } from "jest-axe";
import { afterEach, describe, expect, it, vi } from "vitest";
import { clearToken, getToken, setToken } from "@/lib/auth";
import { Providers } from "./providers";
import { SettingsPage } from "./settings-page";
import { AppShell } from "./app-shell";
import { NotificationCenter } from "./notification-center";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));

const demoToken = (expiry: number) => `1.${expiry}.${"a".repeat(64)}`;
const futureToken = () => demoToken(Math.floor(Date.now() / 1000) + 3600);

afterEach(() => {
  clearToken();
  sessionStorage.clear();
  localStorage.clear();
  vi.useRealTimers();
});

function renderSettings() {
  let client: ReturnType<typeof useQueryClient>;
  function Content() {
    client = useQueryClient();
    return <><NotificationCenter /><SettingsPage demoAuth /></>;
  }
  const result = render(<Providers demoAuth><Content /></Providers>);
  return { ...result, client: () => client! };
}

describe("settings", () => {
  it("validates tokens, displays identity and expiry without exposing the token", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: true, json: async () => ({ user_id: 7, tenant_id: 2, role: "viewer" }) }));
    const user = userEvent.setup();
    const { container } = renderSettings();
    const input = screen.getByLabelText("Demo token");
    expect(input).toHaveAttribute("type", "password");
    await user.type(input, "bad");
    await user.click(screen.getByRole("button", { name: "Start session" }));
    expect(screen.getByRole("alert")).toHaveTextContent(/invalid.*format/i);
    expect(getToken()).toBeNull();
    await user.clear(input);
    await user.type(input, demoToken(1));
    await user.click(screen.getByRole("button", { name: "Start session" }));
    expect(screen.getByRole("alert")).toHaveTextContent(/expired/i);
    await user.clear(input);
    const token = futureToken();
    await user.type(input, token);
    await user.click(screen.getByRole("button", { name: "Start session" }));
    expect(await screen.findByText("7")).toBeInTheDocument();
    expect(screen.getByText("2")).toBeInTheDocument();
    expect(screen.getByText("viewer")).toBeInTheDocument();
    expect(screen.getByText(/expires/i)).toBeInTheDocument();
    expect(container.textContent).not.toContain(token);
    expect(sessionStorage.length).toBe(0);
    expect((await axe(container)).violations).toEqual([]);
  });

  it.each(["Switch identity", "Logout"])("%s clears the session, cached data and active requests", async (action) => {
    const sources: { close: ReturnType<typeof vi.fn> }[] = [];
    class Source {
      close = vi.fn();
      addEventListener = vi.fn();
      constructor() { sources.push(this); }
    }
    vi.stubGlobal("EventSource", Source);
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: true, json: async () => ({ user_id: 1, tenant_id: 1, role: "admin" }) }));
    setToken(futureToken(), true);
    const user = userEvent.setup();
    const { client } = renderSettings();
    await screen.findByText("admin");
    client().setQueryData(["private"], "private data");
    const signal = vi.mocked(fetch).mock.calls[0][1]!.signal as AbortSignal;
    await user.click(screen.getByRole("button", { name: action }));
    expect(getToken()).toBeNull();
    expect(client().getQueryData(["private"])).toBeUndefined();
    expect(signal.aborted).toBe(true);
    expect(sources[0].close).toHaveBeenCalled();
    expect(sessionStorage.length).toBe(0);
  });

  it.each([[403, /permission denied/i], [500, /could not load/i]])("shows an error for status %s", async (status, message) => {
    setToken(futureToken());
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: false, status }));
    renderSettings();
    expect(await screen.findByRole("alert")).toHaveTextContent(message);
  });

  it("shows loading and expired-session states", async () => {
    setToken(futureToken());
    let respond!: (response: unknown) => void;
    vi.stubGlobal("fetch", vi.fn().mockImplementation(() => new Promise((resolve) => { respond = resolve; })));
    renderSettings();
    expect(screen.getByRole("status")).toHaveTextContent(/loading/i);
    await act(async () => respond({ ok: false, status: 401 }));
    await waitFor(() => expect(screen.getByText(/session expired/i)).toBeInTheDocument());
  });

  it("shows an expired session when the token expires while the page is open", () => {
    vi.useFakeTimers();
    vi.stubGlobal("fetch", vi.fn().mockImplementation(() => new Promise(() => {})));
    setToken(demoToken(Math.floor(Date.now() / 1000) + 1));
    renderSettings();
    act(() => vi.advanceTimersByTime(1100));
    expect(screen.getByRole("alert")).toHaveTextContent(/session expired/i);
    expect(getToken()).toBeNull();
  });

  it("updates the shell theme by keyboard and restores the preference", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: true, json: async () => ({ user_id: 1, tenant_id: 1, role: "viewer" }) }));
    const user = userEvent.setup();
    const view = render(<Providers><AppShell><SettingsPage /></AppShell></Providers>);
    await screen.findByText("viewer");
    const button = screen.getAllByRole("button", { name: "Switch to dark theme" })[1];
    button.focus();
    await user.keyboard("{Enter}");
    expect(document.documentElement).toHaveClass("dark");
    expect(localStorage.getItem("theme")).toBe("dark");
    expect(screen.getByText("Current theme: dark")).toBeInTheDocument();
    view.unmount();
    render(<Providers><AppShell><SettingsPage /></AppShell></Providers>);
    expect(screen.getByText("Current theme: dark")).toBeInTheDocument();
    document.documentElement.classList.remove("dark");
  });
});
