"use client";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useEffect, useState, useSyncExternalStore } from "react";
import { getAuthRevision, getToken, restoreToken, subscribeAuth } from "@/lib/auth";

export function useAuth() {
  const revision = useSyncExternalStore(subscribeAuth, getAuthRevision, () => 0);
  return { token: getToken(), revision };
}

export function Providers({ children, demoAuth = false }: { children: React.ReactNode; demoAuth?: boolean }) {
  const [client] = useState(() => new QueryClient());
  const { revision } = useAuth();

  useEffect(() => {
    const unsubscribe = subscribeAuth(() => {
      void client.cancelQueries();
      client.clear();
    });
    if (demoAuth) restoreToken();
    return unsubscribe;
  }, [client, demoAuth]);

  return <QueryClientProvider client={client}><div key={revision}>{children}</div></QueryClientProvider>;
}
