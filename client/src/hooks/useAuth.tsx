import { createContext, useContext, useState, useEffect, ReactNode } from "react";
import { useLocation } from "wouter";
import { supabase } from "@/lib/supabase";
import type { Session } from "@supabase/supabase-js";

const TOKEN_KEY = "botgpt_token";
const PROJECT_KEY = "botgpt_project_id";

interface AuthUser {
  id: string;
  email: string;
}

interface AuthContextType {
  user: AuthUser | null;
  token: string | null;
  projectId: string | null;
  isLoading: boolean;
  logout: () => Promise<void>;
}

const AuthContext = createContext<AuthContextType | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<AuthUser | null>(null);
  const [token, setToken] = useState<string | null>(null);
  const [projectId, setProjectId] = useState<string | null>(() => localStorage.getItem(PROJECT_KEY));
  const [isLoading, setIsLoading] = useState(true);
  const [, setLocation] = useLocation();

  async function syncWithBackend(session: Session) {
    const accessToken = session.access_token;
    localStorage.setItem(TOKEN_KEY, accessToken);
    setToken(accessToken);
    setUser({ id: session.user.id, email: session.user.email ?? "" });

    try {
      const res = await fetch("/api/auth/me", {
        headers: { Authorization: `Bearer ${accessToken}` },
      });
      if (res.ok) {
        const data = await res.json();
        if (data.default_project_id) {
          localStorage.setItem(PROJECT_KEY, data.default_project_id);
          setProjectId(data.default_project_id);
        }
      }
    } catch (_) {
      // non-fatal: workspace init failed but auth token is valid
    }
  }

  useEffect(() => {
    // Restore session on page load
    supabase.auth.getSession().then(({ data: { session } }) => {
      if (session) {
        syncWithBackend(session).finally(() => setIsLoading(false));
      } else {
        // No Supabase session — clear any stale tokens from old auth systems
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
        localStorage.removeItem(TOKEN_KEY);
        localStorage.removeItem(PROJECT_KEY);
        setToken(null);
        setUser(null);
        setProjectId(null);
      }
    });

    return () => subscription.unsubscribe();
  }, []);

  const logout = async () => {
    await supabase.auth.signOut();
    localStorage.removeItem(TOKEN_KEY);
    localStorage.removeItem(PROJECT_KEY);
    setToken(null);
    setUser(null);
    setProjectId(null);
    setLocation("/login");
  };

  return (
    <AuthContext.Provider value={{ user, token, projectId, isLoading, logout }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}
