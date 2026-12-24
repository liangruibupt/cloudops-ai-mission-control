type Listener = () => void;

const storageKey = "cloudops-demo-token";
const listeners = new Set<Listener>();
let token: string | null = null;
let expiredSession = false;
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
  const devToken = /^[1-9]\d{0,18}\.(\d{1,12})\.[0-9a-f]{64}$/.exec(value);
  if (devToken) return Number(devToken[1]) * 1000;
  try {
    const payload = value.split(".")[1].replace(/-/g, "+").replace(/_/g, "/");
    const decoded = JSON.parse(atob(payload)) as { exp?: unknown };
    return typeof decoded.exp === "number" && Number.isFinite(decoded.exp) ? decoded.exp * 1000 : null;
  } catch {
    return null;
  }
}

export function validateDemoToken(value: string): "invalid" | "expired" | null {
  const trimmed = value.trim();
  if (!/^[1-9]\d{0,18}\.\d{1,12}\.[0-9a-f]{64}$/.test(trimmed)) return "invalid";
  return tokenExpiry(trimmed)! <= Date.now() ? "expired" : null;
}

export function getToken(): string | null {
  return token;
}

export function hasExpiredSession(): boolean {
  return expiredSession;
}

export function getAuthRevision(): number {
  return revision;
}

export function subscribeAuth(listener: Listener): () => void {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
}

export function setToken(value: string, persist = false, expired = false): void {
  const next = value.trim() || null;
  const expiry = next ? tokenExpiry(next) : null;
  token = expiry !== null && expiry <= Date.now() ? null : next;
  expiredSession = expired || (!!next && !token);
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
      if (remaining <= 0) setToken("", false, true);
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

export async function authFetch(input: RequestInfo | URL, options: RequestInit = {}): Promise<Response> {
  const signal = options.signal ? AbortSignal.any([options.signal, controller.signal]) : controller.signal;
  const requestRevision = revision;
  const response = await fetch(input, { ...options, signal });
  if (response.status === 401 && token && requestRevision === revision) setToken("", false, true);
  return response;
}

export function checkSession(response: Response): void {
  if (response.status === 401) throw new ExpiredSessionError();
}
