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
  Calendar,
  CalendarClock,
  Receipt,
  Zap,
  Wallet,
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

interface Subscription {
  plan: string;
  plan_id: string;
  status: string;
  is_subscription: boolean;
  current_period_start: string | null;
  current_period_end: string | null;
  days_until_renewal: number | null;
  remaining_queries?: number;
  total_queries_purchased?: number;
  plan_price_usd_cents?: number;
  plan_price_inr_paise?: number;
}

interface Transaction {
  id: string;
  plan_id: string;
  plan_name: string;
  amount_paid: number; // minor units (paise / cents)
  currency: string;
  queries_added: number;
  payment_gateway: string;
  payment_id: string | null;
  status: string;
  created_at: string;
}

const PAID_TXN_STATES = new Set(["success", "paid", "completed", "captured", "succeeded"]);

function fmtMoney(minor: number, currency: string): string {
  const cur = (currency || "INR").toUpperCase();
  const major = (minor || 0) / 100;
  try {
    return new Intl.NumberFormat(cur === "INR" ? "en-IN" : "en-US", {
      style: "currency",
      currency: cur,
      maximumFractionDigits: 2,
    }).format(major);
  } catch {
    return `${cur} ${major.toFixed(2)}`;
  }
}

function fmtDate(iso: string | null): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (isNaN(d.getTime())) return "—";
  return d.toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" });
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

  const [subscription, setSubscription] = useState<Subscription | null>(null);
  const [transactions, setTransactions] = useState<Transaction[]>([]);
  const [planLoading, setPlanLoading] = useState(true);

  useEffect(() => {
    if (!token) return;
    let cancelled = false;
    const auth = { headers: { Authorization: `Bearer ${token}` } };

    setUsageLoading(true);
    fetch("/api/billing/usage", auth)
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => { if (!cancelled) setBilling(d); })
      .catch(() => {})
      .finally(() => { if (!cancelled) setUsageLoading(false); });

    setPlanLoading(true);
    Promise.all([
      fetch("/api/billing/subscription", auth).then((r) => (r.ok ? r.json() : null)).catch(() => null),
      fetch("/api/billing/transactions?limit=50", auth).then((r) => (r.ok ? r.json() : null)).catch(() => null),
    ])
      .then(([sub, txns]) => {
        if (cancelled) return;
        setSubscription(sub);
        setTransactions(Array.isArray(txns?.transactions) ? txns.transactions : []);
      })
      .finally(() => { if (!cancelled) setPlanLoading(false); });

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

  // Actual amount for the current plan: prefer the most recent successful
  // payment (reflects any discount), else fall back to the plan's list price.
  const paidTxns = transactions.filter((t) => PAID_TXN_STATES.has((t.status || "").toLowerCase()));
  const latestPaidTxn = paidTxns[0]; // list is newest-first
  const firstPaidTxn = paidTxns.length ? paidTxns[paidTxns.length - 1] : null; // oldest
  const isPaidSub = subscription && subscription.plan_id !== "free";
  // "Started": the subscription period start, else the first payment date.
  const startedIso = subscription?.current_period_start ?? firstPaidTxn?.created_at ?? null;
  let planAmountLabel = "Free";
  if (isPaidSub) {
    if (latestPaidTxn) {
      planAmountLabel = fmtMoney(latestPaidTxn.amount_paid, latestPaidTxn.currency);
    } else if (subscription?.plan_price_inr_paise) {
      planAmountLabel = fmtMoney(subscription.plan_price_inr_paise, "INR");
    } else if (subscription?.plan_price_usd_cents) {
      planAmountLabel = fmtMoney(subscription.plan_price_usd_cents, "USD");
    }
  }
  const renewLabel =
    subscription?.status === "canceling"
      ? "Access ends"
      : subscription?.is_subscription
        ? "Renews on"
        : "Expires on";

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
                    ? "Reset link sent, check your inbox."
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

        {/* ── Current Plan ─────────────────────────────────── */}
        <div className="glass-card rounded-2xl border-border overflow-hidden">
          <div className="p-5 border-b border-border flex items-center justify-between bg-muted/40">
            <div className="flex items-center gap-3">
              <Wallet className="w-5 h-5 text-muted-foreground" />
              <h3 className="font-medium">Current Plan</h3>
            </div>
            {!planLoading && subscription && <StatusBadge status={subscription.status ?? null} />}
          </div>
          <div className="p-6">
            {planLoading ? (
              <div className="flex justify-center py-6">
                <Loader2 className="w-5 h-5 animate-spin text-muted-foreground" />
              </div>
            ) : (
              <>
                {/* Plan name + amount headline */}
                <div className="flex items-end justify-between gap-4 flex-wrap">
                  <div>
                    <p className="text-2xl font-semibold tracking-tight">
                      {subscription?.plan ?? "Free"}
                    </p>
                    <p className="text-sm text-muted-foreground mt-0.5">
                      {isPaidSub ? "Active subscription" : "Free plan"}
                    </p>
                  </div>
                  <div className="text-right">
                    <p className="text-2xl font-semibold tracking-tight tabular-nums">{planAmountLabel}</p>
                    {isPaidSub && subscription?.is_subscription && (
                      <p className="text-xs text-muted-foreground mt-0.5">per billing cycle</p>
                    )}
                  </div>
                </div>

                {/* Detail grid */}
                <div className="grid grid-cols-2 sm:grid-cols-4 gap-4 mt-6">
                  <div className="rounded-xl border border-border bg-muted/20 p-3">
                    <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
                      <Calendar className="w-3.5 h-3.5" /> Started
                    </div>
                    <p className="text-sm font-medium mt-1.5 tabular-nums">
                      {fmtDate(startedIso)}
                    </p>
                  </div>
                  <div className="rounded-xl border border-border bg-muted/20 p-3">
                    <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
                      <CalendarClock className="w-3.5 h-3.5" /> {renewLabel}
                    </div>
                    <p className="text-sm font-medium mt-1.5 tabular-nums">
                      {fmtDate(subscription?.current_period_end ?? null)}
                    </p>
                  </div>
                  <div className="rounded-xl border border-border bg-muted/20 p-3">
                    <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
                      <CalendarClock className="w-3.5 h-3.5" /> Days left
                    </div>
                    <p className="text-sm font-medium mt-1.5 tabular-nums">
                      {subscription?.days_until_renewal != null ? `${subscription.days_until_renewal} days` : "—"}
                    </p>
                  </div>
                  <div className="rounded-xl border border-border bg-muted/20 p-3">
                    <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
                      <Zap className="w-3.5 h-3.5" /> Queries left
                    </div>
                    <p className="text-sm font-medium mt-1.5 tabular-nums">
                      {subscription?.remaining_queries != null
                        ? subscription.remaining_queries.toLocaleString()
                        : "—"}
                      {subscription?.total_queries_purchased
                        ? ` / ${subscription.total_queries_purchased.toLocaleString()}`
                        : ""}
                    </p>
                  </div>
                </div>

                {/* Actions */}
                <div className="flex flex-wrap items-center gap-3 mt-6">
                  {isFreePlan ? (
                    <Link href="/app/pricing">
                      <Button size="sm" className="rounded-full gap-1.5">
                        Upgrade plan <ArrowRight className="w-3.5 h-3.5" />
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
                        {portalLoading ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <ExternalLink className="w-3.5 h-3.5" />}
                        Manage Billing
                      </Button>
                      <Link href="/app/pricing">
                        <Button size="sm" variant="ghost" className="rounded-full gap-1.5 text-muted-foreground hover:text-foreground">
                          Change plan <ArrowRight className="w-3.5 h-3.5" />
                        </Button>
                      </Link>
                    </>
                  )}
                </div>
              </>
            )}
          </div>
        </div>

        {/* ── Billing History ──────────────────────────────── */}
        <div className="glass-card rounded-2xl border-border overflow-hidden">
          <div className="p-5 border-b border-border flex items-center gap-3 bg-muted/40">
            <Receipt className="w-5 h-5 text-muted-foreground" />
            <h3 className="font-medium">Billing History</h3>
          </div>
          <div className="p-6">
            {planLoading ? (
              <div className="flex justify-center py-6">
                <Loader2 className="w-5 h-5 animate-spin text-muted-foreground" />
              </div>
            ) : transactions.length === 0 ? (
              <div className="rounded-xl border border-dashed border-border px-4 py-8 text-center">
                <Receipt className="w-6 h-6 text-muted-foreground/40 mx-auto mb-2" />
                <p className="text-sm text-muted-foreground">No payments yet.</p>
                <p className="text-xs text-muted-foreground/60 mt-1">
                  Your invoices will appear here after your first purchase.
                </p>
              </div>
            ) : (
              <div className="overflow-x-auto -mx-1">
                <table className="w-full text-sm min-w-[520px]">
                  <thead>
                    <tr className="text-left text-xs text-muted-foreground uppercase tracking-wide">
                      <th className="font-medium pb-3 pl-1">Date</th>
                      <th className="font-medium pb-3">Plan</th>
                      <th className="font-medium pb-3 text-right">Amount</th>
                      <th className="font-medium pb-3 text-right pr-1">Status</th>
                    </tr>
                  </thead>
                  <tbody>
                    {transactions.map((t) => {
                      const paid = PAID_TXN_STATES.has((t.status || "").toLowerCase());
                      return (
                        <tr key={t.id} className="border-t border-border/60">
                          <td className="py-3 pl-1 text-muted-foreground tabular-nums whitespace-nowrap">
                            {fmtDate(t.created_at)}
                          </td>
                          <td className="py-3">
                            <span className="font-medium">{t.plan_name || t.plan_id}</span>
                            {t.queries_added > 0 && (
                              <span className="text-xs text-muted-foreground ml-2">
                                +{t.queries_added.toLocaleString()} queries
                              </span>
                            )}
                            <span className="block text-[11px] text-muted-foreground/70 capitalize">
                              {t.payment_gateway}
                            </span>
                          </td>
                          <td className="py-3 text-right font-medium tabular-nums whitespace-nowrap">
                            {fmtMoney(t.amount_paid, t.currency)}
                          </td>
                          <td className="py-3 text-right pr-1">
                            <span
                              className={`text-xs font-medium px-2 py-0.5 rounded-full ${
                                paid
                                  ? "bg-green-500/15 text-green-500"
                                  : (t.status || "").toLowerCase() === "pending"
                                    ? "bg-amber-500/15 text-amber-500"
                                    : "bg-red-500/15 text-red-500"
                              }`}
                            >
                              {paid ? "Paid" : (t.status || "—").charAt(0).toUpperCase() + (t.status || "—").slice(1)}
                            </span>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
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
