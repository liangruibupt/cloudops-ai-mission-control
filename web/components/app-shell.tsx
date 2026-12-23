"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { GlobalSearch } from "./global-search";
import { InvestigationPanel } from "./investigation-panel";
import { NotificationCenter } from "./notification-center";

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

export function AppShell({ children }: { children: React.ReactNode }) {
  const [dark, setDark] = useState(false);
  const [collapsed, setCollapsed] = useState(false);
  const [chatOpen, setChatOpen] = useState(false);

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
            <Link key={href} href={href} aria-describedby={!["/", "/resources", "/incidents", "/cost", "/approvals", "/automation", "/audit-logs"].includes(href) ? "later-phase" : undefined} title={collapsed ? label : undefined} className="rounded px-3 py-2 text-sm hover:bg-slate-700">
              {collapsed ? <><span aria-hidden="true">{label[0]}</span><span className="sr-only">{label}</span></> : label}
              {!collapsed && !["/", "/resources", "/incidents", "/cost", "/approvals", "/automation", "/audit-logs"].includes(href) && <span aria-hidden="true" className="block text-xs text-slate-300">Coming in a later phase</span>}
            </Link>
          ))}
        </nav>
      </aside>
      <div className="min-w-0 flex-1">
        <header className="shell-header flex flex-wrap items-center gap-4 border-b border-slate-200 bg-white px-6 py-4">
          <span className="font-semibold">CloudOps AI Mission Control</span>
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
  );
}
