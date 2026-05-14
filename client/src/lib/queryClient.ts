import { QueryClient, QueryFunction } from "@tanstack/react-query";
import { supabase } from "./supabase";

const TOKEN_KEY = "botgpt_token";

function getAuthHeaders(): Record<string, string> {
  // Supabase persists the access token in its own storage (IndexedDB by
  // default). We mirror the latest value to localStorage so non-React code
  // (eg the SSE-streamed widget bridge in dev) can read it synchronously,
  // but the source of truth remains the Supabase client.
  const token = localStorage.getItem(TOKEN_KEY);
  return token ? { Authorization: `Bearer ${token}` } : {};
}

// Try to refresh the session ONCE before bouncing to /login. If Supabase
// can mint a fresh JWT (refresh token still valid), the user stays signed
// in transparently. We dedupe in-flight refreshes so a burst of 401s only
// triggers one refresh call.
let _refreshInFlight: Promise<string | null> | null = null;
async function tryRefreshToken(): Promise<string | null> {
  if (_refreshInFlight) return _refreshInFlight;
  _refreshInFlight = (async () => {
    try {
      const { data, error } = await supabase.auth.refreshSession();
      if (error || !data.session?.access_token) return null;
      localStorage.setItem(TOKEN_KEY, data.session.access_token);
      return data.session.access_token;
    } catch {
      return null;
    } finally {
      // Allow the next refresh attempt after this one settles.
      setTimeout(() => { _refreshInFlight = null; }, 50);
    }
  })();
  return _refreshInFlight;
}

async function handleUnauthorized(): Promise<string | null> {
  const fresh = await tryRefreshToken();
  if (fresh) return fresh;
  localStorage.removeItem(TOKEN_KEY);
  localStorage.removeItem("botgpt_project_id");
  if (typeof window !== "undefined" && window.location.pathname !== "/login") {
    window.location.href = "/login";
  }
  return null;
}

async function throwIfResNotOk(res: Response) {
  if (!res.ok) {
    const text = (await res.text()) || res.statusText;
    throw new Error(`${res.status}: ${text}`);
  }
}

async function fetchWithAuthRetry(
  input: RequestInfo,
  init: RequestInit = {},
): Promise<Response> {
  const headers: Record<string, string> = {
    ...(init.headers as Record<string, string> | undefined),
    ...getAuthHeaders(),
  };
  let res = await fetch(input, { ...init, headers });
  if (res.status !== 401) return res;

  // 401: try to refresh once before falling back to logout.
  const fresh = await handleUnauthorized();
  if (!fresh) return res;
  const retryHeaders = { ...headers, Authorization: `Bearer ${fresh}` };
  res = await fetch(input, { ...init, headers: retryHeaders });
  return res;
}

export async function apiRequest(
  method: string,
  url: string,
  data?: unknown,
): Promise<Response> {
  const headers: Record<string, string> = {};
  if (data) headers["Content-Type"] = "application/json";
  const res = await fetchWithAuthRetry(url, {
    method,
    headers,
    body: data ? JSON.stringify(data) : undefined,
  });
  await throwIfResNotOk(res);
  return res;
}

type UnauthorizedBehavior = "returnNull" | "throw";
export const getQueryFn: <T>(options: {
  on401: UnauthorizedBehavior;
}) => QueryFunction<T> =
  ({ on401: unauthorizedBehavior }) =>
  async ({ queryKey }) => {
    const res = await fetchWithAuthRetry(queryKey[0] as string);
    if (unauthorizedBehavior === "returnNull" && res.status === 401) {
      return null;
    }
    await throwIfResNotOk(res);
    return await res.json();
  };

export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      queryFn: getQueryFn({ on401: "throw" }),
      refetchInterval: false,
      // Refocus-refetch storms a 5-page dashboard. Disable by default; pages
      // that genuinely need it can opt in per-query.
      refetchOnWindowFocus: false,
      staleTime: 30_000,
      retry: 1,
    },
    mutations: {
      retry: false,
    },
  },
});
