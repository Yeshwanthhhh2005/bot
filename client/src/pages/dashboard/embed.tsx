import { useState, useEffect } from "react";
import { motion } from "framer-motion";
import {
  Copy, CheckCircle2, Globe, Sparkles, MessageSquare, Loader2, AlertTriangle,
  Palette, Brain, Upload, ArrowRight, Bot, Headphones,
  ShoppingCart, BookOpen, Briefcase, Users, Zap, Heart, Star,
  Wand2, Radio, Smartphone, Mic, MicOff,
  Monitor, MessageCircle, HelpCircle, Smile, Shield, Rocket, Phone, Lightbulb,
} from "lucide-react";

// Maps the customization "icon style" id to the icon shown in the preview
// header, so the preview reflects the actual selected chatbot symbol (matching
// the live widget). Custom uploads use the avatar image instead.
const PREVIEW_ICONS: Record<string, React.ElementType> = {
  message: MessageCircle, bot: Bot, sparkle: Sparkles, zap: Zap, heart: Heart,
  star: Star, help: HelpCircle, square: MessageSquare, smile: Smile,
  headphones: Headphones, shield: Shield, rocket: Rocket, phone: Phone, lightbulb: Lightbulb,
};
import { Button } from "@/components/ui/button";
import { useToast } from "@/hooks/use-toast";
import { useAuth } from "@/hooks/useAuth";
import { resolveChatTheme, type ResolvedPalette } from "@/lib/chat-themes";
import { Link } from "wouter";
import {
  resolveEmbed, webSnippet, buildMobileSnippets,
  EMBED_PREF_KEYS, readEmbedPref, writeEmbedPref,
  type WebPattern, type MobilePattern, type MobilePlatform,
} from "@/lib/embed-snippets";

interface WidgetConfig {
  bot_name: string;
  avatar_url: string;
  theme_color: string;
  welcome_message: string;
  starter_questions: string[];
}

const defaultConfig: WidgetConfig = {
  bot_name: "Assistant",
  avatar_url: "",
  theme_color: "#6366f1",
  welcome_message: "Hi! How can I help you today?",
  starter_questions: [],
};

// Quick questions are stored as ``[{question, answer?}]`` objects in the widget
// config, but the public widget exposes them as plain strings. Normalize either
// shape to a string[] so the preview shows the SAME chips as the live widget.
function toStarterStrings(raw: unknown): string[] {
  if (!Array.isArray(raw)) return [];
  return raw
    .map((q) =>
      typeof q === "string"
        ? q
        : q && typeof q === "object" && typeof (q as { question?: unknown }).question === "string"
          ? (q as { question: string }).question
          : "",
    )
    .filter((q) => q.trim().length > 0);
}

