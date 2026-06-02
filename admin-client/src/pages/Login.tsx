import { useState } from "react";
import { ShieldCheck, KeyRound, Lock, Mail } from "lucide-react";
import { toast } from "sonner";
import { useAuth } from "@/hooks/useAuth";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

export default function Login() {
  const { startLogin, complete2FA, pending } = useAuth();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);

  const submitCreds = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try {
      const { needs2FA } = await startLogin(email, password);
      if (!needs2FA) toast.success("Welcome back");
    } catch (err) {
      toast.error((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const submitOtp = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try {
      await complete2FA(code);
      toast.success("Welcome back");
    } catch (err) {
      toast.error((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="relative flex min-h-screen items-center justify-center bg-background grid-bg px-6">
      <div className="absolute inset-0 bg-gradient-to-b from-transparent via-background/70 to-background pointer-events-none" />

      <div className="relative w-full max-w-md">
        <div className="mb-8 flex flex-col items-center text-center">
          <div className="flex h-12 w-12 items-center justify-center rounded-xl bg-primary text-primary-foreground mb-3 shadow-md">
            <ShieldCheck className="h-6 w-6" />
          </div>
          <h1 className="text-2xl font-bold tracking-tight">BotPlexus Admin Console</h1>
          <p className="mt-1 text-sm text-muted-foreground">Restricted access — authorised personnel only.</p>
        </div>

        <Card className="p-6">
          {!pending ? (
            <form onSubmit={submitCreds} className="space-y-4">
              <div className="space-y-2">
                <Label htmlFor="email">Work email</Label>
                <div className="relative">
                  <Mail className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-muted-foreground" />
                  <Input
                    id="email"
                    type="email"
                    autoComplete="username"
                    placeholder="you@botgpt.com"
                    required
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    className="pl-9"
                  />
                </div>
              </div>

              <div className="space-y-2">
                <Label htmlFor="password">Password</Label>
                <div className="relative">
                  <Lock className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-muted-foreground" />
                  <Input
                    id="password"
                    type="password"
                    autoComplete="current-password"
                    placeholder="••••••••"
                    required
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    className="pl-9"
                  />
                </div>
              </div>

              <Button type="submit" className="w-full" disabled={busy}>
                {busy ? "Signing in…" : "Sign in"}
              </Button>
            </form>
          ) : (
            <form onSubmit={submitOtp} className="space-y-4">
              <div className="rounded-md border border-border bg-secondary/40 p-3 text-xs text-muted-foreground">
                Signed in as <span className="font-medium text-foreground">{pending.email}</span>. Enter the
                6-digit code from your authenticator app.
              </div>
              <div className="space-y-2">
                <Label htmlFor="code">Authentication code</Label>
                <div className="relative">
                  <KeyRound className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-muted-foreground" />
                  <Input
                    id="code"
                    inputMode="numeric"
                    pattern="[0-9]{6}"
                    maxLength={6}
                    autoFocus
                    placeholder="123456"
                    required
                    value={code}
                    onChange={(e) => setCode(e.target.value.replace(/\D/g, "").slice(0, 6))}
                    className="pl-9 tracking-[0.4em] font-mono text-center"
                  />
                </div>
              </div>
              <Button type="submit" className="w-full" disabled={busy || code.length !== 6}>
                {busy ? "Verifying…" : "Verify"}
              </Button>
            </form>
          )}

          <div className="mt-6 border-t border-border pt-4 text-[11px] text-muted-foreground leading-relaxed">
            <p className="font-semibold mb-1 text-foreground">Admin accounts are provisioned by ops</p>
            <p>
              No public sign-up. To create the first admin, run from the project root:
            </p>
            <pre className="mt-1 font-mono text-[10px] bg-muted/50 rounded px-2 py-1 whitespace-pre-wrap break-all">
              python -m scripts.seed_admin you@yourco.com 'YourStrongPass!' --enable-2fa
            </pre>
          </div>
        </Card>

        <p className="mt-4 text-center text-[11px] text-muted-foreground">
          All actions on this console are logged. Unauthorized access is prohibited.
        </p>
      </div>
    </div>
  );
}
