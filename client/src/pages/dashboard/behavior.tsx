import { useState, useEffect } from "react";
import { motion } from "framer-motion";
import {
  Save, Loader2, Smile, Briefcase, Zap, Heart,
  AlignLeft, AlignJustify, BookOpen,
  ShieldCheck, MessageSquareOff, Check, Globe, X, BrainCircuit, LayoutTemplate,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { FormPageSkeleton } from "@/components/skeletons";
import { Label } from "@/components/ui/label";
import { useToast } from "@/hooks/use-toast";
import { useAuth } from "@/hooks/useAuth";
import { usePlan } from "@/hooks/usePlan";
import { Link, useLocation } from "wouter";

// ── Types ──────────────────────────────────────────────────────────────────────
interface BehaviorConfig {
  welcome_message: string;
  greeting: string;
  fallback_answer: string;
  personality: string;
  language: string;
  response_length: string;
  use_emojis: boolean;
  strict_mode: boolean;
  custom_instructions: string;
  topics_to_avoid: string;
  enable_actions: boolean;
  pii_mode: string;
  moderation_level: string;
}

// ── Constants ─────────────────────────────────────────────────────────────────
const PERSONALITIES = [
  {
    value: "friendly",
    label: "Friendly",
    desc: "Warm, approachable, and conversational.",
    Icon: Smile,
  },
  {
    value: "formal",
    label: "Formal",
    desc: "Professional, precise, and structured.",
    Icon: Briefcase,
  },
  {
    value: "concise",
    label: "Concise",
    desc: "Brief, direct, and to the point.",
    Icon: Zap,
  },
  {
    value: "supportive",
    label: "Supportive",
    desc: "Empathetic, encouraging, and patient.",
    Icon: Heart,
  },
];

const RESPONSE_LENGTHS = [
  {
    value: "short",
    label: "Short",
    desc: "1–2 sentences. Best for quick FAQs.",
    Icon: AlignLeft,
  },
  {
    value: "medium",
    label: "Medium",
    desc: "A short paragraph. Balanced detail.",
    Icon: AlignJustify,
  },
  {
    value: "detailed",
    label: "Detailed",
    desc: "Full explanation. Best for complex topics.",
    Icon: BookOpen,
  },
];

const LANGUAGES = [
  { value: "en", label: "English" },
  { value: "es", label: "Spanish" },
  { value: "fr", label: "French" },
  { value: "de", label: "German" },
  { value: "hi", label: "Hindi" },
  { value: "pt", label: "Portuguese" },
  { value: "zh", label: "Chinese" },
  { value: "ar", label: "Arabic" },
  { value: "ja", label: "Japanese" },
  { value: "ko", label: "Korean" },
];

// ── World language browser (grouped by region) ────────────────────────────────
const REGION_LANGUAGES: Record<string, { value: string; label: string }[]> = {
  India: [
    { value: "hi", label: "Hindi" },
    { value: "bn", label: "Bengali" },
    { value: "te", label: "Telugu" },
    { value: "mr", label: "Marathi" },
    { value: "ta", label: "Tamil" },
    { value: "ur", label: "Urdu" },
    { value: "gu", label: "Gujarati" },
    { value: "kn", label: "Kannada" },
    { value: "ml", label: "Malayalam" },
    { value: "pa", label: "Punjabi" },
    { value: "or", label: "Odia" },
    { value: "as", label: "Assamese" },
    { value: "ne", label: "Nepali" },
    { value: "si", label: "Sinhala" },
    { value: "sa", label: "Sanskrit" },
  ],
  Asia: [
    { value: "zh", label: "Chinese (Mandarin)" },
    { value: "ja", label: "Japanese" },
    { value: "ko", label: "Korean" },
    { value: "th", label: "Thai" },
    { value: "vi", label: "Vietnamese" },
    { value: "id", label: "Indonesian" },
    { value: "ms", label: "Malay" },
    { value: "tl", label: "Filipino" },
    { value: "my", label: "Burmese" },
    { value: "km", label: "Khmer" },
    { value: "lo", label: "Lao" },
    { value: "mn", label: "Mongolian" },
    { value: "kk", label: "Kazakh" },
    { value: "uz", label: "Uzbek" },
    { value: "tk", label: "Turkmen" },
  ],
  "North America": [
    { value: "en", label: "English" },
    { value: "es", label: "Spanish (Mexico)" },
    { value: "fr", label: "French (Canada)" },
    { value: "ht", label: "Haitian Creole" },
  ],
  "South America": [
    { value: "es", label: "Spanish" },
    { value: "pt", label: "Portuguese (Brazil)" },
    { value: "qu", label: "Quechua" },
    { value: "gn", label: "Guaraní" },
    { value: "ay", label: "Aymara" },
  ],
  Europe: [
    { value: "en", label: "English" },
    { value: "fr", label: "French" },
    { value: "de", label: "German" },
    { value: "es", label: "Spanish" },
    { value: "it", label: "Italian" },
    { value: "pt", label: "Portuguese" },
    { value: "ru", label: "Russian" },
    { value: "pl", label: "Polish" },
    { value: "nl", label: "Dutch" },
    { value: "sv", label: "Swedish" },
    { value: "no", label: "Norwegian" },
    { value: "da", label: "Danish" },
    { value: "fi", label: "Finnish" },
    { value: "cs", label: "Czech" },
    { value: "sk", label: "Slovak" },
    { value: "hu", label: "Hungarian" },
    { value: "ro", label: "Romanian" },
    { value: "bg", label: "Bulgarian" },
    { value: "el", label: "Greek" },
    { value: "hr", label: "Croatian" },
    { value: "sr", label: "Serbian" },
    { value: "uk", label: "Ukrainian" },
    { value: "lt", label: "Lithuanian" },
    { value: "lv", label: "Latvian" },
    { value: "et", label: "Estonian" },
    { value: "sl", label: "Slovenian" },
    { value: "is", label: "Icelandic" },
    { value: "ga", label: "Irish" },
    { value: "cy", label: "Welsh" },
    { value: "eu", label: "Basque" },
    { value: "ca", label: "Catalan" },
    { value: "mt", label: "Maltese" },
  ],
  Africa: [
    { value: "ar", label: "Arabic" },
    { value: "sw", label: "Swahili" },
    { value: "am", label: "Amharic" },
    { value: "ha", label: "Hausa" },
    { value: "yo", label: "Yoruba" },
    { value: "ig", label: "Igbo" },
    { value: "zu", label: "Zulu" },
    { value: "xh", label: "Xhosa" },
    { value: "af", label: "Afrikaans" },
    { value: "so", label: "Somali" },
    { value: "fr", label: "French" },
    { value: "pt", label: "Portuguese" },
    { value: "mg", label: "Malagasy" },
    { value: "rw", label: "Kinyarwanda" },
    { value: "sn", label: "Shona" },
    { value: "st", label: "Sesotho" },
  ],
  "Middle East": [
    { value: "ar", label: "Arabic" },
    { value: "he", label: "Hebrew" },
    { value: "fa", label: "Persian (Farsi)" },
    { value: "tr", label: "Turkish" },
    { value: "ku", label: "Kurdish" },
    { value: "ps", label: "Pashto" },
  ],
};

// Flat lookup: language code → display label (used for "Selected language:" line)
const LANG_LABELS: Record<string, string> = Object.fromEntries(
  [...LANGUAGES, ...Object.values(REGION_LANGUAGES).flat()].map(({ value, label }) => [value, label])
);

// ── Language modal ─────────────────────────────────────────────────────────────
function LanguageModal({
  current, onSelect, onClose,
}: {
  current: string;
  onSelect: (value: string) => void;
  onClose: () => void;
}) {
  const [region, setRegion] = useState<string | null>(null);
  const regionNames = Object.keys(REGION_LANGUAGES);
  const langList = region ? REGION_LANGUAGES[region] : [];

  return (
    <div
      className="fixed inset-0 z-[9999] flex items-center justify-center p-4"
      style={{ background: "rgba(0,0,0,0.72)", backdropFilter: "blur(6px)" }}
      onClick={(e) => { if (e.target === e.currentTarget) onClose(); }}
    >
      <motion.div
        initial={{ opacity: 0, scale: 0.96, y: 8 }}
        animate={{ opacity: 1, scale: 1, y: 0 }}
        transition={{ duration: 0.15 }}
        className="bg-card border border-border rounded-2xl w-full max-w-2xl shadow-2xl overflow-hidden flex flex-col"
        style={{ maxHeight: "85vh" }}
      >
        {/* Header */}
        <div className="flex items-center justify-between px-5 py-4 border-b border-border flex-shrink-0">
          <div className="flex items-center gap-2">
            <Globe className="w-4 h-4 text-primary" />
            <h3 className="font-semibold text-sm">Select Language</h3>
            <span className="text-xs text-muted-foreground ml-1">Browse by region</span>
          </div>
          <button
            onClick={onClose}
            className="w-7 h-7 rounded-lg hover:bg-muted flex items-center justify-center transition-colors"
          >
            <X size={15} />
          </button>
        </div>

        <div className="p-5 space-y-4 overflow-y-auto flex-1">
          {/* Region selector */}
          <div>
            <p className="text-xs text-muted-foreground uppercase tracking-wide mb-3">Region</p>
            <div className="grid grid-cols-3 sm:grid-cols-4 gap-2">
              {regionNames.map((r) => {
                const isActive = region === r;
                const hasSelected = REGION_LANGUAGES[r].some((l) => l.value === current);
                return (
                  <button
                    key={r}
                    type="button"
                    onClick={() => setRegion(isActive ? null : r)}
                    className={`relative py-2.5 px-3 rounded-xl border text-sm font-medium transition-all text-left ${
                      isActive
                        ? "border-primary bg-primary/10 text-primary"
                        : "border-border bg-background text-muted-foreground hover:border-border hover:bg-muted/50"
                    }`}
                  >
                    {r}
                    {hasSelected && !isActive && (
                      <span className="absolute top-1.5 right-1.5 w-2 h-2 rounded-full bg-primary/60" />
                    )}
                  </button>
                );
              })}
            </div>
          </div>

          {/* Language list for active region */}
          {region && (
            <div>
              <p className="text-xs text-muted-foreground uppercase tracking-wide mb-3">
                {region}
              </p>
              <div className="grid grid-cols-2 sm:grid-cols-3 gap-2">
                {langList.map(({ value, label }) => {
                  const active = current === value;
                  return (
                    <button
                      key={`${region}-${value}`}
                      type="button"
                      onClick={() => { onSelect(value); onClose(); }}
                      className={`relative flex items-center justify-between gap-2 py-2.5 px-3 rounded-xl border text-sm font-medium transition-all text-left ${
                        active
                          ? "border-primary bg-primary/10 text-primary"
                          : "border-border bg-background text-muted-foreground hover:border-border hover:bg-muted/50"
                      }`}
                    >
                      <span className="truncate">{label}</span>
                      {active && (
                        <span className="w-4 h-4 rounded-full bg-primary flex items-center justify-center flex-shrink-0">
                          <Check size={9} className="text-white" />
                        </span>
                      )}
                    </button>
                  );
                })}
              </div>
            </div>
          )}

          {!region && (
            <p className="text-xs text-muted-foreground text-center py-4">
              Click a region above to browse its languages.
            </p>
          )}
        </div>

        {/* Footer, selected language */}
        <div className="px-5 py-3.5 border-t border-border bg-muted/40 flex-shrink-0">
          <p className="text-sm text-muted-foreground">
            Selected language:{" "}
            <span className="text-foreground font-semibold">
              {LANG_LABELS[current] || current}
            </span>
          </p>
        </div>
      </motion.div>
    </div>
  );
}

const DEFAULT_FALLBACK =
  "I'm not sure about that, but I'm here to help with questions about our product and services! Feel free to ask me anything.";

const defaults: BehaviorConfig = {
  welcome_message: "Hi! How can I help you today?",
  greeting: "Hi! How can I help you today?",
  fallback_answer: DEFAULT_FALLBACK,
  personality: "friendly",
  language: "en",
  response_length: "medium",
  use_emojis: false,
  strict_mode: false,
  custom_instructions: "",
  topics_to_avoid: "",
  enable_actions: false,
  pii_mode: "off",
  moderation_level: "off",
};

// ── Toggle row ─────────────────────────────────────────────────────────────────
function ToggleRow({
  label, desc, value, onChange,
}: {
  label: string; desc: string; value: boolean; onChange: (v: boolean) => void;
}) {
  return (
    <div
      className={`flex items-start justify-between gap-4 p-4 rounded-xl border transition-colors cursor-pointer ${
        value ? "border-primary/40 bg-primary/5" : "border-border bg-background hover:bg-muted/50"
      }`}
      onClick={() => onChange(!value)}
    >
      <div className="flex-1 min-w-0">
        <p className={`text-sm font-medium ${value ? "text-primary" : ""}`}>{label}</p>
        <p className="text-xs text-muted-foreground mt-0.5">{desc}</p>
      </div>
      <div
        className={`relative flex-shrink-0 w-11 h-6 rounded-full transition-colors mt-0.5 ${
          value ? "bg-primary" : "bg-muted"
        }`}
      >
        <div
          className={`absolute top-1 w-4 h-4 rounded-full bg-white shadow transition-transform ${
            value ? "translate-x-5" : "translate-x-1"
          }`}
        />
      </div>
    </div>
  );
}

// ── Section card ──────────────────────────────────────────────────────────────
function SectionCard({
  title, desc, children,
}: {
  title: string; desc?: string; children: React.ReactNode;
}) {
  return (
    <div className="glass-card rounded-2xl border-border overflow-hidden">
      <div className="px-6 py-4 border-b border-border bg-muted/40">
        <h3 className="font-medium">{title}</h3>
        {desc && <p className="text-xs text-muted-foreground mt-0.5">{desc}</p>}
      </div>
      <div className="p-6">{children}</div>
    </div>
  );
}

// ── Main component ─────────────────────────────────────────────────────────────
export default function Behavior() {
  const [config, setConfig] = useState<BehaviorConfig>(defaults);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [showLangModal, setShowLangModal] = useState(false);
  // Bug 6 fix: count actions so we can warn when enable_actions is on but the
  // bot has nothing to call.
  const [actionCount, setActionCount] = useState<number | null>(null);
  const { toast } = useToast();
  const { projectId, token } = useAuth();
  const pid = projectId ?? "";
  const [, setLocation] = useLocation();
  // Non-English reply language is a top-3-tier feature; everyone else is English.
  const { plan } = usePlan();
  const allowMultilang = ["standard", "pro", "business"].includes((plan ?? "").toLowerCase());

  const set = <K extends keyof BehaviorConfig>(key: K, val: BehaviorConfig[K]) =>
    setConfig((c) => ({ ...c, [key]: val }));

  // Load both configs + the action count on mount
  useEffect(() => {
    if (!pid) return;
    let cancelled = false;
    const headers: Record<string, string> = token ? { Authorization: `Bearer ${token}` } : {};
    Promise.all([
      fetch(`/api/projects/${pid}/widget-config`, { headers }).then((r) => (r.ok ? r.json() : null)),
      fetch(`/api/projects/${pid}/chatbot-config`, { headers }).then((r) => (r.ok ? r.json() : null)),
      // Bug 6 fix: fetch action count so we can warn "enable_actions on but 0 actions"
      fetch(`/api/projects/${pid}/actions`, { headers })
        .then((r) => (r.ok ? r.json() : []))
        .catch(() => []),
    ])
      .then(([wc, cc, actions]) => {
        if (cancelled) return;
        setConfig({
          welcome_message: wc?.welcome_message || defaults.welcome_message,
          greeting:          cc?.greeting          || defaults.greeting,
          fallback_answer:   cc?.fallback_answer   || defaults.fallback_answer,
          personality:       cc?.personality       || defaults.personality,
          language:          cc?.language          || defaults.language,
          response_length:   cc?.response_length   || defaults.response_length,
          use_emojis:        cc?.use_emojis        ?? defaults.use_emojis,
          strict_mode:       cc?.strict_mode       ?? defaults.strict_mode,
          custom_instructions: cc?.custom_instructions ?? defaults.custom_instructions,
          topics_to_avoid:   cc?.topics_to_avoid   ?? defaults.topics_to_avoid,
          enable_actions:    cc?.enable_actions     ?? defaults.enable_actions,
          pii_mode:          cc?.pii_mode          ?? defaults.pii_mode,
          moderation_level:  cc?.moderation_level  ?? defaults.moderation_level,
        });
        setActionCount(Array.isArray(actions) ? actions.length : 0);
      })
      .catch(() => {})
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [pid]);

  const handleSave = async () => {
    if (!pid) return;
    setSaving(true);
    try {
      const headers: Record<string, string> = {
        "Content-Type": "application/json",
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      };
      const authHeaders: Record<string, string> = token ? { Authorization: `Bearer ${token}` } : {};
      // Fetch both existing configs to preserve fields owned by other pages
      const [existingWc, existingCc] = await Promise.all([
        fetch(`/api/projects/${pid}/widget-config`, { headers: authHeaders }).then((r) => r.ok ? r.json() : {}).catch(() => ({})),
        fetch(`/api/projects/${pid}/chatbot-config`, { headers: authHeaders }).then((r) => r.ok ? r.json() : {}).catch(() => ({})),
      ]);

      const [wcRes, ccRes] = await Promise.all([
        fetch(`/api/projects/${pid}/widget-config`, {
          method: "PUT", headers,
          body: JSON.stringify({ ...existingWc, welcome_message: config.welcome_message }),
        }),
        fetch(`/api/projects/${pid}/chatbot-config`, {
          method: "PUT", headers,
          body: JSON.stringify({
            ...existingCc,                               // preserve role/role_description from Embed page
            greeting:            config.greeting,
            fallback_answer:     config.fallback_answer,
            personality:         config.personality,
            language:            config.language,
            response_length:     config.response_length,
            use_emojis:          config.use_emojis,
            strict_mode:         config.strict_mode,
            custom_instructions: config.custom_instructions,
            topics_to_avoid:     config.topics_to_avoid,
            enable_actions:      config.enable_actions,
            pii_mode:            config.pii_mode,
            moderation_level:    config.moderation_level,
          }),
        }),
      ]);

      if (wcRes.ok && ccRes.ok) {
        // Bug 10 fix: adopt the authoritative server state so a stale cross-tab
        // edit gets reconciled on the next save instead of silently overwritten.
        const [wcData, ccData] = await Promise.all([
          wcRes.json().catch(() => null),
          ccRes.json().catch(() => null),
        ]);
        if (wcData || ccData) {
          setConfig((prev) => ({
            ...prev,
            welcome_message: wcData?.welcome_message ?? prev.welcome_message,
            greeting:          ccData?.greeting          ?? prev.greeting,
            fallback_answer:   ccData?.fallback_answer   ?? prev.fallback_answer,
            personality:       ccData?.personality       ?? prev.personality,
            language:          ccData?.language          ?? prev.language,
            response_length:   ccData?.response_length   ?? prev.response_length,
            use_emojis:        ccData?.use_emojis        ?? prev.use_emojis,
            strict_mode:       ccData?.strict_mode       ?? prev.strict_mode,
            custom_instructions: ccData?.custom_instructions ?? prev.custom_instructions,
            topics_to_avoid:   ccData?.topics_to_avoid   ?? prev.topics_to_avoid,
            enable_actions:    ccData?.enable_actions    ?? prev.enable_actions,
            pii_mode:          ccData?.pii_mode          ?? prev.pii_mode,
            moderation_level:  ccData?.moderation_level  ?? prev.moderation_level,
          }));
        }
        toast({ title: "Saved", description: "Behavior settings saved successfully." });
      } else {
        const errBody = await (wcRes.ok ? ccRes : wcRes).json().catch(() => ({}));
        toast({
          title: "Error",
          description: (errBody as { detail?: string }).detail || "Failed to save",
          variant: "destructive",
        });
      }
    } catch {
      toast({ title: "Error", description: "Failed to save", variant: "destructive" });
    } finally {
      setSaving(false);
    }
  };

  if (loading) {
    return <FormPageSkeleton sections={4} />;
  }

  return (
    <motion.div initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} className="max-w-3xl space-y-6">

      {/* Header, on mobile the title, description, and action buttons stack
          vertically (otherwise the two right-aligned buttons collide with the
          title and overflow the viewport on phones). */}
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-2xl sm:text-3xl font-semibold tracking-tight">Behavior</h1>
          <p className="text-sm sm:text-base text-muted-foreground mt-1.5">
            Control how your chatbot thinks, responds, and communicates.
          </p>
        </div>
        <div className="flex flex-col sm:flex-row items-stretch sm:items-center gap-2">
          <Button variant="outline" onClick={() => setLocation("/app/templates")} className="rounded-full gap-2 px-4 w-full sm:w-auto">
            <LayoutTemplate className="w-4 h-4" />Templates
          </Button>
          <Button onClick={handleSave} disabled={saving} className="rounded-full gap-2 px-5 w-full sm:w-auto">
            {saving ? <Loader2 className="w-4 h-4 animate-spin" /> : <Save className="w-4 h-4" />}
            {saving ? "Saving…" : "Save Changes"}
          </Button>
        </div>
      </div>

      {/* ── 1. Messages ──────────────────────────────────────────────────────── */}
      <SectionCard
        title="Messages"
        desc="What your bot says at the start of every conversation."
      >
        <div className="space-y-5">
          <div>
            <Label className="text-xs text-muted-foreground uppercase tracking-wide">Welcome message</Label>
            <p className="text-xs text-muted-foreground mt-0.5 mb-2">
              The first message bubble shown automatically when a user opens the chat (no user input needed).
            </p>
            <input
              value={config.welcome_message}
              onChange={(e) => set("welcome_message", e.target.value.slice(0, 500))}
              maxLength={500}
              className="w-full bg-background border border-input rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary/50"
              placeholder="Hi! How can I help you today?"
            />
            {/* Bug 9 fix: this field is shared with the Customization page,
                last write wins, so users know to edit it in one place. */}
            <p className="text-[11px] text-muted-foreground/80 mt-1">
              Also editable on <Link href="/app/customization"><a className="underline hover:text-foreground">Customization</a></Link>, saving on either page updates the same setting.
            </p>
          </div>
          <div>
            <Label className="text-xs text-muted-foreground uppercase tracking-wide">Greeting message</Label>
            <p className="text-xs text-muted-foreground mt-0.5 mb-2">
              What the AI says when a user greets it ("hi", "hello", etc.). The AI adapts the wording naturally.
            </p>
            <textarea
              value={config.greeting}
              onChange={(e) => set("greeting", e.target.value)}
              rows={2}
              className="w-full bg-background border border-input rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary/50 resize-none"
              placeholder="Hi! How can I help you today?"
            />
          </div>
          <div>
            <Label className="text-xs text-muted-foreground uppercase tracking-wide">Fallback answer</Label>
            <p className="text-xs text-muted-foreground mt-0.5 mb-2">
              Response when the bot can't find a relevant answer in your documents.
            </p>
            <textarea
              value={config.fallback_answer}
              onChange={(e) => set("fallback_answer", e.target.value)}
              rows={3}
              className="w-full bg-background border border-input rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary/50 resize-none"
              placeholder={DEFAULT_FALLBACK}
            />
          </div>
        </div>
      </SectionCard>

      {/* ── 2. Personality ───────────────────────────────────────────────────── */}
      <SectionCard
        title="Personality"
        desc="Sets the overall tone and communication style across all responses."
      >
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
          {PERSONALITIES.map(({ value, label, desc, Icon }) => {
            const active = config.personality === value;
            return (
              <button
                key={value}
                type="button"
                onClick={() => set("personality", value)}
                className={`relative flex flex-col items-center gap-2.5 p-4 rounded-xl border transition-all text-center ${
                  active
                    ? "border-primary bg-primary/10 text-primary"
                    : "border-border bg-background text-muted-foreground hover:border-border hover:bg-muted/50"
                }`}
              >
                <Icon className={`w-6 h-6 ${active ? "text-primary" : "opacity-60"}`} />
                <div>
                  <p className={`text-sm font-medium leading-none ${active ? "text-primary" : "text-foreground"}`}>{label}</p>
                  <p className="text-[10px] text-muted-foreground mt-1 leading-snug">{desc}</p>
                </div>
                {active && (
                  <span className="absolute top-2 right-2 w-4 h-4 bg-primary rounded-full flex items-center justify-center">
                    <Check size={9} className="text-white" />
                  </span>
                )}
              </button>
            );
          })}
        </div>
      </SectionCard>

      {/* ── 3. Response Style ────────────────────────────────────────────────── */}
      <SectionCard
        title="Response Style"
        desc="Control how the bot formats and structures its answers."
      >
        <div className="space-y-5">
          {/* Response length */}
          <div>
            <Label className="text-xs text-muted-foreground uppercase tracking-wide">Response length</Label>
            <p className="text-xs text-muted-foreground mt-0.5 mb-3">
              How long the bot's answers should be.
            </p>
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
              {RESPONSE_LENGTHS.map(({ value, label, desc, Icon }) => {
                const active = config.response_length === value;
                return (
                  <button
                    key={value}
                    type="button"
                    onClick={() => set("response_length", value)}
                    className={`relative flex flex-col items-center gap-2 p-4 rounded-xl border transition-all text-center ${
                      active
                        ? "border-primary bg-primary/10"
                        : "border-border bg-background hover:border-border hover:bg-muted/50"
                    }`}
                  >
                    <Icon className={`w-5 h-5 ${active ? "text-primary" : "text-muted-foreground opacity-60"}`} />
                    <div>
                      <p className={`text-sm font-medium leading-none ${active ? "text-primary" : "text-foreground"}`}>{label}</p>
                      <p className="text-[10px] text-muted-foreground mt-1 leading-snug">{desc}</p>
                    </div>
                    {active && (
                      <span className="absolute top-2 right-2 w-4 h-4 bg-primary rounded-full flex items-center justify-center">
                        <Check size={9} className="text-white" />
                      </span>
                    )}
                  </button>
                );
              })}
            </div>
          </div>

          {/* Toggles */}
          <div className="space-y-3">
            <ToggleRow
              label="Use emojis"
              desc="Allow the bot to use emojis to make responses more expressive and engaging."
              value={config.use_emojis}
              onChange={(v) => set("use_emojis", v)}
            />
            <ToggleRow
              label="Strict mode"
              desc="Bot only answers from your uploaded documents. If the answer isn't found, it says so instead of guessing."
              value={config.strict_mode}
              onChange={(v) => set("strict_mode", v)}
            />
          </div>
        </div>
      </SectionCard>

      {/* ── 4. Language ──────────────────────────────────────────────────────── */}
      <SectionCard
        title="Language"
        desc="The language your bot will respond in, regardless of the language the user types in."
      >
        <div className="space-y-3">
          {!allowMultilang && (
            <p className="text-[11px] text-amber-600 dark:text-amber-400">
              Your bot replies in English. Upgrade to Standard or higher to reply in your customers&apos; language.
            </p>
          )}
          {/* Quick-access grid */}
          <div className="grid grid-cols-2 sm:grid-cols-5 gap-2">
            {LANGUAGES.map(({ value, label }) => {
              const active = config.language === value;
              const locked = !allowMultilang && value !== "en";
              return (
                <button
                  key={value}
                  type="button"
                  onClick={() => {
                    if (locked) {
                      toast({ title: "Standard plan feature", description: "Replying in other languages is available on Standard and above. Other plans always reply in English." });
                      return;
                    }
                    set("language", value);
                  }}
                  className={`relative flex items-center justify-center gap-1.5 py-2.5 px-3 rounded-xl border text-sm font-medium transition-all ${
                    active
                      ? "border-primary bg-primary/10 text-primary"
                      : "border-border bg-background text-muted-foreground hover:border-border hover:bg-muted/50"
                  } ${locked ? "opacity-50 cursor-not-allowed" : ""}`}
                >
                  <span className="truncate">{label}</span>
                  {active && (
                    <span className="w-3.5 h-3.5 rounded-full bg-primary flex items-center justify-center flex-shrink-0">
                      <Check size={8} className="text-white" />
                    </span>
                  )}
                </button>
              );
            })}
          </div>

          {/* More button */}
          <button
            type="button"
            onClick={() => {
              if (!allowMultilang) {
                toast({ title: "Standard plan feature", description: "Replying in other languages is available on Standard and above." });
                return;
              }
              setShowLangModal(true);
            }}
            className={`flex items-center gap-1.5 text-xs text-muted-foreground hover:text-foreground border border-border rounded-lg px-3 py-2 transition-all hover:bg-muted/50 ${!allowMultilang ? "opacity-50 cursor-not-allowed" : ""}`}
          >
            <Globe size={13} />
            More languages
          </button>

          {/* Selected language display */}
          <p className="text-xs text-muted-foreground pt-0.5">
            Selected language:{" "}
            <span className="text-foreground font-medium">
              {LANG_LABELS[config.language] || config.language}
            </span>
          </p>
        </div>
      </SectionCard>

      {/* ── 5. AI Actions ────────────────────────────────────────────────────── */}
      <SectionCard
        title="AI Actions"
        desc="Let the chatbot take smart actions during conversations using OpenAI function calling."
      >
        <div className="space-y-4">
          <ToggleRow
            label="Enable AI Actions"
            desc="When enabled, the bot can collect lead info, escalate to a human agent, and suggest related topics automatically."
            value={config.enable_actions}
            onChange={(v) => set("enable_actions", v)}
          />
          {/* Bug 6 fix: warn when actions enabled but project has zero custom actions */}
          {config.enable_actions && actionCount === 0 && (
            <div className="rounded-xl border border-amber-500/30 bg-amber-500/10 p-3 text-xs">
              <p className="font-medium text-amber-700 dark:text-amber-400">
                No custom actions configured yet
              </p>
              <p className="text-muted-foreground mt-0.5">
                The 3 built-in tools below will work, but your bot has no project-specific actions
                to call. <Link href="/app/actions"><a className="underline hover:text-foreground">Add one on the Actions page</a></Link>.
              </p>
            </div>
          )}
          {config.enable_actions && (
            <div className="rounded-xl border border-border bg-muted/40 p-4 space-y-3">
              <div className="flex items-center gap-2 mb-1">
                <BrainCircuit className="w-4 h-4 text-primary" />
                <span className="text-sm font-medium">
                  {actionCount !== null && actionCount > 0
                    ? `3 built-in tools + ${actionCount} custom action${actionCount === 1 ? "" : "s"} are active`
                    : "3 built-in tools are active"}
                </span>
              </div>
              {[
                { name: "Collect Lead Info", desc: "Captures the visitor's name, email, phone, company and intent. Saved to your Leads page." },
                { name: "Escalate to Human", desc: "Creates a handoff request when a user asks for a human or the query is too complex." },
                { name: "Suggest Related Topics", desc: "Proposes 2–4 follow-up questions to keep the conversation helpful." },
              ].map(({ name, desc }) => (
                <div key={name} className="flex items-start gap-3">
                  <span className="w-1.5 h-1.5 rounded-full bg-primary mt-1.5 flex-shrink-0" />
                  <div>
                    <p className="text-sm font-medium">{name}</p>
                    <p className="text-xs text-muted-foreground">{desc}</p>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </SectionCard>

      {/* ── 7. Topics to Avoid ───────────────────────────────────────────────── */}
      <SectionCard title="Topics to Avoid">
        <div className="space-y-2">
          <div className="flex items-center gap-2">
            <MessageSquareOff className="w-4 h-4 text-muted-foreground flex-shrink-0" />
            <p className="text-xs text-muted-foreground">
              List topics the bot should never discuss. The bot will politely decline and redirect. Separate topics with commas.
            </p>
          </div>
          <textarea
            value={config.topics_to_avoid}
            // Bug 4 companion: enforce the 1000-char cap that the server validates
            // so users see the limit before they hit a 422.
            onChange={(e) => set("topics_to_avoid", e.target.value.slice(0, 1000))}
            maxLength={1000}
            rows={3}
            className="w-full bg-background border border-input rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary/50 resize-none"
            placeholder="e.g. politics, religion, competitor products, pricing discounts"
          />
          <p className="text-[11px] text-muted-foreground">
            {config.topics_to_avoid.length} / 1000 characters
          </p>
        </div>
      </SectionCard>

      {/* ── 8. Custom Instructions ───────────────────────────────────────────── */}
      <SectionCard title="Custom Instructions">
        <div className="space-y-2">
          <div className="flex items-center gap-2">
            <ShieldCheck className="w-4 h-4 text-muted-foreground flex-shrink-0" />
            <p className="text-xs text-muted-foreground">
              Advanced: additional instructions added directly to the bot's system prompt. Use this to define specific rules, personas, or response formats.
            </p>
          </div>
          <textarea
            value={config.custom_instructions}
            onChange={(e) => set("custom_instructions", e.target.value.slice(0, 2000))}
            maxLength={2000}
            rows={5}
            className="w-full bg-background border border-input rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary/50 resize-none font-mono"
            placeholder={"e.g. Always end responses with a follow-up question.\nNever mention pricing unless explicitly asked.\nRefer to the user as 'valued customer'."}
          />
          <p className="text-[11px] text-muted-foreground">
            {config.custom_instructions.length} / 2000 characters
          </p>
        </div>
      </SectionCard>

      {/* ── Privacy & Safety ─────────────────────────────────────────────────── */}
      <SectionCard
        title="Privacy & Safety"
        desc="Control how the bot handles personal data and potentially harmful content."
      >
        <div className="space-y-5">
          <div>
            <label className="text-xs text-muted-foreground uppercase tracking-wide block mb-1">PII Detection Mode</label>
            <p className="text-xs text-muted-foreground mb-2">
              How to handle personally identifiable information (emails, phone numbers, SSNs) in user messages.
            </p>
            <select
              value={config.pii_mode}
              onChange={(e) => set("pii_mode", e.target.value)}
              className="w-full bg-background border border-input rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary/50"
            >
              <option value="off">Off: no PII handling</option>
              <option value="detect">Detect: log PII occurrences (message unchanged)</option>
              <option value="mask">Mask: replace PII with [TYPE_REDACTED]</option>
              <option value="block">Block: reject messages containing PII</option>
            </select>
          </div>
          <div>
            <label className="text-xs text-muted-foreground uppercase tracking-wide block mb-1">Content Moderation</label>
            <p className="text-xs text-muted-foreground mb-2">
              Screen user messages using OpenAI's free Moderation API before sending to the AI.
            </p>
            <select
              value={config.moderation_level}
              onChange={(e) => set("moderation_level", e.target.value)}
              className="w-full bg-background border border-input rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary/50"
            >
              <option value="off">Off: no moderation</option>
              <option value="low">Low: block only severe content (violence/graphic, self-harm, etc.)</option>
              <option value="strict">Strict: block any flagged content</option>
            </select>
          </div>
        </div>
      </SectionCard>

      {/* Bottom save */}
      <div className="flex flex-col items-start gap-2 pt-2 pb-4">
        <Button onClick={handleSave} disabled={saving} className="rounded-full gap-2 px-6">
          {saving ? <Loader2 className="w-4 h-4 animate-spin" /> : <Save className="w-4 h-4" />}
          {saving ? "Saving…" : "Save Changes"}
        </Button>
        <p className="text-xs text-muted-foreground">
          Save changes and restart your webpage to see the changes in your chatbot.
        </p>
      </div>

      {/* Language modal */}
      {showLangModal && (
        <LanguageModal
          current={config.language}
          onSelect={(v) => set("language", v)}
          onClose={() => setShowLangModal(false)}
        />
      )}
    </motion.div>
  );
}