const ROLE_DESCRIPTIONS: Record<string, string> = {
  customer_support:
    "You are a professional and empathetic customer support agent. Your primary goal is to help users resolve their issues efficiently and pleasantly. Always greet users warmly, acknowledge their concerns, and provide clear step-by-step solutions. Maintain a calm, patient tone even with frustrated users, and escalate complex issues to a human agent when necessary.",
  sales_assistant:
    "You are a knowledgeable and persuasive sales assistant. Help customers find the right products or services that match their needs by highlighting key benefits and value propositions. Answer pricing and feature questions accurately, handle objections gracefully, and guide users through the purchase journey with relevant recommendations, without being pushy.",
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
    "You are a patient and encouraging tutor and educator. Explain concepts clearly at the learner's level using examples, analogies, and step-by-step breakdowns. Ask questions to check understanding, provide constructive feedback, and adapt your teaching style to the student's needs. Foster curiosity and celebrate progress, breaking complex topics into manageable pieces.",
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
  const [hasTrainingData, setHasTrainingData] = useState(true); // assume trained until loaded (avoids warning flash)
  const [projects, setProjects] = useState<{ id: string; name: string }[]>([]);
  const { projectId: authProjectId, token, setProjectId: setAuthProjectId } = useAuth();
  const [projectId, setProjectId] = useState(authProjectId ?? "");
  const [config, setConfig] = useState<WidgetConfig>(defaultConfig);
  const [apiBaseUrl, setApiBaseUrl] = useState(""); // auto-detected, not user-editable
  // Server-supplied URL of the widget.v1.js asset. Set via WIDGET_BASE_URL on
  // the backend when widget.js is served from a CDN (e.g. widget.botgpt.com)
  // separate from the API host. Empty → falls back to apiBaseUrl so a single-
  // domain dev or staging deploy still works without configuration.
  const [widgetScriptUrl, setWidgetScriptUrl] = useState("");
  const [selectedRole, setSelectedRole] = useState("customer_support");
  const [customRoleName, setCustomRoleName] = useState("");
  const [roleDescription, setRoleDescription] = useState("");
  // Bug 4 fix: domain allowlist state. Empty array = allow everywhere (default).
  const [allowedOrigins, setAllowedOrigins] = useState<string[]>([]);
  const [newOrigin, setNewOrigin] = useState("");
  const [savingOrigins, setSavingOrigins] = useState(false);
  // Platform / mode selections are persisted (and shared with the Help Me
  // Embed page) so a user's choice carries through between the two pages.
  const [mobilePlatform, setMobilePlatform] = useState<MobilePlatform>(
    () => readEmbedPref<MobilePlatform>(EMBED_PREF_KEYS.mobilePlatform, ["ios", "android", "reactNative", "flutter"], "ios"),
  );
  const [mobilePattern, setMobilePattern] = useState<MobilePattern>(
    () => readEmbedPref<MobilePattern>(EMBED_PREF_KEYS.mobilePattern, ["fullscreen", "widget"], "fullscreen"),
  );
  const [webPattern, setWebPattern] = useState<WebPattern>(
    () => readEmbedPref<WebPattern>(EMBED_PREF_KEYS.webPattern, ["widget", "fullscreen"], "widget"),
  );
  // Unified embed selector: Website (default) or App, merges the two former
  // sections into one switchable card.
  const [embedTab, setEmbedTab] = useState<"website" | "app">(
    () => readEmbedPref<"website" | "app">(EMBED_PREF_KEYS.tab, ["website", "app"], "website"),
  );

  // Persist selections so the Help Me Embed page reflects the same choice.
  useEffect(() => { writeEmbedPref(EMBED_PREF_KEYS.mobilePlatform, mobilePlatform); }, [mobilePlatform]);
  useEffect(() => { writeEmbedPref(EMBED_PREF_KEYS.mobilePattern, mobilePattern); }, [mobilePattern]);
  useEffect(() => { writeEmbedPref(EMBED_PREF_KEYS.webPattern, webPattern); }, [webPattern]);
  useEffect(() => { writeEmbedPref(EMBED_PREF_KEYS.tab, embedTab); }, [embedTab]);
  const [mobileCopied, setMobileCopied] = useState(false);
  const [urlCopied, setUrlCopied] = useState(false);
  // Live preview is huge on phones, default collapsed below lg.
  const [mobilePreviewOpen, setMobilePreviewOpen] = useState(false);
  const { toast } = useToast();

  useEffect(() => {
    // Ask the server which URLs the snippet should bake in. In production this
    // returns api.botgpt.com + widget.botgpt.com (or a single host); in dev it
    // returns the same host the dashboard is loaded from. Falls back to
    // auto-detection on any error so the page still works offline / pre-deploy.
    let cancelled = false;
    fetch("/api/embed/config")
      .then((r) => (r.ok ? r.json() : null))
      .then((data) => {
        if (cancelled || !data) return;
        if (typeof data.api_base === "string" && data.api_base) {
          setApiBaseUrl((prev) => prev || data.api_base);
        }
        if (typeof data.widget_script_url === "string" && data.widget_script_url) {
          setWidgetScriptUrl(data.widget_script_url);
        }
      })
      .catch(() => {})
      .finally(() => {
        if (cancelled) return;
        // Defensive: if the server didn't answer (offline dev, broken backend),
        // fall back to auto-detection from the dashboard's own origin. Keeps
        // the page useful even when the backend isn't reachable.
        setApiBaseUrl((prev) => {
          if (prev) return prev;
          const origin = typeof window !== "undefined" ? window.location.origin : "";
          const isDev = /:(5173|5174|5175|3000)(\/|$)/.test(origin);
          if (!isDev) return origin;
          const host = window.location.hostname || "localhost";
          const proto = window.location.protocol || "http:";
          // Dev backend port is 5055 (see package.json `dev:server`). Hardcoded
          // because Vite has no way to import the server's port at build time
          // and overriding via a Vite env var would just push the same value
          // somewhere else. The detection condition above only matches Vite's
          // own dev-server ports so this can never trigger in production.
          return `${proto}//${host}:5055`;
        });
      });
    return () => { cancelled = true; };
  }, []);

  // Training-data presence drives the "untrained bot" warning banner.
  // Re-checked whenever the selected project changes.
  useEffect(() => {
    if (!projectId || !token) return;
    let cancelled = false;
    fetch(`/api/documents?project_id=${projectId}&limit=1`, { headers: { Authorization: `Bearer ${token}` } })
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => {
        if (cancelled || !d) return;
        const total = typeof d.total === "number" ? d.total : (Array.isArray(d.documents) ? d.documents.length : 0);
        setHasTrainingData(total > 0);
      })
      .catch(() => {});
    return () => { cancelled = true; };
  }, [projectId, token]);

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
          const safeHex = (v: unknown) =>
            typeof v === "string" && /^#[0-9A-Fa-f]{3,8}$/.test(v) ? v : defaultConfig.theme_color;
          setConfig({
            bot_name: (typeof data.bot_name === "string" && data.bot_name.trim()) ? data.bot_name.trim() : defaultConfig.bot_name,
            avatar_url: typeof data.avatar_url === "string" ? data.avatar_url : "",
            theme_color: safeHex(data.theme_color),
            welcome_message: (typeof data.welcome_message === "string" && data.welcome_message.trim()) ? data.welcome_message.trim() : defaultConfig.welcome_message,
            starter_questions: toStarterStrings(data.starter_questions),
          });
        }
        if (chatbotRes?.ok) {
          const data = await chatbotRes.json();
          if (data.role) setSelectedRole(data.role);
          if (data.custom_role_name) setCustomRoleName(data.custom_role_name);
          if (data.role_description) setRoleDescription(data.role_description);
        }
        // Bug 4 fix: load the allowlist
        try {
          const oRes = await fetch(`/api/projects/${projectId}/allowed-origins`, { headers: authHeaders });
          if (oRes.ok) {
            const oData = await oRes.json();
            if (!cancelled) setAllowedOrigins(Array.isArray(oData.allowed_origins) ? oData.allowed_origins : []);
          }
        } catch { /* non-fatal */ }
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

  // Poll embed activation status every 5 s until the widget goes live, then stop.
  // Bug 5 fix: previously this polled forever (~720 req/hr per open tab even
  // after activation). Now we tear down the interval once we see activated=true.
  useEffect(() => {
    if (!projectId || !token) return;
    let cancelled = false;
    let interval: ReturnType<typeof setInterval> | null = null;
    const authHeaders: Record<string, string> = token ? { Authorization: `Bearer ${token}` } : {};

    const checkStatus = async () => {
      try {
        const res = await fetch(`/api/projects/${projectId}/embed-status`, { headers: authHeaders });
        if (res.ok) {
          const data = await res.json();
          if (!cancelled) {
            setEmbedActive(data.activated);
            if (data.activated && interval !== null) {
              clearInterval(interval);
              interval = null;
            }
          }
        }
      } catch { /* ignore */ }
    };

    checkStatus();
    interval = setInterval(checkStatus, 5000);
    return () => { cancelled = true; if (interval !== null) clearInterval(interval); };
  }, [projectId, token]);

  const handleAiSuggest = async () => {
    // Predefined role, use preset description instantly
    if (selectedRole !== "custom") {
      const preset = ROLE_DESCRIPTIONS[selectedRole];
      if (preset) setRoleDescription(preset);
      return;
    }
    // Custom role, call GPT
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

      // Fetch existing chatbot config to preserve fields owned by other pages
      const existingCcRes = await fetch(`/api/projects/${projectId}/chatbot-config`, { headers: authHeaders }).catch(() => null);
      const existing = existingCcRes?.ok ? await existingCcRes.json() : {};

      const [widgetRes, chatbotRes] = await Promise.all([
        // PATCH only the 4 fields this page owns, avoids plan-gating on
        // chat_theme / custom_css that belong to the Customization page
        fetch(`/api/projects/${projectId}/widget-basics`, {
          method: "PATCH",
          headers: { "Content-Type": "application/json", ...authHeaders },
          body: JSON.stringify({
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
        // Bug 7 fix: adopt the authoritative server response so a stale tab
        // (e.g. someone editing Customization in another window) reconciles.
        const [wcData, ccData] = await Promise.all([
          widgetRes.json().catch(() => null),
          chatbotRes.json().catch(() => null),
        ]);
        if (wcData) {
          const safeHex = (v: unknown) =>
            typeof v === "string" && /^#[0-9A-Fa-f]{3,8}$/.test(v) ? v : defaultConfig.theme_color;
          setConfig({
            bot_name: (typeof wcData.bot_name === "string" && wcData.bot_name.trim()) ? wcData.bot_name.trim() : defaultConfig.bot_name,
            avatar_url: typeof wcData.avatar_url === "string" ? wcData.avatar_url : "",
            theme_color: safeHex(wcData.theme_color),
            welcome_message: (typeof wcData.welcome_message === "string" && wcData.welcome_message.trim()) ? wcData.welcome_message.trim() : defaultConfig.welcome_message,
            starter_questions: toStarterStrings(wcData.starter_questions),
          });
        }
        if (ccData) {
          if (ccData.role) setSelectedRole(ccData.role);
          if (typeof ccData.custom_role_name === "string") setCustomRoleName(ccData.custom_role_name);
          if (typeof ccData.role_description === "string") setRoleDescription(ccData.role_description);
        }
        toast({ title: "Saved", description: "Chatbot setup saved successfully." });
      } else {
        const err = await (widgetRes.ok ? chatbotRes : widgetRes).json().catch(() => ({}));
        const raw = (err as { detail?: unknown }).detail;
        const errMsg = typeof raw === "string"
          ? raw
          : Array.isArray(raw)
            ? (raw as { msg?: string }[]).map((e) => e.msg ?? "Validation error").join("; ")
            : "Failed to save";
        toast({ title: "Error", description: errMsg, variant: "destructive" });
      }
    } catch {
      toast({ title: "Error", description: "Failed to save", variant: "destructive" });
    } finally {
      setSaving(false);
    }
  };

  // Bug 4 fix: domain allowlist save helper.
  const saveAllowedOrigins = async (next: string[]) => {
    if (!projectId) return;
    setSavingOrigins(true);
    try {
      const res = await fetch(`/api/projects/${projectId}/allowed-origins`, {
        method: "PUT",
        headers: {
          "Content-Type": "application/json",
          ...(token ? { Authorization: `Bearer ${token}` } : {}),
        },
        body: JSON.stringify({ allowed_origins: next }),
      });
      if (res.ok) {
        const data = await res.json();
        setAllowedOrigins(Array.isArray(data.allowed_origins) ? data.allowed_origins : []);
        toast({ title: "Saved", description: "Allowed domains updated." });
      } else {
        const err = await res.json().catch(() => ({}));
        toast({ title: "Error", description: (err as { detail?: string }).detail || "Save failed", variant: "destructive" });
      }
    } catch {
      toast({ title: "Error", description: "Save failed", variant: "destructive" });
    } finally {
      setSavingOrigins(false);
    }
  };
  const addOrigin = () => {
    const v = newOrigin.trim();
    if (!v) return;
    if (allowedOrigins.includes(v.toLowerCase())) {
      toast({ title: "Already in list", description: v });
      return;
    }
    saveAllowedOrigins([...allowedOrigins, v]);
    setNewOrigin("");
  };
  const removeOrigin = (o: string) => {
    saveAllowedOrigins(allowedOrigins.filter((x) => x !== o));
  };

  // Resolve every embed string from the shared generator so this page and the
  // Help Me Embed page produce byte-identical snippets (same bot id, same
  // widget.v1.js URL, same iframe / native code).
  const resolved = resolveEmbed({ apiBase: apiBaseUrl, widgetScriptUrl, projectId });
  const { base, embedUrl, isLocalBackend } = resolved;
  const widgetSnippet = webSnippet(resolved, "widget");
  const iframeSnippet = webSnippet(resolved, "fullscreen");
  const embedSnippet = webPattern === "widget" ? widgetSnippet : iframeSnippet;

  // All native mobile snippets (iOS / Android / React Native / Flutter, each in
  // fullscreen and floating-widget form) come from the same shared generator.
  const mobileSnippets = buildMobileSnippets(resolved);

  // Robust clipboard write, falls back to execCommand for browsers without
  // navigator.clipboard (insecure contexts, older Safari, etc.).
  const writeClipboard = async (text: string): Promise<boolean> => {
    try {
      if (navigator.clipboard && window.isSecureContext) {
        await navigator.clipboard.writeText(text);
        return true;
      }
    } catch { /* fall through to execCommand */ }
    try {
      const ta = document.createElement("textarea");
      ta.value = text;
      ta.style.position = "fixed";
      ta.style.left = "-9999px";
      document.body.appendChild(ta);
      ta.focus(); ta.select();
      const ok = document.execCommand("copy");
      document.body.removeChild(ta);
      return ok;
    } catch {
      return false;
    }
  };

  const handleCopy = async () => {
    const ok = await writeClipboard(embedSnippet);
    if (ok) {
      setCopied(true);
      toast({ title: "Copied", description: "Embed code copied to clipboard." });
      setTimeout(() => setCopied(false), 2000);
    } else {
      toast({ title: "Copy failed", description: "Select the snippet manually and press Ctrl+C.", variant: "destructive" });
    }
  };

  const copyMobile = async (platform: MobilePlatform) => {
    const ok = await writeClipboard(mobileSnippets[mobilePattern][platform]);
    if (ok) {
      setMobileCopied(true);
      toast({ title: "Copied", description: `${platform} (${mobilePattern}) snippet copied.` });
      setTimeout(() => setMobileCopied(false), 2000);
    } else {
      toast({ title: "Copy failed", description: "Select the snippet manually and press Ctrl+C.", variant: "destructive" });
    }
  };

  const copyEmbedUrl = async () => {
    const ok = await writeClipboard(embedUrl);
    if (ok) {
      setUrlCopied(true);
      toast({ title: "Copied", description: "Embed URL copied." });
      setTimeout(() => setUrlCopied(false), 2000);
    } else {
      toast({ title: "Copy failed", description: "Select the URL manually and press Ctrl+C.", variant: "destructive" });
    }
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
    <motion.div initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} className="space-y-6 sm:space-y-8 max-w-6xl">
      {/* Header, text-2xl on mobile so it doesn't dwarf the page on a phone */}
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-2xl sm:text-3xl font-semibold tracking-tight">Embed Widget</h1>
          <p className="text-sm sm:text-base text-muted-foreground mt-2">
            Set up your chatbot role, customize its appearance, then embed it on your website in seconds.
          </p>
        </div>
        <Link href="/app/help-embed">
          <Button className="rounded-full gap-2 px-5 w-full sm:w-auto shrink-0">
            <Wand2 className="w-4 h-4" />
            Help Me Embed
          </Button>
        </Link>
      </div>

      {/* Untrained-bot warning: shown only when the bot has no training data.
          Disappears automatically once a document/knowledge base is added. */}
      {!hasTrainingData && (
        <div className="rounded-2xl border border-amber-500/40 bg-amber-500/10 p-4 sm:p-5 flex flex-col sm:flex-row sm:items-center gap-3">
          <div className="flex items-start gap-3 flex-1 min-w-0">
            <AlertTriangle className="w-5 h-5 text-amber-500 shrink-0 mt-0.5" />
            <div>
              <p className="text-sm font-medium text-foreground">Your chatbot has no training data yet</p>
              <p className="text-xs sm:text-sm text-muted-foreground mt-0.5">
                Your chatbot will not be able to answer questions without training data. Visit the Training page to add your knowledge base.
              </p>
            </div>
          </div>
          <Link href="/app/upload" className="shrink-0">
            <Button variant="outline" className="rounded-full gap-2 border-amber-500/50 text-amber-600 dark:text-amber-400 hover:bg-amber-500/10 w-full sm:w-auto">
              <Upload className="w-4 h-4" />
              Go to Training
            </Button>
          </Link>
        </div>
      )}

      {/* ── Widget Status ──
          Top-level indicator that tells the operator at a glance whether the
          embed has been detected as live on an external domain yet. Drives
          the same `embedActive` state the InlineChatPreview header was using
          (it shows a small "Live" pill); promoting it here means new users
          aren't left wondering whether their installation worked. */}
      <div className="glass-card rounded-2xl border-border overflow-hidden">
        <div className="px-4 sm:px-6 py-3 sm:py-4 border-b border-border bg-muted/40">
          <h3 className="font-medium">Widget status</h3>
          <p className="text-xs text-muted-foreground mt-0.5">
            Detected automatically the first time the widget loads from an external domain.
          </p>
        </div>
        <div className="p-5 sm:p-6 flex items-center gap-3">
          <div className={`w-3 h-3 rounded-full flex-shrink-0 ${
            embedActive
              ? "bg-emerald-500 shadow-[0_0_0_3px_rgba(16,185,129,0.18)]"
              : "bg-amber-500/70"
          }`} />
          <div className="flex-1 min-w-0">
            {embedActive ? (
              <>
                <p className="text-sm font-medium">Active on the web</p>
                <p className="text-xs text-muted-foreground mt-0.5">
                  Your widget is loading and serving chat traffic on at least one external domain.
                </p>
              </>
            ) : (
              <>
                <p className="text-sm font-medium">Not detected yet</p>
                <p className="text-xs text-muted-foreground mt-0.5">
                  Paste the snippet below into a real (non-localhost) page. We'll flip this to active
                  the first time the widget loads from a public domain.
                </p>
              </>
            )}
          </div>
        </div>
      </div>

      {/* ── Mobile-only notice ──
          The full embed page is dense (role picker + customization + snippet
          + install guides + mobile-app code + allowed-domains + live preview).
          Trying to use it on a phone is unpleasant and nothing actionable
          here actually needs a phone (you're embedding the snippet on a
          website, which you build on a laptop). On mobile we show ONLY the
          page header, the widget-status card, and this notice, every other
          dashboard page still works on mobile. */}
      <div className="lg:hidden">
        <div className="glass-card rounded-2xl border-border p-6 flex flex-col items-center text-center gap-4">
          <div className="w-14 h-14 rounded-2xl bg-primary/10 flex items-center justify-center">
            <Monitor className="w-7 h-7 text-primary" />
          </div>
          <div>
            <p className="text-base font-semibold">Open this page on a desktop</p>
            <p className="text-sm text-muted-foreground mt-1.5 leading-relaxed">
              The Embed page is built for a larger screen. You'll be copying snippets,
              tweaking colors, and previewing a live chat side-by-side, so hop onto a
              laptop or desktop to set this up properly.
            </p>
            <p className="text-xs text-muted-foreground/80 mt-3 leading-relaxed">
              Every other page in the dashboard works fine on mobile, use the menu
              in the top-left to navigate.
            </p>
          </div>
        </div>
      </div>

      {/* Mobile only: once the widget is actually embedded on a site, show the
          live chatbot preview here. Before it's embedded we show nothing (no
          empty placeholder). The full setup UI stays desktop-only. */}
      {embedActive && (
        <div className="lg:hidden">
          <InlineChatPreview
            projectId={projectId}
            botName={config.bot_name}
            avatarUrl={config.avatar_url}
            welcomeMessage={config.welcome_message}
            themeColor={config.theme_color}
            embedActive={embedActive}
            starterQuestions={config.starter_questions || []}
          />
        </div>
      )}

      {/* Desktop-only: full embed page (everything below this line is hidden
          on phones via `hidden lg:grid`). */}
      <div className="hidden lg:grid lg:grid-cols-2 gap-6 lg:gap-8">
        {/* Left column */}
        <div className="space-y-6">

          {/* ── Chatbot Role ── */}
          <div className="glass-card rounded-2xl border-border overflow-hidden">
            <div className="px-4 sm:px-6 py-3 sm:py-4 border-b border-border bg-muted/40">
              <h3 className="font-medium">Chatbot role</h3>
              <p className="text-xs text-muted-foreground mt-0.5">
                Pick a preset to auto-fill the bot name and instructions.
              </p>
            </div>
            <div className="p-4 sm:p-6 space-y-5">
              <p className="text-xs text-muted-foreground">Choose the role your chatbot will play. The bot name and behaviour update automatically.</p>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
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
                    <span className="normal-case ml-1 text-muted-foreground/60">(tell the AI exactly how to behave)</span>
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
            <div className="px-4 sm:px-6 py-3 sm:py-4 border-b border-border bg-muted/40">
              <h3 className="font-medium">Basic customization</h3>
              <p className="text-xs text-muted-foreground mt-0.5">
                Project picker + bot name, welcome message, and theme color.
              </p>
            </div>
            <div className="p-4 sm:p-6 space-y-5">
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
                {/* Bug 6 fix: this field is also editable on Customization. */}
                <p className="text-xs text-muted-foreground/60 mt-1.5">
                  Auto-filled when you pick a role, but you can always edit it.{" "}
                  Also editable on <Link href="/app/customization"><a className="underline hover:text-foreground">Customization</a></Link>.
                </p>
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
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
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

        {/* Right column, Embed + Preview */}
        <div className="lg:sticky lg:top-6 self-start space-y-5">

          {/* ── Embed Snippet ── */}
          {/* Standardised header to match other dashboard pages
              (px-6 py-4 + bg-muted/40 + h3 font-medium + xs muted desc).
              Earlier this section had a showy gradient header with an icon
              chip and "1 STEP" badge, it stuck out as inconsistent. */}
          <div className="glass-card rounded-2xl border-border overflow-hidden">
            <div className="px-4 sm:px-6 py-3 sm:py-4 border-b border-border bg-muted/40">
              <h3 className="font-medium">Embed your chatbot</h3>
              <p className="text-xs text-muted-foreground mt-0.5">
                Choose where your assistant should live, then copy the code.
              </p>
              {/* Website / App selector, Website is the default. */}
              <div className="mt-3 grid grid-cols-2 gap-1 p-1 rounded-xl bg-muted/40 border border-border">
                {([
                  { id: "website", label: "Website", Icon: Globe },
                  { id: "app", label: "App", Icon: Smartphone },
                ] as const).map((opt) => (
                  <button
                    key={opt.id}
                    type="button"
                    onClick={() => setEmbedTab(opt.id)}
                    className={`flex items-center justify-center gap-1.5 px-3 py-2 rounded-lg text-sm font-semibold transition ${
                      embedTab === opt.id
                        ? "bg-background text-foreground shadow-sm"
                        : "text-muted-foreground hover:text-foreground"
                    }`}
                  >
                    <opt.Icon className="w-3.5 h-3.5" /> {opt.label}
                  </button>
                ))}
              </div>
            </div>

            {embedTab === "website" && (
            <div className="p-5 sm:p-6 space-y-4">
              {/* Pattern toggle, Widget (floating bubble) vs Full Screen (iframe) */}
              <div>
                <p className="text-[10px] font-semibold uppercase tracking-wider text-muted-foreground mb-1.5">Pattern</p>
                <div className="grid grid-cols-2 gap-1 p-1 rounded-xl bg-muted/40 border border-border">
                  {([
                    { id: "widget",     label: "Widget",       hint: "Floating bubble + popup" },
                    { id: "fullscreen", label: "Full Screen",  hint: "Iframe inside a page" },
                  ] as const).map((opt) => (
                    <button
                      key={opt.id}
                      type="button"
                      onClick={() => setWebPattern(opt.id)}
                      className={`px-3 py-2 rounded-lg text-left transition ${
                        webPattern === opt.id
                          ? "bg-background text-foreground shadow-sm"
                          : "text-muted-foreground hover:text-foreground"
                      }`}
                    >
                      <p className="text-[12px] font-semibold leading-tight">{opt.label}</p>
                      <p className="text-[10px] text-muted-foreground mt-0.5 leading-tight">{opt.hint}</p>
                    </button>
                  ))}
                </div>
              </div>

              {/* Instruction steps */}
              <div className="rounded-xl bg-muted/20 border border-border divide-y divide-border overflow-hidden">
                {(webPattern === "widget" ? [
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
                ] : [
                  {
                    n: "1",
                    label: "Copy the iframe snippet",
                    text: <>Same chat as the widget, just rendered as a full panel instead of a bubble.</>,
                  },
                  {
                    n: "2",
                    label: "Pick a container",
                    text: <>Drop it inside any <code className="text-[11px] bg-muted px-1.5 py-0.5 rounded font-mono text-primary/80">{`<div>`}</code> on your page (e.g. a dedicated "Help" or "Ask AI" page).</>,
                  },
                  {
                    n: "3",
                    label: "Adjust size",
                    text: <>Tweak <code className="text-[11px] bg-muted px-1.5 py-0.5 rounded font-mono text-primary/80">width</code> / <code className="text-[11px] bg-muted px-1.5 py-0.5 rounded font-mono text-primary/80">height</code> in the inline style to fit your layout (the iframe is responsive by default).</>,
                  },
                ]).map(({ n, label, text }) => (
                  <div key={n} className="flex items-start gap-3.5 px-4 py-3">
                    <span className="w-5 h-5 rounded-full bg-primary/25 border border-primary/35 text-primary text-[10px] font-black flex items-center justify-center flex-shrink-0 mt-0.5">{n}</span>
                    <div>
                      <p className="text-xs font-semibold text-foreground/90 mb-0.5">{label}</p>
                      <p className="text-[11px] text-muted-foreground leading-relaxed">{text}</p>
                    </div>
                  </div>
                ))}
              </div>

              {/* Bug 3 fix: warn loudly when the snippet points at localhost.
                  Pasting a localhost snippet on a production site silently
                  fails because the visitor's browser can't reach localhost. */}
              {isLocalBackend && (
                <div className="rounded-xl border border-amber-500/30 bg-amber-500/10 px-4 py-3 text-xs">
                  <p className="font-medium text-amber-700 dark:text-amber-400">
                    Snippet points at <code className="font-mono">{base}</code>
                  </p>
                  <p className="text-muted-foreground mt-0.5">
                    That URL only works from your own machine. Before deploying, replace it with your
                    publicly reachable backend URL (the one your customers' browsers can hit).
                  </p>
                </div>
              )}

              {/* Bug 10 fix: surface CORS guidance prominently, it's the
                  single most common cause of "the widget loads but says
                  Failed to send" reports. */}
              <div className="rounded-xl border border-border bg-muted/30 px-4 py-3 text-xs flex gap-3">
                <Globe className="w-4 h-4 text-muted-foreground shrink-0 mt-0.5" />
                <div>
                  <p className="font-medium">Before embedding on a customer domain</p>
                  <p className="text-muted-foreground mt-0.5">
                    Make sure <code className="font-mono">CORS_ORIGINS</code> in your backend env includes that domain
                    (or <code className="font-mono">*</code> to allow all). Without it the widget will fail
                    silently in the browser console.
                  </p>
                </div>
              </div>

              {/* Code block, masked preview */}
              <div className="relative rounded-xl overflow-hidden border border-border bg-[#0d0d14] group cursor-pointer" onClick={handleCopy}>
                {/* Traffic lights + an always-visible copy button (high contrast on
                    the dark code box, so it reads clearly in both light and dark mode). */}
                <div className="flex items-center justify-between px-3.5 py-2.5 border-b border-white/[0.06] bg-white/[0.015]">
                  <div className="flex items-center gap-1.5">
                    <span className="w-2.5 h-2.5 rounded-full bg-red-500/60" />
                    <span className="w-2.5 h-2.5 rounded-full bg-yellow-500/60" />
                    <span className="w-2.5 h-2.5 rounded-full bg-green-500/60" />
                  </div>
                  <button
                    type="button"
                    onClick={(e) => { e.stopPropagation(); handleCopy(); }}
                    aria-label="Copy snippet"
                    className="flex items-center gap-1 text-[11px] font-medium text-white/80 hover:text-white bg-white/10 hover:bg-white/20 border border-white/15 px-2 py-1 rounded-md transition-colors"
                  >
                    {copied ? <><CheckCircle2 className="w-3 h-3" /> Copied</> : <><Copy className="w-3 h-3" /> Copy</>}
                  </button>
                </div>
                <div className="px-4 py-3.5 font-mono text-[11px] text-blue-300/70 whitespace-nowrap overflow-hidden select-none leading-relaxed group-hover:text-blue-300/90 transition-colors duration-200">
                  {embedSnippet}
                </div>
                {/* Right fade mask, lifts slightly on hover */}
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

              {/* CORS note removed, now surfaced prominently above (Bug 10 fix). */}
            </div>
            )}

            {embedTab === "app" && (
            <div className="p-5 sm:p-6 space-y-3">
              <p className="text-xs text-muted-foreground">
                Pick your platform and embed style, then copy the code into your app. Your bot's address is already baked into the snippet.
              </p>

              {/* Pattern toggle, let the user pick fullscreen page vs floating widget */}
              <div>
                <p className="text-[10px] font-semibold uppercase tracking-wider text-muted-foreground mb-1.5">Pattern</p>
                <div className="grid grid-cols-2 gap-1 p-1 rounded-xl bg-muted/40 border border-border">
                  {([
                    { id: "fullscreen", label: "Full Screen",       hint: "Dedicated chat page" },
                    { id: "widget",     label: "Widget (FAB)",      hint: "Floating button + sheet" },
                  ] as const).map((opt) => (
                    <button
                      key={opt.id}
                      type="button"
                      onClick={() => setMobilePattern(opt.id)}
                      className={`px-3 py-2 rounded-lg text-left transition ${
                        mobilePattern === opt.id
                          ? "bg-background text-foreground shadow-sm"
                          : "text-muted-foreground hover:text-foreground"
                      }`}
                    >
                      <p className="text-[12px] font-semibold leading-tight">{opt.label}</p>
                      <p className="text-[10px] text-muted-foreground mt-0.5 leading-tight">{opt.hint}</p>
                    </button>
                  ))}
                </div>
              </div>

              {/* Platform tabs, 2×2 on mobile (4 buttons squeezed into one
                  row become unreadable on phones), 4-up on sm+. min-h-[44px]
                  meets the iOS tap-target standard for thumb taps. */}
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-1 p-1 rounded-xl bg-muted/40 border border-border">
                {([
                  { id: "ios",         label: "iOS"        },
                  { id: "android",     label: "Android"    },
                  { id: "reactNative", label: "React Native" },
                  { id: "flutter",     label: "Flutter"    },
                ] as const).map((p) => (
                  <button
                    key={p.id}
                    type="button"
                    onClick={() => setMobilePlatform(p.id)}
                    className={`px-2 py-2 min-h-[40px] sm:min-h-0 rounded-lg text-[11px] font-semibold transition ${
                      mobilePlatform === p.id
                        ? "bg-background text-foreground shadow-sm"
                        : "text-muted-foreground hover:text-foreground"
                    }`}
                  >
                    {p.label}
                  </button>
                ))}
              </div>

              {/* Snippet block */}
              <div className="relative rounded-xl overflow-hidden border border-border bg-[#0d0d14]">
                <div className="flex items-center justify-between gap-2 px-3.5 py-2 border-b border-white/[0.06] bg-white/[0.015]">
                  <div className="flex items-center gap-1.5">
                    <span className="w-2.5 h-2.5 rounded-full bg-red-500/60" />
                    <span className="w-2.5 h-2.5 rounded-full bg-yellow-500/60" />
                    <span className="w-2.5 h-2.5 rounded-full bg-green-500/60" />
                  </div>
                  <span className="text-[10px] font-mono text-white/40 uppercase tracking-wider">
                    {mobilePlatform === "reactNative" ? "react native" : mobilePlatform} · {mobilePattern}
                  </span>
                </div>
                <pre className="px-4 py-3 font-mono text-[11px] text-blue-300/80 leading-relaxed overflow-x-auto whitespace-pre m-0 max-h-72">
                  {mobileSnippets[mobilePattern][mobilePlatform]}
                </pre>
                <button
                  type="button"
                  onClick={() => copyMobile(mobilePlatform)}
                  className={`absolute top-1.5 right-2 z-10 flex items-center gap-1 text-[11px] font-semibold border px-2.5 py-1 rounded-md shadow-md transition-all duration-200 active:scale-95 ${
                    mobileCopied
                      ? "bg-green-600 text-white border-green-600"
                      : "bg-primary text-white border-primary hover:bg-primary/90 hover:shadow-lg"
                  }`}
                >
                  {mobileCopied
                    ? <><CheckCircle2 className="w-3 h-3" /> Copied!</>
                    : <><Copy className="w-3 h-3" /> Copy</>
                  }
                </button>
              </div>

              {/* Full-width Copy Snippet button */}
              <button
                type="button"
                onClick={() => copyMobile(mobilePlatform)}
                className={`w-full h-11 rounded-xl text-sm font-semibold flex items-center justify-center gap-2 transition-all duration-300 focus:outline-none focus-visible:ring-2 focus-visible:ring-primary/50 ${
                  mobileCopied
                    ? "bg-green-600/90 text-white shadow-lg shadow-green-700/30"
                    : "bg-primary text-primary-foreground hover:bg-primary/90 shadow-lg shadow-primary/25 hover:shadow-primary/40 hover:scale-[1.01] active:scale-[0.99]"
                }`}
              >
                {mobileCopied
                  ? <><CheckCircle2 className="w-4 h-4" /> Snippet Copied!</>
                  : <><Copy className="w-4 h-4" /> Copy {mobilePlatform === "reactNative" ? "React Native" : mobilePlatform.charAt(0).toUpperCase() + mobilePlatform.slice(1)} Snippet</>
                }
              </button>

            </div>
            )}
          </div>

          {/* Live Preview, always visible on lg+ (it's the centerpiece of
              the side column there). On mobile it's collapsible because the
              chat panel is ~500 px tall and dominates a phone screen, making
              it hard to reach the rest of the page. Toggle button visible
              only below lg; component is rendered once and just hidden via
              CSS when collapsed so its state survives toggling. */}
          <button
            type="button"
            onClick={() => setMobilePreviewOpen((v) => !v)}
            className="lg:hidden w-full h-11 rounded-xl border border-border bg-muted/40 text-sm font-medium flex items-center justify-center gap-2 hover:bg-muted transition"
          >
            <MessageSquare className="w-4 h-4" />
            {mobilePreviewOpen ? "Hide live preview" : "Show live preview"}
          </button>
          <div className={mobilePreviewOpen ? "" : "hidden lg:block"}>
            <InlineChatPreview
              projectId={projectId}
              botName={config.bot_name}
              avatarUrl={config.avatar_url}
              welcomeMessage={config.welcome_message}
              themeColor={config.theme_color}
              embedActive={embedActive}
              starterQuestions={config.starter_questions || []}
            />
          </div>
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
  projectId, botName, avatarUrl = "", welcomeMessage, themeColor, embedActive,
  starterQuestions = [],
}: {
  projectId: string;
  botName: string;
  avatarUrl?: string;
  welcomeMessage: string;
  themeColor: string;
  embedActive: boolean;
  starterQuestions?: string[];
}) {
  const [messages, setMessages] = useState<ChatMsg[]>([]);
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const [sessionId, setSessionId] = useState<string | null>(null);
  // Hide starter pills the moment the user sends anything.
  const [startersDismissed, setStartersDismissed] = useState(false);
  // Quick questions read from the SAME source the live widget uses
  // (/api/widget/config) so the preview always matches the real chatbot. Falls
  // back to the prop if the live config hasn't loaded yet.
  const [previewStarters, setPreviewStarters] = useState<string[]>([]);
  const effectiveStarters = previewStarters.length > 0 ? previewStarters : starterQuestions;
  const [listening, setListening] = useState(false);
  const endRef = { current: null as HTMLDivElement | null };

  // Resolve the bot's ACTUAL theme palette (same source/precedence the live
  // widget uses) so the preview looks exactly like the selected theme. These
  // are explicit hex colors, so the preview is also immune to the dashboard's
  // light/dark mode (no CSS-variable bleed / flicker).
  const [palette, setPalette] = useState<ResolvedPalette>(() => resolveChatTheme(undefined, { theme_color: themeColor }));
  // The selected chatbot symbol (preset icon style), fetched with the config so
  // the preview header shows the same symbol as the live widget.
  const [iconStyle, setIconStyle] = useState("");
  useEffect(() => {
    if (!projectId) return;
    let cancelled = false;
    // X-BotPlexus-Test marks this as the in-dashboard preview so the backend
    // never counts it as a real external embed ("Active on the web").
    fetch(`/api/widget/config?project_id=${projectId}`, { headers: { "X-BotPlexus-Test": "1" } })
      .then((r) => (r.ok ? r.json() : null))
      .then((cfg) => {
        if (cancelled || !cfg) return;
        setPalette(resolveChatTheme(cfg.chat_theme, {
          theme_color: themeColor || cfg.theme_color,
          bg_color: cfg.bg_color,
          bot_msg_color: cfg.bot_msg_color,
          user_msg_color: cfg.user_msg_color,
          text_color: cfg.text_color,
          input_bg_color: cfg.input_bg_color,
        }));
        setIconStyle(typeof cfg.icon_style === "string" ? cfg.icon_style : "");
        setPreviewStarters(toStarterStrings(cfg.starter_questions));
      })
      .catch(() => { /* keep light default */ });
    return () => { cancelled = true; };
  }, [projectId, themeColor]);

  // ── Voice input (Web Speech API) ────────────────────────────────────────
  // Browser exposes either SpeechRecognition (Edge/Safari) or webkitSpeechRecognition (Chrome).
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  const SpeechRec: any = typeof window !== "undefined"
    ? ((window as unknown as { SpeechRecognition?: unknown; webkitSpeechRecognition?: unknown }).SpeechRecognition
        ?? (window as unknown as { SpeechRecognition?: unknown; webkitSpeechRecognition?: unknown }).webkitSpeechRecognition
        ?? null)
    : null;
  const voiceSupported = !!SpeechRec;
  // Refs avoid the re-render hops that made dictation feel laggy.
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  const recRef = { current: null as any };
  const baseTextRef = { current: "" };
  const finalisedRef = { current: "" };
  const userStoppedRef = { current: false };

  function toggleListening() {
    if (listening) {
      userStoppedRef.current = true;
      try { recRef.current?.stop(); } catch { /* ignore */ }
      setListening(false);
      return;
    }
    if (!SpeechRec) return;
    try {
      // eslint-disable-next-line @typescript-eslint/no-explicit-any
      const rec: any = new SpeechRec();
      rec.lang = "en-US";
      // continuous:false, Chrome/Edge stream interim results word-by-word in
      // single-utterance mode and auto-stop on silence (~1-2s). continuous:true
      // caused many Chromium builds to buffer interim results until the
      // utterance boundary, making transcription look batched.
      rec.continuous = false;
      rec.interimResults = true;
      rec.maxAlternatives = 1;
      baseTextRef.current = input.trimEnd();
      finalisedRef.current = "";
      userStoppedRef.current = false;
      const sep = baseTextRef.current ? " " : "";

      // eslint-disable-next-line @typescript-eslint/no-explicit-any
      rec.onresult = (ev: any) => {
        let newlyFinal = "";
        let interim = "";
        for (let i = ev.resultIndex; i < ev.results.length; i++) {
          const r = ev.results[i];
          if (r.isFinal) newlyFinal += r[0].transcript;
          else interim += r[0].transcript;
        }
        if (newlyFinal) finalisedRef.current += newlyFinal;
        setInput(baseTextRef.current + sep + finalisedRef.current + interim);
      };
      // eslint-disable-next-line @typescript-eslint/no-explicit-any
      rec.onerror = (ev: any) => {
        if (ev?.error === "not-allowed" || ev?.error === "audio-capture") {
          userStoppedRef.current = true;
          setListening(false);
        }
      };
      rec.onend = () => {
        // User tapped stop → finalize. Otherwise the session ended on a brief
        // pause, so relaunch it to keep listening continuously until the user
        // actually stops (fixes the mic cutting off mid-sentence).
        if (userStoppedRef.current) { setListening(false); return; }
        try { rec.start(); } catch { setListening(false); }
      };
      rec.start();
      recRef.current = rec;
      setListening(true);
    } catch {
      setListening(false);
    }
  }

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

  // Scroll only the messages container, NOT the page. The previous
  // `scrollIntoView` call on the sentinel scrolled every ancestor scroll
  // root, which on /embed dragged the whole dashboard page down to the
  // chat preview as soon as the welcome message was set on mount.
  useEffect(() => {
    const sentinel = endRef.current;
    if (!sentinel) return;
    // The .overflow-y-auto messages list is the sentinel's direct parent.
    const list = sentinel.parentElement;
    if (list) list.scrollTop = list.scrollHeight;
  }, [messages, sending]);

  async function send(overrideText?: string) {
    const q = (overrideText ?? input).trim();
    if (!q || sending || !projectId) return;
    setInput("");
    setStartersDismissed(true);  // hide the pill bar after first send
    setMessages((m) => [...m, { role: "user", text: q }]);
    setSending(true);
    try {
      const body: Record<string, string> = { project_id: projectId, question: q };
      if (sessionId) body.session_id = sessionId;

      const res = await fetch("/api/widget/query", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-BotPlexus-Test": "1" },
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

  const previewBorder = palette.dark ? "rgba(255,255,255,0.12)" : "rgba(0,0,0,0.08)";
  const HeaderSym = PREVIEW_ICONS[iconStyle] || MessageSquare;

  return (
    <div className="space-y-2">
      <p className="text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">Live preview</p>
      {/* Presentation frame, gives the panel the look of sitting on a real
          site, so it reads as a live chatbot rather than a plain box. */}
      <div className="relative rounded-2xl border border-border bg-gradient-to-br from-muted/40 via-muted/15 to-transparent p-4 sm:p-6 flex justify-center">
        {/* Real widget panel — fixed LIGHT colors + colorScheme:light so it always
            matches the embedded widget's default appearance and never flips/flickers
            with the dashboard's light/dark mode (Bug 1/4). */}
        <div className="w-full max-w-[384px] border rounded-[22px] flex flex-col overflow-hidden shadow-2xl" style={{ height: 560, colorScheme: palette.dark ? "dark" : "light", background: palette.panelBg, borderColor: previewBorder }}>
          {/* Header */}
          <div
            className="px-4 py-3 flex items-center justify-between flex-shrink-0"
            style={{ backgroundColor: themeColor }}
          >
            <div className="flex items-center gap-2.5 min-w-0">
              <div className="w-8 h-8 rounded-full bg-white/25 flex items-center justify-center overflow-hidden flex-shrink-0">
                {avatarUrl
                  ? <img src={avatarUrl} alt="" className="w-full h-full object-cover" />
                  : <HeaderSym className="w-4 h-4 text-white" />}
              </div>
              <div className="min-w-0">
                <p className="text-sm font-semibold text-white truncate leading-tight">{botName || "Assistant"}</p>
                <p className="text-[10px] text-white/80 flex items-center gap-1 leading-tight mt-0.5">
                  <span className="w-1.5 h-1.5 rounded-full bg-green-300" /> Online
                </p>
              </div>
            </div>
            <div className="flex items-center gap-2 flex-shrink-0">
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
      <div className="flex-1 overflow-y-auto p-4 space-y-3" style={{ background: palette.panelBg }}>
        {messages.map((msg, i) => (
          <div key={i} className={`flex flex-col ${msg.role === "user" ? "items-end" : "items-start"}`}>
            <div
              className={`max-w-[82%] rounded-2xl px-3.5 py-2.5 text-sm leading-relaxed whitespace-pre-wrap ${
                msg.role === "user"
                  ? "text-white rounded-br-sm"
                  : "rounded-bl-sm"
              }`}
              style={msg.role === "user" ? { backgroundColor: themeColor } : { backgroundColor: palette.botMsgBg, color: palette.textColor }}
            >
              {msg.text}
            </div>
            {/* Low confidence note, operator-only signal. Shown ONLY in the
                dashboard preview (this component) so the owner can spot
                weak answers while testing. End-user widgets never display
                it (it's stripped from the SSE/HTTP response paths and the
                widget never renders any such flag). */}
            {msg.role === "bot" && msg.lowConfidence && (
              <p className="text-[10px] text-muted-foreground/60 mt-1 ml-1">
                ⚠ Low confidence, visible to you, not to end-users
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
                    className="text-[11px] px-2.5 py-1 rounded-full border border-slate-200 bg-white hover:bg-slate-50 text-slate-500 hover:text-slate-800 transition-colors"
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
            <div className="rounded-2xl rounded-bl-sm px-3.5 py-2.5 flex items-center gap-1.5" style={{ background: palette.botMsgBg }}>
              <span className="w-1.5 h-1.5 rounded-full animate-bounce" style={{ background: palette.textColor, opacity: 0.5, animationDelay: "0ms" }} />
              <span className="w-1.5 h-1.5 rounded-full animate-bounce" style={{ background: palette.textColor, opacity: 0.5, animationDelay: "150ms" }} />
              <span className="w-1.5 h-1.5 rounded-full animate-bounce" style={{ background: palette.textColor, opacity: 0.5, animationDelay: "300ms" }} />
            </div>
          </div>
        )}
        <div ref={(el) => { endRef.current = el; }} />
      </div>

      {/* Starter-question pills, pinned above the input. Each pill is
          content-width and left-aligned (items-start prevents the default
          flex-stretch behaviour from making them full-width). */}
      {!startersDismissed && effectiveStarters.length > 0 && (
        <div
          className="px-4 pt-3 pb-1 flex flex-col items-start gap-1.5 border-t"
          style={{ maxHeight: "40vh", overflowY: "auto", background: palette.panelBg, borderColor: previewBorder }}
        >
          {effectiveStarters.slice(0, 4).map((q) => (
            <button
              key={q}
              type="button"
              onClick={() => send(q)}
              disabled={sending || !projectId}
              className="self-start px-3 py-1.5 rounded-full text-xs font-medium border transition-all hover:-translate-y-0.5 disabled:opacity-40 disabled:hover:translate-y-0 text-left whitespace-normal break-words"
              style={{
                width: "max-content",
                maxWidth: "90%",
                borderColor: themeColor,
                color: themeColor,
                background: `${themeColor}0d`,
              }}
              onMouseEnter={(e) => { e.currentTarget.style.background = `${themeColor}24`; }}
              onMouseLeave={(e) => { e.currentTarget.style.background = `${themeColor}0d`; }}
            >
              {q}
            </button>
          ))}
        </div>
      )}

      {/* Input */}
      <div className="px-4 py-3 border-t flex items-center gap-2" style={{ background: palette.panelBg, borderColor: previewBorder }}>
        <input
          className="flex-1 rounded-xl px-3.5 py-2 text-sm outline-none focus:ring-2 placeholder:opacity-50"
          style={{ background: palette.inputBg, color: palette.textColor }}
          placeholder={listening ? "Listening…" : "Type a message…"}
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } }}
          disabled={sending || !projectId}
        />
        {voiceSupported && (
          <button
            type="button"
            onClick={toggleListening}
            disabled={sending || !projectId}
            aria-label={listening ? "Stop voice input" : "Start voice input"}
            title={listening ? "Stop voice input" : "Start voice input"}
            className={`w-9 h-9 rounded-xl flex items-center justify-center border transition-all disabled:opacity-40 ${listening ? "text-white animate-pulse" : ""}`}
            style={listening
              ? { backgroundColor: themeColor, borderColor: themeColor }
              : { borderColor: previewBorder, color: palette.textColor }}
          >
            {listening ? <MicOff className="w-4 h-4" /> : <Mic className="w-4 h-4" />}
          </button>
        )}
        <button
          onClick={() => send()}
          disabled={sending || !input.trim() || !projectId}
          className="w-9 h-9 rounded-xl flex items-center justify-center text-white transition-opacity disabled:opacity-40"
          style={{ backgroundColor: themeColor }}
        >
          <ArrowRight className="w-4 h-4" />
        </button>
      </div>

      {!projectId && (
        <p className="text-center text-xs py-2 border-t" style={{ color: palette.textColor, opacity: 0.55, borderColor: previewBorder }}>
          Select a project to enable preview
        </p>
      )}

      {/* Branding — shown exactly like the real widget (plain text, not a link). */}
      <div className="text-center text-[11px] py-2 border-t select-none" style={{ color: palette.textColor, opacity: 0.6, borderColor: previewBorder }}>
        Powered by BotPlexus
      </div>
        </div>
      </div>
    </div>
  );
}
