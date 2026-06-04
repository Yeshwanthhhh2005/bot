import { createContext, useContext, useState, useEffect, useRef, ReactNode } from "react";
import { useLocation } from "wouter";
import { supabase } from "@/lib/supabase";
import type { Session } from "@supabase/supabase-js";
import { queryClient } from "@/lib/queryClient";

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
  /** True only after /api/auth/me has confirmed (and provisioned) the account
   *  for the current session. The dashboard must not render until this is true,
   *  so a user is never shown the app before the backend account exists. */
  accountReady: boolean;
  isNewUser: boolean;
  /** True for a Google/GitHub user who hasn't filled in the profile details
   *  (business name) that the email signup form collects. */
  needsProfile: boolean;
  markProfileComplete: () => void;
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
  const [accountReady, setAccountReady] = useState(false);
  const [isNewUser, setIsNewUser] = useState(false);
  const [needsProfile, setNeedsProfile] = useState(false);
  const [onboardingCompleted, setOnboardingCompleted] = useState(false);
  const [, setLocation] = useLocation();
  // Guards against syncing the same session twice (getSession + onAuthStateChange
  // both fire on an OAuth return). Keyed by access token so a refreshed token
  // still re-syncs.
  const syncedTokenRef = useRef<string | null>(null);

  const setProjectId = (id: string) => {
    if (id === projectId) return;
    setProjectIdState(id);
    localStorage.setItem(PROJECT_KEY, id);
    // Switching the active project (chatbot): wipe all cached query data so every
    // dashboard page reloads for the newly selected project instead of showing the
    // previous project's cached analytics / config / conversations.
    queryClient.clear();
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

    // Google/GitHub users skip the email signup form, so they have no business
    // name yet. Flag them so we can collect it once, right after login.
    const provider = (session.user.app_metadata as { provider?: string } | undefined)?.provider;
    const isOAuth = provider === "google" || provider === "github";
    const hasBusiness = !!(session.user.user_metadata as { business_name?: string } | undefined)?.business_name;
    setNeedsProfile(isOAuth && !hasBusiness);

    // If this sync follows an OAuth click, the originating page told us whether
    // to allow account creation. It's one-shot: consume it now.
    const intent = sessionStorage.getItem("oauth_intent");
    sessionStorage.removeItem("oauth_intent");
    const isOAuthReturn = intent === "login" || intent === "signup";
    const url = isOAuthReturn ? `/api/auth/me?intent=${intent}` : "/api/auth/me";

    // Fail closed: if the account can't be confirmed/provisioned, send the user
    // back to /login with a notice rather than into a broken dashboard.
    const bounceToLogin = async (notice: string) => {
      sessionStorage.setItem("auth_notice", notice);
      syncedTokenRef.current = null;
      setAccountReady(false);
      await supabase.auth.signOut();
      setLocation("/login");
    };

    try {
      const res = await fetch(url, {
        headers: { Authorization: `Bearer ${accessToken}` },
      });

      // Login page + unregistered Google/GitHub account → backend refuses to
      // create one. Bounce back with a clear message.
      if (res.status === 403) {
        const body = await res.json().catch(() => null);
        const code = body?.detail?.code ?? body?.code;
        if (code === "not_registered") {
          await bounceToLogin("no_account");
          return;
        }
      }

      if (!res.ok) {
        // Account couldn't be loaded/created (e.g. server error). Do NOT show
        // the dashboard — bounce to login so the user can retry cleanly.
        await bounceToLogin("sync_failed");
        return;
      }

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
      // Only now is the account confirmed — allow the dashboard to render.
      setAccountReady(true);
    } catch (_) {
      // Network/transport failure — also fail closed.
      await bounceToLogin("sync_failed");
    }
  }

  const markProfileComplete = () => setNeedsProfile(false);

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
        setNeedsProfile(false);
        setOnboardingCompleted(false);
        setAccountReady(false);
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
    setAccountReady(false);
    setLocation("/login");
  };

  return (
    <AuthContext.Provider value={{
      user,
      token,
      projectId,
      setProjectId,
      isLoading,
      accountReady,
      isNewUser,
      needsProfile,
      markProfileComplete,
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
