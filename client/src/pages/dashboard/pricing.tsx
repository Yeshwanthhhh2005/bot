/**
 * Authenticated billing page. Monthly subscriptions + a paid-only top-up,
 * all via Razorpay (INR). Razorpay's modal covers UPI (PhonePe/GPay), cards,
 * netbanking and wallets, so there's a single "Subscribe" path per tier.
 */
import { useState, useEffect, useCallback } from "react";
import { motion } from "framer-motion";
import { Check, CreditCard, Loader2, Zap, Plus, Info } from "lucide-react";

import { Button } from "@/components/ui/button";
import { useAuth } from "@/hooks/useAuth";
import { StatCardsSkeleton } from "@/components/skeletons";
import { useToast } from "@/hooks/use-toast";
import { useQueryBalance } from "@/hooks/usePlan";
import {
  type Plan,
  type PlansResponse,
  type SubscriptionStatus,
  supportLabel,
} from "@/lib/plans";
import { openRazorpayCheckout } from "@/lib/razorpay";
import { CustomPlanSection } from "@/components/CustomPlanSection";

interface Transaction {
  id: string;
  plan_name: string;
  amount_paid: number;
  currency: string;
  queries_added: number;
  payment_gateway: string;
  status: string;
  created_at: string;
}

const PLAN_GRADIENTS: Record<string, string> = {
  starter:  "from-blue-500/10 to-blue-500/5",
  basic:    "from-emerald-500/10 to-emerald-500/5",
  standard: "from-cyan-500/10 to-cyan-500/5",
  pro:      "from-violet-500/15 to-purple-500/5",
  business: "from-orange-500/10 to-orange-500/5",
};

