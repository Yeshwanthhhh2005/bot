import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import type { AdminRole, AdminUser } from "../lib/types";
import {
  fetchCurrentAdmin,
  login as apiLogin,
  logout as apiLogout,
  verify2FA as apiVerify2FA,
} from "../lib/api";

interface PendingTwoFA {
  email: string;
  pendingToken: string;
}

interface AuthCtx {
  user: AdminUser | null;
  pending: PendingTwoFA | null;
  loading: boolean;
  startLogin: (email: string, password: string) => Promise<{ needs2FA: boolean }>;
  complete2FA: (code: string) => Promise<void>;
  logout: () => Promise<void>;
  can: (role: AdminRole | AdminRole[]) => boolean;
  isReadOnly: () => boolean;
}

const Ctx = createContext<AuthCtx | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<AdminUser | null>(null);
  const [pending, setPending] = useState<PendingTwoFA | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    (async () => {
      try {
        const u = await fetchCurrentAdmin();
        if (u) setUser(u);
      } catch {
        // unauthenticated — fine, just leave user=null
      } finally {
        setLoading(false);
      }
    })();
  }, []);

  const startLogin = async (email: string, password: string) => {
    const r = await apiLogin(email, password);
    if (r.needs2FA) {
      setPending({ email, pendingToken: r.pendingToken });
      return { needs2FA: true };
    }
    setUser(r.admin);
    setPending(null);
    return { needs2FA: false };
  };

  const complete2FA = async (code: string) => {
    if (!pending) throw new Error("No pending login");
    const admin = await apiVerify2FA(pending.pendingToken, code);
    setUser(admin);
    setPending(null);
  };

  const logout = async () => {
    await apiLogout();
    setUser(null);
    setPending(null);
  };

  const can: AuthCtx["can"] = (role) => {
    if (!user) return false;
    if (user.role === "super_admin") return true;
    const wanted = Array.isArray(role) ? role : [role];
    return wanted.includes(user.role);
  };

  const isReadOnly = () => user?.role === "analytics_admin";

  return (
    <Ctx.Provider value={{ user, pending, loading, startLogin, complete2FA, logout, can, isReadOnly }}>
      {children}
    </Ctx.Provider>
  );
}

export function useAuth() {
  const v = useContext(Ctx);
  if (!v) throw new Error("useAuth must be used inside <AuthProvider>");
  return v;
}
