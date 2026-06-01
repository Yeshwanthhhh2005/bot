import { useState } from "react";
import { Github } from "lucide-react";
import { Button } from "@/components/ui/button";
import { supabase } from "@/lib/supabase";
import { friendlyAuthError } from "@/lib/authErrors";

/**
 * Google + GitHub sign-in via Supabase OAuth.
 *
 * Clicking a provider redirects the browser to that provider, and on return
 * Supabase establishes the session. The existing onAuthStateChange listener in
 * AuthProvider then syncs the token with the backend, so no extra handling is
 * needed here. Providers must be enabled in the Supabase dashboard (Auth ->
 * Providers) with their OAuth client id/secret, and the site origin must be in
 * the allowed Redirect URLs.
 */
function GoogleIcon() {
  return (
    <svg className="w-4 h-4" viewBox="0 0 24 24" aria-hidden="true">
      <path fill="#4285F4" d="M22.56 12.25c0-.78-.07-1.53-.2-2.25H12v4.26h5.92a5.06 5.06 0 0 1-2.2 3.32v2.77h3.57c2.08-1.92 3.27-4.74 3.27-8.1z" />
      <path fill="#34A853" d="M12 23c2.97 0 5.46-.98 7.28-2.66l-3.57-2.77c-.98.66-2.23 1.06-3.71 1.06-2.86 0-5.29-1.93-6.16-4.53H2.18v2.84A11 11 0 0 0 12 23z" />
      <path fill="#FBBC05" d="M5.84 14.1a6.6 6.6 0 0 1 0-4.2V7.06H2.18a11 11 0 0 0 0 9.88l3.66-2.84z" />
      <path fill="#EA4335" d="M12 4.75c1.62 0 3.06.56 4.21 1.64l3.15-3.15C17.45 1.46 14.97.5 12 .5A11 11 0 0 0 2.18 6.94l3.66 2.84C6.71 7.18 9.14 4.75 12 4.75z" />
    </svg>
  );
}

export function OAuthButtons({
  onError,
  redirectTo = "/app/widget",
  intent = "login",
}: {
  onError?: (message: string) => void;
  redirectTo?: string;
  /**
   * "login"  — only existing accounts may sign in; unregistered Google/GitHub
   *            accounts are rejected ("no account, please sign up").
   * "signup" — first-time Google/GitHub sign-in creates the account.
   * Stored in sessionStorage and read back after the OAuth redirect by
   * AuthProvider.syncWithBackend, which forwards it to /api/auth/me.
   */
  intent?: "login" | "signup";
}) {
  const [loading, setLoading] = useState<"google" | "github" | null>(null);

  async function signInWith(provider: "google" | "github") {
    setLoading(provider);
    onError?.("");
    try {
      // Remember which page started the OAuth flow so the post-redirect sync
      // knows whether to allow account creation.
      sessionStorage.setItem("oauth_intent", intent);
      const { error } = await supabase.auth.signInWithOAuth({
        provider,
        options: { redirectTo: `${window.location.origin}${redirectTo}` },
      });
      // On success the browser navigates away to the provider, so nothing
      // below runs. An error here means the provider isn't configured.
      if (error) throw error;
    } catch (e) {
      // Redirect never happened — drop the stored intent so it can't leak into
      // a later sync.
      sessionStorage.removeItem("oauth_intent");
      onError?.(friendlyAuthError(e));
      setLoading(null);
    }
  }

  return (
    <div className="mt-6 space-y-4">
      <div className="flex items-center gap-3 text-xs text-muted-foreground">
        <span className="h-px flex-1 bg-border" />
        Or continue with
        <span className="h-px flex-1 bg-border" />
      </div>
      <div className="grid grid-cols-2 gap-3">
        <Button
          type="button"
          variant="outline"
          className="h-11 rounded-lg gap-2"
          disabled={loading !== null}
          onClick={() => signInWith("google")}
        >
          <GoogleIcon />
          {loading === "google" ? "Redirecting…" : "Google"}
        </Button>
        <Button
          type="button"
          variant="outline"
          className="h-11 rounded-lg gap-2"
          disabled={loading !== null}
          onClick={() => signInWith("github")}
        >
          <Github className="w-4 h-4" />
          {loading === "github" ? "Redirecting…" : "GitHub"}
        </Button>
      </div>
    </div>
  );
}
