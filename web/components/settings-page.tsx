"use client";

import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { clearToken, ExpiredSessionError, hasExpiredSession, setToken, tokenExpiry, validateDemoToken } from "@/lib/auth";
import { fetchRole } from "@/lib/incidents";
import { ResourceApiError } from "@/lib/resources";
import { useAuth } from "./providers";
import { useTheme } from "./app-shell";

export function SettingsPage({ demoAuth = false }: { demoAuth?: boolean }) {
  const { token } = useAuth();
  const { dark, toggleTheme } = useTheme();
  const [input, setInput] = useState("");
  const [error, setError] = useState("");
  const identity = useQuery({
    queryKey: ["settings", "identity"],
    queryFn: ({ signal }) => fetchRole(signal),
    enabled: !demoAuth || !!token,
    retry: false,
  });
  const expiry = token ? tokenExpiry(token) : null;

  return <div className="space-y-6">
    <h1 className="text-2xl font-bold">Settings</h1>
    <section className="space-y-3 rounded border bg-white p-4" aria-labelledby="identity-heading">
      <h2 id="identity-heading" className="text-xl font-semibold">Identity</h2>
      {identity.isFetching && <p role="status">Loading identity...</p>}
      {hasExpiredSession() && <p role="alert">Session expired. Enter a new token.</p>}
      {!token && demoAuth && !hasExpiredSession() && <p>No active demo session.</p>}
      {identity.isError && !hasExpiredSession() && <div role="alert">
        <p>{identity.error instanceof ExpiredSessionError ? "Session expired. Enter a new token." : identity.error instanceof ResourceApiError && identity.error.status === 403 ? "Permission denied." : "Could not load identity."}</p>
        <button type="button" className="rounded border px-3 py-1" onClick={() => void identity.refetch()}>Retry</button>
      </div>}
      {identity.data && <dl className="space-y-1">
        <div><dt className="inline font-semibold">User ID: </dt><dd className="inline">{identity.data.user_id}</dd></div>
        <div><dt className="inline font-semibold">Tenant ID: </dt><dd className="inline">{identity.data.tenant_id}</dd></div>
        <div><dt className="inline font-semibold">Role: </dt><dd className="inline">{identity.data.role}</dd></div>
      </dl>}
    </section>
    <section className="space-y-3 rounded border bg-white p-4" aria-labelledby="theme-heading">
      <h2 id="theme-heading" className="text-xl font-semibold">Theme</h2>
      <p>Current theme: {dark ? "dark" : "light"}</p>
      <button type="button" className="rounded border px-3 py-1" onClick={toggleTheme}>Switch to {dark ? "light" : "dark"} theme</button>
    </section>
    {demoAuth && <section className="space-y-3 rounded border bg-white p-4" aria-labelledby="session-heading">
      <h2 id="session-heading" className="text-xl font-semibold">Local-demo session</h2>
      <p>Demo tokens are for trusted local environments only. Anyone with a token can act as that identity. The server verifies tokens and permissions; expiry shown here is not verification. Tokens are kept in memory by default and are not saved to local storage.</p>
      <p>Live event streams may send the token in the URL, which can appear in logs. Do not use real credentials.</p>
      {token && expiry !== null && <p>Session expires: {new Date(expiry).toLocaleString()}</p>}
      <form className="space-y-3" onSubmit={(event) => {
        event.preventDefault();
        const validation = validateDemoToken(input);
        if (validation) {
          setError(validation === "expired" ? "Token has expired." : "Invalid demo token format.");
          return;
        }
        setInput("");
        setError("");
        setToken(input);
      }}>
        <label className="block">Demo token <input type="password" autoComplete="off" className="rounded border px-2 py-1" value={input} onChange={(event) => setInput(event.target.value)} /></label>
        {error && <p role="alert">{error}</p>}
        <button type="submit" className="rounded border px-3 py-1">Start session</button>
      </form>
      <div className="flex gap-2">
        <button type="button" className="rounded border px-3 py-1" onClick={clearToken}>Switch identity</button>
        <button type="button" className="rounded border px-3 py-1" onClick={clearToken}>Logout</button>
      </div>
    </section>}
  </div>;
}
