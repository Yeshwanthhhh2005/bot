import { motion } from "framer-motion";
import { Link } from "wouter";
import { 
  Bot, 
  Sparkles, 
  UploadCloud, 
  Code, 
  BarChart, 
  Zap,
  ArrowRight,
  ChevronRight,
  CheckCircle2,
  MessageSquare,
  Palette,
  Rocket,
  Headset,
  ShoppingCart,
  Users,
  BookOpen,
  LayoutDashboard,
  Layers
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { ThemeToggle } from "@/components/theme-toggle";
import { Accordion, AccordionContent, AccordionItem, AccordionTrigger } from "@/components/ui/accordion";

export default function Landing() {
  return (
    <div className="min-h-screen bg-background text-foreground overflow-x-hidden selection:bg-primary/20">
      {/* Navigation */}
      <nav className="fixed top-0 left-0 right-0 z-50 glass border-b border-white/5">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 h-14 sm:h-16 flex items-center justify-between gap-4">
          <Link href="/" className="flex items-center gap-2 min-w-0">
            <div className="w-8 h-8 sm:w-9 sm:h-9 rounded-lg bg-primary flex items-center justify-center shrink-0">
              <Bot className="w-4 h-4 sm:w-5 sm:h-5 text-primary-foreground" />
            </div>
            <span className="font-semibold text-base sm:text-lg tracking-tight truncate">botGPT</span>
          </Link>
          <div className="flex items-center gap-1 sm:gap-2 shrink-0">
            <ThemeToggle />
            <Link href="/pricing">
              <Button variant="ghost" size="sm" className="hidden sm:inline-flex rounded-full h-9 px-4">Pricing</Button>
            </Link>
            <Link href="/login">
              <Button variant="ghost" size="sm" className="hidden sm:inline-flex rounded-full h-9 px-4">Sign In</Button>
            </Link>
            <Link href="/signup">
              <Button className="rounded-full h-9 sm:h-10 px-4 sm:px-6 text-sm sm:text-base min-w-[100px] sm:min-w-0">Get Started</Button>
            </Link>
          </div>
        </div>
      </nav>

      {/* Hero Section */}
      <section className="relative pt-24 sm:pt-28 md:pt-32 lg:pt-40 xl:pt-48 pb-16 sm:pb-20 lg:pb-28 xl:pb-32 px-4 sm:px-6 max-w-7xl mx-auto">
        <div className="absolute inset-0 -z-10 overflow-hidden">
          <div className="absolute top-1/4 left-1/2 -translate-x-1/2 w-[min(800px,100vw)] h-[300px] sm:h-[400px] bg-primary/20 blur-[100px] sm:blur-[120px] rounded-full opacity-40 sm:opacity-50" />
        </div>
        
        <div className="grid lg:grid-cols-2 gap-10 lg:gap-12 xl:gap-16 items-center">
          <motion.div 
            initial={{ opacity: 0, y: 24 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.5, ease: [0.25, 0.46, 0.45, 0.94] }}
            className="flex flex-col gap-4 sm:gap-6 text-center lg:text-left"
          >
            <div className="inline-flex items-center gap-2 px-3 py-1.5 rounded-full border border-white/10 bg-white/5 w-fit mx-auto lg:mx-0">
              <Sparkles className="w-3.5 h-3.5 sm:w-4 sm:h-4 text-primary shrink-0" />
              <span className="text-xs sm:text-sm font-medium">Your AI, your way</span>
            </div>
            <h1 className="text-3xl sm:text-4xl md:text-5xl lg:text-6xl xl:text-7xl font-semibold tracking-tighter leading-[1.08] sm:leading-[1.1]">
              Train and customise your chatbot{" "}
              <br className="hidden sm:block" />
              <span className="text-muted-foreground block sm:inline mt-1 sm:mt-0">the way you want.</span>
            </h1>
            <p className="text-base sm:text-lg text-muted-foreground max-w-xl mx-auto lg:mx-0 leading-relaxed">
              botGPT lets you build an AI chatbot from your own content—documents, FAQs, or knowledge base. Train it on what you know, customise its look and behaviour, then embed it on your site or app. No coding required.
            </p>
            <div className="flex flex-col sm:flex-row gap-3 sm:gap-4 pt-2 sm:pt-4 justify-center lg:justify-start">
              <Link href="/pricing" className="w-full sm:w-auto">
                <Button size="lg" className="rounded-full px-6 sm:px-8 h-11 sm:h-12 text-sm sm:text-base w-full group">
                  View Pricing
                  <ArrowRight className="w-4 h-4 ml-2 group-hover:translate-x-0.5 transition-transform duration-200" />
                </Button>
              </Link>
              <Button size="lg" variant="outline" asChild className="rounded-full px-6 sm:px-8 h-11 sm:h-12 text-sm sm:text-base w-full sm:w-auto bg-transparent border-white/10 hover:bg-white/5 hover:border-white/20 transition-colors">
                <a href="#features">View Features</a>
              </Button>
            </div>
          </motion.div>

          {/* Animated Hero Visual */}
          <motion.div 
            initial={{ opacity: 0, scale: 0.96 }}
            animate={{ opacity: 1, scale: 1 }}
            transition={{ duration: 0.6, delay: 0.15, ease: [0.25, 0.46, 0.45, 0.94] }}
            className="relative order-first lg:order-none flex justify-center"
          >
            <div className="absolute inset-0 bg-gradient-to-tr from-primary/10 to-transparent blur-2xl sm:blur-3xl -z-10 rounded-full scale-90 sm:scale-100" />
            <div className="glass-card rounded-xl sm:rounded-2xl p-4 sm:p-6 border border-white/10 shadow-xl sm:shadow-2xl relative overflow-hidden w-full max-w-[340px] sm:max-w-[380px] mx-auto">
              <div className="absolute top-0 left-0 right-0 h-0.5 sm:h-1 bg-gradient-to-r from-transparent via-primary to-transparent opacity-50" />
              
              <div className="flex items-center gap-3 border-b border-white/5 pb-3 sm:pb-4 mb-3 sm:mb-4">
                <div className="w-9 h-9 sm:w-10 sm:h-10 rounded-full bg-primary/20 flex items-center justify-center border border-primary/30 shrink-0">
                  <Bot className="w-4 h-4 sm:w-5 sm:h-5 text-primary" />
                </div>
                <div className="min-w-0">
                  <h3 className="font-medium text-xs sm:text-sm truncate">botGPT Assistant</h3>
                  <div className="flex items-center gap-1.5">
                    <span className="w-1.5 h-1.5 sm:w-2 sm:h-2 rounded-full bg-green-500 animate-pulse shrink-0" />
                    <span className="text-[10px] sm:text-xs text-muted-foreground">Online</span>
                  </div>
                </div>
              </div>

              <div className="space-y-3 sm:space-y-4 font-mono text-xs sm:text-sm">
                <motion.div 
                  initial={{ opacity: 0, x: 16 }}
                  animate={{ opacity: 1, x: 0 }}
                  transition={{ delay: 0.7, duration: 0.3 }}
                  className="bg-white/5 p-2.5 sm:p-3 rounded-xl sm:rounded-2xl rounded-tr-sm w-[85%] ml-auto border border-white/5"
                >
                  How do I reset my password?
                </motion.div>
                <motion.div 
                  initial={{ opacity: 0, x: -16 }}
                  animate={{ opacity: 1, x: 0 }}
                  transition={{ delay: 1.2, duration: 0.3 }}
                  className="bg-primary/10 p-2.5 sm:p-3 rounded-xl sm:rounded-2xl rounded-tl-sm w-[90%] border border-primary/20"
                >
                  To reset your password, go to settings &gt; security and click &quot;Reset Password&quot;. We&apos;ll send a secure link to your email.
                </motion.div>
              </div>
            </div>
          </motion.div>
        </div>
      </section>

      {/* Features Section — Use cases & chatbot types */}
      <section id="features" className="py-16 sm:py-20 lg:py-28 px-4 sm:px-6 relative border-t border-white/5 bg-white/[0.02] overflow-hidden scroll-mt-20">
        <div className="max-w-7xl mx-auto relative">
          <motion.div
            initial={{ opacity: 0, y: 20 }}
            whileInView={{ opacity: 1, y: 0 }}
            viewport={{ once: true }}
            transition={{ duration: 0.5 }}
            className="text-center mb-14 sm:mb-16 lg:mb-20"
          >
            <p className="text-primary font-medium text-sm sm:text-base tracking-wide uppercase mb-3">Features</p>
            <h2 className="text-2xl sm:text-3xl lg:text-4xl font-semibold mb-4 sm:mb-5 tracking-tight max-w-3xl mx-auto">
              One platform. Every kind of chatbot.
            </h2>
            <p className="text-muted-foreground text-sm sm:text-base lg:text-lg max-w-2xl mx-auto leading-relaxed">
              From customer support to internal knowledge, sales to FAQs—train one bot or many. Each use case stays on-brand, on your site, and under your control.
            </p>
          </motion.div>

          <div className="space-y-12 sm:space-y-16 lg:space-y-20">
            {[
              {
                icon: Headset,
                title: "Customer support & help desk",
                tagline: "Answer tickets before they’re opened.",
                desc: "Let your knowledge base and policies power 24/7 support. Reduce wait times and free your team for complex issues.",
                points: ["Instant answers from docs, FAQs, and policies", "Consistent tone and escalation paths", "Embed on help centers, portals, or in-app"],
                align: "left",
                preview: { type: "chat", user: "My order #8821 hasn't shipped yet", bot: "I found your order—it's scheduled to ship tomorrow. You'll get tracking by email. Need anything else?" },
              },
              {
                icon: ShoppingCart,
                title: "Sales & lead qualification",
                tagline: "Engage visitors and qualify leads in real time.",
                desc: "Guide prospects through products and pricing, capture intent, and hand off warm leads to your team.",
                points: ["Product and pricing FAQs on autopilot", "Lead capture and routing", "Works on landing pages and checkout flows"],
                align: "right",
                preview: { type: "chat-cta", user: "What's included in the Pro plan?", bot: "Pro includes 10K queries/mo, API access, and priority support.", cta: "Request a demo" },
              },
              {
                icon: Users,
                title: "Internal knowledge & HR",
                tagline: "One place for policies, onboarding, and how-tos.",
                desc: "Give employees a single place to ask about benefits, IT, or processes—without digging through wikis or tickets.",
                points: ["Secure, internal-only bots", "Onboarding and policy Q&A", "Reduces repeat questions to HR and IT"],
                align: "left",
                preview: { type: "qa", question: "How do I submit PTO?", answer: "Workday → Time → Time Off → Request. Approvals go to your manager." },
              },
              {
                icon: BookOpen,
                title: "FAQ & document Q&A",
                tagline: "Turn any document into a conversational search.",
                desc: "Upload PDFs, docs, or spreadsheets. Users ask in plain language and get precise answers with source references.",
                points: ["PDF, DOCX, CSV, and more", "Strictly document-based answers", "Ideal for manuals, specs, and compliance"],
                align: "right",
                preview: { type: "cited", question: "What's the return window?", answer: "Returns are accepted within 30 days of delivery.", source: "Policy doc §3.2" },
              },
              {
                icon: LayoutDashboard,
                title: "Product & onboarding assistant",
                tagline: "Guide users from signup to success.",
                desc: "In-app or on-site assistants that explain features, suggest next steps, and cut time-to-value.",
                points: ["Feature and workflow guidance", "Customizable by product or segment", "Embed in app, docs, or community"],
                align: "left",
                preview: { type: "steps", steps: ["Go to Settings → Team", "Click Invite members", "Add up to 5 on Free plan"] },
              },
              {
                icon: Layers,
                title: "And more",
                tagline: "Your use case, your rules.",
                desc: "Custom flows, integrations, and APIs let you build exactly the experience you need—support, sales, education, or something new.",
                points: ["Flexible training and customization", "API and embed options", "Scale from one bot to many"],
                align: "right",
                preview: { type: "badges", labels: ["REST API", "Webhooks", "Custom flows", "Zapier", "Slack"] },
              },
            ].map((feature, i) => (
              <motion.article
                key={i}
                initial={{ opacity: 0, y: 24 }}
                whileInView={{ opacity: 1, y: 0 }}
                viewport={{ once: true, margin: "-50px" }}
                transition={{ duration: 0.45, delay: 0.05 }}
                className="grid lg:grid-cols-2 gap-8 lg:gap-12 xl:gap-16 items-center"
              >
                <div className={feature.align === "right" ? "lg:order-2" : ""}>
                  <div className="inline-flex items-center justify-center w-12 h-12 sm:w-14 sm:h-14 rounded-2xl bg-white/5 border border-white/10 mb-4 sm:mb-5">
                    <feature.icon className="w-6 h-6 sm:w-7 sm:h-7 text-primary" />
                  </div>
                  <h3 className="text-xl sm:text-2xl font-semibold tracking-tight mb-2 sm:mb-3">
                    {feature.title}
                  </h3>
                  <p className="text-primary/90 text-sm sm:text-base font-medium mb-3 sm:mb-4">
                    {feature.tagline}
                  </p>
                  <p className="text-muted-foreground text-sm sm:text-base leading-relaxed mb-4 sm:mb-5 max-w-xl">
                    {feature.desc}
                  </p>
                  <ul className="space-y-2 sm:space-y-2.5">
                    {feature.points.map((point, j) => (
                      <li key={j} className="flex items-start gap-2.5 text-sm sm:text-base text-muted-foreground">
                        <CheckCircle2 className="w-4 h-4 sm:w-5 sm:h-5 text-primary shrink-0 mt-0.5" />
                        <span>{point}</span>
                      </li>
                    ))}
                  </ul>
                </div>
                <div className={`relative min-h-[200px] sm:min-h-[240px] rounded-2xl border border-white/10 bg-white/[0.02] flex items-center justify-center ${feature.align === "right" ? "lg:order-1" : ""}`}>
                  <div className="absolute inset-0 rounded-2xl bg-gradient-to-br from-primary/5 to-transparent pointer-events-none" />
                  <div className="relative w-full p-4 sm:p-6 flex flex-col justify-center min-h-[200px] sm:min-h-[240px]">
                    {feature.preview.type === "chat" && (
                      <div className="space-y-3">
                        <div className="ml-auto max-w-[85%] bg-white/5 border border-white/10 rounded-2xl rounded-tr-sm px-3 py-2 text-xs sm:text-sm text-right">{feature.preview.user}</div>
                        <div className="max-w-[90%] bg-primary/10 border border-primary/20 rounded-2xl rounded-tl-sm px-3 py-2 text-xs sm:text-sm">{feature.preview.bot}</div>
                      </div>
                    )}
                    {feature.preview.type === "chat-cta" && (
                      <div className="space-y-3">
                        <div className="ml-auto max-w-[85%] bg-white/5 border border-white/10 rounded-2xl rounded-tr-sm px-3 py-2 text-xs sm:text-sm text-right">{feature.preview.user}</div>
                        <div className="max-w-[90%] space-y-2">
                          <div className="bg-primary/10 border border-primary/20 rounded-2xl rounded-tl-sm px-3 py-2 text-xs sm:text-sm">{feature.preview.bot}</div>
                          <button type="button" className="w-full py-1.5 rounded-lg bg-primary/20 text-primary text-xs sm:text-sm font-medium border border-primary/30">{feature.preview.cta}</button>
                        </div>
                      </div>
                    )}
                    {feature.preview.type === "qa" && (
                      <div className="space-y-2 text-left">
                        <p className="text-xs sm:text-sm text-muted-foreground font-medium">Q: {feature.preview.question}</p>
                        <p className="text-xs sm:text-sm text-foreground/90 pl-3 border-l-2 border-primary/30">{feature.preview.answer}</p>
                      </div>
                    )}
                    {feature.preview.type === "cited" && (
                      <div className="space-y-2 text-left">
                        <p className="text-xs sm:text-sm text-muted-foreground font-medium">Q: {feature.preview.question}</p>
                        <p className="text-xs sm:text-sm text-foreground/90">{feature.preview.answer}</p>
                        <p className="text-[10px] sm:text-xs text-muted-foreground/80 font-mono">Source: {feature.preview.source}</p>
                      </div>
                    )}
                    {feature.preview.type === "steps" && (
                      <ol className="space-y-2 text-left text-xs sm:text-sm text-foreground/90 list-decimal list-inside">
                        {(feature.preview.steps ?? []).map((step, k) => (
                          <li key={k}>{step}</li>
                        ))}
                      </ol>
                    )}
                    {feature.preview.type === "badges" && (
                      <div className="flex flex-wrap gap-2 justify-center">
                        {(feature.preview.labels ?? []).map((label, k) => (
                          <span key={k} className="px-2.5 py-1 rounded-lg bg-white/5 border border-white/10 text-xs sm:text-sm text-muted-foreground">{label}</span>
                        ))}
                      </div>
                    )}
                  </div>
                </div>
              </motion.article>
            ))}
          </div>

          <motion.div
            initial={{ opacity: 0, y: 16 }}
            whileInView={{ opacity: 1, y: 0 }}
            viewport={{ once: true }}
            className="text-center mt-14 sm:mt-16 lg:mt-20 pt-10 sm:pt-14 border-t border-white/5"
          >
            <p className="text-muted-foreground text-sm sm:text-base max-w-xl mx-auto mb-6">
              Join teams who use botGPT to cut support load, qualify more leads, and keep knowledge in one place.
            </p>
            <Button size="lg" asChild className="rounded-full px-6 sm:px-8 h-11 sm:h-12 text-sm sm:text-base group">
              <a href="#how-it-works">
                How to use?
                <ArrowRight className="w-4 h-4 ml-2 group-hover:translate-x-0.5 transition-transform" />
              </a>
            </Button>
          </motion.div>
        </div>
      </section>

      {/* How it Works */}
      <section id="how-it-works" className="py-16 sm:py-20 lg:py-24 px-4 sm:px-6 max-w-7xl mx-auto scroll-mt-20">
        <div className="text-center mb-10 sm:mb-16">
          <h2 className="text-2xl sm:text-3xl font-semibold mb-3 sm:mb-4 tracking-tight">From zero to live in 60 seconds</h2>
          <p className="text-muted-foreground text-sm sm:text-base max-w-xl mx-auto">Six simple steps to your own AI chatbot.</p>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 lg:grid-cols-6 gap-4 sm:gap-6 md:gap-8 lg:gap-4 xl:gap-6 relative">
          {[
            { icon: UploadCloud, title: "Upload Document", desc: "Quick, seamless, and requires zero technical knowledge." },
            { icon: Zap, title: "AI Trains Automatically", desc: "Quick, seamless, and requires zero technical knowledge." },
            { icon: Code, title: "Embed Anywhere", desc: "Drop a single line of JavaScript onto your website." },
            { icon: Palette, title: "Customize Widget", desc: "Match your brand with colors, welcome message, and launcher style." },
            { icon: Rocket, title: "Go Live", desc: "Publish with one click. Your chatbot is live on your site in seconds." },
            { icon: BarChart, title: "Query Analytics", desc: "Track usage, sentiment, and accuracy in real-time." },
          ].map((step, i) => (
            <motion.div 
              key={i} 
              initial={{ opacity: 0, y: 12 }}
              whileInView={{ opacity: 1, y: 0 }}
              viewport={{ once: true, margin: "-20px" }}
              transition={{ delay: i * 0.06, duration: 0.35 }}
              className="relative flex flex-col items-center sm:items-start text-center sm:text-left p-4 sm:p-0 md:p-4 lg:p-3 xl:p-4 rounded-xl md:rounded-2xl md:bg-white/[0.02] md:border md:border-white/5 lg:border-white/5 hover:border-white/10 transition-colors min-h-0"
            >
              {/* Horizontal connector: visible on lg (6-col), from center of icon to next */}
              {i !== 5 && (
                <div
                  className="hidden lg:block absolute top-6 xl:top-7 left-[calc(50%+1.5rem)] xl:left-[calc(50%+1.75rem)] right-0 h-[2px] min-w-[8px] xl:min-w-[12px] bg-white/30 pointer-events-none z-0 rounded-full"
                  style={{ boxShadow: "0 0 8px hsl(var(--primary) / 0.2)" }}
                  aria-hidden
                />
              )}
              {/* Vertical connector: only on mobile (1-col) where steps stack */}
              {i !== 5 && (
                <div
                  className="sm:hidden absolute top-10 left-1/2 -translate-x-1/2 w-[2px] h-8 bg-white/30 rounded-full pointer-events-none z-0"
                  style={{ boxShadow: "0 0 6px hsl(var(--primary) / 0.15)" }}
                  aria-hidden
                />
              )}
              <div className="w-10 h-10 sm:w-12 sm:h-12 md:w-14 md:h-14 lg:w-12 lg:h-12 xl:w-14 xl:h-14 rounded-xl sm:rounded-2xl bg-white/5 border border-white/10 flex items-center justify-center mb-2 sm:mb-3 md:mb-4 lg:mb-3 relative z-10 shadow-sm shrink-0">
                <step.icon className="w-5 h-5 sm:w-6 sm:h-6 md:w-7 md:h-7 lg:w-6 lg:h-6 xl:w-7 xl:h-7 text-primary" />
              </div>
              <h4 className="font-medium text-sm sm:text-base md:text-lg lg:text-sm xl:text-base mb-1 sm:mb-1.5 md:mb-2 lg:mb-1.5">{step.title}</h4>
              <p className="text-xs sm:text-sm md:text-sm lg:text-xs xl:text-xs text-muted-foreground leading-relaxed max-w-[260px] sm:max-w-none md:max-w-[220px] lg:max-w-none">{step.desc}</p>
            </motion.div>
          ))}
        </div>
      </section>

      {/* FAQ */}
      <section className="py-16 sm:py-20 lg:py-24 px-4 sm:px-6 border-t border-white/5">
        <div className="max-w-3xl mx-auto">
          <h2 className="text-2xl sm:text-3xl font-semibold mb-6 sm:mb-8 text-center tracking-tight">Frequently asked questions</h2>
          <Accordion type="single" collapsible className="w-full space-y-1">
            <AccordionItem value="item-1" className="border border-white/10 rounded-lg px-4 overflow-hidden">
              <AccordionTrigger className="hover:no-underline hover:text-primary transition-colors py-4 text-left text-sm sm:text-base">What file formats are supported?</AccordionTrigger>
              <AccordionContent className="text-muted-foreground text-sm sm:text-base pb-4">
                We support PDF, DOCX, CSV, and plain TXT files. Each file can be up to 50MB. You can upload multiple files to build one knowledge base.
              </AccordionContent>
            </AccordionItem>
            <AccordionItem value="item-2" className="border border-white/10 rounded-lg px-4 overflow-hidden">
              <AccordionTrigger className="hover:no-underline hover:text-primary transition-colors py-4 text-left text-sm sm:text-base">Can I customize the widget design?</AccordionTrigger>
              <AccordionContent className="text-muted-foreground text-sm sm:text-base pb-4">
                Yes. You can change the primary color, launcher icon, chat bubble style, and welcome message so the chatbot matches your brand.
              </AccordionContent>
            </AccordionItem>
            <AccordionItem value="item-3" className="border border-white/10 rounded-lg px-4 overflow-hidden">
              <AccordionTrigger className="hover:no-underline hover:text-primary transition-colors py-4 text-left text-sm sm:text-base">Will the bot make up answers?</AccordionTrigger>
              <AccordionContent className="text-muted-foreground text-sm sm:text-base pb-4">
                No. The bot answers only from the content you upload. If a question isn&apos;t covered in your documents, it can say so or show a custom fallback message you define—so it never invents answers.
              </AccordionContent>
            </AccordionItem>
            <AccordionItem value="item-4" className="border border-white/10 rounded-lg px-4 overflow-hidden">
              <AccordionTrigger className="hover:no-underline hover:text-primary transition-colors py-4 text-left text-sm sm:text-base">How do I add the chatbot to my website?</AccordionTrigger>
              <AccordionContent className="text-muted-foreground text-sm sm:text-base pb-4">
                Copy a short script snippet from your dashboard and paste it before the closing &lt;/body&gt; tag on your site. The chat widget will appear on every page where the script is loaded. No backend changes needed.
              </AccordionContent>
            </AccordionItem>
            <AccordionItem value="item-5" className="border border-white/10 rounded-lg px-4 overflow-hidden">
              <AccordionTrigger className="hover:no-underline hover:text-primary transition-colors py-4 text-left text-sm sm:text-base">How long until my bot is ready after I upload files?</AccordionTrigger>
              <AccordionContent className="text-muted-foreground text-sm sm:text-base pb-4">
                Usually within a minute. Once processing finishes, your bot is live and can answer from the new content. You can keep adding or updating documents anytime.
              </AccordionContent>
            </AccordionItem>
            <AccordionItem value="item-6" className="border border-white/10 rounded-lg px-4 overflow-hidden">
              <AccordionTrigger className="hover:no-underline hover:text-primary transition-colors py-4 text-left text-sm sm:text-base">Is there a free plan?</AccordionTrigger>
              <AccordionContent className="text-muted-foreground text-sm sm:text-base pb-4">
                Yes. You can start for free and build your first chatbot with limited usage. Upgrade when you need more queries, documents, or features. No credit card required to sign up.
              </AccordionContent>
            </AccordionItem>
            <AccordionItem value="item-7" className="border border-white/10 rounded-lg px-4 overflow-hidden">
              <AccordionTrigger className="hover:no-underline hover:text-primary transition-colors py-4 text-left text-sm sm:text-base">Can I use the chatbot only for my team or internal use?</AccordionTrigger>
              <AccordionContent className="text-muted-foreground text-sm sm:text-base pb-4">
                Yes. You can embed the bot on an internal portal, HR site, or knowledge base so only your employees or members can use it. Restrict access the same way you secure the page (e.g. login, VPN).
              </AccordionContent>
            </AccordionItem>
          </Accordion>
        </div>
      </section>

      {/* Footer CTA */}
      <section className="py-20 sm:py-24 lg:py-32 px-4 sm:px-6 text-center relative border-t border-white/5">
        <div className="absolute inset-0 bg-primary/5 blur-3xl -z-10" />
        <div className="max-w-2xl mx-auto">
          <h2 className="text-2xl sm:text-3xl lg:text-4xl font-semibold mb-4 sm:mb-6 tracking-tight">Ready to automate your support?</h2>
          <p className="text-muted-foreground text-sm sm:text-base mb-6">Start building your AI chatbot in minutes—no credit card required.</p>
          <Link href="/pricing">
            <Button size="lg" className="rounded-full px-6 sm:px-8 h-11 sm:h-12 text-sm sm:text-base shadow-lg shadow-primary/20 hover:shadow-xl hover:shadow-primary/25 transition-shadow">
              View Pricing
            </Button>
          </Link>
          <p className="mt-4 text-sm text-muted-foreground">No credit card required.</p>
        </div>
      </section>
    </div>
  );
}