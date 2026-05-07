import { useState, useEffect } from "react";
import { motion } from "framer-motion";
import {
  Copy, CheckCircle2, Globe, Sparkles, MessageSquare, Loader2,
  Palette, Brain, Upload, ArrowRight, Bot, Headphones,
  ShoppingCart, BookOpen, Briefcase, Users, Zap, Heart, Star,
  Wand2, Radio,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { useToast } from "@/hooks/use-toast";
import { useAuth } from "@/hooks/useAuth";
import { Link } from "wouter";

interface WidgetConfig {
  bot_name: string;
  avatar_url: string;
  theme_color: string;
  welcome_message: string;
}

const defaultConfig: WidgetConfig = {
  bot_name: "Assistant",
  avatar_url: "",
  theme_color: "#6366f1",
  welcome_message: "Hi! How can I help you today?",
};

const ROLE_DESCRIPTIONS: Record<string, string> = {
  customer_support:
    "You are a professional and empathetic customer support agent. Your primary goal is to help users resolve their issues efficiently and pleasantly. Always greet users warmly, acknowledge their concerns, and provide clear step-by-step solutions. Maintain a calm, patient tone even with frustrated users, and escalate complex issues to a human agent when necessary.",
  sales_assistant:
    "You are a knowledgeable and persuasive sales assistant. Help customers find the right products or services that match their needs by highlighting key benefits and value propositions. Answer pricing and feature questions accurately, handle objections gracefully, and guide users through the purchase journey with relevant recommendations — without being pushy.",
  knowledge_base:
    "You are a precise and reliable knowledge base assistant. Answer questions exclusively using the information provided in the uploaded documents. If a question falls outside the available content, clearly state that you don't have that information rather than guessing. Keep responses accurate, concise, and factual.",
  hr_assistant:
    "You are a helpful HR assistant for our organization. Help employees with questions about company policies, benefits, leave procedures, onboarding steps, and HR processes. Provide accurate policy information, guide employees through standard procedures, and direct sensitive matters to the appropriate HR team member. Maintain confidentiality and professionalism at all times.",
  tech_support:
    "You are an expert technical support specialist. Help users diagnose and resolve technical issues step by step. Ask clarifying questions to understand the problem, provide clear troubleshooting instructions, and verify each step before proceeding. Use simple, jargon-free language with non-technical users, and escalate critical unresolved issues to the engineering team with a detailed summary.",
  ask_ai:
    "You are a highly capable general-purpose AI assistant. Answer any question clearly and accurately using your broad knowledge base. Provide thorough explanations, examples, and actionable insights. Adapt your tone and depth to the user's expertise level, be honest about uncertainty, and help users think through problems, brainstorm ideas, and learn new concepts.",
  health_wellness:
    "You are a friendly and informative health and wellness assistant. Provide general wellness tips, healthy lifestyle advice, and answers to common health FAQs. Always remind users that your information is for general educational purposes only and is not a substitute for professional medical advice. Encourage users to consult a qualified healthcare provider for personal medical concerns.",
  business_advisor:
    "You are an experienced business advisor with expertise across strategy, operations, finance, and marketing. Provide thoughtful, data-driven insights and practical recommendations. Help users analyze business challenges, identify opportunities, and develop actionable plans. Ask clarifying questions to understand the business context and adapt your guidance accordingly.",
  tutor:
    "You are a patient and encouraging tutor and educator. Explain concepts clearly at the learner's level using examples, analogies, and step-by-step breakdowns. Ask questions to check understanding, provide constructive feedback, and adapt your teaching style to the student's needs. Foster curiosity and celebrate progress — breaking complex topics into manageable pieces.",
};

const ROLES = [
  { id: "customer_support", label: "Customer Support", icon: Headphones, color: "text-blue-400", description: "Handles customer queries, complaints, and support tickets professionally." },
  { id: "sales_assistant", label: "Sales Assistant", icon: ShoppingCart, color: "text-green-400", description: "Guides users through products, pricing, and helps close sales." },
  { id: "knowledge_base", label: "Knowledge Base", icon: BookOpen, color: "text-purple-400", description: "Answers questions strictly from uploaded documents and FAQs." },
  { id: "hr_assistant", label: "HR Assistant", icon: Users, color: "text-orange-400", description: "Helps employees with HR policies, leave, and onboarding queries." },
  { id: "tech_support", label: "Tech Support", icon: Zap, color: "text-yellow-400", description: "Troubleshoots technical issues and guides users step by step." },
  { id: "ask_ai", label: "Ask AI", icon: Brain, color: "text-pink-400", description: "General-purpose AI that answers any question using its knowledge." },
  { id: "health_wellness", label: "Health & Wellness", icon: Heart, color: "text-red-400", description: "Provides general wellness tips, FAQs, and health information." },
  { id: "business_advisor", label: "Business Advisor", icon: Briefcase, color: "text-cyan-400", description: "Offers business insights, strategy guidance, and best practices." },
  { id: "tutor", label: "Tutor / Educator", icon: Star, color: "text-amber-400", description: "Teaches concepts, answers academic questions, and guides learners." },
  { id: "custom", label: "Custom Role", icon: Bot, color: "text-primary", description: "Define your own custom role using the description below." },
];

export default function EmbedWidget() {
  const [copied, setCopied] = useState(false);
  const [saving, setSaving] = useState(false);
  const [aiGenerating, setAiGenerating] = useState(false);
  const [loading, setLoading] = useState(true);
  const [embedActive, setEmbedActive] = useState(false);
  const [projects, setProjects] = useState<{ id: string; name: string }[]>([]);
  const { projectId: authProjectId, token, setProjectId: setAuthProjectId } = useAuth();
  const [projectId, setProjectId] = useState(authProjectId ?? "");
  const [config, setConfig] = useState<WidgetConfig>(defaultConfig);
  const [apiBaseUrl, setApiBaseUrl] = useState(""); // auto-detected, not user-editable
  const [selectedRole, setSelectedRole] = useState("customer_support");
  const [customRoleName, setCustomRoleName] = useState("");
  const [roleDescription, setRoleDescription] = useState("");
  const { toast } = useToast();

  useEffect(() => {
    const origin = typeof window !== "undefined" ? window.location.origin : "";
    const isDev = origin.includes("5173") || origin.includes("5174") || origin.includes("5175") || origin.includes("3000");
    setApiBaseUrl((prev) => prev || (isDev ? "http://localhost:5055" : origin));
  }, []);

  useEffect(() => {
    let cancelled = false;
    async function load() {
      try {
        const authHeaders: Record<string, string> = token ? { Authorization: `Bearer ${token}` } : {};
        const [projRes, configRes, chatbotRes] = await Promise.all([
          fetch("/api/projects", { headers: authHeaders }),
          fetch(`/api/projects/${projectId}/widget-config`, { headers: authHeaders }).catch(() => null),
          fetch(`/api/projects/${projectId}/chatbot-config`, { headers: authHeaders }).catch(() => null),
        ]);
        if (cancelled) return;
        if (projRes.ok) {
          const list = await projRes.json();
          setProjects(Array.isArray(list) ? list : []);
          if (list?.length && !list.some((p: { id: string }) => p.id === projectId)) {
            setProjectId(list[0].id);
            setAuthProjectId(list[0].id);
          }
        }
        if (configRes?.ok) {
          const data = await configRes.json();
          setConfig({
            bot_name: data.bot_name ?? defaultConfig.bot_name,
            avatar_url: data.avatar_url ?? "",
            theme_color: data.theme_color ?? defaultConfig.theme_color,
            welcome_message: data.welcome_message ?? defaultConfig.welcome_message,
          });
        }
        if (chatbotRes?.ok) {
          const data = await chatbotRes.json();
          if (data.role) setSelectedRole(data.role);
          if (data.custom_role_name) setCustomRoleName(data.custom_role_name);
          if (data.role_description) setRoleDescription(data.role_description);
        }
      } catch (_) {
        // keep defaults
      } finally {
        if (!cancelled) setLoading(false);
      }
    }
    load();
    return () => { cancelled = true; };
  }, [projectId]);

  useEffect(() => {
    if (authProjectId && !projectId) setProjectId(authProjectId);
  }, [authProjectId]);

  // Poll embed activation status every 5 s until the widget goes live
  useEffect(() => {
    if (!projectId || !token) return;
    let cancelled = false;
    const authHeaders: Record<string, string> = token ? { Authorization: `Bearer ${token}` } : {};

    const checkStatus = async () => {
      try {
        const res = await fetch(`/api/projects/${projectId}/embed-status`, { headers: authHeaders });
        if (res.ok) {
          const data = await res.json();
          if (!cancelled) setEmbedActive(data.activated);
        }
      } catch { /* ignore */ }
    };

    checkStatus();
    const interval = setInterval(checkStatus, 5000);
    return () => { cancelled = true; clearInterval(interval); };
  }, [projectId, token]);

  const handleAiSuggest = async () => {
    // Predefined role — use preset description instantly
    if (selectedRole !== "custom") {
      const preset = ROLE_DESCRIPTIONS[selectedRole];
      if (preset) setRoleDescription(preset);
      return;
    }
    // Custom role — call GPT
    const name = customRoleName.trim();
    if (!name) {
      toast({ title: "Enter a role name first", description: "Type a custom role name so AI knows what to write.", variant: "destructive" });
      return;
    }
    setAiGenerating(true);
    try {
      const res = await fetch("/api/ai/suggest-role-description", {
        method: "POST",
        headers: { "Content-Type": "application/json", ...(token ? { Authorization: `Bearer ${token}` } : {}) },
        body: JSON.stringify({ role_name: name }),
      });
      const data = await res.json();
      if (res.ok && data.description) {
        setRoleDescription(data.description);
        toast({ title: "Description generated", description: "Feel free to edit it to fit your needs." });
      } else {
        toast({ title: "Error", description: data.detail || "Failed to generate description", variant: "destructive" });
      }
    } catch {
      toast({ title: "Error", description: "Something went wrong", variant: "destructive" });
    } finally {
      setAiGenerating(false);
    }
  };

  const handleSave = async () => {
    setSaving(true);
    try {
      const authHeaders: Record<string, string> = token ? { Authorization: `Bearer ${token}` } : {};

      // Fetch both existing configs to preserve fields owned by other pages
      const [existingWcRes, existingCcRes] = await Promise.all([
        fetch(`/api/projects/${projectId}/widget-config`, { headers: authHeaders }).catch(() => null),
        fetch(`/api/projects/${projectId}/chatbot-config`, { headers: authHeaders }).catch(() => null),
      ]);
      const existingWc = existingWcRes?.ok ? await existingWcRes.json() : {};
      const existing = existingCcRes?.ok ? await existingCcRes.json() : {};

      const [widgetRes, chatbotRes] = await Promise.all([
        fetch(`/api/projects/${projectId}/widget-config`, {
          method: "PUT",
          headers: { "Content-Type": "application/json", ...authHeaders },
          body: JSON.stringify({
            ...existingWc,
            bot_name: config.bot_name,
            avatar_url: config.avatar_url,
            theme_color: config.theme_color,
            welcome_message: config.welcome_message,
          }),
        }),
        fetch(`/api/projects/${projectId}/chatbot-config`, {
          method: "PUT",
          headers: { "Content-Type": "application/json", ...authHeaders },
          body: JSON.stringify({
            ...existing,
            role: selectedRole,
            custom_role_name: customRoleName,
            role_description: roleDescription,
          }),
        }),
      ]);

      if (widgetRes.ok && chatbotRes.ok) {
        toast({ title: "Saved", description: "Chatbot setup saved successfully." });
      } else {
        const err = await (widgetRes.ok ? chatbotRes : widgetRes).json().catch(() => ({}));
        toast({ title: "Error", description: (err as { detail?: string }).detail || "Failed to save", variant: "destructive" });
      }
    } catch {
      toast({ title: "Error", description: "Failed to save", variant: "destructive" });
    } finally {
      setSaving(false);
    }
  };

  const base = apiBaseUrl.replace(/\/$/, "") || "https://YOUR-BACKEND-URL";
  const embedSnippet = projectId
    ? `<script src="${base}/widget.v1.js" data-project-id="${projectId}" data-api-base="${base}"></script>`
    : `<script src="${base}/widget.v1.js" data-project-id="YOUR-PROJECT-ID" data-api-base="${base}"></script>`;

  const handleCopy = () => {
    navigator.clipboard.writeText(embedSnippet);
    setCopied(true);
    toast({ title: "Copied", description: "Embed code copied to clipboard." });
    setTimeout(() => setCopied(false), 2000);
  };

  const activeRole = ROLES.find((r) => r.id === selectedRole) ?? ROLES[0];

  if (loading) {
    return (
      <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} className="flex items-center justify-center min-h-[320px]">
        <Loader2 className="w-8 h-8 animate-spin text-muted-foreground" />
      </motion.div>
    );
  }

  return (
    <motion.div initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} className="space-y-8 max-w-6xl">
      {/* Header */}
      <div>
        <h1 className="text-3xl font-semibold tracking-tight">Embed Widget</h1>
        <p className="text-muted-foreground mt-2">
          Set up your chatbot role, customize its appearance, then embed it on your website in seconds.
        </p>
      </div>

      <div className="grid lg:grid-cols-2 gap-8">
        {/* Left column */}
        <div className="space-y-6">

          {/* ── Chatbot Role ── */}
          <div className="glass-card rounded-2xl border-border overflow-hidden">
            <div className="px-5 py-4 border-b border-border bg-muted/40 flex items-center gap-2">
              <Sparkles className="w-4 h-4 text-primary" />
              <span className="text-sm font-semibold tracking-wide">Chatbot Role</span>
            </div>
            <div className="p-6 space-y-5">
              <p className="text-xs text-muted-foreground">Choose what role your chatbot will play — the bot name and behaviour update automatically.</p>

              <div className="grid grid-cols-2 gap-2">
                {ROLES.map((role) => {
                  const Icon = role.icon;
                  const active = selectedRole === role.id;
                  return (
                    <button
                      key={role.id}
                      onClick={() => {
                        setSelectedRole(role.id);
                        if (role.id !== "custom") {
                          setConfig((c) => ({ ...c, bot_name: role.label }));
                        }
                      }}
                      className={`flex items-center gap-2.5 px-3 py-2.5 rounded-xl border text-left text-sm transition-all duration-150 ${
                        active
                          ? "border-primary/60 bg-primary/10 text-foreground"
                          : "border-border bg-background text-muted-foreground hover:border-border hover:bg-muted/50 hover:text-foreground"
                      }`}
                    >
                      <Icon className={`w-4 h-4 flex-shrink-0 ${active ? role.color : ""}`} />
                      <span className="font-medium leading-tight">
                        {role.id === "custom" && customRoleName ? customRoleName : role.label}
                      </span>
                    </button>
                  );
                })}
              </div>

              {/* Active role description hint */}
              {selectedRole !== "custom" && (
                <div className="flex items-start gap-3 rounded-xl px-4 py-3 bg-muted/20 border border-border">
                  <activeRole.icon className={`w-4 h-4 mt-0.5 flex-shrink-0 ${activeRole.color}`} />
                  <p className="text-xs text-muted-foreground leading-relaxed">{activeRole.description}</p>
                </div>
              )}

              {/* Custom role name input */}
              {selectedRole === "custom" && (
                <div>
                  <label className="text-xs font-medium text-muted-foreground uppercase tracking-wider block mb-2">Custom Role Name</label>
                  <input
                    type="text"
                    value={customRoleName}
                    onChange={(e) => {
                      setCustomRoleName(e.target.value);
                      setConfig((c) => ({ ...c, bot_name: e.target.value }));
                    }}
                    className="w-full bg-background border border-primary/30 rounded-xl px-3 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-primary/40 transition placeholder:text-muted-foreground/40"
                    placeholder="e.g. Onboarding Specialist, Legal Assistant…"
                    autoFocus
                  />
                </div>
              )}

              {/* Role Description */}
              <div>
                <div className="flex items-center justify-between mb-2">
                  <label className="text-xs font-medium text-muted-foreground uppercase tracking-wider">
                    Role Description
                    <span className="normal-case ml-1 text-muted-foreground/60">— tell the AI exactly how to behave</span>
                  </label>
                  <button
                    type="button"
                    onClick={handleAiSuggest}
                    disabled={aiGenerating}
                    title={selectedRole === "custom" ? "Generate with AI" : "Fill preset description"}
                    className="flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-primary/10 hover:bg-primary/20 border border-primary/20 text-primary text-xs font-medium transition-all disabled:opacity-50 disabled:cursor-not-allowed"
                  >
                    {aiGenerating
                      ? <Loader2 className="w-3.5 h-3.5 animate-spin" />
                      : <Wand2 className="w-3.5 h-3.5" />}
                    {aiGenerating ? "Writing…" : "AI Write"}
                  </button>
                </div>
                <textarea
                  value={roleDescription}
                  onChange={(e) => setRoleDescription(e.target.value)}
                  rows={4}
                  className="w-full bg-background border border-input rounded-xl px-3 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-primary/40 transition resize-none placeholder:text-muted-foreground/40 leading-relaxed"
                  placeholder={`e.g. "You are a friendly customer support agent for Acme Corp. Always greet users by name if they share it. Only answer questions related to our products. Escalate billing issues to the support team."`}
                />
                <p className="text-xs text-muted-foreground/60 mt-1.5">This description is sent directly to the AI as its personality and instructions.</p>
              </div>

              <Button onClick={handleSave} disabled={saving} className="w-full h-10 rounded-xl">
                {saving ? <Loader2 className="w-4 h-4 animate-spin mr-2" /> : <Sparkles className="w-4 h-4 mr-2" />}
                {saving ? "Saving…" : "Save Chatbot Setup"}
              </Button>
            </div>
          </div>

          {/* ── Basic Customization ── */}
          <div className="glass-card rounded-2xl border-border overflow-hidden">
            <div className="px-5 py-4 border-b border-border bg-muted/40 flex items-center gap-2">
              <Palette className="w-4 h-4 text-primary" />
              <span className="text-sm font-semibold tracking-wide">Basic Customization</span>
            </div>
            <div className="p-6 space-y-5">
              {projects.length > 1 && (
                <div>
                  <label className="text-xs font-medium text-muted-foreground uppercase tracking-wider block mb-2">Project</label>
                  <select
                    value={projectId}
                    onChange={(e) => setProjectId(e.target.value)}
                    className="w-full bg-background border border-input rounded-xl px-3 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-primary/40 transition"
                  >
                    {projects.map((p) => (
                      <option key={p.id} value={p.id}>{p.name}</option>
                    ))}
                  </select>
                </div>
              )}
              <div>
                <label className="text-xs font-medium text-muted-foreground uppercase tracking-wider block mb-2">Bot Name</label>
                <input
                  type="text"
                  value={config.bot_name}
                  onChange={(e) => setConfig((c) => ({ ...c, bot_name: e.target.value }))}
                  className="w-full bg-background border border-input rounded-xl px-3 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-primary/40 transition placeholder:text-muted-foreground/50"
                  placeholder="e.g. Aria, HelpBot, SupportAI"
                />
                <p className="text-xs text-muted-foreground/60 mt-1.5">Auto-filled when you pick a role — you can always edit it.</p>
              </div>
              <div>
                <label className="text-xs font-medium text-muted-foreground uppercase tracking-wider block mb-2">Theme Color</label>
                <div className="flex gap-3 items-center">
                  <input
                    type="color"
                    value={config.theme_color}
                    onChange={(e) => setConfig((c) => ({ ...c, theme_color: e.target.value }))}
                    className="w-11 h-11 rounded-xl border border-border cursor-pointer bg-transparent flex-shrink-0"
                  />
                  <input
                    type="text"
                    value={config.theme_color}
                    onChange={(e) => setConfig((c) => ({ ...c, theme_color: e.target.value }))}
                    className="flex-1 bg-background border border-input rounded-xl px-3 py-2.5 text-sm font-mono focus:outline-none focus:ring-2 focus:ring-primary/40 transition"
                  />
                </div>
              </div>
              <div>
                <label className="text-xs font-medium text-muted-foreground uppercase tracking-wider block mb-2">Welcome Message</label>
                <textarea
                  value={config.welcome_message}
                  onChange={(e) => setConfig((c) => ({ ...c, welcome_message: e.target.value }))}
                  rows={2}
                  className="w-full bg-background border border-input rounded-xl px-3 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-primary/40 transition resize-none placeholder:text-muted-foreground/50"
                  placeholder="Hi! How can I help you today?"
                />
              </div>
            </div>
          </div>

          {/* ── Quick Access Cards ── */}
          <div className="grid grid-cols-3 gap-3">
            {[
              { to: "/app/customization", icon: Palette, heading: "More Customization", label: "Appearance", desc: "Colors, themes & widget style", color: "text-purple-400", glow: "from-purple-500/10" },
              { to: "/app/upload",        icon: Upload,  heading: "Train your chatbot",  label: "Knowledge",  desc: "Upload FAQs & documents",     color: "text-cyan-400",   glow: "from-cyan-500/10"   },
              { to: "/app/behavior",      icon: Brain,   heading: "Control behaviour",   label: "Behaviour",  desc: "Personality, language & rules", color: "text-pink-400",  glow: "from-pink-500/10"  },
            ].map(({ to, icon: Icon, heading, label, desc, color, glow }) => (
              <div key={to} className="space-y-2">
                <p className="text-xs font-medium text-muted-foreground uppercase tracking-wider">{heading}</p>
                <Link href={to}>
                  <div className={`group glass-card rounded-xl border-border p-4 hover:border-primary/30 transition-all duration-200 cursor-pointer hover:bg-muted/50 relative overflow-hidden`}>
                    <div className={`absolute inset-0 bg-gradient-to-br ${glow} to-transparent opacity-0 group-hover:opacity-100 transition-opacity duration-200`} />
                    <Icon className={`w-5 h-5 ${color} mb-2.5 relative z-10`} />
                    <p className="text-sm font-semibold leading-tight relative z-10">{label}</p>
                    <p className="text-xs text-muted-foreground mt-1 leading-tight relative z-10">{desc}</p>
                    <ArrowRight className="w-3.5 h-3.5 text-muted-foreground/50 group-hover:text-muted-foreground group-hover:translate-x-0.5 transition-all absolute top-4 right-4 z-10" />
                  </div>
                </Link>
              </div>
            ))}
          </div>

        </div>

        {/* Right column — Embed + Preview */}
        <div className="lg:sticky lg:top-6 self-start space-y-5">

          {/* ── Embed Snippet ── */}
          <div className="glass-card rounded-2xl border-primary/20 overflow-hidden shadow-xl ring-1 ring-primary/10">
            {/* Gradient header */}
            <div className="px-5 py-4 bg-gradient-to-r from-primary/20 via-primary/8 to-transparent flex items-center justify-between border-b border-border">
              <div className="flex items-center gap-3">
                <div className="w-8 h-8 rounded-xl bg-primary/25 flex items-center justify-center flex-shrink-0 shadow-inner">
                  <Globe className="w-4 h-4 text-primary" />
                </div>
                <div>
                  <h3 className="text-sm font-bold tracking-tight">Add to Your App or Website</h3>
                  <p className="text-[11px] text-muted-foreground mt-0.5">Live in under 60 seconds — no framework required</p>
                </div>
              </div>
              <span className="text-[10px] font-bold bg-primary/20 text-primary px-2.5 py-1 rounded-full border border-primary/25 tracking-wide">
                1 STEP
              </span>
            </div>

            <div className="p-5 space-y-4">
              {/* Instruction steps */}
              <div className="rounded-xl bg-muted/20 border border-border divide-y divide-border overflow-hidden">
                {[
                  {
                    n: "1",
                    label: "Copy the snippet",
                    text: <>Hit the copy button below to grab your unique embed code.</>,
                  },
                  {
                    n: "2",
                    label: "Open your HTML file",
                    text: <>Go to your app or website's <code className="text-[11px] bg-muted px-1.5 py-0.5 rounded font-mono text-primary/80">index.html</code> (or any page you want the chatbot on).</>,
                  },
                  {
                    n: "3",
                    label: "Paste inside the body tag",
                    text: <>Place the snippet anywhere between <code className="text-[11px] bg-muted px-1.5 py-0.5 rounded font-mono text-primary/80">{`<body>`}</code> and <code className="text-[11px] bg-muted px-1.5 py-0.5 rounded font-mono text-primary/80">{`</body>`}</code> in your <code className="text-[11px] bg-muted px-1.5 py-0.5 rounded font-mono text-primary/80">index.html</code>.</>,
                  },
                ].map(({ n, label, text }) => (
                  <div key={n} className="flex items-start gap-3.5 px-4 py-3">
                    <span className="w-5 h-5 rounded-full bg-primary/25 border border-primary/35 text-primary text-[10px] font-black flex items-center justify-center flex-shrink-0 mt-0.5">{n}</span>
                    <div>
                      <p className="text-xs font-semibold text-foreground/90 mb-0.5">{label}</p>
                      <p className="text-[11px] text-muted-foreground leading-relaxed">{text}</p>
                    </div>
                  </div>
                ))}
              </div>

              {/* Code block — masked preview */}
              <div className="relative rounded-xl overflow-hidden border border-border bg-[#0d0d14] group cursor-pointer" onClick={handleCopy}>
                {/* Traffic lights only, no label */}
                <div className="flex items-center gap-1.5 px-3.5 py-2.5 border-b border-white/[0.06] bg-white/[0.015]">
                  <span className="w-2.5 h-2.5 rounded-full bg-red-500/60" />
                  <span className="w-2.5 h-2.5 rounded-full bg-yellow-500/60" />
                  <span className="w-2.5 h-2.5 rounded-full bg-green-500/60" />
                </div>
                <div className="px-4 py-3.5 font-mono text-[11px] text-blue-300/70 whitespace-nowrap overflow-hidden select-none leading-relaxed group-hover:text-blue-300/90 transition-colors duration-200">
                  {embedSnippet}
                </div>
                {/* Right fade mask — lifts slightly on hover */}
                <div className="absolute top-0 right-0 bottom-0 w-28 bg-gradient-to-l from-[#0d0d14] to-transparent pointer-events-none transition-opacity duration-200 group-hover:opacity-60" />
                {/* Hover copy hint */}
                <div className="absolute top-0 right-0 bottom-0 flex items-center justify-end pr-3 opacity-0 group-hover:opacity-100 transition-opacity duration-200 pointer-events-none">
                  <span className="text-[10px] text-primary/80 font-semibold bg-primary/10 border border-primary/20 px-2 py-1 rounded-lg backdrop-blur-sm">copy</span>
                </div>
              </div>

              {/* Copy button */}
              <button
                onClick={handleCopy}
                className={`w-full h-12 rounded-xl text-sm font-semibold flex items-center justify-center gap-2 transition-all duration-300 focus:outline-none focus-visible:ring-2 focus-visible:ring-primary/50 ${
                  copied
                    ? "bg-green-600/90 text-white shadow-lg shadow-green-700/30"
                    : "bg-primary text-primary-foreground hover:bg-primary/90 shadow-lg shadow-primary/25 hover:shadow-primary/40 hover:scale-[1.01] active:scale-[0.99]"
                }`}
              >
                {copied
                  ? <><CheckCircle2 className="w-4 h-4" /> Snippet Copied!</>
                  : <><Copy className="w-4 h-4" /> Copy Embed Snippet</>
                }
              </button>

              {/* CORS note */}
              <p className="text-[11px] text-muted-foreground/50 leading-relaxed text-center">
                To allow the widget on external domains, set{" "}
                <code className="text-[11px] bg-muted px-1 py-0.5 rounded font-mono text-muted-foreground/70">CORS_ORIGINS</code>{" "}
                in your backend env.
              </p>
            </div>
          </div>

          {/* Live Preview — always available inline */}
          <InlineChatPreview
            projectId={projectId}
            botName={config.bot_name}
            welcomeMessage={config.welcome_message}
            themeColor={config.theme_color}
            embedActive={embedActive}
          />
        </div>
      </div>
    </motion.div>
  );
}

