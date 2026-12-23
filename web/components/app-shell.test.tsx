import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AppShell } from "./app-shell";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));

function renderShell() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  return render(<QueryClientProvider client={client}><AppShell><p>Content</p></AppShell></QueryClientProvider>);
}

describe("app shell", () => {
  afterEach(() => {
    localStorage.clear();
    document.documentElement.classList.remove("dark");
  });

  it("provides navigation to each module", () => {
    renderShell();
    for (const [name, path] of [
      ["Dashboard", "/"], ["Resources", "/resources"], ["Incidents", "/incidents"],
      ["AI Agent", "/ai-agent"], ["Approvals", "/approvals"], ["Automation", "/automation"], ["Audit logs", "/audit-logs"], ["Cost", "/cost"],
      ["Settings", "/settings"],
    ]) {
      expect(screen.getByRole("link", { name })).toHaveAttribute("href", path);
    }
    expect(screen.getByRole("main")).toHaveTextContent("Content");
  });

  it("uses the system theme, persists a toggle, and restores it", async () => {
    vi.stubGlobal("matchMedia", vi.fn().mockReturnValue({
      matches: true, addEventListener: vi.fn(), removeEventListener: vi.fn(),
    }));
    const user = userEvent.setup();
    const shell = renderShell();
    expect(document.documentElement).toHaveClass("dark");
    await user.click(screen.getByRole("button", { name: /light theme/i }));
    expect(document.documentElement).not.toHaveClass("dark");
    expect(localStorage.getItem("theme")).toBe("light");
    shell.unmount();
    renderShell();
    expect(document.documentElement).not.toHaveClass("dark");
  });

  it("collapses navigation with the keyboard and restores the setting", async () => {
    const user = userEvent.setup();
    const shell = renderShell();
    const button = screen.getByRole("button", { name: "Collapse navigation" });
    button.focus();
    await user.keyboard("{Enter}");
    expect(screen.getByRole("button", { name: "Expand navigation" })).toHaveAttribute("aria-expanded", "false");
    expect(localStorage.getItem("nav-collapsed")).toBe("true");
    shell.unmount();
    renderShell();
    expect(screen.getByRole("button", { name: "Expand navigation" })).toHaveAttribute("aria-expanded", "false");
  });
});
