type Listener = () => void;

const storageKey = "cloudops-demo-token";
const listeners = new Set<Listener>();
let token: string | null = null;
let revision = 0;
let controller = new AbortController();
let expiryTimer: ReturnType<typeof setTimeout> | undefined;

export class ExpiredSessionError extends Error {
  readonly status = 401;

  constructor() {
    super("Session expired. Enter a new token.");
    this.name = "ExpiredSessionError";
  }
}

export function tokenExpiry(value: string): number | null {
  try {
    const payload = value.split(".")[1].replace(/-/g, "+").replace(/_/g, "/");
    const decoded = JSON.parse(atob(payload)) as { exp?: unknown };
    return typeof decoded.exp === "number" && Number.isFinite(decoded.exp) ? decoded.exp * 1000 : null;
  } catch {
    return null;
  }
}

export function getToken(): string | null {
  return token;
}

export function getAuthRevision(): number {
  return revision;
}

export function subscribeAuth(listener: Listener): () => void {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
}

export function setToken(value: string, persist = false): void {
  const next = value.trim() || null;
  const expiry = next ? tokenExpiry(next) : null;
  token = expiry !== null && expiry <= Date.now() ? null : next;
  clearTimeout(expiryTimer);
  try {
    if (persist && token) sessionStorage.setItem(storageKey, token);
    else sessionStorage.removeItem(storageKey);
  } catch {}
  controller.abort();
  controller = new AbortController();
  revision++;
  listeners.forEach((listener) => listener());
  if (token && expiry !== null) {
    const scheduleExpiry = () => {
      const remaining = expiry - Date.now();
      if (remaining <= 0) clearToken();
      else expiryTimer = setTimeout(scheduleExpiry, Math.min(remaining, 2147483647));
    };
    scheduleExpiry();
  }
}

export function clearToken(): void {
  setToken("");
}

export function restoreToken(): void {
  try {
    const saved = sessionStorage.getItem(storageKey);
    if (saved) setToken(saved, true);
  } catch {}
}

export function authHeaders(): Record<string, string> {
  return token ? { Authorization: "Bearer " + token } : {};
}

export function authFetch(input: RequestInfo | URL, options: RequestInit = {}): Promise<Response> {
  const signal = options.signal ? AbortSignal.any([options.signal, controller.signal]) : controller.signal;
  return fetch(input, { ...options, signal });
}

export function checkSession(response: Response): void {
  if (response.status === 401) throw new ExpiredSessionError();
}
