import { motion } from "framer-motion";
import { Link } from "wouter";
import { Check, ArrowRight, CreditCard } from "lucide-react";
import { Button } from "@/components/ui/button";

const PLANS = [
  {
    name: "Free",
    price: "$0",
    period: "forever",
    description: "Get started and build your first chatbot.",
    features: [
      "1 chatbot",
      "Up to 1,000 queries/month",
      "3 document uploads",
      "Basic customization",
      "Embed on 1 domain",
    ],
    cta: "Current plan",
    href: "/app/settings",
    highlighted: false,
    current: true,
  },
  {
    name: "Pro",
    price: "$49",
    period: "/month",
    description: "For growing teams and serious support.",
    features: [
      "Up to 5 chatbots",
      "50,000 queries/month",
      "Unlimited documents",
      "Full customization & analytics",
      "Multiple domains & API access",
    ],
    cta: "Upgrade to Pro",
    href: "/app/settings",
    highlighted: true,
    current: false,
  },
  {
    name: "Enterprise",
    price: "Custom",
    period: "",
    description: "Scale, security, and dedicated support.",
    features: [
      "Unlimited chatbots",
      "Custom query limits",
      "SSO & advanced security",
      "Dedicated success manager",
      "SLA & compliance",
    ],
    cta: "Contact sales",
    href: "/app/settings",
    highlighted: false,
    current: false,
  },
];

export default function DashboardPricing() {
  return (
    <motion.div
      initial={{ opacity: 0, y: 10 }}
      animate={{ opacity: 1, y: 0 }}
      className="space-y-8 max-w-6xl"
    >
      <div className="flex items-center gap-3">
        <div className="w-10 h-10 rounded-xl bg-white/5 border border-white/10 flex items-center justify-center">
          <CreditCard className="w-5 h-5 text-muted-foreground" />
        </div>
        <div>
          <h1 className="text-3xl font-semibold tracking-tight">Pricing</h1>
          <p className="text-muted-foreground mt-1 text-sm sm:text-base">
            Choose the plan that fits your team. Upgrade or change plan anytime in Settings.
          </p>
        </div>
      </div>

      <div className="grid md:grid-cols-3 gap-6 lg:gap-8">
        {PLANS.map((plan, i) => (
          <motion.div
            key={plan.name}
            initial={{ opacity: 0, y: 16 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ delay: i * 0.08 }}
            className={`relative rounded-2xl border p-6 sm:p-8 flex flex-col ${
              plan.highlighted
                ? "border-primary/30 bg-primary/5 shadow-lg shadow-primary/10"
                : "border-white/10 bg-white/[0.02] glass-card"
            }`}
          >
            {plan.highlighted && (
              <div className="absolute -top-3 left-1/2 -translate-x-1/2 px-3 py-0.5 rounded-full bg-primary text-primary-foreground text-xs font-medium">
                Most popular
              </div>
            )}
            {plan.current && (
              <div className="absolute -top-3 right-4 px-3 py-0.5 rounded-full bg-white/10 text-muted-foreground text-xs font-medium">
                Current
              </div>
            )}
            <h2 className="text-lg font-semibold mb-1">{plan.name}</h2>
            <div className="flex items-baseline gap-1 mb-2">
              <span className="text-3xl sm:text-4xl font-semibold tracking-tight">{plan.price}</span>
              {plan.period && <span className="text-muted-foreground text-sm">{plan.period}</span>}
            </div>
            <p className="text-sm text-muted-foreground mb-6 min-h-[40px]">{plan.description}</p>
            <ul className="space-y-3 mb-8 flex-1">
              {plan.features.map((feature, j) => (
                <li key={j} className="flex items-start gap-2.5 text-sm text-foreground/90">
                  <Check className="w-4 h-4 text-primary shrink-0 mt-0.5" />
                  <span>{feature}</span>
                </li>
              ))}
            </ul>
            <Link href={plan.href}>
              <Button
                variant={plan.current ? "outline" : "default"}
                className={`w-full rounded-full h-11 ${
                  plan.current ? "border-white/10" : plan.highlighted ? "" : "bg-white/5 border border-white/10 hover:bg-white/10"
                }`}
              >
                {plan.cta}
                {!plan.current && <ArrowRight className="w-4 h-4 ml-2" />}
              </Button>
            </Link>
          </motion.div>
        ))}
      </div>

      <div className="rounded-xl border border-white/10 bg-white/[0.02] p-4 sm:p-6 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <p className="text-sm text-muted-foreground">
          Billing and payment methods are managed in Settings.
        </p>
        <Link href="/app/settings">
          <Button variant="outline" size="sm" className="border-white/10 rounded-full">
            Open Settings
          </Button>
        </Link>
      </div>
    </motion.div>
  );
}
