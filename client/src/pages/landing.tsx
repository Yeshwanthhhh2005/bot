import { motion } from "framer-motion";
import { Link } from "wouter";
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
    desc: "Set your bot's personality, appearance, tone, and behavior.",
  },
  {
    icon: Code,
    step: "3",
    title: "Embed",
    desc: "Copy one line of code and paste it on your website. Done.",
  },
];

// ── Feature cards ────────────────────────────────────────────────────────────
const FEATURES = [
  {
    icon: Zap,
    title: "Agent Actions",
    desc: "The bot doesn't just answer — it acts. Trigger Zendesk tickets, HubSpot contacts, Calendly bookings, and custom webhooks mid-conversation.",
  },
  {
    icon: Globe,
    title: "Omnichannel",
    desc: "Deploy to your website widget, Slack workspace, and WhatsApp Business number — all from one project.",
  },
  {
    icon: RefreshCw,
    title: "Self-Improving",
    desc: "BotBlend analyses unanswered questions and drafts FAQ entries for you to review and publish with one click.",
  },
  {
    icon: Users,
    title: "Cross-Channel Memory",
    desc: "Unified contact profiles link conversations across channels. Know when a Slack user is the same person who chatted on your website.",
  },
  {
    icon: Brain,
    title: "Team Collaboration",
    desc: "Invite teammates with role-based permissions. Manage documents, review leads, and monitor analytics together.",
  },
  {
    icon: Terminal,
    title: "Developer-First",
    desc: "Official JS and Python SDKs, REST API, webhooks, and environment separation (dev / staging / production) built in.",
  },
];

// ── Pricing tiers preview ─────────────────────────────────────────────────────
const PLANS = [
  {
    id: "free",
    name: "Free",
    price: "$0",
    period: "forever",
    highlight: false,
    features: ["500 queries / month", "3 documents", "1 project", "Embeddable widget", "Basic analytics"],
  },
  {
    id: "growth",
    name: "Growth",
    price: "$29",
    period: "/ month",
    highlight: false,
    features: ["10,000 queries / month", "100 documents", "5 projects", "API access", "Email support"],
  },
  {
    id: "pro",
    name: "Pro",
    price: "$59",
    period: "/ month",
    highlight: true,
    features: ["50,000 queries / month", "500 documents", "20 projects", "Remove branding", "Priority support"],
  },
  {
    id: "enterprise",
    name: "Enterprise",
    price: "Custom",
    period: "",
    highlight: false,
    features: ["Unlimited queries", "Unlimited documents", "Unlimited projects", "SLA + SSO", "Dedicated support"],
  },
];