export default function DashboardPricing() {
  const { token } = useAuth();
  const { toast } = useToast();
  const { balance, refresh } = useQueryBalance();

  const [plansData, setPlansData] = useState<PlansResponse | null>(null);
  const [sub, setSub] = useState<SubscriptionStatus | null>(null);
  const [loading, setLoading] = useState(true);
  const [actionLoading, setActionLoading] = useState<string | null>(null);
  const [txns, setTxns] = useState<Transaction[]>([]);

  const authHeaders = useCallback(
    () => ({ "Content-Type": "application/json", Authorization: `Bearer ${token}` }),
    [token],
  );

  const loadSubscription = useCallback(async () => {
    if (!token) return;
    const s = await fetch("/api/billing/subscription", {
      headers: { Authorization: `Bearer ${token}` },
    }).then((r) => (r.ok ? r.json() : null));
    if (s) setSub(s);
  }, [token]);

  const loadTxns = useCallback(async () => {
    if (!token) return;
    const t = await fetch("/api/billing/transactions?limit=10", {
      headers: { Authorization: `Bearer ${token}` },
    }).then((r) => (r.ok ? r.json() : null));
    if (t?.transactions) setTxns(t.transactions);
  }, [token]);

  useEffect(() => {
    if (!token) return;
    setLoading(true);
    Promise.all([
      fetch("/api/billing/plans", { headers: { Authorization: `Bearer ${token}` } })
        .then((r) => (r.ok ? r.json() : null)),
      loadSubscription(),
      loadTxns(),
    ])
      .then(([p]) => p && setPlansData(p))
      .catch(() => {})
      .finally(() => setLoading(false));
  }, [token, loadSubscription, loadTxns]);

  const plans = (plansData?.plans ?? []).filter((p) => p.id !== "free");
  const topup = plansData?.topup ?? null;
  const keyId = plansData?.razorpay_key_id ?? "";

  async function afterPayment() {
    refresh();
    await Promise.all([loadSubscription(), loadTxns()]);
  }

  async function subscribe(plan: Plan) {
    if (!token) return;
    if (!keyId) {
      toast({ title: "Payments unavailable", description: "Razorpay isn't configured yet.", variant: "destructive" });
      return;
    }
    setActionLoading(plan.id);
    try {
      const res = await fetch("/api/billing/checkout/razorpay", {
        method: "POST",
        headers: authHeaders(),
        body: JSON.stringify({ plan_id: plan.id }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data?.detail?.detail || data?.detail || "Could not start checkout");

      const result = await openRazorpayCheckout({
        key: data.key_id,
        name: "BotPlexus",
        description: `${data.plan_name}, ${data.queries_included.toLocaleString()} queries / month`,
        subscription_id: data.subscription_id,
        currency: "INR",
        prefill: data.prefill,
        theme: { color: "#7c3aed" },
      });
      if (!result) return; // dismissed

      const verify = await fetch("/api/billing/razorpay/verify", {
        method: "POST",
        headers: authHeaders(),
        body: JSON.stringify({
          kind: "subscription",
          razorpay_payment_id: result.razorpay_payment_id,
          razorpay_subscription_id: result.razorpay_subscription_id,
          razorpay_signature: result.razorpay_signature,
        }),
      });
      if (!verify.ok) throw new Error("Payment verification failed. If you were charged, your queries will appear shortly.");

      toast({ title: "Subscribed!", description: `Your ${data.plan_name} plan is active.` });
      await afterPayment();
    } catch (e) {
      toast({ title: "Checkout error", description: (e as Error).message, variant: "destructive" });
    } finally {
      setActionLoading(null);
    }
  }

  async function buyTopup() {
    if (!token || !topup) return;
    setActionLoading("topup");
    try {
      const res = await fetch("/api/billing/topup", {
        method: "POST",
        headers: authHeaders(),
        body: JSON.stringify({}),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data?.detail?.detail || data?.detail || "Top-up unavailable");

      const result = await openRazorpayCheckout({
        key: data.key_id,
        name: "BotPlexus",
        description: `${data.queries_included} query top-up`,
        order_id: data.order_id,
        amount: data.amount,
        currency: "INR",
        prefill: data.prefill,
        theme: { color: "#7c3aed" },
      });
      if (!result) return;

      const verify = await fetch("/api/billing/razorpay/verify", {
        method: "POST",
        headers: authHeaders(),
        body: JSON.stringify({
          kind: "order",
          razorpay_payment_id: result.razorpay_payment_id,
          razorpay_order_id: result.razorpay_order_id,
          razorpay_signature: result.razorpay_signature,
        }),
      });
      if (!verify.ok) throw new Error("Payment verification failed. If you were charged, your queries will appear shortly.");

      toast({ title: "Top-up added", description: `${data.queries_included} queries added to your balance.` });
      await afterPayment();
    } catch (e) {
      toast({ title: "Top-up error", description: (e as Error).message, variant: "destructive" });
    } finally {
      setActionLoading(null);
    }
  }

  const currentPlanId = sub?.is_subscription ? sub.plan_id : null;

  return (
    <motion.div
      initial={{ opacity: 0, y: 10 }}
      animate={{ opacity: 1, y: 0 }}
      className="space-y-10 max-w-full"
    >
      {/* Header + balance */}
      <div className="flex flex-col sm:flex-row sm:items-end sm:justify-between gap-6">
        <div>
          <div className="flex items-center gap-2 text-primary text-xs font-semibold uppercase tracking-widest mb-2">
            <CreditCard className="w-3.5 h-3.5" /> Subscription
          </div>
          <h1 className="text-3xl font-bold tracking-tight">Plans &amp; billing</h1>
          <p className="text-muted-foreground mt-1.5 text-sm">
            {balance ? (
              <>
                You have{" "}
                <span className="font-semibold text-foreground tabular-nums">
                  {balance.remaining.toLocaleString()}
                </span>{" "}
                {balance.remaining === 1 ? "query" : "queries"} left
                {sub?.is_subscription && sub.days_until_renewal != null && (
                  <> · renews in {sub.days_until_renewal} day{sub.days_until_renewal === 1 ? "" : "s"}</>
                )}
                .
              </>
            ) : (
              <>Monthly plans. Your quota resets each renewal.</>
            )}
          </p>
        </div>
        <div className="self-start sm:self-auto shrink-0 text-right">
          <p className="text-xs text-muted-foreground">
            Billed in <span className="font-semibold text-foreground">INR (₹)</span> via Razorpay.
          </p>
          <p className="text-[11px] text-muted-foreground mt-0.5">
            UPI (PhonePe / GPay), cards, netbanking &amp; wallets supported.
          </p>
        </div>
      </div>

      {loading ? (
        <StatCardsSkeleton count={5} />
      ) : (
        <>
          {/* Plan grid */}
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-5 gap-5">
            {plans.map((plan, i) => {
              const isPopular = plan.id === "pro";
              const isCurrent = plan.id === currentPlanId;
              const gradient = PLAN_GRADIENTS[plan.id] ?? "from-primary/10 to-primary/5";
              const hasMemory = ["standard", "pro", "business"].includes(plan.id);
              const highlights = [
                `${(plan.queries_included ?? plan.query_limit ?? 0).toLocaleString()} queries / month`,
                hasMemory
                  ? "✓ Chat memory"
                  : "✗ No chat memory",
                hasMemory
                  ? "✓ Any language supported"
                  : "✓ Supported language: English",
                `${plan.document_limit.toLocaleString()} docs`,
                `${plan.max_file_size_mb} MB uploads`,
              ];
              if (plan.features.streaming) highlights.push("Streaming");
              if (plan.features.handoff) highlights.push("Handoff");
              if (plan.features.remove_branding) highlights.push("No branding");
              const sup = supportLabel(plan.features.support);
              if (sup) highlights.push(sup);

              const busy = actionLoading === plan.id;

              return (
                <motion.div
                  key={plan.id}
                  initial={{ opacity: 0, y: 20 }}
                  animate={{ opacity: 1, y: 0 }}
                  transition={{ delay: i * 0.05 }}
                  className={`relative rounded-2xl border p-5 flex flex-col transition-all ${
                    isCurrent
                      ? "border-emerald-500/50 bg-gradient-to-br from-emerald-500/10 to-emerald-500/5 shadow-md"
                      : isPopular
                      ? `border-primary/40 bg-gradient-to-br ${gradient} shadow-md`
                      : "border-border bg-card hover:border-border/60 hover:shadow-md"
                  }`}
                >
                  {isCurrent ? (
                    <div className="absolute -top-3 left-1/2 -translate-x-1/2 px-3 py-0.5 rounded-full text-xs font-semibold whitespace-nowrap bg-emerald-600 text-white shadow-sm">
                      Current plan
                    </div>
                  ) : isPopular ? (
                    <div className="absolute -top-3 left-1/2 -translate-x-1/2 px-3 py-0.5 rounded-full text-xs font-semibold whitespace-nowrap bg-violet-600 text-white shadow-sm">
                      Most Popular
                    </div>
                  ) : null}

                  <div className="mb-3">
                    <h2 className="text-base font-bold">{plan.name}</h2>
                    {(plan.discount_percent ?? 0) > 0 && plan.original_price_display ? (
                      <div className="flex items-center gap-2 mt-2">
                        <span className="text-sm line-through text-muted-foreground">{plan.original_price_display}</span>
                        <span className="text-[11px] font-semibold px-1.5 py-0.5 rounded bg-emerald-500/15 text-emerald-600 dark:text-emerald-400">
                          {plan.discount_label || `${plan.discount_percent}% off`}
                        </span>
                      </div>
                    ) : null}
                    <div className="flex items-baseline gap-1 mt-2">
                      <span className="text-3xl font-extrabold tracking-tight">
                        {plan.price_display}
                      </span>
                      <span className="text-muted-foreground text-xs font-medium">/ month</span>
                    </div>
                    <p className="text-xs text-muted-foreground mt-1">
                      {(plan.queries_included ?? plan.query_limit ?? 0).toLocaleString()} queries every month.
                    </p>
                  </div>

                  <div className="h-px bg-border mb-3" />

                  <ul className="space-y-1.5 mb-4 flex-1">
                    {highlights.map((h, j) => (
                      <li key={j} className="flex items-center gap-2 text-xs">
                        <div className="w-4 h-4 rounded-full flex items-center justify-center shrink-0 bg-muted">
                          <Check className="w-2.5 h-2.5 text-muted-foreground" />
                        </div>
                        <span className="text-foreground/80">{h}</span>
                      </li>
                    ))}
                  </ul>

                  <Button
                    className="w-full rounded-xl h-9 font-semibold text-sm"
                    variant={isCurrent ? "outline" : "default"}
                    disabled={busy || isCurrent || !!actionLoading}
                    onClick={() => subscribe(plan)}
                  >
                    {busy ? (
                      <Loader2 className="w-4 h-4 animate-spin" />
                    ) : isCurrent ? (
                      "Active"
                    ) : (
                      <>
                        <CreditCard className="w-3.5 h-3.5 mr-1.5" />
                        Subscribe
                      </>
                    )}
                  </Button>
                </motion.div>
              );
            })}
          </div>

          {/* Top-up */}
          {topup && (
            <div className="rounded-2xl border border-border bg-card p-5 flex flex-col sm:flex-row sm:items-center gap-4 justify-between">
              <div className="flex items-start gap-3">
                <div className="w-10 h-10 rounded-xl bg-primary/10 flex items-center justify-center shrink-0">
                  <Plus className="w-5 h-5 text-primary" />
                </div>
                <div>
                  <h3 className="font-semibold text-sm">Need more this month?</h3>
                  <p className="text-xs text-muted-foreground mt-0.5">
                    Add <span className="font-semibold text-foreground">{topup.queries} queries</span> for{" "}
                    <span className="font-semibold text-foreground">{topup.price_display}</span>.
                    {sub?.is_subscription && (
                      <> Top-ups expire at your next renewal{sub.days_until_renewal != null ? ` (in ${sub.days_until_renewal} day${sub.days_until_renewal === 1 ? "" : "s"})` : ""}.</>
                    )}
                  </p>
                </div>
              </div>
              {sub?.topup_eligible ? (
                <Button
                  className="rounded-xl h-9 font-semibold text-sm shrink-0"
                  disabled={!!actionLoading}
                  onClick={buyTopup}
                >
                  {actionLoading === "topup" ? (
                    <Loader2 className="w-4 h-4 animate-spin" />
                  ) : (
                    <>Buy {topup.queries} queries · {topup.price_display}</>
                  )}
                </Button>
              ) : (
                <div className="flex items-center gap-2 text-xs text-muted-foreground shrink-0 max-w-xs">
                  <Info className="w-3.5 h-3.5 shrink-0" />
                  <span>
                    {sub?.is_subscription
                      ? `Available again after your renewal, top-ups are disabled within ${sub.topup_min_days ?? 5} days of a reset.`
                      : "Subscribe to a monthly plan to unlock top-ups."}
                  </span>
                </div>
              )}
            </div>
          )}

          <p className="text-xs text-muted-foreground">
            Monthly subscriptions · Quota resets each renewal (unused queries don&apos;t roll over) ·
            Cancel anytime · Test UPI &amp; cards available in Razorpay test mode
          </p>

          {/* Custom plans / pay-as-you-go / negotiation portal */}
          <CustomPlanSection />

          {/* Transaction history */}
          {txns.length > 0 && (
            <div className="space-y-3">
              <h2 className="text-lg font-semibold tracking-tight flex items-center gap-2">
                <Zap className="w-4 h-4 text-primary" />
                Recent payments
              </h2>
              <div className="rounded-2xl border border-border overflow-hidden">
                <table className="w-full text-sm">
                  <thead className="bg-muted/30">
                    <tr className="text-left text-xs uppercase tracking-wider text-muted-foreground">
                      <th className="py-2.5 px-4 font-medium">Date</th>
                      <th className="py-2.5 px-4 font-medium">Plan</th>
                      <th className="py-2.5 px-4 font-medium text-right">Amount</th>
                      <th className="py-2.5 px-4 font-medium text-right">Queries</th>
                      <th className="py-2.5 px-4 font-medium">Method</th>
                      <th className="py-2.5 px-4 font-medium">Status</th>
                    </tr>
                  </thead>
                  <tbody>
                    {txns.map((t) => (
                      <tr key={t.id} className="border-t border-border/50">
                        <td className="py-2.5 px-4 text-muted-foreground">
                          {new Date(t.created_at).toLocaleDateString()}
                        </td>
                        <td className="py-2.5 px-4 font-medium">{t.plan_name}</td>
                        <td className="py-2.5 px-4 text-right tabular-nums">
                          {t.currency === "inr" ? "₹" : "$"}
                          {(t.amount_paid / 100).toLocaleString()}
                        </td>
                        <td className="py-2.5 px-4 text-right tabular-nums">
                          +{t.queries_added.toLocaleString()}
                        </td>
                        <td className="py-2.5 px-4 capitalize text-muted-foreground">
                          {t.payment_gateway}
                        </td>
                        <td className="py-2.5 px-4">
                          <span
                            className={`inline-flex items-center px-2 py-0.5 rounded-full text-xs font-medium ${
                              t.status === "success"
                                ? "bg-emerald-500/10 text-emerald-600"
                                : t.status === "failed"
                                ? "bg-rose-500/10 text-rose-600"
                                : "bg-amber-500/10 text-amber-600"
                            }`}
                          >
                            {t.status}
                          </span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </>
      )}
    </motion.div>
  );
}