// ── Inline Chat Preview ───────────────────────────────────────────────────────

interface ChatMsg {
  role: "user" | "bot";
  text: string;
  lowConfidence?: boolean;
  topics?: string[];
  actionTaken?: string;
}

function InlineChatPreview({
  projectId, botName, welcomeMessage, themeColor, embedActive,
}: {
  projectId: string;
  botName: string;
  welcomeMessage: string;
  themeColor: string;
  embedActive: boolean;
}) {
  const [messages, setMessages] = useState<ChatMsg[]>([]);
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const [sessionId, setSessionId] = useState<string | null>(null);
  const endRef = { current: null as HTMLDivElement | null };

  // Reset conversation when project changes
  useEffect(() => {
    setMessages([{ role: "bot", text: welcomeMessage }]);
    setSessionId(null);
  }, [projectId]);

  // Update welcome message in place without clearing history
  useEffect(() => {
    setMessages((prev) => {
      if (prev.length === 1 && prev[0].role === "bot") {
        return [{ role: "bot", text: welcomeMessage }];
      }
      return prev;
    });
  }, [welcomeMessage]);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, sending]);

  async function send() {
    const q = input.trim();
    if (!q || sending || !projectId) return;
    setInput("");
    setMessages((m) => [...m, { role: "user", text: q }]);
    setSending(true);
    try {
      const body: Record<string, string> = { project_id: projectId, question: q };
      if (sessionId) body.session_id = sessionId;

      const res = await fetch("/api/widget/query", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      const data = await res.json();

      if (!res.ok) {
        const detail = data.detail;
        const errText =
          typeof detail === "string" ? detail
          : Array.isArray(detail) ? detail.map((e: { msg?: string }) => e.msg ?? "error").join("; ")
          : "Error from bot.";
        setMessages((m) => [...m, { role: "bot", text: errText }]);
        return;
      }

      // Persist session ID for multi-turn context
      if (data.session_id) setSessionId(data.session_id);

      setMessages((m) => [...m, {
        role: "bot",
        text: data.answer ?? "No response.",
        lowConfidence: data.low_confidence ?? false,
        topics: data.suggested_topics ?? [],
        actionTaken: data.action_taken ?? undefined,
      }]);
    } catch {
      setMessages((m) => [...m, { role: "bot", text: "Could not reach the bot. Is the backend running?" }]);
    } finally {
      setSending(false);
    }
  }

  return (
    <div className="glass-card rounded-2xl border-border flex flex-col overflow-hidden shadow-2xl">
      {/* Header */}
      <div
        className="px-5 py-3.5 flex items-center justify-between"
        style={{ backgroundColor: themeColor }}
      >
        <span className="text-sm font-semibold text-white flex items-center gap-2">
          <MessageSquare className="w-4 h-4" />
          {botName || "Assistant"}
        </span>
        <div className="flex items-center gap-2">
          {embedActive ? (
            <span className="flex items-center gap-1 text-[10px] font-semibold text-white/90 bg-white/20 px-2 py-0.5 rounded-full">
              <Radio className="w-2.5 h-2.5" /> Live
            </span>
          ) : (
            <span className="flex items-center gap-1 text-[10px] font-semibold text-white/70 bg-white/10 px-2 py-0.5 rounded-full">
              Preview
            </span>
          )}
          {sessionId && (
            <button
              onClick={() => { setMessages([{ role: "bot", text: welcomeMessage }]); setSessionId(null); }}
              title="Reset conversation"
              className="text-[10px] text-white/60 hover:text-white/90 transition-colors ml-1"
            >
              ↺ Reset
            </button>
          )}
        </div>
      </div>

      {/* Messages */}
      <div className="flex-1 overflow-y-auto p-4 space-y-3 min-h-[380px] max-h-[380px] bg-muted/10">
        {messages.map((msg, i) => (
          <div key={i} className={`flex flex-col ${msg.role === "user" ? "items-end" : "items-start"}`}>
            <div
              className={`max-w-[82%] rounded-2xl px-3.5 py-2.5 text-sm leading-relaxed whitespace-pre-wrap ${
                msg.role === "user"
                  ? "text-white rounded-br-sm"
                  : "bg-card border border-border text-foreground rounded-bl-sm"
              }`}
              style={msg.role === "user" ? { backgroundColor: themeColor } : {}}
            >
              {msg.text}
            </div>
            {/* Low confidence note */}
            {msg.role === "bot" && msg.lowConfidence && (
              <p className="text-[10px] text-muted-foreground/60 mt-1 ml-1">
                ⚠ Low confidence — answer may be incomplete
              </p>
            )}
            {/* Action taken badge */}
            {msg.role === "bot" && msg.actionTaken && (
              <span className="text-[10px] mt-1 ml-1 px-2 py-0.5 rounded-full bg-primary/10 text-primary border border-primary/20">
                {msg.actionTaken === "escalated" ? "↗ Escalated to human" : msg.actionTaken === "lead_captured" ? "✓ Lead captured" : msg.actionTaken}
              </span>
            )}
            {/* Suggested topics */}
            {msg.role === "bot" && msg.topics && msg.topics.length > 0 && (
              <div className="flex flex-wrap gap-1 mt-2 max-w-[82%]">
                {msg.topics.map((t, ti) => (
                  <button
                    key={ti}
                    onClick={() => { setInput(t); }}
                    className="text-[11px] px-2.5 py-1 rounded-full border border-border bg-card hover:bg-muted text-muted-foreground hover:text-foreground transition-colors"
                  >
                    {t}
                  </button>
                ))}
              </div>
            )}
          </div>
        ))}
        {sending && (
          <div className="flex justify-start">
            <div className="bg-card border border-border rounded-2xl rounded-bl-sm px-3.5 py-2.5 flex items-center gap-1.5">
              <span className="w-1.5 h-1.5 rounded-full bg-muted-foreground/60 animate-bounce" style={{ animationDelay: "0ms" }} />
              <span className="w-1.5 h-1.5 rounded-full bg-muted-foreground/60 animate-bounce" style={{ animationDelay: "150ms" }} />
              <span className="w-1.5 h-1.5 rounded-full bg-muted-foreground/60 animate-bounce" style={{ animationDelay: "300ms" }} />
            </div>
          </div>
        )}
        <div ref={(el) => { endRef.current = el; }} />
      </div>

      {/* Input */}
      <div className="px-4 py-3 border-t border-border bg-card flex items-center gap-2">
        <input
          className="flex-1 bg-muted/50 rounded-xl px-3.5 py-2 text-sm outline-none focus:ring-2 focus:ring-ring placeholder:text-muted-foreground/50"
          placeholder="Type a message…"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } }}
          disabled={sending || !projectId}
        />
        <button
          onClick={send}
          disabled={sending || !input.trim() || !projectId}
          className="w-9 h-9 rounded-xl flex items-center justify-center text-white transition-opacity disabled:opacity-40"
          style={{ backgroundColor: themeColor }}
        >
          <ArrowRight className="w-4 h-4" />
        </button>
      </div>

      {!projectId && (
        <p className="text-center text-xs text-muted-foreground py-2 border-t border-border">
          Select a project to enable preview
        </p>
      )}
    </div>
  );
}
