import { useState, useEffect } from "react";
import { motion } from "framer-motion";
import { Link } from "wouter";
import { Check } from "lucide-react";

import { Button } from "@/components/ui/button";
import { ThemeToggle } from "@/components/theme-toggle";
import {
  type Plan,
  type PlansResponse,
  supportLabel,
} from "@/lib/plans";
import { useDetectedRegion } from "@/lib/region";

const POPULAR = "pro";
const BEST_VALUE = "starter";

function PlanCard({
  plan,
  index,
  currencySymbol,
}: {
  plan: Plan;
  index: number;
  currencySymbol: string;
}) {
  const isFree = plan.id === "free";
  const isPopular = plan.id === POPULAR;
  const isBestValue = plan.id === BEST_VALUE;

  const features: string[] = [];
  features.push(
    isFree
      ? `${(plan.queries_included ?? plan.query_limit ?? 0).toLocaleString()} free queries to start`
      : `${(plan.queries_included ?? plan.query_limit ?? 0).toLocaleString()} queries / month`,
  );
  if (!isFree) features.push("Resets every month");
  // Conversation memory is a Standard-and-above differentiator (positive bullet
  // only here; the dashboard Plans & Billing page shows the explicit yes/no).
  if (["standard", "pro", "business"].includes(plan.id)) {
    features.push("Chat memory");
  }
  features.push(
    ["standard", "pro", "business"].includes(plan.id)
      ? "Any language supported"
      : "Supported language: English",
  );
  features.push(`${plan.document_limit.toLocaleString()} documents`);
  features.push(`${plan.project_limit.toLocaleString()} projects`);
  features.push(`${plan.max_file_size_mb} MB file uploads`);
  if (plan.features.streaming) features.push("Streaming responses");
  if (plan.features.handoff) features.push("Human handoff");
  if (plan.features.remove_branding) features.push("Remove branding");
  if (plan.features.url_scraping) features.push("URL scraping");
  if (plan.features.export) features.push("Analytics export");
  const support = supportLabel(plan.features.support);
  if (support) features.push(support);

  return (
    <motion.div
      initial={{ opacity: 0, y: 20 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.4, delay: index * 0.06 }}
      className={`relative rounded-2xl border p-6 flex flex-col min-w-[260px] ${
        isPopular
          ? "border-primary/40 bg-primary/5 shadow-lg shadow-primary/10"
          : "border-white/10 bg-white/[0.02]"
      }`}
    >
      {isPopular && (
        <div className="absolute -top-3 left-1/2 -translate-x-1/2 px-3 py-0.5 rounded-full bg-primary text-primary-foreground text-xs font-medium whitespace-nowrap">
          Most Popular
        </div>
      )}
      {isBestValue && (
        <div className="absolute -top-3 left-1/2 -translate-x-1/2 px-3 py-0.5 rounded-full bg-emerald-500 text-white text-xs font-medium whitespace-nowrap">
          Best Value
        </div>
      )}

      <h2 className="text-lg font-semibold mb-1">{plan.name}</h2>
      {!isFree && (plan.discount_percent ?? 0) > 0 && plan.original_price_display && (
        <div className="flex items-center gap-2 mb-1">
          <span className="text-sm line-through text-muted-foreground">{plan.original_price_display}</span>
          <span className="text-[11px] font-semibold px-1.5 py-0.5 rounded bg-emerald-500/15 text-emerald-400">
            {plan.discount_label || `${plan.discount_percent}% off`}
          </span>
        </div>
      )}
      <div className="flex items-baseline gap-1 mb-1">
        <span className="text-3xl font-semibold tracking-tight">
          {isFree ? `${currencySymbol}0` : plan.price_display}
        </span>
        <span className="text-muted-foreground text-sm">
          {isFree ? "/ forever" : "/ month"}
        </span>
      </div>

      <ul className="space-y-2.5 my-5 flex-1">
        {features.map((f, i) => (
          <li key={i} className="flex items-start gap-2 text-sm text-foreground/90">
            <Check className="w-4 h-4 text-primary shrink-0 mt-0.5" />
            <span>{f}</span>
          </li>
        ))}
      </ul>

      {isFree ? (
        <Link href="/signup">
          <Button variant="outline" className="w-full rounded-full h-10 border-border">
            Get Started Free
          </Button>
        </Link>
      ) : (
        <Link href="/signup">
          <Button
            className={`w-full rounded-full h-10 ${
              isPopular
                ? ""
                : "bg-muted border border-border hover:bg-muted/80 text-foreground"
            }`}
          >
            Subscribe to {plan.name}
          </Button>
        </Link>
      )}
    </motion.div>
  );
}

