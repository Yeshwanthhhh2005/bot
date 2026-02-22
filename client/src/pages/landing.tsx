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
  MessageSquare
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Accordion, AccordionContent, AccordionItem, AccordionTrigger } from "@/components/ui/accordion";

export default function Landing() {
  return (
    <div className="min-h-screen bg-background text-foreground overflow-hidden selection:bg-primary/20">
      {/* Navigation */}
      <nav className="fixed top-0 w-full z-50 glass border-b-0 border-white/5">
        <div className="max-w-7xl mx-auto px-6 h-16 flex items-center justify-between">
          <div className="flex items-center gap-2">
            <div className="w-8 h-8 rounded-lg bg-primary flex items-center justify-center">
              <Bot className="w-5 h-5 text-primary-foreground" />
            </div>
            <span className="font-semibold text-lg tracking-tight">botGPT</span>
          </div>
          <div className="flex items-center gap-4">
            <Link href="/login">
              <Button variant="ghost" className="hidden sm:inline-flex">Sign In</Button>
            </Link>
            <Link href="/signup">
              <Button className="rounded-full px-6">Get Started</Button>
            </Link>
          </div>
        </div>
      </nav>

      {/* Hero Section */}
      <section className="relative pt-32 pb-20 lg:pt-48 lg:pb-32 px-6 max-w-7xl mx-auto">
        <div className="absolute inset-0 -z-10">
          <div className="absolute top-1/4 left-1/2 -translate-x-1/2 w-[800px] h-[400px] bg-primary/20 blur-[120px] rounded-full opacity-50" />
        </div>
        
        <div className="grid lg:grid-cols-2 gap-12 lg:gap-8 items-center">
          <motion.div 
            initial={{ opacity: 0, y: 20 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.5 }}
            className="flex flex-col gap-6"
          >
            <div className="inline-flex items-center gap-2 px-3 py-1 rounded-full border border-white/10 bg-white/5 w-fit">
              <Sparkles className="w-4 h-4 text-primary" />
              <span className="text-sm font-medium">botGPT 2.0 is now live</span>
            </div>
            <h1 className="text-5xl lg:text-7xl font-semibold tracking-tighter leading-[1.1]">
              Upload Your FAQs. <br/>
              <span className="text-muted-foreground">Get a 24/7 AI Support Agent.</span>
            </h1>
            <p className="text-lg text-muted-foreground max-w-xl">
              Turn your static documents into an intelligent conversational agent in seconds. Embed anywhere, train instantly, and resolve customer queries automatically.
            </p>
            <div className="flex flex-col sm:flex-row gap-4 pt-4">
              <Link href="/signup">
                <Button size="lg" className="rounded-full px-8 h-12 text-base w-full sm:w-auto group">
                  Start Building Free
                  <ArrowRight className="w-4 h-4 ml-2 group-hover:translate-x-1 transition-transform" />
                </Button>
              </Link>
              <Button size="lg" variant="outline" className="rounded-full px-8 h-12 text-base w-full sm:w-auto bg-transparent border-white/10 hover:bg-white/5">
                View Demo
              </Button>
            </div>
          </motion.div>

          {/* Animated Hero Visual */}
          <motion.div 
            initial={{ opacity: 0, scale: 0.95 }}
            animate={{ opacity: 1, scale: 1 }}
            transition={{ duration: 0.7, delay: 0.2 }}
            className="relative"
          >
            <div className="absolute inset-0 bg-gradient-to-tr from-primary/10 to-transparent blur-3xl -z-10 rounded-full" />
            <div className="glass-card rounded-2xl p-6 border border-white/10 shadow-2xl relative overflow-hidden">
              <div className="absolute top-0 left-0 w-full h-1 bg-gradient-to-r from-transparent via-primary to-transparent opacity-50" />
              
              <div className="flex items-center gap-3 border-b border-white/5 pb-4 mb-4">
                <div className="w-10 h-10 rounded-full bg-primary/20 flex items-center justify-center border border-primary/30">
                  <Bot className="w-5 h-5 text-primary" />
                </div>
                <div>
                  <h3 className="font-medium text-sm">botGPT Assistant</h3>
                  <div className="flex items-center gap-1.5">
                    <span className="w-2 h-2 rounded-full bg-green-500 animate-pulse" />
                    <span className="text-xs text-muted-foreground">Online</span>
                  </div>
                </div>
              </div>

              <div className="space-y-4 font-mono text-sm">
                <motion.div 
                  initial={{ opacity: 0, x: 20 }}
                  animate={{ opacity: 1, x: 0 }}
                  transition={{ delay: 0.8 }}
                  className="bg-white/5 p-3 rounded-2xl rounded-tr-sm w-[80%] ml-auto border border-white/5"
                >
                  How do I reset my password?
                </motion.div>
                <motion.div 
                  initial={{ opacity: 0, x: -20 }}
                  animate={{ opacity: 1, x: 0 }}
                  transition={{ delay: 1.5 }}
                  className="bg-primary/10 p-3 rounded-2xl rounded-tl-sm w-[85%] border border-primary/20"
                >
                  To reset your password, go to settings &gt; security and click on "Reset Password". We will send a secure link to your registered email.
                </motion.div>
              </div>
            </div>
          </motion.div>
        </div>
      </section>

      {/* Features Section */}
      <section className="py-24 px-6 relative border-t border-white/5 bg-white/[0.02]">
        <div className="max-w-7xl mx-auto">
          <div className="text-center mb-16">
            <h2 className="text-3xl font-semibold mb-4">Everything you need to scale support</h2>
            <p className="text-muted-foreground max-w-2xl mx-auto">Enterprise-grade capabilities packed into an elegant, easy-to-use platform.</p>
          </div>
          
          <div className="grid md:grid-cols-2 lg:grid-cols-4 gap-6">
            {[
              { icon: UploadCloud, title: "File Upload Automation", desc: "Drag and drop PDFs, DOCX, or CSVs. We parse it instantly." },
              { icon: Zap, title: "Smart RAG Engine", desc: "Hallucination-free responses based strictly on your documents." },
              { icon: Code, title: "Embed Anywhere", desc: "Drop a single line of JavaScript onto your website." },
              { icon: BarChart, title: "Query Analytics", desc: "Track usage, sentiment, and accuracy in real-time." }
            ].map((f, i) => (
              <motion.div 
                key={i}
                initial={{ opacity: 0, y: 20 }}
                whileInView={{ opacity: 1, y: 0 }}
                viewport={{ once: true }}
                transition={{ delay: i * 0.1 }}
                className="group p-6 rounded-2xl glass-card border border-white/5 hover:border-white/10 transition-colors"
              >
                <div className="w-12 h-12 rounded-xl bg-white/5 flex items-center justify-center mb-4 group-hover:bg-primary/20 transition-colors">
                  <f.icon className="w-6 h-6 text-muted-foreground group-hover:text-primary transition-colors" />
                </div>
                <h3 className="font-medium mb-2">{f.title}</h3>
                <p className="text-sm text-muted-foreground">{f.desc}</p>
              </motion.div>
            ))}
          </div>
        </div>
      </section>

      {/* How it Works */}
      <section className="py-24 px-6 max-w-7xl mx-auto">
        <div className="text-center mb-16">
          <h2 className="text-3xl font-semibold mb-4">From zero to live in 60 seconds</h2>
        </div>

        <div className="grid md:grid-cols-4 gap-8">
          {["Upload Document", "AI Trains Automatically", "Customize Widget", "Go Live"].map((step, i) => (
            <div key={i} className="relative">
              {i !== 3 && <div className="hidden md:block absolute top-6 left-[60%] w-full h-[1px] bg-white/10" />}
              <div className="w-12 h-12 rounded-full bg-white/5 border border-white/10 flex items-center justify-center text-lg font-medium mb-4 relative z-10">
                {i + 1}
              </div>
              <h4 className="font-medium text-lg mb-2">{step}</h4>
              <p className="text-sm text-muted-foreground">Quick, seamless, and requires zero technical knowledge.</p>
            </div>
          ))}
        </div>
      </section>

      {/* FAQ */}
      <section className="py-24 px-6 max-w-3xl mx-auto border-t border-white/5">
        <h2 className="text-3xl font-semibold mb-8 text-center">Frequently asked questions</h2>
        <Accordion type="single" collapsible className="w-full">
          <AccordionItem value="item-1" className="border-white/10">
            <AccordionTrigger className="hover:no-underline hover:text-primary transition-colors">What file formats are supported?</AccordionTrigger>
            <AccordionContent className="text-muted-foreground">
              We currently support PDF, DOCX, CSV, and plain TXT files up to 50MB per upload.
            </AccordionContent>
          </AccordionItem>
          <AccordionItem value="item-2" className="border-white/10">
            <AccordionTrigger className="hover:no-underline hover:text-primary transition-colors">Can I customize the widget design?</AccordionTrigger>
            <AccordionContent className="text-muted-foreground">
              Yes, you can fully customize the primary colors, launcher icons, chat bubble styles, and welcome messages to match your brand perfectly.
            </AccordionContent>
          </AccordionItem>
          <AccordionItem value="item-3" className="border-white/10">
            <AccordionTrigger className="hover:no-underline hover:text-primary transition-colors">Does it hallucinate answers?</AccordionTrigger>
            <AccordionContent className="text-muted-foreground">
              Our RAG (Retrieval-Augmented Generation) engine strictly confines the AI's knowledge to the documents you upload. If it doesn't know the answer, it gracefully falls back to a custom message.
            </AccordionContent>
          </AccordionItem>
        </Accordion>
      </section>

      {/* Footer CTA */}
      <section className="py-32 px-6 text-center relative border-t border-white/5">
        <div className="absolute inset-0 bg-primary/5 blur-3xl -z-10" />
        <h2 className="text-4xl font-semibold mb-6">Ready to automate your support?</h2>
        <Link href="/signup">
          <Button size="lg" className="rounded-full px-8 h-12 text-base">
            Start Building Free
          </Button>
        </Link>
      </section>
    </div>
  );
}