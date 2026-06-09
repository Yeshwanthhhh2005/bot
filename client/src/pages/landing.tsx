import { motion } from "framer-motion";
import { Link } from "wouter";
import { useState, useEffect } from "react";
import {
  Sparkles,
  UploadCloud,
  Code,
  Palette,
  ArrowRight,
  CheckCircle2,
  MessageSquare,
  Brain,
  ChevronDown,
  Zap,
  Globe,
  RefreshCw,
  Users,
  Terminal,
  BookOpen,
  Workflow,
  Instagram,
  BadgePercent,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { ThemeToggle } from "@/components/theme-toggle";
import { Accordion, AccordionContent, AccordionItem, AccordionTrigger } from "@/components/ui/accordion";

// ── How it Works steps ──────────────────────────────────────────────────────
const HOW_IT_WORKS = [
  {
    icon: UploadCloud,
    step: "1",
    title: "Upload",
    desc: "Drop in your PDFs, docs, CSVs, or paste a URL. Any format works.",
  },
  {
    icon: Palette,
    step: "2",
    title: "Customize",
    desc: "Choose a bot type, then set its personality, appearance, tone, and rules.",
  },
  {
    icon: Code,
    step: "3",
    title: "Embed",
    desc: "Copy one line of code, paste it on your website, and you are live.",
  },
];

// ── The two bot types ─────────────────────────────────────────────────────────
const BOT_TYPES = [
  {
    icon: BookOpen,
    label: "FAQ Bot",
    title: "Grounded answers from your knowledge",
    desc: "A retrieval bot that answers strictly from your uploaded documents and website. Turn on Strict Mode and it never invents an answer. When something is out of scope, it shows the fallback message you define and points to the source it used.",
    points: ["Answers cite your own files", "Strict Mode stops hallucinations", "Ideal for support and FAQs"],
  },
  {
    icon: Workflow,
    label: "Agentic Bot",
    title: "Run your whole customer care, on autopilot",
    desc: "Everything the FAQ bot does, plus the ability to act. Hand it your entire customer care workflow: it books meetings, raises and tracks support tickets, updates your CRM, checks order status, processes routine requests, and calls your own APIs right inside the conversation. It escalates to a human only when it should.",
    points: ["Resolves support end to end, not just FAQs", "Connect Zendesk, HubSpot, Calendly, and custom webhooks", "Smart human handoff when a case needs it"],
  },
];

// ── Feature cards ────────────────────────────────────────────────────────────
const FEATURES = [
  {
    icon: Zap,
    title: "Agent Actions",
    desc: "The agentic bot does more than reply. It opens Zendesk tickets, creates HubSpot contacts, books Calendly meetings, and calls custom webhooks mid conversation.",
  },
  {
    icon: Globe,
    title: "Omnichannel",
    desc: "Deploy to your website widget, Slack workspace, and WhatsApp Business number, all from a single project.",
  },
  {
    icon: RefreshCw,
    title: "Self Improving",
    desc: "BotPlexus reviews unanswered questions and drafts new FAQ entries for you to approve and publish in one click.",
  },
  {
    icon: Users,
    title: "Cross Channel Memory",
    desc: "Unified contact profiles link conversations across channels, so you know when a Slack user is the same person who chatted on your website.",
  },
  {
    icon: Brain,
    title: "Team Collaboration",
    desc: "Invite teammates with role based permissions to manage documents, review leads, and monitor analytics together.",
  },
  {
    icon: Terminal,
    title: "Developer First",
    desc: "Official JavaScript and Python SDKs, a REST API, webhooks, and separate dev, staging, and production environments.",
  },
];

// ── Pricing tiers preview (INR monthly, mirrors /pricing) ─────────────────────
const PLANS = [
  {
    id: "free",
    name: "Free",
    price: "₹0",
    period: "to start",
    highlight: false,
    features: ["25 queries to get going", "3 documents", "1 project", "Embeddable widget", "No card required"],
  },
  {
    id: "starter",
    name: "Starter",
    price: "₹415",
    period: "/ month",
    highlight: false,
    features: ["1,000 queries / month", "20 documents", "2 projects", "Streaming replies", "Email support"],
  },
  {
    id: "pro",
    name: "Pro",
    price: "₹3,320",
    period: "/ month",
    highlight: true,
    features: ["15,000 queries / month", "150 documents", "8 projects", "Agentic actions", "Remove branding"],
  },
  {
    id: "business",
    name: "Business",
    price: "₹6,640",
    period: "/ month",
    highlight: false,
    features: ["40,000 queries / month", "500 documents", "10 projects", "Custom CSS", "Slack support"],
  },
];

interface ApiPlan {
  id: string;
  price_display?: string;
  discount_percent?: number;
  discount_label?: string | null;
  original_price_display?: string | null;
  queries_included: number;
  document_limit: number;
  project_limit: number;
}

export default function Landing() {
  // Pull the REAL limits + prices from the live billing plans so the pricing
  // cards always match what's actually enforced (never drifts from the DB).
  const [apiPlans, setApiPlans] = useState<ApiPlan[]>([]);
  useEffect(() => {
    let cancelled = false;
    fetch("/api/billing/plans")
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => { if (!cancelled && d && Array.isArray(d.plans)) setApiPlans(d.plans); })
      .catch(() => { /* keep static fallback */ });
    return () => { cancelled = true; };
  }, []);

  // Live promo banner: driven by the actual discount on the plans, so it shows
  // the real offer and auto-hides the moment the discount expires or is cleared
  // in Admin → Pricing (no hardcoded date to maintain).
  const promoPct = apiPlans.reduce((m, p) => Math.max(m, p.discount_percent || 0), 0);
  const promoLabel =
    apiPlans.find((p) => (p.discount_percent || 0) === promoPct && p.discount_label)?.discount_label ||
    `${promoPct}% OFF all plans`;

  return (
    <div className="min-h-screen bg-background text-foreground overflow-x-hidden selection:bg-primary/20">

      {/* ── Navigation ───────────────────────────────────────────────────────── */}
      <nav className="fixed top-0 left-0 right-0 z-50 glass border-b border-white/5">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 h-14 sm:h-16 flex items-center justify-between gap-4">
          <Link href="/" className="flex items-center gap-2 min-w-0">
            <img src="/favicon.svg" alt="BotPlexus" className="w-8 h-8 sm:w-9 sm:h-9 rounded-lg shrink-0" />
            <span className="font-semibold text-base sm:text-lg tracking-tight truncate">BotPlexus</span>
          </Link>
          <div className="flex items-center gap-1 sm:gap-2 shrink-0">
            <ThemeToggle />
            <a href="#bot-types" className="hidden md:inline-flex">
              <Button variant="ghost" size="sm" className="rounded-full h-9 px-4">Product</Button>
            </a>
            <Link href="/pricing">
              <Button variant="ghost" size="sm" className="hidden sm:inline-flex rounded-full h-9 px-4">Pricing</Button>
            </Link>
            <Link href="/login" className="sm:hidden">
              <Button className="rounded-full h-9 px-4 text-sm">Sign In</Button>
            </Link>
            <Link href="/login" className="hidden sm:inline-flex">
              <Button variant="ghost" size="sm" className="rounded-full h-9 px-4">Sign In</Button>
            </Link>
            <Link href="/signup" className="hidden sm:inline-flex">
              <Button className="rounded-full h-9 sm:h-10 px-4 sm:px-6 text-sm sm:text-base">Get Started Free</Button>
            </Link>
          </div>
        </div>
      </nav>

      {/* ── Hero ─────────────────────────────────────────────────────────────── */}
      <section className="relative pt-24 sm:pt-28 md:pt-36 lg:pt-44 pb-16 sm:pb-20 lg:pb-28 px-4 sm:px-6 max-w-7xl mx-auto">
        {/* Background orbs */}
        <div className="absolute inset-0 -z-10 overflow-hidden pointer-events-none">
          <div className="absolute inset-0 opacity-[0.025]" style={{ backgroundImage: "radial-gradient(circle, white 1px, transparent 1px)", backgroundSize: "38px 38px" }} />
          <motion.div
            animate={{ y: [0, -20, 0] }}
            transition={{ duration: 12, repeat: Infinity, ease: "easeInOut" }}
            className="absolute top-1/3 left-1/2 -translate-x-1/2 w-[min(700px,100vw)] h-[320px] bg-primary/20 blur-[120px] rounded-full opacity-50"
          />
          <motion.div
            animate={{ y: [0, 16, 0] }}
            transition={{ duration: 15, repeat: Infinity, ease: "easeInOut", delay: 3 }}
            className="absolute top-1/4 right-1/4 w-80 h-80 bg-violet-500/8 blur-[100px] rounded-full"
          />
        </div>

        <div className="flex flex-col items-center text-center gap-6 sm:gap-8 max-w-4xl mx-auto">
          <motion.div
            initial={{ opacity: 0, y: 18 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.5 }}
            className="inline-flex items-center gap-2 px-3 py-1.5 rounded-full border border-white/10 bg-white/5 w-fit"
          >
            <Sparkles className="w-3.5 h-3.5 sm:w-4 sm:h-4 text-primary shrink-0" />
            <span className="text-xs sm:text-sm font-medium">FAQ and agentic AI bots, ready in minutes</span>
          </motion.div>

          {promoPct > 0 && (
            <motion.div
              initial={{ opacity: 0, scale: 0.92 }}
              animate={{ opacity: 1, scale: 1 }}
              transition={{ duration: 0.5, delay: 0.15 }}
              className="inline-flex items-center gap-2 px-3.5 py-1.5 rounded-full border border-emerald-400/30 bg-gradient-to-r from-emerald-500/20 to-emerald-400/10 w-fit shadow-[0_0_24px_-6px_rgba(16,185,129,0.5)]"
            >
              <BadgePercent className="w-4 h-4 text-emerald-400 shrink-0" />
              <span className="text-xs sm:text-sm font-semibold text-emerald-300">
                Launch offer · {promoLabel}
              </span>
            </motion.div>
          )}

          <motion.h1
            initial={{ opacity: 0, y: 22 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.55, delay: 0.1 }}
            className="text-3xl sm:text-5xl md:text-6xl lg:text-7xl font-semibold tracking-tighter leading-[1.08]"
          >
            The AI agent that doesn&apos;t just answer.{" "}
            <span className="text-primary">It acts.</span>
          </motion.h1>

          <motion.p
            initial={{ opacity: 0, y: 22 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.55, delay: 0.2 }}
            className="text-base sm:text-lg text-muted-foreground max-w-2xl leading-relaxed"
          >
            BotPlexus is a platform where you can train and customize your chatbot exactly the way you want and embed it on your
            websites/apps in just 2 minutes, no coding skills needed. It answers customer questions, books meetings, raises
            support tickets, captures leads, and many more.
          </motion.p>

          <motion.div
            initial={{ opacity: 0, y: 22 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.55, delay: 0.3 }}
            className="flex flex-col sm:flex-row gap-3 sm:gap-4"
          >
            <Link href="/signup" className="w-full sm:w-auto">
              <Button size="lg" className="rounded-full px-8 h-12 text-base w-full group">
                Get Started Free
                <ArrowRight className="w-4 h-4 ml-2 group-hover:translate-x-0.5 transition-transform duration-200" />
              </Button>
            </Link>
            <Button size="lg" variant="outline" asChild className="rounded-full px-8 h-12 text-base w-full sm:w-auto bg-transparent border-white/10 hover:bg-white/5 hover:border-white/20 transition-colors">
              <a href="#how-it-works" className="flex items-center gap-2">
                See How It Works
                <ChevronDown className="w-4 h-4" />
              </a>
            </Button>
          </motion.div>

          <motion.p
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            transition={{ duration: 0.5, delay: 0.45 }}
            className="text-xs sm:text-sm text-muted-foreground/80"
          >
            Free to start with 25 queries. No credit card required.
          </motion.p>
        </div>
      </section>

      {/* ── Two bot types ─────────────────────────────────────────────────────── */}
      <section id="bot-types" className="py-16 sm:py-20 lg:py-28 px-4 sm:px-6 border-t border-white/5 scroll-mt-20">
        <div className="max-w-6xl mx-auto">
          <motion.div
            initial={{ opacity: 0, y: 20 }}
            whileInView={{ opacity: 1, y: 0 }}
            viewport={{ once: true }}
            transition={{ duration: 0.5 }}
            className="text-center mb-12 sm:mb-16"
          >
            <p className="text-primary font-medium text-sm tracking-wide uppercase mb-3">Two ways to build</p>
            <h2 className="text-2xl sm:text-3xl lg:text-4xl font-semibold tracking-tight mb-4">
              Pick the bot that fits the job
            </h2>
            <p className="text-muted-foreground text-sm sm:text-base max-w-2xl mx-auto leading-relaxed">
              Run a grounded FAQ bot, a tool using agentic bot, or both. You can switch the bot type anytime from your dashboard.
            </p>
          </motion.div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-5 sm:gap-6">
            {BOT_TYPES.map((b, i) => (
              <motion.div
                key={b.label}
                initial={{ opacity: 0, y: 18 }}
                whileInView={{ opacity: 1, y: 0 }}
                viewport={{ once: true }}
                transition={{ duration: 0.45, delay: i * 0.1 }}
                className="rounded-2xl border border-white/10 bg-white/[0.03] p-7 sm:p-8 hover:border-primary/30 hover:bg-white/[0.05] transition-colors flex flex-col gap-4"
              >
                <div className="flex items-center gap-3">
                  <div className="w-12 h-12 rounded-xl bg-primary/10 border border-primary/20 flex items-center justify-center shrink-0">
                    <b.icon className="w-6 h-6 text-primary" />
                  </div>
                  <span className="text-xs font-semibold px-2.5 py-1 rounded-full bg-primary/15 text-primary border border-primary/25">
                    {b.label}
                  </span>
                </div>
                <h3 className="text-xl font-semibold tracking-tight">{b.title}</h3>
                <p className="text-sm text-muted-foreground leading-relaxed">{b.desc}</p>
                <ul className="space-y-2 mt-1">
                  {b.points.map((p) => (
                    <li key={p} className="flex items-start gap-2 text-sm text-foreground/90">
                      <CheckCircle2 className="w-4 h-4 text-primary shrink-0 mt-0.5" />
                      <span>{p}</span>
                    </li>
                  ))}
                </ul>
              </motion.div>
            ))}
          </div>
        </div>
      </section>

      {/* ── How It Works ─────────────────────────────────────────────────────── */}
      <section id="how-it-works" className="py-16 sm:py-20 lg:py-24 px-4 sm:px-6 border-t border-white/5 scroll-mt-20">
        <div className="max-w-5xl mx-auto">
          <motion.div
            initial={{ opacity: 0, y: 20 }}
            whileInView={{ opacity: 1, y: 0 }}
            viewport={{ once: true }}
            transition={{ duration: 0.5 }}
            className="text-center mb-12 sm:mb-16"
          >
            <p className="text-primary font-medium text-sm tracking-wide uppercase mb-3">How it works</p>
            <h2 className="text-2xl sm:text-3xl lg:text-4xl font-semibold tracking-tight">From zero to live bot in three steps</h2>
          </motion.div>

          <div className="grid grid-cols-1 md:grid-cols-3 gap-8 md:gap-6 lg:gap-10 relative">
            {/* Connector line on md+ */}
            <div className="hidden md:block absolute top-10 left-[calc(16.67%+2rem)] right-[calc(16.67%+2rem)] h-px bg-white/10 pointer-events-none" />

            {HOW_IT_WORKS.map((s, i) => (
              <motion.div
                key={i}
                initial={{ opacity: 0, y: 20 }}
                whileInView={{ opacity: 1, y: 0 }}
                viewport={{ once: true }}
                transition={{ duration: 0.4, delay: i * 0.1 }}
                className="flex flex-col items-center text-center gap-4"
              >
                <div className="relative">
                  <div className="w-16 h-16 rounded-2xl bg-primary/10 border border-primary/20 flex items-center justify-center">
                    <s.icon className="w-7 h-7 text-primary" />
                  </div>
                  <span className="absolute -top-2 -right-2 w-6 h-6 rounded-full bg-primary text-primary-foreground text-xs font-bold flex items-center justify-center">
                    {s.step}
                  </span>
                </div>
                <h3 className="text-lg font-semibold">{s.title}</h3>
                <p className="text-sm text-muted-foreground leading-relaxed max-w-xs">{s.desc}</p>
              </motion.div>
            ))}
          </div>
        </div>
      </section>

      {/* ── Features Grid ─────────────────────────────────────────────────────── */}
      <section id="features" className="py-16 sm:py-20 lg:py-28 px-4 sm:px-6 border-t border-white/5 bg-white/[0.02] scroll-mt-20">
        <div className="max-w-7xl mx-auto">
          <motion.div
            initial={{ opacity: 0, y: 20 }}
            whileInView={{ opacity: 1, y: 0 }}
            viewport={{ once: true }}
            transition={{ duration: 0.5 }}
            className="text-center mb-12 sm:mb-16"
          >
            <p className="text-primary font-medium text-sm tracking-wide uppercase mb-3">Features</p>
            <h2 className="text-2xl sm:text-3xl lg:text-4xl font-semibold tracking-tight mb-4">
              Everything you need to run it in production
            </h2>
            <p className="text-muted-foreground text-sm sm:text-base max-w-2xl mx-auto leading-relaxed">
              From knowledge ingestion to cross channel deployment, every capability you need is built in.
            </p>
          </motion.div>

          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4 sm:gap-6">
            {FEATURES.map((f, i) => (
              <motion.div
                key={i}
                initial={{ opacity: 0, y: 16 }}
                whileInView={{ opacity: 1, y: 0 }}
                viewport={{ once: true }}
                transition={{ duration: 0.4, delay: i * 0.07 }}
                className="rounded-2xl border border-white/10 bg-white/[0.03] p-6 hover:border-white/20 hover:bg-white/[0.05] transition-colors"
              >
                <div className="w-11 h-11 rounded-xl bg-primary/10 border border-primary/20 flex items-center justify-center mb-4">
                  <f.icon className="w-5 h-5 text-primary" />
                </div>
                <h3 className="font-semibold text-base mb-2">{f.title}</h3>
                <p className="text-sm text-muted-foreground leading-relaxed">{f.desc}</p>
              </motion.div>
            ))}
          </div>
        </div>
      </section>

      {/* ── Interactive Demo placeholder ──────────────────────────────────────── */}
      <section className="py-16 sm:py-20 lg:py-24 px-4 sm:px-6 border-t border-white/5">
        <div className="max-w-3xl mx-auto text-center">
          <motion.div
            initial={{ opacity: 0, y: 20 }}
            whileInView={{ opacity: 1, y: 0 }}
            viewport={{ once: true }}
            transition={{ duration: 0.5 }}
          >
            <p className="text-primary font-medium text-sm tracking-wide uppercase mb-3">Live demo</p>
            <h2 className="text-2xl sm:text-3xl font-semibold tracking-tight mb-4">See it in action</h2>
            <p className="text-muted-foreground text-sm sm:text-base mb-8">A grounded answer with a cited source, just like your customers will get.</p>
          </motion.div>

          {/* Mock widget conversation */}
          <motion.div
            initial={{ opacity: 0, y: 16 }}
            whileInView={{ opacity: 1, y: 0 }}
            viewport={{ once: true }}
            transition={{ duration: 0.45, delay: 0.1 }}
            className="rounded-2xl border border-white/10 bg-white/[0.03] p-6 text-left space-y-4 max-w-md mx-auto"
          >
            <div className="flex items-center gap-2 mb-2">
              <div className="w-8 h-8 rounded-full bg-primary/20 flex items-center justify-center">
                <MessageSquare className="w-4 h-4 text-primary" />
              </div>
              <span className="text-sm font-medium">Support Bot</span>
              <span className="ml-auto text-xs text-green-500 font-medium">● Online</span>
            </div>
            <div className="space-y-3">
              <div className="ml-auto max-w-[80%] bg-primary/15 border border-primary/20 rounded-2xl rounded-tr-sm px-3 py-2 text-sm text-right">
                What is your return policy?
              </div>
              <div className="max-w-[85%] bg-white/5 border border-white/10 rounded-2xl rounded-tl-sm px-3 py-2 text-sm text-muted-foreground">
                We accept returns within 30 days of delivery. Items must be unused and in original packaging. Refunds are processed within 5 to 7 business days.
                <p className="text-xs text-muted-foreground/60 mt-1 font-mono">Source: returns-policy.pdf</p>
              </div>
            </div>
            <p className="text-xs text-center text-muted-foreground/50 pt-2 border-t border-white/5">
              Sign up to create your own bot
            </p>
          </motion.div>

          <div className="mt-6">
            <Link href="/signup">
              <Button className="rounded-full px-8 h-11 group">
                Build your bot
                <ArrowRight className="w-4 h-4 ml-2 group-hover:translate-x-0.5 transition-transform" />
              </Button>
            </Link>
          </div>
        </div>
      </section>

      {/* ── Pricing Preview ───────────────────────────────────────────────────── */}
      <section id="pricing" className="py-16 sm:py-20 lg:py-28 px-4 sm:px-6 border-t border-white/5 bg-white/[0.02] scroll-mt-20">
        <div className="max-w-5xl mx-auto">
          <motion.div
            initial={{ opacity: 0, y: 20 }}
            whileInView={{ opacity: 1, y: 0 }}
            viewport={{ once: true }}
            transition={{ duration: 0.5 }}
            className="text-center mb-12"
          >
            <p className="text-primary font-medium text-sm tracking-wide uppercase mb-3">Pricing</p>
            <h2 className="text-2xl sm:text-3xl lg:text-4xl font-semibold tracking-tight mb-4">
              Simple monthly pricing in rupees
            </h2>
            <p className="text-muted-foreground text-sm sm:text-base">Start free, then pick a monthly plan that refreshes your quota every month.</p>
          </motion.div>

          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-5">
            {PLANS.map((plan, i) => {
              const real = apiPlans.find((p) => p.id === plan.id);
              const price = real?.price_display ?? plan.price;
              const discPct = real?.discount_percent ?? 0;
              const origDisplay = real?.original_price_display;
              const discLabel = real?.discount_label;
              const langFeat = ["standard", "pro", "business"].includes(plan.id)
                ? "Any language supported"
                : "Supported language: English";
              const features = real
                ? [
                    `${real.queries_included.toLocaleString()} queries${plan.id === "free" ? " to get going" : " / month"}`,
                    `${real.document_limit.toLocaleString()} documents`,
                    `${real.project_limit.toLocaleString()} project${real.project_limit === 1 ? "" : "s"}`,
                    langFeat,
                    ...plan.features.slice(3),
                  ]
                : [...plan.features, langFeat];
              return (
              <motion.div
                key={plan.id}
                initial={{ opacity: 0, y: 16 }}
                whileInView={{ opacity: 1, y: 0 }}
                viewport={{ once: true }}
                transition={{ duration: 0.4, delay: i * 0.08 }}
                className={`rounded-2xl border p-6 flex flex-col gap-5 ${
                  plan.highlight
                    ? "border-primary/40 bg-primary/5 ring-1 ring-primary/20"
                    : "border-white/10 bg-white/[0.03]"
                }`}
              >
                {plan.highlight && (
                  <span className="self-start text-xs font-semibold px-2.5 py-1 rounded-full bg-primary/20 text-primary border border-primary/30">
                    Most popular
                  </span>
                )}
                <div>
                  <h3 className="text-lg font-semibold mb-1">{plan.name}</h3>
                  {discPct > 0 && origDisplay && (
                    <div className="flex items-center gap-2 mb-0.5">
                      <span className="text-sm line-through text-muted-foreground">{origDisplay}</span>
                      <span className="text-[11px] font-semibold px-1.5 py-0.5 rounded bg-emerald-500/15 text-emerald-400">
                        {discLabel || `${discPct}% off`}
                      </span>
                    </div>
                  )}
                  <p className="text-3xl font-bold">
                    {price}
                    <span className="text-sm font-normal text-muted-foreground ml-1">{plan.period}</span>
                  </p>
                </div>
                <ul className="space-y-2 flex-1">
                  {features.map((f, j) => (
                    <li key={j} className="flex items-center gap-2 text-sm text-muted-foreground">
                      <CheckCircle2 className="w-4 h-4 text-primary shrink-0" />
                      {f}
                    </li>
                  ))}
                </ul>
                {plan.id === "free" ? (
                  <Link href="/signup">
                    <Button className="w-full rounded-full" variant="outline">
                      Get started free
                    </Button>
                  </Link>
                ) : (
                  <Link href="/pricing">
                    <Button
                      className="w-full rounded-full"
                      variant={plan.highlight ? "default" : "outline"}
                    >
                      Subscribe
                    </Button>
                  </Link>
                )}
              </motion.div>
              );
            })}
          </div>

          <p className="text-center text-sm text-muted-foreground mt-8">
            Quota resets every renewal. Need <span className="text-foreground font-medium">unlimited queries</span>? We&apos;ve got you covered.{" "}
            <Link href="/pricing" className="text-primary hover:underline">
              See all 6 plans
            </Link>
          </p>
        </div>
      </section>

      {/* ── FAQ ───────────────────────────────────────────────────────────────── */}
      <section className="py-16 sm:py-20 lg:py-24 px-4 sm:px-6 border-t border-white/5">
        <div className="max-w-3xl mx-auto">
          <h2 className="text-2xl sm:text-3xl font-semibold mb-8 text-center tracking-tight">Frequently asked questions</h2>
          <Accordion type="single" collapsible className="w-full space-y-1">
            <AccordionItem value="q1" className="border border-white/10 rounded-lg px-4 overflow-hidden">
              <AccordionTrigger className="hover:no-underline hover:text-primary transition-colors py-4 text-left text-sm sm:text-base">What is the difference between the FAQ bot and the agentic bot?</AccordionTrigger>
              <AccordionContent className="text-muted-foreground text-sm sm:text-base pb-4">
                The FAQ bot answers questions using only your uploaded knowledge, which is perfect for support and documentation. The agentic bot does all of that and can also take action, such as booking a meeting, raising a ticket, or calling your own API. You can switch a project between the two at any time.
              </AccordionContent>
            </AccordionItem>
            <AccordionItem value="q2" className="border border-white/10 rounded-lg px-4 overflow-hidden">
              <AccordionTrigger className="hover:no-underline hover:text-primary transition-colors py-4 text-left text-sm sm:text-base">What file formats are supported?</AccordionTrigger>
              <AccordionContent className="text-muted-foreground text-sm sm:text-base pb-4">
                PDF, DOCX, CSV, TXT, HTML, Excel, Markdown, and JSON. Each file can be up to 50 MB, and you can upload many files to build one knowledge base.
              </AccordionContent>
            </AccordionItem>
            <AccordionItem value="q3" className="border border-white/10 rounded-lg px-4 overflow-hidden">
              <AccordionTrigger className="hover:no-underline hover:text-primary transition-colors py-4 text-left text-sm sm:text-base">Will the bot make up answers?</AccordionTrigger>
              <AccordionContent className="text-muted-foreground text-sm sm:text-base pb-4">
                No. Turn on Strict Mode and the bot only answers from your uploaded documents. If a question is not covered, it shows a custom fallback message that you define.
              </AccordionContent>
            </AccordionItem>
            <AccordionItem value="q4" className="border border-white/10 rounded-lg px-4 overflow-hidden">
              <AccordionTrigger className="hover:no-underline hover:text-primary transition-colors py-4 text-left text-sm sm:text-base">How do I add the bot to my website?</AccordionTrigger>
              <AccordionContent className="text-muted-foreground text-sm sm:text-base pb-4">
                Copy one &lt;script&gt; tag from your dashboard and paste it before the &lt;/body&gt; tag. The chat widget then appears on every page that loads the script.
              </AccordionContent>
            </AccordionItem>
            <AccordionItem value="q5" className="border border-white/10 rounded-lg px-4 overflow-hidden">
              <AccordionTrigger className="hover:no-underline hover:text-primary transition-colors py-4 text-left text-sm sm:text-base">How does pricing work?</AccordionTrigger>
              <AccordionContent className="text-muted-foreground text-sm sm:text-base pb-4">
                Start free with 25 queries and no credit card. Paid plans are monthly subscriptions in rupees, and your query quota refreshes at every renewal. Pay by UPI, card, netbanking, or wallet through Razorpay.
              </AccordionContent>
            </AccordionItem>
          </Accordion>
        </div>
      </section>

      {/* ── Footer CTA ────────────────────────────────────────────────────────── */}
      <section className="py-20 sm:py-24 lg:py-32 px-4 sm:px-6 text-center relative border-t border-white/5">
        <div className="absolute inset-0 bg-primary/5 blur-3xl -z-10" />
        <div className="max-w-2xl mx-auto">
          <h2 className="text-2xl sm:text-3xl lg:text-4xl font-semibold mb-4 sm:mb-6 tracking-tight">
            Ready to deploy an AI bot that acts?
          </h2>
          <p className="text-muted-foreground text-sm sm:text-base mb-8">
            Start free, no credit card required, and go live in minutes.
          </p>
          <div className="flex flex-col sm:flex-row gap-3 justify-center">
            <Link href="/signup">
              <Button size="lg" className="rounded-full px-8 h-12 text-base shadow-lg shadow-primary/20 hover:shadow-xl hover:shadow-primary/25 transition-shadow group">
                Get Started Free
                <ArrowRight className="w-4 h-4 ml-2 group-hover:translate-x-0.5 transition-transform" />
              </Button>
            </Link>
            <Link href="/pricing">
              <Button size="lg" variant="outline" className="rounded-full px-8 h-12 text-base bg-transparent border-white/10 hover:bg-white/5">
                View Pricing
              </Button>
            </Link>
          </div>
        </div>
      </section>

      {/* ── Footer ────────────────────────────────────────────────────────────── */}
      <footer className="border-t border-white/5 py-8 px-4 sm:px-6">
        <div className="max-w-7xl mx-auto flex flex-col sm:flex-row items-center justify-between gap-4 text-sm text-muted-foreground">
          <div className="flex items-center gap-2">
            <img src="/favicon.svg" alt="BotPlexus" className="w-6 h-6 rounded" />
            <span className="font-medium text-foreground">BotPlexus</span>
            <span className="hidden sm:inline text-muted-foreground/70">AI bots that answer and act</span>
          </div>
          <nav className="flex flex-wrap items-center gap-4 sm:gap-6 justify-center">
            <Link href="/pricing" className="hover:text-foreground transition-colors">Pricing</Link>
            <a href="#bot-types" className="hover:text-foreground transition-colors">Product</a>
            <Link href="/login" className="hover:text-foreground transition-colors">Login</Link>
            <Link href="/signup" className="hover:text-foreground transition-colors">Sign Up</Link>
            <a
              href="https://instagram.com/botplexus"
              target="_blank"
              rel="noopener noreferrer"
              aria-label="BotPlexus on Instagram"
              className="hover:text-foreground transition-colors"
            >
              <Instagram className="w-5 h-5" />
            </a>
          </nav>
          <p className="text-xs">© {new Date().getFullYear()} BotPlexus. All rights reserved.</p>
        </div>
      </footer>

    </div>
  );
}
