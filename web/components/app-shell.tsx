"use client";

import Link from "next/link";
import { createContext, useContext, useEffect, useState } from "react";
import { GlobalSearch } from "./global-search";
import { InvestigationPanel } from "./investigation-panel";
import { NotificationCenter } from "./notification-center";
import { clearToken, setToken, tokenExpiry, validateDemoToken } from "@/lib/auth";
import { useAuth } from "./providers";

const navigation = [
  ["Dashboard", "/"],
  ["Resources", "/resources"],
  ["Incidents", "/incidents"],
  ["AI Agent", "/ai-agent"],
  ["Approvals", "/approvals"],
  ["Automation", "/automation"],
  ["Audit logs", "/audit-logs"],
  ["Cost", "/cost"],
  ["Settings", "/settings"],
] as const;

const ThemeContext = createContext({ dark: false, toggleTheme: () => {} });
export const useTheme = () => useContext(ThemeContext);

export function AppShell({ children, demoAuth = false }: { children: React.ReactNode; demoAuth?: boolean }) {
  const [dark, setDark] = useState(false);
  const [collapsed, setCollapsed] = useState(false);
  const [chatOpen, setChatOpen] = useState(false);
  const [tokenInput, setTokenInput] = useState("");
  const [persist, setPersist] = useState(false);
  const [tokenError, setTokenError] = useState("");
  const { token } = useAuth();
  const expiry = token ? tokenExpiry(token) : null;

  useEffect(() => {
    const media = window.matchMedia?.("(prefers-color-scheme: dark)");
    function syncTheme() {
      let saved: string | null = null;
      try { saved = localStorage.getItem("theme"); } catch {}
      const next = saved === "dark" || (saved !== "light" && !!media?.matches);
      document.documentElement.classList.toggle("dark", next);
      setDark(next);
    }
    function restoreNavigation() {
      try { setCollapsed(localStorage.getItem("nav-collapsed") === "true"); } catch {}
    }
    syncTheme();
    restoreNavigation();
    media?.addEventListener("change", syncTheme);
    return () => media?.removeEventListener("change", syncTheme);
  }, []);

  function toggleTheme() {
    const next = !dark;
    setDark(next);
    document.documentElement.classList.toggle("dark", next);
    try { localStorage.setItem("theme", next ? "dark" : "light"); } catch {}
  }

  function toggleNavigation() {
    const next = !collapsed;
    setCollapsed(next);
    try { localStorage.setItem("nav-collapsed", String(next)); } catch {}
  }

  return (
    <ThemeContext.Provider value={{ dark, toggleTheme }}>
    <div className="min-h-screen md:flex">
      <a href="#main-content" className="sr-only focus:not-sr-only focus:absolute focus:z-50 focus:bg-white focus:p-3 focus:text-slate-900">Skip to main content</a>
      <aside className={`bg-slate-900 p-5 text-white md:min-h-screen ${collapsed ? "md:w-24" : "md:w-56"}`}>
        <div className="mb-6 flex items-center justify-between gap-2">
          {!collapsed && <span className="font-bold">CloudOps</span>}
          <button type="button" aria-label={collapsed ? "Expand navigation" : "Collapse navigation"} aria-expanded={!collapsed} aria-controls="main-navigation" onClick={toggleNavigation} className="rounded px-2 py-1 hover:bg-slate-700">
            {collapsed ? "»" : "«"}
          </button>
        </div>
        <nav id="main-navigation" aria-label="Main navigation" className="flex flex-wrap gap-2 md:flex-col">
          <span id="later-phase" className="sr-only">Coming in a later phase</span>
          {navigation.map(([label, href]) => (
            <Link key={href} href={href} aria-describedby={!["/", "/resources", "/incidents", "/ai-agent", "/cost", "/approvals", "/automation", "/audit-logs", "/settings"].includes(href) ? "later-phase" : undefined} title={collapsed ? label : undefined} className="rounded px-3 py-2 text-sm hover:bg-slate-700">
              {collapsed ? <><span aria-hidden="true">{label[0]}</span><span className="sr-only">{label}</span></> : label}
              {!collapsed && !["/", "/resources", "/incidents", "/ai-agent", "/cost", "/approvals", "/automation", "/audit-logs", "/settings"].includes(href) && <span aria-hidden="true" className="block text-xs text-slate-300">Coming in a later phase</span>}
            </Link>
          ))}
        </nav>
      </aside>
      <div className="min-w-0 flex-1">
        <header className="shell-header flex flex-wrap items-center gap-4 border-b border-slate-200 bg-white px-6 py-4">
          <span className="font-semibold">CloudOps AI Mission Control</span>
          {demoAuth && <form className="flex flex-wrap items-center gap-2" onSubmit={(event) => {
            event.preventDefault();
            const error = validateDemoToken(tokenInput);
            if (error) {
              setTokenError(error === "expired" ? "Token has expired." : "Invalid demo token format.");
              return;
            }
            setToken(tokenInput, persist);
            setTokenInput("");
            setTokenError("");
          }}>
            <label>Demo token <input type="password" autoComplete="off" className="rounded border px-2 py-1" value={tokenInput} onChange={(event) => setTokenInput(event.target.value)} /></label>
            <label><input type="checkbox" checked={persist} onChange={(event) => setPersist(event.target.checked)} /> Keep for this tab</label>
            <button type="submit" className="rounded border px-2 py-1" disabled={!tokenInput.trim()}>Set token</button>
            {token && <button type="button" className="rounded border px-2 py-1" onClick={clearToken}>Clear token</button>}
            {token && <span>Session active{expiry !== null && ` until ${new Date(expiry).toLocaleString()}`}</span>}
            {tokenError && <span role="alert">{tokenError}</span>}
          </form>}
          <GlobalSearch />
          <NotificationCenter />
          <button type="button" aria-expanded={chatOpen} aria-controls="ai-investigation-panel" onClick={() => setChatOpen(!chatOpen)} className="rounded border px-3 py-2 text-sm">
            AI investigation
          </button>
          <button type="button" onClick={toggleTheme} className="rounded border px-3 py-2 text-sm">
            Switch to {dark ? "light" : "dark"} theme
          </button>
        </header>
        {chatOpen && <div id="ai-investigation-panel" className="mx-auto max-w-7xl p-6"><InvestigationPanel /></div>}
        <main id="main-content" tabIndex={-1} className="mx-auto max-w-7xl p-6">{children}</main>
      </div>
    </div>
      </ThemeContext.Provider>
  );
}
