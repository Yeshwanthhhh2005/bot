/**
 * Authenticated pricing page. Triggers real Stripe (cards, global) or
 * PhonePe UPI (INR, India) checkout sessions and shows the user's current
 * balance + transaction history.
 */
import { useState, useEffect } from "react";
import { motion } from "framer-motion";
import { Check, CreditCard, Loader2, Zap, Smartphone } from "lucide-react";

import { Button } from "@/components/ui/button";
import { useAuth } from "@/hooks/useAuth";
import { useToast } from "@/hooks/use-toast";
import { useQueryBalance } from "@/hooks/usePlan";
import {
  type Plan,
  type PlansResponse,
  supportLabel,
} from "@/lib/plans";
import { useDetectedRegion } from "@/lib/region";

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
  free:     "from-slate-500/10 to-slate-500/5",
  starter:  "from-blue-500/10 to-blue-500/5",
  basic:    "from-emerald-500/10 to-emerald-500/5",
  standard: "from-cyan-500/10 to-cyan-500/5",
  pro:      "from-violet-500/15 to-purple-500/5",
  business: "from-orange-500/10 to-orange-500/5",
};

type Gateway = "stripe" | "phonepe";

export default function DashboardPricing() {
  const { token } = useAuth();
  const { toast } = useToast();
  const { balance, refresh } = useQueryBalance();
  const { region: detected, loading: regionLoading } = useDetectedRegion();

  const [plansData, setPlansData] = useState<PlansResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [actionLoading, setActionLoading] = useState<string | null>(null);
  const [txns, setTxns] = useState<Transaction[]>([]);

  useEffect(() => {
    if (!token) return;
    if (regionLoading) return;
    setLoading(true);
    const params = detected.country
      ? `?country=${encodeURIComponent(detected.country)}`
      : "";
    Promise.all([
      fetch(`/api/billing/plans${params}`, {
        headers: { Authorization: `Bearer ${token}` },
      }).then((r) => (r.ok ? r.json() : null)),
      fetch("/api/billing/transactions?limit=10", {
        headers: { Authorization: `Bearer ${token}` },
      }).then((r) => (r.ok ? r.json() : null)),
    ])
      .then(([p, t]) => {
        if (p) setPlansData(p);
        if (t?.transactions) setTxns(t.transactions);
      })
      .catch(() => {})
      .finally(() => setLoading(false));
  }, [token, regionLoading, detected.country]);

  // Detect ?billing=success in URL and refresh balance immediately.
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    if (params.get("billing") === "success") {
      toast({
        title: "Payment successful",
        description: "Your queries have been credited. Happy chatting!",
      });
      refresh();
      // Re-pull the transactions list too.
      if (token) {
        fetch("/api/billing/transactions?limit=10", {
          headers: { Authorization: `Bearer ${token}` },
        })
          .then((r) => (r.ok ? r.json() : null))
          .then((t) => t?.transactions && setTxns(t.transactions))
          .catch(() => {});
      }
      // Clean URL.
      window.history.replaceState({}, "", window.location.pathname);
    }
  }, [token]);

  const plans = (plansData?.plans ?? []).filter((p) => p.id !== "free");
  const symbol = plansData?.currency_symbol ?? detected.currency_symbol ?? "$";
  const currencyCode = (plansData?.currency ?? detected.currency).toUpperCase();
  const supportsUpi = (plansData?.supports_upi ?? detected.supports_upi) === true;

  async function checkout(plan: Plan, gateway: Gateway) {
    if (!token) return;
    const loadingKey = `${plan.id}:${gateway}`;
    setActionLoading(loadingKey);
    try {
      const endpoint =
        gateway === "stripe"
          ? "/api/billing/checkout/stripe"
          : "/api/billing/checkout/phonepe";
      const body =
        gateway === "stripe"
          ? {
              plan_id: plan.id,
              country: detected.country,
              success_url: `${window.location.origin}/app/pricing?billing=success`,
              cancel_url: `${window.location.origin}/app/pricing?billing=cancelled`,
            }
          : {
              plan_id: plan.id,
              success_url: `${window.location.origin}/app/pricing?billing=success`,
              cancel_url: `${window.location.origin}/app/pricing?billing=cancelled`,
            };
      const res = await fetch(endpoint, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify(body),
      });
      const data = await res.json();
      if (res.ok && data.url) {
        window.location.href = data.url;
      } else {
        const detail =
          typeof data.detail === "string"
            ? data.detail
            : data.detail?.detail || "Checkout failed";
        toast({ title: "Error", description: detail, variant: "destructive" });
      }
    } catch (e) {
      toast({
        title: "Error",
        description: "Something went wrong starting checkout.",
        variant: "destructive",
      });
    } finally {
      setActionLoading(null);
    }
  }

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
            <CreditCard className="w-3.5 h-3.5" /> Query Packs
          </div>
          <h1 className="text-3xl font-bold tracking-tight">Buy more queries</h1>
          <p className="text-muted-foreground mt-1.5 text-sm">
            {balance ? (
              <>
                You have{" "}
                <span className="font-semibold text-foreground tabular-nums">
                  {balance.remaining.toLocaleString()}
                </span>{" "}
                {balance.remaining === 1 ? "query" : "queries"} left
                {balance.purchased > 0 && (
                  <>
                    {" "}
                    · purchased{" "}
                    <span className="font-semibold text-foreground tabular-nums">
                      {balance.purchased.toLocaleString()}
                    </span>{" "}
                    lifetime
                  </>
                )}
                .
              </>
            ) : (
              <>One-time packs. Queries never expire.</>
            )}
          </p>
        </div>

        <div className="self-start sm:self-auto shrink-0 text-right">
          <p className="text-xs text-muted-foreground">
            Prices shown in <span className="font-semibold text-foreground">{currencyCode}</span> ({symbol})
            {detected.country ? ` for ${detected.country}` : ""}.
          </p>
          {supportsUpi && (
            <p className="text-[11px] text-muted-foreground mt-0.5">
              UPI (PhonePe + GPay) available for INR.
            </p>
          )}
        </div>
      </div>

      {loading ? (
        <div className="flex justify-center py-24">
          <Loader2 className="w-8 h-8 animate-spin text-muted-foreground" />
        </div>
      ) : (
        <>
          {/* Plan grid */}
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-5 gap-5">
            {plans.map((plan, i) => {
              const isPopular = plan.id === "pro";
              const gradient = PLAN_GRADIENTS[plan.id] ?? "from-primary/10 to-primary/5";
              const highlights = [
                `${(plan.queries_included ?? plan.query_limit ?? 0).toLocaleString()} queries`,
                `${plan.document_limit.toLocaleString()} docs`,
                `${plan.max_file_size_mb} MB uploads`,
              ];
              if (plan.features.streaming) highlights.push("Streaming");
              if (plan.features.handoff) highlights.push("Handoff");
              if (plan.features.remove_branding) highlights.push("No branding");
              const sup = supportLabel(plan.features.support);
              if (sup) highlights.push(sup);

              const stripeKey = `${plan.id}:stripe`;
              const phonepeKey = `${plan.id}:phonepe`;
              const stripeLoading = actionLoading === stripeKey;
              const phonepeLoading = actionLoading === phonepeKey;

              return (
                <motion.div
                  key={plan.id}
                  initial={{ opacity: 0, y: 20 }}
                  animate={{ opacity: 1, y: 0 }}
                  transition={{ delay: i * 0.05 }}
                  className={`relative rounded-2xl border p-5 flex flex-col transition-all ${
                    isPopular
                      ? `border-primary/40 bg-gradient-to-br ${gradient} shadow-md`
                      : "border-border bg-card hover:border-border/60 hover:shadow-md"
                  }`}
                >
                  {isPopular && (
                    <div className="absolute -top-3 left-1/2 -translate-x-1/2 px-3 py-0.5 rounded-full text-xs font-semibold whitespace-nowrap bg-violet-600 text-white shadow-sm">
                      Most Popular
                    </div>
                  )}

                  <div className="mb-3">
                    <h2 className="text-base font-bold">{plan.name}</h2>
                    <div className="flex items-baseline gap-1 mt-2">
                      <span className="text-3xl font-extrabold tracking-tight">
                        {plan.price_display}
                      </span>
                      <span className="text-muted-foreground text-xs font-medium">
                        one-time
                      </span>
                    </div>
                    <p className="text-xs text-muted-foreground mt-1">
                      Adds {(plan.queries_included ?? plan.query_limit ?? 0).toLocaleString()} queries to
                      your balance.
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

                  <div className="space-y-2">
                    <Button
                      className="w-full rounded-xl h-9 font-semibold text-sm"
                      disabled={stripeLoading || phonepeLoading}
                      onClick={() => checkout(plan, "stripe")}
                    >
                      {stripeLoading ? (
                        <Loader2 className="w-4 h-4 animate-spin" />
                      ) : (
                        <>
                          <CreditCard className="w-3.5 h-3.5 mr-1.5" />
                          Card
                        </>
                      )}
                    </Button>
                    {supportsUpi && (
                      <Button
                        variant="outline"
                        className="w-full rounded-xl h-9 font-semibold text-sm border-emerald-500/40 hover:bg-emerald-500/10"
                        disabled={stripeLoading || phonepeLoading}
                        onClick={() => checkout(plan, "phonepe")}
                      >
                        {phonepeLoading ? (
                          <Loader2 className="w-4 h-4 animate-spin" />
                        ) : (
                          <>
                            <Smartphone className="w-3.5 h-3.5 mr-1.5" />
                            UPI / PhonePe / GPay
                          </>
                        )}
                      </Button>
                    )}
                  </div>
                </motion.div>
              );
            })}
          </div>

          <p className="text-xs text-muted-foreground">
            700 queries per $5 across every tier · One-time, never expires ·
            Test cards: 4242 4242 4242 4242 (Stripe)
            {supportsUpi && " · UPI via PhonePe sandbox"}
          </p>

          {/* Transaction history */}
          {txns.length > 0 && (
            <div className="space-y-3">
              <h2 className="text-lg font-semibold tracking-tight flex items-center gap-2">
                <Zap className="w-4 h-4 text-primary" />
                Recent purchases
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
