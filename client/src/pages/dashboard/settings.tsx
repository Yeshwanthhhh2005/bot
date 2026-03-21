import { useState, useEffect } from "react";
import { motion } from "framer-motion";
import {
  User,
  Lock,
  CreditCard,
  Loader2,
  CheckCircle2,
  Copy,
  ArrowRight,
} from "lucide-react";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Button } from "@/components/ui/button";
import { useAuth } from "@/hooks/useAuth";
import { useToast } from "@/hooks/use-toast";
import { supabase } from "@/lib/supabase";
import { Link } from "wouter";

const FREE_PLAN = {
  name: "Free",
  queryLimit: 1000,
  docLimit: 3,
};

export default function Settings() {
  const { user, token, projectId } = useAuth();
  const { toast } = useToast();
  const pid = projectId ?? "";

  const [resettingPassword, setResettingPassword] = useState(false);
  const [passwordResetSent, setPasswordResetSent] = useState(false);
  const [copiedId, setCopiedId] = useState(false);

  const [queriesUsed, setQueriesUsed] = useState<number | null>(null);
  const [docsCount, setDocsCount] = useState<number | null>(null);
  const [usageLoading, setUsageLoading] = useState(true);

  // Fetch real usage: queries this month + doc count
  useEffect(() => {
    if (!pid || !token) return;
    let cancelled = false;
    const now = new Date();
    const startStr = new Date(now.getFullYear(), now.getMonth(), 1)
      .toISOString()
      .slice(0, 10);
    const endStr = now.toISOString().slice(0, 10);

    Promise.all([
      fetch(
        `/api/analytics/queries?start=${startStr}&end=${endStr}&project_id=${pid}`,
        { headers: { Authorization: `Bearer ${token}` } }
      ).then((r) => (r.ok ? r.json() : null)),
      fetch(`/api/documents?project_id=${pid}&limit=1`, {
        headers: { Authorization: `Bearer ${token}` },
      }).then((r) => (r.ok ? r.json() : null)),
    ])
      .then(([analytics, docs]) => {
        if (cancelled) return;
        if (analytics) setQueriesUsed(analytics.total_queries ?? 0);
        if (docs) setDocsCount(docs.total ?? 0);
      })
      .catch(() => {})
      .finally(() => {
        if (!cancelled) setUsageLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [pid, token]);

  const handlePasswordReset = async () => {
    if (!user?.email) return;
    setResettingPassword(true);
    try {
      const { error } = await supabase.auth.resetPasswordForEmail(user.email, {
        redirectTo: `${window.location.origin}/login`,
      });
      if (error) throw error;
      setPasswordResetSent(true);
      toast({
        title: "Email sent",
        description: "Check your inbox for a password reset link.",
      });
    } catch {
      toast({
        title: "Error",
        description: "Failed to send reset email. Please try again.",
        variant: "destructive",
      });
    } finally {
      setResettingPassword(false);
    }
  };

  const copyAccountId = () => {
    if (!user?.id) return;
    navigator.clipboard.writeText(user.id);
    setCopiedId(true);
    setTimeout(() => setCopiedId(false), 2000);
  };

  const queryPct =
    queriesUsed != null
      ? Math.min(100, (queriesUsed / FREE_PLAN.queryLimit) * 100)
      : 0;
  const docPct =
    docsCount != null
      ? Math.min(100, (docsCount / FREE_PLAN.docLimit) * 100)
      : 0;

  function barColor(pct: number) {
    if (pct >= 90) return "bg-red-500";
    if (pct >= 70) return "bg-amber-500";
    return "bg-primary";
  }

  const currentMonth = new Date().toLocaleString("en-US", {
    month: "long",
    year: "numeric",
  });

  return (
    <motion.div
      initial={{ opacity: 0, y: 10 }}
      animate={{ opacity: 1, y: 0 }}
      className="space-y-8 max-w-3xl"
    >
      <div>
        <h1 className="text-3xl font-semibold tracking-tight">Settings</h1>
        <p className="text-muted-foreground mt-2">
          Manage your profile, security, and subscription.
        </p>
      </div>

      <div className="space-y-6">
        {/* ── Profile ─────────────────────────────────────── */}
        <div className="glass-card rounded-2xl border-white/5 overflow-hidden">
          <div className="p-5 border-b border-white/5 flex items-center gap-3 bg-white/[0.02]">
            <User className="w-5 h-5 text-muted-foreground" />
            <h3 className="font-medium">Profile</h3>
          </div>
          <div className="p-6 space-y-5">
            <div>
              <Label className="text-xs text-muted-foreground uppercase tracking-wide">
                Email address
              </Label>
              <Input
                value={user?.email ?? ""}
                disabled
                className="mt-2 bg-black/20 border-white/5"
              />
              <p className="text-xs text-muted-foreground mt-1.5">
                Your login email. Contact support to change it.
              </p>
            </div>
            <div>
              <Label className="text-xs text-muted-foreground uppercase tracking-wide">
                Account ID
              </Label>
              <div className="flex gap-2 mt-2">
                <Input
                  value={user?.id ?? ""}
                  disabled
                  className="bg-black/20 border-white/5 font-mono text-xs flex-1"
                />
                <Button
                  variant="outline"
                  size="sm"
                  onClick={copyAccountId}
                  className="border-white/10 px-3 shrink-0"
                >
                  {copiedId ? (
                    <CheckCircle2 className="w-4 h-4 text-green-500" />
                  ) : (
                    <Copy className="w-4 h-4" />
                  )}
                </Button>
              </div>
              <p className="text-xs text-muted-foreground mt-1.5">
                Reference this ID when contacting support.
              </p>
            </div>
          </div>
        </div>

        {/* ── Security ─────────────────────────────────────── */}
        <div className="glass-card rounded-2xl border-white/5 overflow-hidden">
          <div className="p-5 border-b border-white/5 flex items-center gap-3 bg-white/[0.02]">
            <Lock className="w-5 h-5 text-muted-foreground" />
            <h3 className="font-medium">Security</h3>
          </div>
          <div className="p-6">
            <div className="flex items-center justify-between gap-4">
              <div>
                <p className="text-sm font-medium">Password</p>
                <p className="text-sm text-muted-foreground mt-0.5">
                  {passwordResetSent
                    ? "Reset link sent — check your inbox."
                    : "We'll email you a secure link to set a new password."}
                </p>
              </div>
              <Button
                variant="outline"
                size="sm"
                onClick={handlePasswordReset}
                disabled={resettingPassword || passwordResetSent}
                className="border-white/10 shrink-0"
              >
                {resettingPassword ? (
                  <Loader2 className="w-4 h-4 animate-spin" />
                ) : passwordResetSent ? (
                  <>
                    <CheckCircle2 className="w-4 h-4 mr-2 text-green-500" />
                    Email sent
                  </>
                ) : (
                  "Reset password"
                )}
              </Button>
            </div>
          </div>
        </div>

        {/* ── Plan & Usage ─────────────────────────────────── */}
        <div className="glass-card rounded-2xl border-white/5 overflow-hidden">
          <div className="p-5 border-b border-white/5 flex items-center justify-between bg-white/[0.02]">
            <div className="flex items-center gap-3">
              <CreditCard className="w-5 h-5 text-muted-foreground" />
              <h3 className="font-medium">Plan &amp; Usage</h3>
            </div>
            <span className="text-xs font-medium px-2.5 py-1 rounded-full bg-white/10 text-muted-foreground">
              Free plan
            </span>
          </div>
          <div className="p-6 space-y-6">
            {/* Usage bars */}
            <div className="space-y-4">
              <p className="text-xs text-muted-foreground uppercase tracking-wide">
                {currentMonth}
              </p>

              {/* Queries */}
              <div>
                <div className="flex items-center justify-between mb-2">
                  <span className="text-sm text-muted-foreground">
                    Queries used
                  </span>
                  <span className="text-sm font-medium tabular-nums">
                    {usageLoading ? (
                      <Loader2 className="w-3.5 h-3.5 animate-spin inline" />
                    ) : (
                      `${(queriesUsed ?? 0).toLocaleString()} / ${FREE_PLAN.queryLimit.toLocaleString()}`
                    )}
                  </span>
                </div>
                <div className="h-2 bg-white/5 rounded-full overflow-hidden">
                  <div
                    className={`h-full rounded-full transition-all duration-700 ${barColor(queryPct)}`}
                    style={{ width: usageLoading ? "0%" : `${queryPct}%` }}
                  />
                </div>
                {queryPct >= 90 && !usageLoading && (
                  <p className="text-xs text-red-400 mt-1.5">
                    You're nearly at your monthly limit. Upgrade to avoid interruptions.
                  </p>
                )}
              </div>

              {/* Documents */}
              <div>
                <div className="flex items-center justify-between mb-2">
                  <span className="text-sm text-muted-foreground">
                    Documents uploaded
                  </span>
                  <span className="text-sm font-medium tabular-nums">
                    {usageLoading ? (
                      <Loader2 className="w-3.5 h-3.5 animate-spin inline" />
                    ) : (
                      `${docsCount ?? 0} / ${FREE_PLAN.docLimit}`
                    )}
                  </span>
                </div>
                <div className="h-2 bg-white/5 rounded-full overflow-hidden">
                  <div
                    className={`h-full rounded-full transition-all duration-700 ${barColor(docPct)}`}
                    style={{ width: usageLoading ? "0%" : `${docPct}%` }}
                  />
                </div>
              </div>
            </div>

            {/* Upgrade CTA */}
            <div className="rounded-xl border border-primary/20 bg-primary/5 p-4 flex items-center justify-between gap-4">
              <div>
                <p className="text-sm font-semibold">Upgrade to Pro</p>
                <p className="text-xs text-muted-foreground mt-0.5">
                  50,000 queries/mo · Unlimited documents · Full analytics &amp; API access
                </p>
              </div>
              <Link href="/app/pricing">
                <Button size="sm" className="rounded-full shrink-0 gap-1.5">
                  See plans
                  <ArrowRight className="w-3.5 h-3.5" />
                </Button>
              </Link>
            </div>
          </div>
        </div>
      </div>
    </motion.div>
  );
}