export default function Landing() {
  return (
    <div className="min-h-screen bg-background text-foreground overflow-x-hidden selection:bg-primary/20">

      {/* ── Navigation ───────────────────────────────────────────────────────── */}
      <nav className="fixed top-0 left-0 right-0 z-50 glass border-b border-white/5">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 h-14 sm:h-16 flex items-center justify-between gap-4">
          <Link href="/" className="flex items-center gap-2 min-w-0">
            <img src="/favicon.svg" alt="BotBlend" className="w-8 h-8 sm:w-9 sm:h-9 rounded-lg shrink-0" />
            <span className="font-semibold text-base sm:text-lg tracking-tight truncate">BotBlend</span>
          </Link>
          <div className="flex items-center gap-1 sm:gap-2 shrink-0">
            <ThemeToggle />
            <Link href="/pricing">
              <Button variant="ghost" size="sm" className="hidden sm:inline-flex rounded-full h-9 px-4">Pricing</Button>
            </Link>
            {/* Mobile: a single primary "Sign In" replaces "Get Started Free"
                so there's only one CTA in the cramped top-right cluster.
                Desktop: the original ghost "Sign In" + primary "Get Started
                Free" pair stays unchanged. */}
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
            <span className="text-xs sm:text-sm font-medium">Agentic AI. Ready in minutes.</span>
          </motion.div>

          <motion.h1
            initial={{ opacity: 0, y: 22 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.55, delay: 0.1 }}
            className="text-3xl sm:text-5xl md:text-6xl lg:text-7xl font-semibold tracking-tighter leading-[1.08]"
          >
            The AI agent that doesn't just answer —{" "}
            <span className="text-primary">it acts.</span>
          </motion.h1>

          <motion.p
            initial={{ opacity: 0, y: 22 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.55, delay: 0.2 }}
            className="text-base sm:text-lg text-muted-foreground max-w-2xl leading-relaxed"
          >
            Upload your docs. Connect your tools. Deploy across every channel. BotBlend turns your knowledge base into an AI agent that answers, books, escalates, and learns — automatically.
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
            <h2 className="text-2xl sm:text-3xl lg:text-4xl font-semibold tracking-tight">From zero to live chatbot in 3 steps</h2>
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
              Not just a chatbot. An AI agent.
            </h2>
            <p className="text-muted-foreground text-sm sm:text-base max-w-2xl mx-auto leading-relaxed">
              From knowledge ingestion to cross-channel deployment — every capability you need, out of the box.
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
            <h2 className="text-2xl sm:text-3xl font-semibold tracking-tight mb-4">Try it yourself</h2>
            <p className="text-muted-foreground text-sm sm:text-base mb-8">Ask a question below — powered by a real BotBlend project.</p>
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
                What's your return policy?
              </div>
              <div className="max-w-[85%] bg-white/5 border border-white/10 rounded-2xl rounded-tl-sm px-3 py-2 text-sm text-muted-foreground">
                We accept returns within 30 days of delivery. Items must be unused and in original packaging. Refunds are processed within 5–7 business days.
                <p className="text-xs text-muted-foreground/60 mt-1 font-mono">Source: returns-policy.pdf</p>
              </div>
            </div>
            <p className="text-xs text-center text-muted-foreground/50 pt-2 border-t border-white/5">
              Sign up to create your own chatbot
            </p>
          </motion.div>

          <div className="mt-6">
            <Link href="/signup">
              <Button className="rounded-full px-8 h-11 group">
                Build your chatbot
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
              Simple, transparent pricing
            </h2>
            <p className="text-muted-foreground text-sm sm:text-base">Start free. Upgrade when you're ready.</p>
          </motion.div>

          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-5">
            {PLANS.map((plan, i) => (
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
                  <p className="text-3xl font-bold">
                    {plan.price}
                    <span className="text-sm font-normal text-muted-foreground ml-1">{plan.period}</span>
                  </p>
                </div>
                <ul className="space-y-2 flex-1">
                  {plan.features.map((f, j) => (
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
                ) : plan.id === "enterprise" ? (
                  <a href="mailto:sales@botgpt.com">
                    <Button className="w-full rounded-full" variant="outline">
                      Contact sales
                    </Button>
                  </a>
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
            ))}
          </div>

          <p className="text-center text-sm text-muted-foreground mt-8">
            No free trials. No hidden fees. Cancel anytime.{" "}
            <Link href="/pricing" className="text-primary hover:underline">
              See all 7 plans →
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
              <AccordionTrigger className="hover:no-underline hover:text-primary transition-colors py-4 text-left text-sm sm:text-base">What file formats are supported?</AccordionTrigger>
              <AccordionContent className="text-muted-foreground text-sm sm:text-base pb-4">
                PDF, DOCX, CSV, TXT, HTML, Excel, Markdown, and JSON. Each file can be up to 50 MB. Upload multiple files to build one knowledge base.
              </AccordionContent>
            </AccordionItem>
            <AccordionItem value="q2" className="border border-white/10 rounded-lg px-4 overflow-hidden">
              <AccordionTrigger className="hover:no-underline hover:text-primary transition-colors py-4 text-left text-sm sm:text-base">Will the bot make up answers?</AccordionTrigger>
              <AccordionContent className="text-muted-foreground text-sm sm:text-base pb-4">
                No. Enable Strict Mode and the bot will only answer from your uploaded documents. If a question isn't covered, it shows a custom fallback message you define.
              </AccordionContent>
            </AccordionItem>
            <AccordionItem value="q3" className="border border-white/10 rounded-lg px-4 overflow-hidden">
              <AccordionTrigger className="hover:no-underline hover:text-primary transition-colors py-4 text-left text-sm sm:text-base">How do I add the chatbot to my website?</AccordionTrigger>
              <AccordionContent className="text-muted-foreground text-sm sm:text-base pb-4">
                Copy one &lt;script&gt; tag from your dashboard and paste it before the &lt;/body&gt; tag. The chat widget appears on every page that loads the script.
              </AccordionContent>
            </AccordionItem>
            <AccordionItem value="q4" className="border border-white/10 rounded-lg px-4 overflow-hidden">
              <AccordionTrigger className="hover:no-underline hover:text-primary transition-colors py-4 text-left text-sm sm:text-base">How quickly is the bot ready after upload?</AccordionTrigger>
              <AccordionContent className="text-muted-foreground text-sm sm:text-base pb-4">
                Usually within a minute. Once processing finishes, your bot is live. Add or update documents at any time.
              </AccordionContent>
            </AccordionItem>
            <AccordionItem value="q5" className="border border-white/10 rounded-lg px-4 overflow-hidden">
              <AccordionTrigger className="hover:no-underline hover:text-primary transition-colors py-4 text-left text-sm sm:text-base">Is there a free plan?</AccordionTrigger>
              <AccordionContent className="text-muted-foreground text-sm sm:text-base pb-4">
                Yes. Start for free with 500 queries/month and 5 documents. No credit card required. Upgrade when you need more.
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
            Ready to deploy an AI agent that acts?
          </h2>
          <p className="text-muted-foreground text-sm sm:text-base mb-8">
            Start free. No credit card required. Live in minutes.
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
            <img src="/favicon.svg" alt="BotBlend" className="w-6 h-6 rounded" />
            <span className="font-medium text-foreground">BotBlend</span>
            <span className="hidden sm:inline">— Built with FastAPI, React, and OpenAI</span>
          </div>
          <nav className="flex flex-wrap items-center gap-4 sm:gap-6 justify-center">
            <Link href="/pricing" className="hover:text-foreground transition-colors">Pricing</Link>
            <a href="#" className="hover:text-foreground transition-colors">Docs</a>
            <Link href="/login" className="hover:text-foreground transition-colors">Login</Link>
            <Link href="/signup" className="hover:text-foreground transition-colors">Sign Up</Link>
          </nav>
          <p className="text-xs">© {new Date().getFullYear()} BotBlend. All rights reserved.</p>
        </div>
      </footer>

    </div>
  );
}
