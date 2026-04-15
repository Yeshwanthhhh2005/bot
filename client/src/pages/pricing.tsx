import { useState, useEffect } from "react";
import { motion } from "framer-motion";
import { Link } from "wouter";
import { Check } from "lucide-react";
import { Button } from "@/components/ui/button";
import { ThemeToggle } from "@/components/theme-toggle";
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
  { key: "queries", label: "Queries/mo" },
  { key: "documents", label: "Documents" },
  { key: "projects", label: "Projects" },
  { key: "file_size", label: "File Size" },
  { key: "api_keys", label: "API Keys" },
  { key: "streaming", label: "Streaming" },
  { key: "handoff", label: "Human Handoff" },
  { key: "export", label: "Export" },
  { key: "branding", label: "Remove Branding" },
  { key: "scraping", label: "URL Scraping" },
  { key: "themes", label: "Themes" },
  { key: "support", label: "Support" },
  { key: "rate_limit", label: "Rate Limit" },
];

function getCellValue(plan: Plan, rowKey: string): string {
  switch (rowKey) {
    case "queries":
      return formatQueryLimit(plan.query_limit) + "/mo";
    case "documents":
      return formatDocLimit(plan.document_limit);
    case "projects":
      return formatProjectLimit(plan.project_limit);
    case "file_size":
      return `${plan.max_file_size_mb} MB`;
    case "api_keys":
      return plan.features.api_keys === 0
        ? "—"
        : plan.features.api_keys >= 9999
        ? "Unlimited"
        : String(plan.features.api_keys);
    case "streaming":
      return plan.features.streaming ? "✓" : "—";
    case "handoff":
      return plan.features.handoff ? "✓" : "—";
    case "export":
      return plan.features.export ? "✓" : "—";
    case "branding":
      return plan.features.remove_branding ? "✓" : "—";
    case "scraping":
      return plan.features.url_scraping
        ? `✓ (${plan.features.max_scrape_pages >= 99999 ? "Unlimited" : plan.features.max_scrape_pages + " pages"})`
        : "—";
    case "themes":
      return plan.features.themes === "all_custom"
        ? "All + Custom"
        : plan.features.themes === "all"
        ? "All"
        : "Limited";
    case "support":
      return supportLabel(plan.features.support) || "—";
    case "rate_limit":
      return `${plan.features.rate_limit_per_min}/min`;
    default:
      return "—";
  }
}

function PlanCard({
  plan,
  currencySymbol,
  index,
}: {
  plan: Plan;
  currencySymbol: string;
  index: number;
}) {
  const isPopular = plan.id === "pro";
  const isBestValue = plan.id === "starter";
  const isEnterprise = plan.id === "enterprise";

  const features: string[] = [];
  features.push(
    `${formatQueryLimit(plan.query_limit)} queries/month`
  );
  features.push(`${formatDocLimit(plan.document_limit)} documents`);
  features.push(`${formatProjectLimit(plan.project_limit)} projects`);
  features.push(`Up to ${plan.max_file_size_mb} MB files`);
  if (plan.features.api_keys > 0)
    features.push(
      `${plan.features.api_keys >= 9999 ? "Unlimited" : plan.features.api_keys} API keys`
    );
  if (plan.features.streaming) features.push("Streaming responses");
  if (plan.features.handoff) features.push("Human handoff");
  if (plan.features.remove_branding) features.push("Remove branding");
  if (plan.features.url_scraping)
    features.push(
      `URL scraping (${plan.features.max_scrape_pages >= 99999 ? "Unlimited" : plan.features.max_scrape_pages} pages)`
    );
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
      <div className="flex items-baseline gap-1 mb-1">
        <span className="text-3xl font-semibold tracking-tight">
          {plan.id === "free" ? `${currencySymbol}0` : plan.price_display}
        </span>
        {plan.id !== "free" && (
          <span className="text-muted-foreground text-sm">/month</span>
        )}
        {plan.id === "free" && (
          <span className="text-muted-foreground text-sm">/ forever</span>
        )}
      </div>
      <ul className="space-y-2.5 my-5 flex-1">
        {features.map((f, i) => (
          <li key={i} className="flex items-start gap-2 text-sm text-foreground/90">
            <Check className="w-4 h-4 text-primary shrink-0 mt-0.5" />
            <span>{f}</span>
          </li>
        ))}
      </ul>
      {isEnterprise ? (
        <a href="mailto:sales@botgpt.com">
          <Button variant="outline" className="w-full rounded-full h-10 border-border">
            Contact Sales
          </Button>
        </a>
      ) : plan.id === "free" ? (
        <Link href="/signup">
          <Button variant="outline" className="w-full rounded-full h-10 border-border">
            Get Started Free
          </Button>
        </Link>
      ) : (
        <Link href="/signup">
          <Button className={`w-full rounded-full h-10 ${isPopular ? "" : "bg-muted border border-border hover:bg-muted/80 text-foreground"}`}>
            Subscribe
          </Button>
        </Link>
      )}
    </motion.div>
  );
}

