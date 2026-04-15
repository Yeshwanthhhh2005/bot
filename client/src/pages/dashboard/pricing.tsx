import { useState, useEffect } from "react";
import { motion, AnimatePresence } from "framer-motion";
import {
  Check, CreditCard, Loader2, Zap, ChevronDown, ChevronUp,
  Sparkles, Shield, Headphones, BarChart2, Globe, Key,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { useAuth } from "@/hooks/useAuth";
import { useToast } from "@/hooks/use-toast";
import {
  type Plan,
  type PlansResponse,
  detectRegion,
  formatQueryLimit,
  formatDocLimit,
  formatProjectLimit,
  supportLabel,
} from "@/lib/plans";


const TABLE_ROWS = [
  { key: "queries",   label: "Queries / month",   icon: BarChart2 },
  { key: "documents", label: "Documents",          icon: null },
  { key: "projects",  label: "Projects",           icon: null },
  { key: "file_size", label: "Max file size",      icon: null },
  { key: "api_keys",  label: "API Keys",           icon: Key },
  { key: "rate_limit",label: "Rate limit",         icon: null },
  { key: "streaming", label: "Streaming",          icon: Zap },
  { key: "handoff",   label: "Human handoff",      icon: Headphones },
  { key: "export",    label: "Analytics export",   icon: BarChart2 },
  { key: "branding",  label: "Remove branding",    icon: Sparkles },
  { key: "scraping",  label: "URL scraping",       icon: Globe },
  { key: "themes",    label: "Themes",             icon: null },
  { key: "support",   label: "Support",            icon: Shield },
];

function getCellValue(plan: Plan, key: string): { text: string; positive: boolean } {
  switch (key) {
    case "queries":    return { text: formatQueryLimit(plan.query_limit) + "/mo", positive: true };
    case "documents":  return { text: formatDocLimit(plan.document_limit), positive: true };
    case "projects":   return { text: formatProjectLimit(plan.project_limit), positive: true };
    case "file_size":  return { text: `${plan.max_file_size_mb} MB`, positive: true };
    case "api_keys":   return plan.features.api_keys === 0
      ? { text: "—", positive: false }
      : { text: plan.features.api_keys >= 9999 ? "Unlimited" : String(plan.features.api_keys), positive: true };
    case "rate_limit": return { text: `${plan.features.rate_limit_per_min}/min`, positive: true };
    case "streaming":  return plan.features.streaming ? { text: "✓", positive: true } : { text: "—", positive: false };
    case "handoff":    return plan.features.handoff ? { text: "✓", positive: true } : { text: "—", positive: false };
    case "export":     return plan.features.export ? { text: "✓", positive: true } : { text: "—", positive: false };
    case "branding":   return plan.features.remove_branding ? { text: "✓", positive: true } : { text: "—", positive: false };
    case "scraping":   return plan.features.url_scraping
      ? { text: plan.features.max_scrape_pages >= 99999 ? "Unlimited" : `${plan.features.max_scrape_pages} pages`, positive: true }
      : { text: "—", positive: false };
    case "themes":     return {
      text: plan.features.themes === "all_custom" ? "All + Custom"
          : plan.features.themes === "all" ? "All" : "Limited",
      positive: plan.features.themes !== "limited",
    };
    case "support":    return { text: supportLabel(plan.features.support) || "Community", positive: !!supportLabel(plan.features.support) };
    default:           return { text: "—", positive: false };
  }
}

interface UsageData {
  plan: string;
  plan_name: string;
  status: string;
  current_period_end: string | null;
  region: string;
}

const PLAN_GRADIENTS: Record<string, string> = {
  free:       "from-slate-500/10 to-slate-500/5",
  starter:    "from-blue-500/10 to-blue-500/5",
  growth:     "from-emerald-500/10 to-emerald-500/5",
  pro:        "from-violet-500/15 to-purple-500/5",
  business:   "from-orange-500/10 to-orange-500/5",
  scale:      "from-pink-500/10 to-pink-500/5",
  enterprise: "from-amber-500/10 to-amber-500/5",
};

const PLAN_ACCENT: Record<string, string> = {
  free:       "border-slate-500/20",
  starter:    "border-blue-500/30",
  growth:     "border-emerald-500/30",
  pro:        "border-violet-500/40",
  business:   "border-orange-500/30",
  scale:      "border-pink-500/30",
  enterprise: "border-amber-500/30",
};

export default function DashboardPricing() {
  const { token } = useAuth();
  const { toast } = useToast();

  const [region, setRegion] = useState<string>(() => detectRegion());
  const [plansData, setPlansData] = useState<PlansResponse | null>(null);
  const [usage, setUsage] = useState<UsageData | null>(null);
  const [loading, setLoading] = useState(true);
  const [actionLoading, setActionLoading] = useState<string | null>(null);
  const [showTable, setShowTable] = useState(false);
  const [confirmPlan, setConfirmPlan] = useState<Plan | null>(null);

  useEffect(() => {
    if (!token) return;
    setLoading(true);
    Promise.all([
      fetch(`/api/billing/plans?region=${region}`, {
        headers: { Authorization: `Bearer ${token}` },
      }).then((r) => (r.ok ? r.json() : null)),
      fetch("/api/billing/usage", {
        headers: { Authorization: `Bearer ${token}` },
      }).then((r) => (r.ok ? r.json() : null)),
    ])
      .then(([p, u]) => { if (p) setPlansData(p); if (u) setUsage(u); })
      .catch(() => {})
      .finally(() => setLoading(false));
  }, [token, region]);

  const plans = plansData?.plans ?? [];
  const symbol = plansData?.currency_symbol ?? "$";
  const currentPlanId = usage?.plan ?? "free";
  const isPaid = currentPlanId !== "free";

  const getPlanSortOrder = (planId: string) => plans.findIndex((p) => p.id === planId);

  async function handleCheckout(plan: Plan) {
    if (!token) return;
    setActionLoading(plan.id);
    try {
      const res = await fetch("/api/billing/checkout", {
        method: "POST",
        headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
        body: JSON.stringify({
          plan_id: plan.id, region,
          success_url: `${window.location.origin}/app/settings?billing=success`,
          cancel_url: `${window.location.origin}/app/pricing`,
        }),
      });
      const data = await res.json();
      if (res.ok && data.url) window.location.href = data.url;
      else toast({ title: "Error", description: data.detail || "Checkout failed", variant: "destructive" });
    } catch { toast({ title: "Error", description: "Something went wrong", variant: "destructive" }); }
    finally { setActionLoading(null); }
  }

  async function handleDowngrade(plan: Plan) {
    if (!token) return;
    setActionLoading(plan.id);
    try {
      const res = await fetch("/api/billing/change-plan", {
        method: "POST",
        headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
        body: JSON.stringify({ plan_id: plan.id, region }),
      });
      const data = await res.json();
      if (res.ok) {
        if (data.action === "checkout_required") {
          // Let handleCheckout own the loading state — don't clear it here
          setConfirmPlan(null);
          await handleCheckout(plan);
          return;
        } else {
          toast({ title: "Plan changed", description: data.message });
          const u = await fetch("/api/billing/usage", { headers: { Authorization: `Bearer ${token}` } }).then((r) => r.ok ? r.json() : null);
          if (u) setUsage(u);
        }
      } else toast({ title: "Error", description: data.detail || "Failed", variant: "destructive" });
    } catch { toast({ title: "Error", description: "Something went wrong", variant: "destructive" }); }
    finally { setActionLoading(null); setConfirmPlan(null); }
  }

  async function handlePortal() {
    if (!token) return;
    setActionLoading("portal");
    try {
      const res = await fetch(`/api/billing/portal?return_url=${encodeURIComponent(window.location.href)}`, {
        method: "POST", headers: { Authorization: `Bearer ${token}` },
      });
      const data = await res.json();
      if (res.ok && data.url) window.location.href = data.url;
      else toast({ title: "Error", description: data.detail || "Failed", variant: "destructive" });
    } catch { toast({ title: "Error", description: "Something went wrong", variant: "destructive" }); }
    finally { setActionLoading(null); }
  }

  async function handleCancel() {
    if (!token) return;
    setActionLoading("cancel");
    try {
      const res = await fetch("/api/billing/cancel", { method: "POST", headers: { Authorization: `Bearer ${token}` } });
      const data = await res.json();
      if (res.ok) {
        toast({ title: "Subscription canceling", description: data.message });
        const u = await fetch("/api/billing/usage", { headers: { Authorization: `Bearer ${token}` } }).then((r) => r.ok ? r.json() : null);
        if (u) setUsage(u);
      } else toast({ title: "Error", description: data.detail || "Failed", variant: "destructive" });
    } catch { toast({ title: "Error", description: "Something went wrong", variant: "destructive" }); }
    finally { setActionLoading(null); }
  }

  function renderCTA(plan: Plan) {
    const isCurrentPlan = plan.id === currentPlanId;
    const isUpgrade = getPlanSortOrder(plan.id) > getPlanSortOrder(currentPlanId);
    const isEnterprise = plan.id === "enterprise";

    if (isEnterprise) return (
      <a href="mailto:sales@botgpt.com">
        <Button variant="outline" className="w-full rounded-xl h-10 border-border font-medium">Contact Sales</Button>
      </a>
    );
    if (isCurrentPlan) return (
      <Button variant="outline" disabled className="w-full rounded-xl h-10 opacity-50 font-medium">Current Plan</Button>
    );
    if (isUpgrade) return (
      <Button className="w-full rounded-xl h-10 font-semibold shadow-md" disabled={actionLoading === plan.id} onClick={() => handleCheckout(plan)}>
        {actionLoading === plan.id ? <Loader2 className="w-4 h-4 animate-spin" /> : <><Zap className="w-4 h-4 mr-1.5" />Upgrade</>}
      </Button>
    );
    return (
      <Button variant="outline" className="w-full rounded-xl h-10 border-border text-muted-foreground font-medium"
        disabled={actionLoading === plan.id} onClick={() => setConfirmPlan(plan)}>
        {actionLoading === plan.id ? <Loader2 className="w-4 h-4 animate-spin" /> : plan.id === "free" ? "Downgrade to Free" : "Downgrade"}
      </Button>
    );
  }

  return (
    <motion.div initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} className="space-y-10 max-w-full">

      {/* Confirm downgrade dialog */}
      <AnimatePresence>
        {confirmPlan && (
          <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }}
            className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm p-4">
            <motion.div initial={{ scale: 0.95, y: 10 }} animate={{ scale: 1, y: 0 }} exit={{ scale: 0.95 }}
              className="bg-background rounded-2xl border border-border p-6 max-w-sm w-full shadow-2xl space-y-4">
              <div className="w-10 h-10 rounded-full bg-amber-500/10 border border-amber-500/20 flex items-center justify-center mb-2">
                <CreditCard className="w-5 h-5 text-amber-500" />
              </div>
              <h3 className="text-lg font-semibold">Downgrade to {confirmPlan.name}?</h3>
              <p className="text-sm text-muted-foreground leading-relaxed">
                You'll lose access to features not included in the {confirmPlan.name} plan. Your current plan stays active until the end of the billing period.
              </p>
              <div className="flex gap-3 pt-1">
                <Button variant="outline" className="flex-1 border-border rounded-xl" onClick={() => setConfirmPlan(null)}>Keep plan</Button>
                <Button variant="destructive" className="flex-1 rounded-xl" disabled={actionLoading === confirmPlan.id} onClick={() => handleDowngrade(confirmPlan)}>
                  {actionLoading === confirmPlan.id ? <Loader2 className="w-4 h-4 animate-spin" /> : "Downgrade"}
                </Button>
              </div>
            </motion.div>
          </motion.div>
        )}
      </AnimatePresence>

      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-end sm:justify-between gap-6">
        <div>
          <div className="flex items-center gap-2 text-primary text-xs font-semibold uppercase tracking-widest mb-2">
            <CreditCard className="w-3.5 h-3.5" /> Plans & Billing
          </div>
          <h1 className="text-3xl font-bold tracking-tight">Choose your plan</h1>
          <p className="text-muted-foreground mt-1.5 text-sm">
            {usage ? (
              <>You're on the <span className="font-semibold text-foreground">{usage.plan_name}</span> plan.
              {usage.status === "past_due" && <span className="text-amber-500 ml-2 font-medium">Payment past due.</span>}
              </>
            ) : "Upgrade anytime. Cancel anytime."}
          </p>
        </div>

        {/* Currency toggle */}
        <div className="inline-flex items-center p-1 rounded-full border border-border bg-muted/40 self-start sm:self-auto shrink-0">
          <button onClick={() => setRegion("global")}
            className={`px-4 py-1.5 rounded-full text-sm font-medium transition-all ${region !== "in" ? "bg-background text-foreground shadow-sm" : "text-muted-foreground hover:text-foreground"}`}>
            $ USD
          </button>
          <button onClick={() => setRegion("in")}
            className={`px-4 py-1.5 rounded-full text-sm font-medium transition-all ${region === "in" ? "bg-background text-foreground shadow-sm" : "text-muted-foreground hover:text-foreground"}`}>
            ₹ INR
          </button>
        </div>
      </div>

      {loading ? (
        <div className="flex justify-center py-24">
          <Loader2 className="w-8 h-8 animate-spin text-muted-foreground" />
        </div>
      ) : (
        <>
          {/* Plan cards — 3 per row, no free plan */}
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-6">
            {plans.filter((p) => p.id !== "free").map((plan, i) => {
              const isCurrentPlan = plan.id === currentPlanId;
              const isPopular = plan.id === "pro";
              const gradient = PLAN_GRADIENTS[plan.id] ?? "from-primary/10 to-primary/5";
              const accent = PLAN_ACCENT[plan.id] ?? "border-border";

              const highlights: string[] = [];
              highlights.push(`${formatQueryLimit(plan.query_limit)} queries/mo`);
              highlights.push(`${formatDocLimit(plan.document_limit)} docs`);
              if (plan.features.streaming) highlights.push("Streaming");
              if (plan.features.handoff) highlights.push("Handoff");
              if (plan.features.remove_branding) highlights.push("No branding");
              if (plan.features.url_scraping) highlights.push("URL scraping");
              if (plan.features.export) highlights.push("Export");
              const sup = supportLabel(plan.features.support);
              if (sup) highlights.push(sup);

              return (
                <motion.div key={plan.id}
                  initial={{ opacity: 0, y: 20 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: i * 0.05 }}
                  className={`relative rounded-2xl border p-5 flex flex-col transition-all duration-200 ${
                    isCurrentPlan
                      ? `${accent} bg-gradient-to-br ${gradient} shadow-lg ring-1 ring-primary/20`
                      : isPopular
                      ? `${accent} bg-gradient-to-br ${gradient} shadow-md`
                      : "border-border bg-card hover:border-border/60 hover:shadow-md"
                  }`}
                >
                  {/* Badge */}
                  {(isCurrentPlan || isPopular) && (
                    <div className={`absolute -top-3 left-1/2 -translate-x-1/2 px-3 py-0.5 rounded-full text-xs font-semibold whitespace-nowrap shadow-sm ${
                      isCurrentPlan ? "bg-primary text-primary-foreground" : "bg-violet-600 text-white"
                    }`}>
                      {isCurrentPlan ? "✓ Current" : "Most Popular"}
                    </div>
                  )}

                  {/* Plan name */}
                  <div className="mb-4">
                    <h2 className="text-base font-bold">{plan.name}</h2>
                    <div className="flex items-baseline gap-1 mt-2">
                      <span className="text-3xl font-extrabold tracking-tight">
                        {plan.id === "free" ? `${symbol}0` : plan.price_display}
                      </span>
                      {plan.id !== "free" && plan.id !== "enterprise" && (
                        <span className="text-muted-foreground text-xs font-medium">/mo</span>
                      )}
                    </div>
                    {plan.id === "enterprise" && (
                      <p className="text-xs text-muted-foreground mt-1">Custom pricing</p>
                    )}
                  </div>

                  {/* Divider */}
                  <div className="h-px bg-border mb-4" />

                  {/* Highlights */}
                  <ul className="space-y-2 mb-5 flex-1">
                    {highlights.map((h, j) => (
                      <li key={j} className="flex items-center gap-2 text-xs">
                        <div className={`w-4 h-4 rounded-full flex items-center justify-center shrink-0 ${isCurrentPlan ? "bg-primary/20" : "bg-muted"}`}>
                          <Check className={`w-2.5 h-2.5 ${isCurrentPlan ? "text-primary" : "text-muted-foreground"}`} />
                        </div>
                        <span className="text-foreground/80">{h}</span>
                      </li>
                    ))}
                  </ul>

                  {renderCTA(plan)}
                </motion.div>
              );
            })}
          </div>

          {/* Fine print */}
          <p className="text-xs text-muted-foreground">
            No free trials · No hidden fees · Cancel anytime ·{" "}
            <a href="mailto:sales@botgpt.com" className="underline underline-offset-2 hover:text-foreground transition-colors">Contact sales</a> for Enterprise
          </p>

          {/* Billing actions */}
          {isPaid && (
            <div className="flex flex-wrap gap-3 items-center">
              <Button variant="outline" className="rounded-xl border-border gap-2" disabled={actionLoading === "portal"} onClick={handlePortal}>
                {actionLoading === "portal" ? <Loader2 className="w-4 h-4 animate-spin" /> : <CreditCard className="w-4 h-4" />}
                Manage Billing
              </Button>
              <Button variant="ghost" className="rounded-xl text-muted-foreground hover:text-destructive gap-2" disabled={actionLoading === "cancel"} onClick={handleCancel}>
                {actionLoading === "cancel" ? <Loader2 className="w-4 h-4 animate-spin" /> : null}
                Cancel subscription
              </Button>
            </div>
          )}

          {/* Feature comparison table */}
          <div>
            <button onClick={() => setShowTable((v) => !v)}
              className="flex items-center gap-2 text-sm text-muted-foreground hover:text-foreground transition-colors font-medium">
              {showTable ? <ChevronUp className="w-4 h-4" /> : <ChevronDown className="w-4 h-4" />}
              {showTable ? "Hide" : "Show"} full feature comparison
            </button>

            <AnimatePresence>
              {showTable && (
                <motion.div initial={{ opacity: 0, height: 0 }} animate={{ opacity: 1, height: "auto" }} exit={{ opacity: 0, height: 0 }}
                  className="overflow-hidden mt-4">
                  <div className="overflow-x-auto rounded-2xl border border-border shadow-sm">
                    <table className="w-full text-sm min-w-[800px]">
                      <thead>
                        <tr className="border-b border-border bg-muted/30">
                          <th className="sticky left-0 bg-muted/50 text-left py-3.5 px-5 font-semibold text-muted-foreground min-w-[160px] text-xs uppercase tracking-wider">
                            Feature
                          </th>
                          {plans.map((p) => (
                            <th key={p.id} className={`py-3.5 px-4 text-center font-semibold text-xs ${p.id === currentPlanId ? "text-primary" : "text-muted-foreground"}`}>
                              <div>{p.name}</div>
                              {p.id === currentPlanId && <div className="text-[10px] font-normal text-primary/60 mt-0.5">current</div>}
                            </th>
                          ))}
                        </tr>
                      </thead>
                      <tbody>
                        {TABLE_ROWS.map((row, i) => (
                          <tr key={row.key} className={`border-b border-border/50 last:border-0 transition-colors hover:bg-muted/20 ${i % 2 === 0 ? "" : "bg-muted/10"}`}>
                            <td className="sticky left-0 bg-background py-3 px-5 font-medium text-sm text-muted-foreground whitespace-nowrap">
                              {row.label}
                            </td>
                            {plans.map((p) => {
                              const { text, positive } = getCellValue(p, row.key);
                              const isCurrent = p.id === currentPlanId;
                              return (
                                <td key={p.id} className={`py-3 px-4 text-center text-sm ${isCurrent ? "font-semibold" : ""}`}>
                                  {text === "✓" ? (
                                    <span className={`inline-flex items-center justify-center w-5 h-5 rounded-full ${isCurrent ? "bg-primary/20 text-primary" : "bg-emerald-500/10 text-emerald-600"}`}>
                                      <Check className="w-3 h-3" />
                                    </span>
                                  ) : text === "—" ? (
                                    <span className="text-muted-foreground/40 font-light">—</span>
                                  ) : (
                                    <span className={positive ? (isCurrent ? "text-primary" : "text-foreground") : "text-muted-foreground"}>
                                      {text}
                                    </span>
                                  )}
                                </td>
                              );
                            })}
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </motion.div>
              )}
            </AnimatePresence>
          </div>
        </>
      )}
    </motion.div>
  );
}
