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
  ExternalLink,
} from "lucide-react";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Button } from "@/components/ui/button";
import { useAuth } from "@/hooks/useAuth";
import { useToast } from "@/hooks/use-toast";
import { supabase } from "@/lib/supabase";
import { Link } from "wouter";

interface UsageMetric {
  used: number;
  limit: number;
  percent: number;
}

interface BillingUsage {
  plan_id: string;
  plan_name: string;
  status: string | null;
  current_period_end: string | null;
  cancel_at_period_end: boolean;
  usage: {
    queries: UsageMetric;
    documents: UsageMetric;
    projects: UsageMetric;
    api_keys: UsageMetric;
  };
  features: Record<string, unknown>;
}

export default function Settings() {
  const { user, token } = useAuth();
  const { toast } = useToast();

  const [resettingPassword, setResettingPassword] = useState(false);
  const [passwordResetSent, setPasswordResetSent] = useState(false);
  const [copiedId, setCopiedId] = useState(false);

  const [billing, setBilling] = useState<BillingUsage | null>(null);
  const [usageLoading, setUsageLoading] = useState(true);
  const [portalLoading, setPortalLoading] = useState(false);

  useEffect(() => {
    if (!token) return;
    let cancelled = false;
    setUsageLoading(true);
    fetch("/api/billing/usage", { headers: { Authorization: `Bearer ${token}` } })
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => { if (!cancelled) setBilling(d); })
      .catch(() => {})
      .finally(() => { if (!cancelled) setUsageLoading(false); });
    return () => { cancelled = true; };
  }, [token]);

  const handlePortal = async () => {
    if (!token) return;
    setPortalLoading(true);
    try {
      const res = await fetch(`/api/billing/portal?return_url=${encodeURIComponent(window.location.href)}`, {
        method: "POST",
        headers: { Authorization: `Bearer ${token}` },
      });
      const data = await res.json();
      if (data.url) window.location.href = data.url;
    } catch {
      toast({ title: "Error", description: "Could not open billing portal.", variant: "destructive" });
    } finally {
      setPortalLoading(false);
    }
  };

  const handlePasswordReset = async () => {
    if (!user?.email) return;
    setResettingPassword(true);
    try {
      const { error } = await supabase.auth.resetPasswordForEmail(user.email, {
        redirectTo: `${window.location.origin}/app/settings`,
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

  function barColor(pct: number) {
    if (pct >= 90) return "bg-red-500";
    if (pct >= 70) return "bg-amber-500";
    return "bg-primary";
  }

  function StatusBadge({ status }: { status: string | null }) {
    if (!status || status === "active") {
      return (
        <span className="text-xs font-medium px-2.5 py-1 rounded-full bg-green-500/15 text-green-500">
          Active
        </span>
      );
    }
    if (status === "past_due") {
      return (
        <span className="text-xs font-medium px-2.5 py-1 rounded-full bg-amber-500/15 text-amber-500">
          Payment Failed
        </span>
      );
    }
    if (status === "canceling") {
      return (
        <span className="text-xs font-medium px-2.5 py-1 rounded-full bg-orange-500/15 text-orange-500">
          Canceling
        </span>
      );
    }
    if (status === "canceled" || status === "unpaid") {
      return (
        <span className="text-xs font-medium px-2.5 py-1 rounded-full bg-red-500/15 text-red-500">
          Canceled
        </span>
      );
    }
    return (
      <span className="text-xs font-medium px-2.5 py-1 rounded-full bg-muted text-muted-foreground">
        {billing?.plan_name ?? "Free"}
      </span>
    );
  }

  const isFreePlan = !billing || billing.plan_id === "free";
  const isPaidPlan = billing && billing.plan_id !== "free" && billing.plan_id !== "enterprise";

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
        <div className="glass-card rounded-2xl border-border overflow-hidden">
          <div className="p-5 border-b border-border flex items-center gap-3 bg-muted/40">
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
                className="mt-2 bg-muted border-border"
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
                  className="bg-muted border-border font-mono text-xs flex-1"
                />
                <Button
                  variant="outline"
                  size="sm"
                  onClick={copyAccountId}
                  className="border-border px-3 shrink-0"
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
        <div className="glass-card rounded-2xl border-border overflow-hidden">
          <div className="p-5 border-b border-border flex items-center gap-3 bg-muted/40">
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
                className="border-border shrink-0"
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
        <div className="glass-card rounded-2xl border-border overflow-hidden">
          <div className="p-5 border-b border-border flex items-center justify-between bg-muted/40">
            <div className="flex items-center gap-3">
              <CreditCard className="w-5 h-5 text-muted-foreground" />
              <h3 className="font-medium">Plan &amp; Usage</h3>
            </div>
            {usageLoading ? (
              <Loader2 className="w-4 h-4 animate-spin text-muted-foreground" />
            ) : (
              <div className="flex items-center gap-2">
                <span className="text-xs font-medium px-2.5 py-1 rounded-full bg-muted text-muted-foreground">
                  {billing?.plan_name ?? "Free"}
                </span>
                <StatusBadge status={billing?.status ?? null} />
              </div>
            )}
          </div>
          <div className="p-6 space-y-6">
            {/* Usage bars */}
            <div className="space-y-4">
              <p className="text-xs text-muted-foreground uppercase tracking-wide">
                {currentMonth}
              </p>

              {usageLoading ? (
                <div className="flex justify-center py-6">
                  <Loader2 className="w-5 h-5 animate-spin text-muted-foreground" />
                </div>
              ) : (
                <>
                  {/* Queries */}
                  {billing?.usage.queries && (() => {
                    const m = billing.usage.queries;
                    const pct = m.percent;
                    return (
                      <div>
                        <div className="flex items-center justify-between mb-2">
                          <span className="text-sm text-muted-foreground">Queries / month</span>
                          <span className="text-sm font-medium tabular-nums">
                            {m.used.toLocaleString()} / {m.limit >= 999999999 ? "Unlimited" : m.limit.toLocaleString()}
                          </span>
                        </div>
                        {m.limit < 999999999 && (
                          <div className="h-2 bg-muted rounded-full overflow-hidden">
                            <div
                              className={`h-full rounded-full transition-all duration-700 ${barColor(pct)}`}
                              style={{ width: `${pct}%` }}
                            />
                          </div>
                        )}
                        {pct >= 90 && m.limit < 999999999 && (
                          <p className="text-xs text-red-400 mt-1.5">
                            Nearly at your monthly limit. Upgrade to avoid interruptions.
                          </p>
                        )}
                      </div>
                    );
                  })()}

                  {/* Documents */}
                  {billing?.usage.documents && (() => {
                    const m = billing.usage.documents;
                    const pct = m.percent;
                    return (
                      <div>
                        <div className="flex items-center justify-between mb-2">
                          <span className="text-sm text-muted-foreground">Documents</span>
                          <span className="text-sm font-medium tabular-nums">
                            {m.used.toLocaleString()} / {m.limit >= 999999 ? "Unlimited" : m.limit.toLocaleString()}
                          </span>
                        </div>
                        {m.limit < 999999 && (
                          <div className="h-2 bg-muted rounded-full overflow-hidden">
                            <div
                              className={`h-full rounded-full transition-all duration-700 ${barColor(pct)}`}
                              style={{ width: `${pct}%` }}
                            />
                          </div>
                        )}
                      </div>
                    );
                  })()}

                  {/* Projects */}
                  {billing?.usage.projects && (() => {
                    const m = billing.usage.projects;
                    const pct = m.percent;
                    return (
                      <div>
                        <div className="flex items-center justify-between mb-2">
                          <span className="text-sm text-muted-foreground">Projects</span>
                          <span className="text-sm font-medium tabular-nums">
                            {m.used.toLocaleString()} / {m.limit >= 9999 ? "Unlimited" : m.limit.toLocaleString()}
                          </span>
                        </div>
                        {m.limit < 9999 && (
                          <div className="h-2 bg-muted rounded-full overflow-hidden">
                            <div
                              className={`h-full rounded-full transition-all duration-700 ${barColor(pct)}`}
                              style={{ width: `${pct}%` }}
                            />
                          </div>
                        )}
                      </div>
                    );
                  })()}

                  {/* API Keys */}
                  {billing?.usage.api_keys && billing.usage.api_keys.limit > 0 && (() => {
                    const m = billing.usage.api_keys;
                    const pct = m.percent;
                    return (
                      <div>
                        <div className="flex items-center justify-between mb-2">
                          <span className="text-sm text-muted-foreground">API Keys</span>
                          <span className="text-sm font-medium tabular-nums">
                            {m.used.toLocaleString()} / {m.limit >= 9999 ? "Unlimited" : m.limit.toLocaleString()}
                          </span>
                        </div>
                        {m.limit < 9999 && (
                          <div className="h-2 bg-muted rounded-full overflow-hidden">
                            <div
                              className={`h-full rounded-full transition-all duration-700 ${barColor(pct)}`}
                              style={{ width: `${pct}%` }}
                            />
                          </div>
                        )}
                      </div>
                    );
                  })()}
                </>
              )}
            </div>

            {/* Billing date */}
            {!usageLoading && billing?.current_period_end && (
              <p className="text-xs text-muted-foreground">
                {billing.status === "canceling"
                  ? `Access ends ${new Date(billing.current_period_end).toLocaleDateString("en-US", { month: "long", day: "numeric", year: "numeric" })}`
                  : `Next billing date: ${new Date(billing.current_period_end).toLocaleDateString("en-US", { month: "long", day: "numeric", year: "numeric" })}`}
              </p>
            )}

            {/* Past due warning */}
            {!usageLoading && billing?.status === "past_due" && (
              <div className="rounded-xl border border-amber-500/30 bg-amber-500/10 p-3 text-sm text-amber-600 dark:text-amber-400">
                Your last payment failed. Please update your payment method to avoid service interruption.
              </div>
            )}

            {/* Actions */}
            {!usageLoading && (
              <div className="flex flex-wrap items-center gap-3">
                {isFreePlan ? (
                  <Link href="/app/pricing">
                    <Button size="sm" className="rounded-full gap-1.5">
                      Upgrade plan
                      <ArrowRight className="w-3.5 h-3.5" />
                    </Button>
                  </Link>
                ) : (
                  <>
                    <Button
                      size="sm"
                      variant="outline"
                      className="rounded-full border-border gap-1.5"
                      onClick={handlePortal}
                      disabled={portalLoading}
                    >
                      {portalLoading ? (
                        <Loader2 className="w-3.5 h-3.5 animate-spin" />
                      ) : (
                        <ExternalLink className="w-3.5 h-3.5" />
                      )}
                      Manage Billing
                    </Button>
                    {isPaidPlan && (
                      <Link href="/app/pricing">
                        <Button size="sm" variant="ghost" className="rounded-full gap-1.5 text-muted-foreground hover:text-foreground">
                          Change plan
                          <ArrowRight className="w-3.5 h-3.5" />
                        </Button>
                      </Link>
                    )}
                  </>
                )}
              </div>
            )}
          </div>
        </div>
      </div>
    </motion.div>
  );
}
