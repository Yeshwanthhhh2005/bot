import { useState, useEffect } from "react";
import { Link, useLocation } from "wouter";
import { motion } from "framer-motion";
import { ArrowRight, KeyRound, CheckCircle2, Eye, EyeOff } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ThemeToggle } from "@/components/theme-toggle";
import { supabase } from "@/lib/supabase";
import { friendlyAuthError } from "@/lib/authErrors";

/**
 * Lands here from the "reset password" email link. Supabase parses the
 * recovery token from the URL (detectSessionInUrl) and fires a
 * PASSWORD_RECOVERY event, giving a short-lived session. The user sets a new
 * password via updateUser(), which both changes it and logs them in.
 */
export default function ResetPassword() {
  const [, setLocation] = useLocation();
  const [hasSession, setHasSession] = useState<boolean | null>(null); // null = still checking
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [showPw, setShowPw] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [done, setDone] = useState(false);

  useEffect(() => {
    const { data: { subscription } } = supabase.auth.onAuthStateChange((event, session) => {
      if (event === "PASSWORD_RECOVERY" || session) setHasSession(true);
    });

    // Recovery links can arrive in three shapes — handle all so a reset never
    // silently dead-ends:
    //   1. ?token_hash=…&type=recovery → verifyOtp. The reliable path: it needs
    //      NO PKCE verifier from localStorage, so it works even when the link is
    //      opened on a different device/browser or after a cross-origin redirect.
    //   2. ?code=…                     → PKCE, exchanged by detectSessionInUrl
    //      (only works in the same browser that requested the reset).
    //   3. #access_token=…             → implicit, parsed by detectSessionInUrl.
    const params = new URLSearchParams(window.location.search);
    const tokenHash = params.get("token_hash");
    const linkErr = params.get("error_description") || params.get("error");

    if (linkErr) {
      console.error("reset-password: link error:", linkErr);
      setHasSession(false);
    } else if (tokenHash) {
      supabase.auth
        .verifyOtp({ token_hash: tokenHash, type: "recovery" })
        .then(({ error: vErr }) => {
          if (vErr) { console.error("reset-password: verifyOtp failed:", vErr); setHasSession(false); }
          else setHasSession(true);
        });
    } else {
      supabase.auth.getSession().then(({ data: { session } }) => {
        if (session) setHasSession(true);
        // Give detectSessionInUrl a moment to parse a ?code= / #access_token
        // recovery token; if no session appears, the link is invalid/expired.
        else setTimeout(() => setHasSession((v) => (v === null ? false : v)), 1800);
      });
    }
    return () => subscription.unsubscribe();
  }, []);

  const handleSubmit = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setError(null);
    if (password.length < 8) { setError("Password must be at least 8 characters."); return; }
    if (!/[a-zA-Z]/.test(password) || !/[0-9]/.test(password)) {
      setError("Password must include at least one letter and one number.");
      return;
    }
    if (password !== confirm) { setError("Passwords don't match."); return; }
    setSaving(true);
    try {
      const { error: uErr } = await supabase.auth.updateUser({ password });
      if (uErr) throw uErr;
      setDone(true);
      setTimeout(() => setLocation("/app/widget"), 1600);
    } catch (err) {
      // Log the full error for diagnosis; show a clean, friendly message.
      console.error("reset-password: updateUser failed:", err);
      const raw = (err instanceof Error ? err.message : "").toLowerCase();
      if (raw.includes("session") || raw.includes("missing") || raw.includes("expired") ||
          raw.includes("not authenticated") || raw.includes("jwt")) {
        setError("This reset link is invalid or has expired. Request a new one from the login page.");
      } else {
        // In the reset flow an unexplained failure is almost always the new
        // password itself — guide the user to a valid one instead of a vague
        // "something went wrong". Specific reasons (leaked, same-as-old, too
        // short) still come through friendlyAuthError's own mappings.
        setError(friendlyAuthError(
          err,
          "We couldn't update your password. Use at least 8 characters with at least one letter and one number, then try again.",
        ));
      }
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="min-h-screen bg-background flex flex-col justify-center py-12 sm:px-6 lg:px-8 relative overflow-hidden">
      <div className="fixed top-4 right-4 z-20"><ThemeToggle /></div>
      <Link href="/login" className="fixed top-4 left-4 z-20 flex items-center gap-1.5 text-sm text-muted-foreground hover:text-foreground transition-colors">
        <ArrowRight className="w-4 h-4 rotate-180" /> Back to sign in
      </Link>
      <div className="absolute top-0 left-1/2 -translate-x-1/2 w-[800px] h-[300px] bg-primary/10 blur-[120px] rounded-full opacity-50 pointer-events-none" />

      <div className="sm:mx-auto sm:w-full sm:max-w-md z-10">
        <Link href="/">
          <div className="flex justify-center items-center gap-2 cursor-pointer mb-6">
            <img src="/favicon.svg" alt="BotPlexus" className="w-10 h-10 rounded-xl" />
          </div>
        </Link>
        <h2 className="mt-2 text-center text-3xl font-semibold tracking-tight text-foreground">Set a new password</h2>
      </div>

      <motion.div
        initial={{ opacity: 0, y: 20 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.4 }}
        className="mt-8 sm:mx-auto sm:w-full sm:max-w-md z-10"
      >
        <div className="glass-card py-8 px-4 shadow-2xl sm:rounded-2xl sm:px-10">
          {done ? (
            <div className="text-center space-y-3 py-4">
              <div className="w-12 h-12 rounded-full bg-emerald-500/10 flex items-center justify-center mx-auto">
                <CheckCircle2 className="w-6 h-6 text-emerald-500" />
              </div>
              <p className="text-sm text-foreground">Password updated. Signing you in…</p>
            </div>
          ) : hasSession === null ? (
            <div className="flex flex-col items-center gap-3 py-6">
              <div className="w-6 h-6 border-2 border-primary border-t-transparent rounded-full animate-spin" />
              <p className="text-sm text-muted-foreground">Verifying your reset link…</p>
            </div>
          ) : hasSession === false ? (
            <div className="text-center space-y-3 py-4">
              <p className="text-sm text-red-400">This reset link is invalid or has expired.</p>
              <Link href="/login" className="inline-block font-medium text-primary hover:text-primary/80 transition-colors text-sm">
                Request a new reset link
              </Link>
            </div>
          ) : (
            <>
              <div className="flex justify-center mb-4">
                <div className="w-12 h-12 rounded-full bg-primary/10 flex items-center justify-center">
                  <KeyRound className="w-6 h-6 text-primary" />
                </div>
              </div>
              <form className="space-y-5" onSubmit={handleSubmit}>
                <div>
                  <Label htmlFor="password" className="text-muted-foreground">New password</Label>
                  <div className="mt-1 relative">
                    <Input id="password" type={showPw ? "text" : "password"} required minLength={8} value={password}
                      onChange={(e) => setPassword(e.target.value)}
                      className="bg-background border-input h-11 rounded-lg focus-visible:ring-primary/50 pr-10" placeholder="••••••••" autoFocus />
                    <button type="button" onClick={() => setShowPw((v) => !v)} tabIndex={-1}
                      aria-label={showPw ? "Hide password" : "Show password"}
                      className="absolute inset-y-0 right-0 flex items-center pr-3 text-muted-foreground hover:text-foreground transition-colors">
                      {showPw ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
                    </button>
                  </div>
                  <p className="text-xs text-muted-foreground mt-1.5">
                    At least 8 characters, including one letter and one number.
                  </p>
                </div>
                <div>
                  <Label htmlFor="confirm" className="text-muted-foreground">Confirm new password</Label>
                  <div className="mt-1 relative">
                    <Input id="confirm" type={showPw ? "text" : "password"} required minLength={8} value={confirm}
                      onChange={(e) => setConfirm(e.target.value)}
                      className="bg-background border-input h-11 rounded-lg focus-visible:ring-primary/50 pr-10" placeholder="••••••••" />
                    <button type="button" onClick={() => setShowPw((v) => !v)} tabIndex={-1}
                      aria-label={showPw ? "Hide password" : "Show password"}
                      className="absolute inset-y-0 right-0 flex items-center pr-3 text-muted-foreground hover:text-foreground transition-colors">
                      {showPw ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
                    </button>
                  </div>
                </div>

                {error && <p className="text-sm text-red-400 text-center">{error}</p>}

                <Button type="submit" disabled={saving} className="w-full h-11 rounded-lg text-base">
                  {saving ? "Updating..." : "Update password"}
                </Button>
              </form>
            </>
          )}
        </div>
      </motion.div>
    </div>
  );
}
