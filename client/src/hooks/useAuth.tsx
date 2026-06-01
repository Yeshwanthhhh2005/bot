import { createContext, useContext, useState, useEffect, useRef, ReactNode } from "react";
import { useLocation } from "wouter";
import { supabase } from "@/lib/supabase";
import type { Session } from "@supabase/supabase-js";

const TOKEN_KEY = "botgpt_token";
const PROJECT_KEY = "botgpt_project_id";

interface AuthUser {
  id: string;
  email: string;
  name: string;
}

interface AuthContextType {
  user: AuthUser | null;
  token: string | null;
  projectId: string | null;
  setProjectId: (id: string) => void;
  isLoading: boolean;
  /** True while an OAuth return is being verified against the backend, so the
   *  dashboard isn't shown before we know the account is allowed in. */
  isVerifying: boolean;
  isNewUser: boolean;
  onboardingCompleted: boolean;
  markOnboardingComplete: () => Promise<void>;
  logout: () => Promise<void>;
}

const AuthContext = createContext<AuthContextType | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<AuthUser | null>(null);
  const [token, setToken] = useState<string | null>(null);
  const [projectId, setProjectIdState] = useState<string | null>(() => localStorage.getItem(PROJECT_KEY));
  const [isLoading, setIsLoading] = useState(true);
  const [isVerifying, setIsVerifying] = useState(false);
  const [isNewUser, setIsNewUser] = useState(false);
  const [onboardingCompleted, setOnboardingCompleted] = useState(false);
  const [, setLocation] = useLocation();
  // Guards against syncing the same session twice (getSession + onAuthStateChange
  // both fire on an OAuth return). Keyed by access token so a refreshed token
  // still re-syncs.
  const syncedTokenRef = useRef<string | null>(null);

  const setProjectId = (id: string) => {
    setProjectIdState(id);
    localStorage.setItem(PROJECT_KEY, id);
  };

  async function syncWithBackend(session: Session) {
    const accessToken = session.access_token;
    if (syncedTokenRef.current === accessToken) return; // already handled this session
    syncedTokenRef.current = accessToken;

    localStorage.setItem(TOKEN_KEY, accessToken);
    setToken(accessToken);
    const email = session.user.email ?? "";
    const name = (session.user.user_metadata?.name as string | undefined)
      || (session.user.user_metadata?.full_name as string | undefined)
      || email.split("@")[0];
    setUser({ id: session.user.id, email, name });

    // If this sync follows an OAuth click, the originating page told us whether
    // to allow account creation. It's one-shot: consume it now.
    const intent = sessionStorage.getItem("oauth_intent");
    sessionStorage.removeItem("oauth_intent");
    const isOAuthReturn = intent === "login" || intent === "signup";
    const url = isOAuthReturn ? `/api/auth/me?intent=${intent}` : "/api/auth/me";

    // While an OAuth return is being checked, hold the dashboard back so a
    // soon-to-be-rejected login doesn't flash the dashboard for a second.
    if (isOAuthReturn) setIsVerifying(true);

    try {
      const res = await fetch(url, {
        headers: { Authorization: `Bearer ${accessToken}` },
      });

      // Login page + unregistered Google/GitHub account → backend refuses to
      // create one. Sign back out and bounce to /login with a clear message
      // instead of dropping them into a half-created dashboard.
      if (res.status === 403) {
        const body = await res.json().catch(() => null);
        const code = body?.detail?.code ?? body?.code;
        if (code === "not_registered") {
          sessionStorage.setItem("auth_notice", "no_account");
          syncedTokenRef.current = null;
          await supabase.auth.signOut();
          setLocation("/login");
          return;
        }
      }

      if (res.ok) {
        const data = await res.json();
        if (data.default_project_id) {
          localStorage.setItem(PROJECT_KEY, data.default_project_id);
          setProjectIdState(data.default_project_id);
        }
        if (data.is_new_user) {
          setIsNewUser(true);
        }
        if (typeof data.onboarding_completed === "boolean") {
          setOnboardingCompleted(data.onboarding_completed);
        }
      }
    } catch (_) {
      // non-fatal: workspace init failed but auth token is valid
    } finally {
      if (isOAuthReturn) setIsVerifying(false);
    }
  }

  const markOnboardingComplete = async () => {
    setIsNewUser(false);
    setOnboardingCompleted(true);
    try {
      const t = localStorage.getItem(TOKEN_KEY);
      await fetch("/api/auth/onboarding-complete", {
        method: "PUT",
        headers: t ? { Authorization: `Bearer ${t}` } : {},
      });
    } catch (_) {
      // non-fatal
    }
  };

  useEffect(() => {
    // Restore session on page load
    supabase.auth.getSession().then(({ data: { session } }) => {
      if (session) {
        syncWithBackend(session).finally(() => setIsLoading(false));
      } else {
        // No Supabase session — clear any stale tokens
        localStorage.removeItem(TOKEN_KEY);
        localStorage.removeItem(PROJECT_KEY);
        setIsLoading(false);
      }
    });

    // Listen for login / logout / token refresh events
    const { data: { subscription } } = supabase.auth.onAuthStateChange((_event, session) => {
      if (session) {
        syncWithBackend(session);
      } else {
        syncedTokenRef.current = null;
        localStorage.removeItem(TOKEN_KEY);
        localStorage.removeItem(PROJECT_KEY);
        setToken(null);
        setUser(null);
        setProjectIdState(null);
        setIsNewUser(false);
        setOnboardingCompleted(false);
      }
    });

    return () => subscription.unsubscribe();
  }, []);

  const logout = async () => {
    syncedTokenRef.current = null;
    await supabase.auth.signOut();
    localStorage.removeItem(TOKEN_KEY);
    localStorage.removeItem(PROJECT_KEY);
    setToken(null);
    setUser(null);
    setProjectIdState(null);
    setIsNewUser(false);
    setOnboardingCompleted(false);
    setLocation("/login");
  };

  return (
    <AuthContext.Provider value={{
      user,
      token,
      projectId,
      setProjectId,
      isLoading,
      isVerifying,
      isNewUser,
      onboardingCompleted,
      markOnboardingComplete,
      logout,
    }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}