export default function Pricing() {
  const { region: detected, loading: regionLoading } = useDetectedRegion();
  const [data, setData] = useState<PlansResponse | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    // Wait until region detection completes so we never fetch with USD then
    // re-fetch with INR — that flash is what the IP-detection rework is
    // meant to remove.
    if (regionLoading) return;
    setLoading(true);
    const params = detected.country
      ? `?country=${encodeURIComponent(detected.country)}`
      : "";
    fetch(`/api/billing/plans${params}`)
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => setData(d))
      .catch(() => {})
      .finally(() => setLoading(false));
  }, [regionLoading, detected.country]);

  const plans = data?.plans ?? [];
  const symbol = data?.currency_symbol ?? detected.currency_symbol ?? "$";
  const currencyCode = (data?.currency ?? detected.currency).toUpperCase();

  return (
    <div className="min-h-screen bg-background text-foreground overflow-x-hidden">
      <nav className="fixed top-0 left-0 right-0 z-50 glass border-b border-white/5">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 h-14 sm:h-16 flex items-center justify-between gap-4">
          <Link href="/" className="flex items-center gap-2 min-w-0">
            <img src="/favicon.svg" alt="BotPlexus" className="w-8 h-8 sm:w-9 sm:h-9 rounded-lg shrink-0" />
            <span className="font-semibold text-base sm:text-lg tracking-tight truncate">BotPlexus</span>
          </Link>
          <div className="flex items-center gap-1 sm:gap-2 shrink-0">
            <ThemeToggle />
            <Link href="/login">
              <Button variant="ghost" size="sm" className="hidden sm:inline-flex rounded-full h-9 px-4">Sign In</Button>
            </Link>
            <Link href="/signup">
              <Button className="rounded-full h-9 sm:h-10 px-4 sm:px-6 text-sm sm:text-base">Get Started</Button>
            </Link>
          </div>
        </div>
      </nav>

      <section className="pt-24 sm:pt-28 pb-16 sm:pb-20 px-4 sm:px-6">
        <div className="max-w-7xl mx-auto">
          <motion.div
            initial={{ opacity: 0, y: 20 }}
            animate={{ opacity: 1, y: 0 }}
            className="text-center mb-10"
          >
            <h1 className="text-3xl sm:text-4xl font-semibold tracking-tight mb-3">
              Simple monthly pricing
            </h1>
            <p className="text-muted-foreground text-sm sm:text-base max-w-xl mx-auto mb-5">
              Start free with 25 queries. Upgrade to a monthly plan that refreshes
              your quota every month.
            </p>

            <p className="text-xs text-muted-foreground mt-1">
              Prices shown in {currencyCode} ({symbol})
              {detected.country ? ` for ${detected.country}` : ""}.
            </p>

            {detected.supports_upi && (
              <p className="text-xs text-muted-foreground mt-1">
                UPI (PhonePe + GPay) supported for INR payments.
              </p>
            )}
          </motion.div>

          {loading ? (
            <div className="flex justify-center py-20">
              <div className="w-8 h-8 border-2 border-primary border-t-transparent rounded-full animate-spin" />
            </div>
          ) : (
            <>
              <div className="grid gap-5 grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-6">
                {plans.map((plan, i) => (
                  <PlanCard key={plan.id} plan={plan} index={i} currencySymbol={symbol} />
                ))}
              </div>

              <p className="text-center text-sm text-muted-foreground mt-8">
                Monthly plans · Quota resets every renewal · Cancel anytime ·
                Pay by UPI, card, netbanking or wallet
              </p>
            </>
          )}
        </div>
      </section>
    </div>
  );
}
