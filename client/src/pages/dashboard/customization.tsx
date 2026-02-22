import { useState, useEffect } from "react";
import { motion } from "framer-motion";
import { Save, Loader2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { useToast } from "@/hooks/use-toast";

const DEFAULT_PROJECT_ID = "00000000-0000-0000-0000-000000000001";

interface ChatbotConfig {
  greeting: string;
  fallback_answer: string;
  personality: string;
  language: string;
}

const defaultConfig: ChatbotConfig = {
  greeting: "Hi! How can I help you today?",
  fallback_answer:
    "I don't have enough information to answer that. Please try rephrasing or ask something covered in the uploaded documents.",
  personality: "friendly",
  language: "en",
};

const PERSONALITIES = [
  { value: "friendly", label: "Friendly & helpful" },
  { value: "formal", label: "Formal & professional" },
  { value: "concise", label: "Concise & direct" },
  { value: "supportive", label: "Supportive & empathetic" },
];

const LANGUAGES = [
  { value: "en", label: "English" },
  { value: "es", label: "Spanish" },
  { value: "fr", label: "French" },
  { value: "de", label: "German" },
  { value: "hi", label: "Hindi" },
];

export default function Customization() {
  const [config, setConfig] = useState<ChatbotConfig>(defaultConfig);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const { toast } = useToast();

  useEffect(() => {
    let cancelled = false;
    fetch(`/api/projects/${DEFAULT_PROJECT_ID}/chatbot-config`)
      .then((r) => (r.ok ? r.json() : null))
      .then((data: ChatbotConfig | null) => {
        if (cancelled) return;
        if (data) {
          setConfig({
            greeting: data.greeting ?? defaultConfig.greeting,
            fallback_answer: data.fallback_answer ?? defaultConfig.fallback_answer,
            personality: data.personality ?? defaultConfig.personality,
            language: data.language ?? defaultConfig.language,
          });
        }
      })
      .catch(() => {})
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const handleSave = async () => {
    setSaving(true);
    try {
      const res = await fetch(`/api/projects/${DEFAULT_PROJECT_ID}/chatbot-config`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(config),
      });
      if (res.ok) {
        toast({ title: "Saved", description: "Chatbot behavior updated. It will apply to new queries." });
      } else {
        const err = await res.json().catch(() => ({}));
        toast({
          title: "Error",
          description: (err as { detail?: string }).detail || "Failed to save",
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
    return (
      <motion.div
        initial={{ opacity: 0 }}
        animate={{ opacity: 1 }}
        className="flex items-center gap-2 text-muted-foreground"
      >
        <Loader2 className="w-5 h-5 animate-spin" />
        <span>Loading…</span>
      </motion.div>
    );
  }

  return (
    <motion.div
      initial={{ opacity: 0, y: 10 }}
      animate={{ opacity: 1, y: 0 }}
      className="max-w-3xl space-y-8"
    >
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-3xl font-semibold tracking-tight">Chatbot Customization</h1>
          <p className="text-muted-foreground mt-2">
            Edit default messages and tone so the chatbot matches your company voice.
          </p>
        </div>
        <Button onClick={handleSave} disabled={saving} className="rounded-full gap-2">
          {saving ? <Loader2 className="w-4 h-4 animate-spin" /> : <Save className="w-4 h-4" />}
          {saving ? "Saving…" : "Save Changes"}
        </Button>
      </div>

      <div className="space-y-8">
        <div className="glass-card rounded-2xl p-6 border-white/5 space-y-6">
          <h3 className="text-lg font-medium border-b border-white/5 pb-4">Default Messages</h3>
          <div>
            <Label className="text-muted-foreground">Intro / Greeting</Label>
            <p className="text-xs text-muted-foreground mb-2">
              Shown when the user opens the chat (widget welcome message is set in Embed Widget).
            </p>
            <textarea
              value={config.greeting}
              onChange={(e) => setConfig((c) => ({ ...c, greeting: e.target.value }))}
              className="w-full mt-2 bg-black/40 border border-white/10 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary/50 min-h-[80px] resize-none"
              placeholder="Hi! How can I help you today?"
            />
          </div>
          <div>
            <Label className="text-muted-foreground">Fallback Answer</Label>
            <p className="text-xs text-muted-foreground mb-2">
              Shown when the bot has no relevant context or the API is unavailable.
            </p>
            <textarea
              value={config.fallback_answer}
              onChange={(e) => setConfig((c) => ({ ...c, fallback_answer: e.target.value }))}
              className="w-full mt-2 bg-black/40 border border-white/10 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary/50 min-h-[100px] resize-none"
              placeholder="I don't have enough information…"
            />
          </div>
        </div>

        <div className="glass-card rounded-2xl p-6 border-white/5 space-y-6">
          <h3 className="text-lg font-medium border-b border-white/5 pb-4">Tone & Language</h3>
          <div>
            <Label className="text-muted-foreground">Personality</Label>
            <select
              value={config.personality}
              onChange={(e) => setConfig((c) => ({ ...c, personality: e.target.value }))}
              className="w-full mt-2 bg-black/40 border border-white/10 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary/50"
            >
              {PERSONALITIES.map((p) => (
                <option key={p.value} value={p.value}>
                  {p.label}
                </option>
              ))}
            </select>
          </div>
          <div>
            <Label className="text-muted-foreground">Response Language</Label>
            <select
              value={config.language}
              onChange={(e) => setConfig((c) => ({ ...c, language: e.target.value }))}
              className="w-full mt-2 bg-black/40 border border-white/10 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary/50"
            >
              {LANGUAGES.map((l) => (
                <option key={l.value} value={l.value}>
                  {l.label}
                </option>
              ))}
            </select>
          </div>
        </div>
      </div>
    </motion.div>
  );
}