export default function Pricing() {
  const [region, setRegion] = useState<string>(() => detectRegion());
  const [data, setData] = useState<PlansResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [showTable, setShowTable] = useState(false);

  useEffect(() => {
    setLoading(true);
    fetch(`/api/billing/plans?region=${region}`)
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => setData(d))
      .catch(() => {})
      .finally(() => setLoading(false));
  }, [region]);

  const toggleRegion = () =>
    setRegion((r) => (r === "in" ? "global" : "in"));

  const plans = data?.plans ?? [];
  const symbol = data?.currency_symbol ?? "$";

  return (
    <div className="min-h-screen bg-background text-foreground overflow-x-hidden selection:bg-primary/20">
      <nav className="fixed top-0 left-0 right-0 z-50 glass border-b border-white/5">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 h-14 sm:h-16 flex items-center justify-between gap-4">
          <Link href="/" className="flex items-center gap-2 min-w-0">
            <img src="/favicon.svg" alt="botGPT" className="w-8 h-8 sm:w-9 sm:h-9 rounded-lg shrink-0" />
            <span className="font-semibold text-base sm:text-lg tracking-tight truncate">botGPT</span>
          </Link>
          <div className="flex items-center gap-1 sm:gap-2 shrink-0">
            <ThemeToggle />
            <Link href="/">
              <Button variant="ghost" size="sm" className="hidden sm:inline-flex rounded-full h-9 px-4">Home</Button>
            </Link>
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
              Simple, transparent pricing
            </h1>
            <p className="text-muted-foreground text-sm sm:text-base max-w-xl mx-auto mb-5">
              Start free. Scale as you grow.
            </p>

            {/* Currency toggle */}
            <div className="inline-flex items-center gap-1 p-1 rounded-full border border-border bg-muted/40">
              <button
                onClick={() => setRegion("global")}
                className={`px-4 py-1.5 rounded-full text-sm font-medium transition-colors ${
                  region !== "in"
                    ? "bg-background text-foreground shadow-sm"
                    : "text-muted-foreground hover:text-foreground"
                }`}
              >
                USD ($)
              </button>
              <button
                onClick={() => setRegion("in")}
                className={`px-4 py-1.5 rounded-full text-sm font-medium transition-colors ${
                  region === "in"
                    ? "bg-background text-foreground shadow-sm"
                    : "text-muted-foreground hover:text-foreground"
                }`}
              >
                INR (₹)
              </button>
            </div>
          </motion.div>

          {loading ? (
            <div className="flex justify-center py-20">
              <div className="w-8 h-8 border-2 border-primary border-t-transparent rounded-full animate-spin" />
            </div>
          ) : (
            <>
              {/* Plan cards — horizontal scroll on mobile */}
              <div className="flex gap-5 overflow-x-auto pb-4 snap-x snap-mandatory md:grid md:grid-cols-4 md:overflow-visible lg:grid-cols-7">
                {plans.map((plan, i) => (
                  <div key={plan.id} className="snap-start shrink-0 w-[260px] md:w-auto">
                    <PlanCard plan={plan} currencySymbol={symbol} index={i} />
                  </div>
                ))}
              </div>

              <p className="text-center text-sm text-muted-foreground mt-8">
                No free trials. No hidden fees. Cancel anytime.
              </p>

              {/* Comparison table toggle */}
              <div className="mt-10 text-center">
                <button
                  onClick={() => setShowTable((v) => !v)}
                  className="text-sm text-primary underline underline-offset-2"
                >
                  {showTable ? "Hide" : "Show"} full feature comparison
                </button>
              </div>

              {showTable && (
                <motion.div
                  initial={{ opacity: 0, y: 10 }}
                  animate={{ opacity: 1, y: 0 }}
                  className="mt-6 overflow-x-auto rounded-2xl border border-border"
                >
                  <table className="w-full text-sm min-w-[700px]">
                    <thead>
                      <tr className="border-b border-border">
                        <th className="sticky left-0 bg-background/95 text-left py-3 px-4 font-medium text-muted-foreground min-w-[140px]">
                          Feature
                        </th>
                        {plans.map((p) => (
                          <th key={p.id} className="py-3 px-3 text-center font-medium">
                            {p.name}
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {TABLE_ROWS.map((row, i) => (
                        <tr
                          key={row.key}
                          className={i % 2 === 0 ? "bg-muted/20" : ""}
                        >
                          <td className="sticky left-0 bg-background/95 py-2.5 px-4 text-muted-foreground font-medium">
                            {row.label}
                          </td>
                          {plans.map((p) => (
                            <td key={p.id} className="py-2.5 px-3 text-center">
                              {getCellValue(p, row.key)}
                            </td>
                          ))}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </motion.div>
              )}
            </>
          )}
        </div>
      </section>
    </div>
  );
}
