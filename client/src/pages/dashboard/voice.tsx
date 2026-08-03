import { useState, useEffect, useRef } from "react";
import { motion, AnimatePresence } from "framer-motion";
import {
  Mic, Volume2, Play, Loader2, Save, Info,
  ToggleLeft, ToggleRight, MessageSquare, Sparkles, Globe,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { FormPageSkeleton } from "@/components/skeletons";
import { useAuth } from "@/hooks/useAuth";
import { useToast } from "@/hooks/use-toast";
import { parseApiError } from "@/lib/api-error";

const SETTINGS_API = (pid: string) => `/api/projects/${pid}/voice-settings`;
const PREVIEW_API = (pid: string) => `/api/projects/${pid}/voice-preview`;

interface VoiceSettings {
  enabled: boolean;
  embed_in_widget: boolean;
  provider: string;
  voice: string;
  language: string;
  tone: string;
  first_message: string;
}

// OpenAI TTS voices. Kept in sync with server/voice/tts.py OPENAI_VOICES.
const VOICES: { id: string; label: string; blurb: string }[] = [
  { id: "alloy",   label: "Alloy",   blurb: "Neutral & balanced" },
  { id: "ash",     label: "Ash",     blurb: "Warm & expressive" },
  { id: "ballad",  label: "Ballad",  blurb: "Soft & gentle" },
  { id: "coral",   label: "Coral",   blurb: "Bright & friendly" },
  { id: "echo",    label: "Echo",    blurb: "Calm & measured" },
  { id: "fable",   label: "Fable",   blurb: "Animated storyteller" },
  { id: "nova",    label: "Nova",    blurb: "Energetic & upbeat" },
  { id: "onyx",    label: "Onyx",    blurb: "Deep & authoritative" },
  { id: "sage",    label: "Sage",    blurb: "Steady & wise" },
  { id: "shimmer", label: "Shimmer", blurb: "Light & cheerful" },
  { id: "verse",   label: "Verse",   blurb: "Versatile & natural" },
];

const TONES: { id: string; label: string; blurb: string }[] = [
  { id: "friendly",     label: "Friendly",     blurb: "Warm, conversational" },
  { id: "professional", label: "Professional", blurb: "Polished, precise" },
  { id: "concise",      label: "Concise",      blurb: "Answer first, no filler" },
  { id: "empathetic",   label: "Empathetic",   blurb: "Patient, reassuring" },
];

// OpenAI TTS speaks whichever language the answer text is in, so this is a hint
// for the answer language (and, later, speech-to-text). Codes are stored as-is.
const LANGUAGES: { code: string; label: string }[] = [
  { code: "en", label: "English" },
  { code: "es", label: "Spanish" },
  { code: "fr", label: "French" },
  { code: "de", label: "German" },
  { code: "hi", label: "Hindi" },
  { code: "pt", label: "Portuguese" },
  { code: "it", label: "Italian" },
  { code: "nl", label: "Dutch" },
  { code: "ja", label: "Japanese" },
  { code: "zh", label: "Chinese" },
  { code: "ar", label: "Arabic" },
  { code: "ru", label: "Russian" },
];

function Toggle({
  on, onClick, labelOn = "On", labelOff = "Off",
}: { on: boolean; onClick: () => void; labelOn?: string; labelOff?: string }) {
  return (
    <button type="button" onClick={onClick} aria-pressed={on} className="flex items-center gap-2 shrink-0">
      {on ? <ToggleRight className="w-9 h-9 text-primary" /> : <ToggleLeft className="w-9 h-9 text-muted-foreground" />}
      <span className={`text-sm font-medium ${on ? "text-primary" : "text-muted-foreground"}`}>
        {on ? labelOn : labelOff}
      </span>
    </button>
  );
}

export default function VoiceAgent() {
  const { projectId, token } = useAuth();
  const { toast } = useToast();
  const pid = projectId ?? "";
  const headers: Record<string, string> = token ? { Authorization: `Bearer ${token}` } : {};

  const [enabled, setEnabled] = useState(false);
  const [embedInWidget, setEmbedInWidget] = useState(true);
  const [voice, setVoice] = useState("alloy");
  const [language, setLanguage] = useState("en");
  const [tone, setTone] = useState("friendly");
  const [firstMessage, setFirstMessage] = useState("");

  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [previewing, setPreviewing] = useState<string | null>(null);
  const audioRef = useRef<HTMLAudioElement | null>(null);

  useEffect(() => {
    if (!pid) return;
    let cancelled = false;
    fetch(SETTINGS_API(pid), { headers })
      .then((r) => (r.ok ? r.json() : null))
      .then((data: VoiceSettings | null) => {
        if (cancelled || !data) return;
        setEnabled(!!data.enabled);
        setEmbedInWidget(data.embed_in_widget !== false);
        setVoice(data.voice || "alloy");
        setLanguage(data.language || "en");
        setTone(data.tone || "friendly");
        setFirstMessage(data.first_message || "");
      })
      .catch(() => {})
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pid]);

  // Stop any playing audio on unmount.
  useEffect(() => () => { audioRef.current?.pause(); }, []);

  async function preview(voiceId: string) {
    if (!pid || previewing) return;
    audioRef.current?.pause();
    setPreviewing(voiceId);
    try {
      const res = await fetch(PREVIEW_API(pid), {
        method: "POST",
        headers: { "Content-Type": "application/json", ...headers },
        body: JSON.stringify({ voice: voiceId }),
      });
      if (!res.ok) {
        const detail = await parseApiError(res);
        toast({ title: "Preview failed", description: detail, variant: "destructive" });
        return;
      }
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const audio = new Audio(url);
      audioRef.current = audio;
      audio.onended = () => { URL.revokeObjectURL(url); setPreviewing((v) => (v === voiceId ? null : v)); };
      audio.onerror = () => { URL.revokeObjectURL(url); setPreviewing((v) => (v === voiceId ? null : v)); };
      await audio.play();
    } catch {
      toast({ title: "Preview failed", description: "Could not play the sample.", variant: "destructive" });
      setPreviewing(null);
    }
  }

  async function save() {
    if (!pid) return;
    setSaving(true);
    try {
      const payload = {
        enabled, embed_in_widget: embedInWidget, provider: "openai",
        voice, language, tone, first_message: firstMessage.trim(),
      };
      const res = await fetch(SETTINGS_API(pid), {
        method: "PUT",
        headers: { "Content-Type": "application/json", ...headers },
        body: JSON.stringify(payload),
      });
      if (res.ok) {
        const data = (await res.json()) as VoiceSettings;
        setEnabled(!!data.enabled);
        setEmbedInWidget(data.embed_in_widget !== false);
        setVoice(data.voice || "alloy");
        setLanguage(data.language || "en");
        setTone(data.tone || "friendly");
        setFirstMessage(data.first_message || "");
        toast({ title: "Saved", description: "Voice agent settings updated." });
      } else {
        toast({ title: "Error", description: await parseApiError(res), variant: "destructive" });
      }
    } catch {
      toast({ title: "Error", description: "Failed to save settings.", variant: "destructive" });
    } finally {
      setSaving(false);
    }
  }

  if (loading) return <FormPageSkeleton sections={3} />;

  return (
    <motion.div initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} className="space-y-6 max-w-4xl">
      <div>
        <h1 className="text-3xl font-semibold tracking-tight flex items-center gap-2.5">
          <Mic className="w-7 h-7 text-primary" /> Voice Agent
        </h1>
        <p className="text-muted-foreground mt-2">
          Give your assistant a voice. It answers out loud from the same knowledge as your chatbot —
          so voice replies always match your chat replies.
        </p>
      </div>

      {/* Intro */}
      <div className="rounded-xl border border-border bg-muted/30 p-5 flex items-start gap-3">
        <Info className="w-5 h-5 text-primary shrink-0 mt-0.5" />
        <div className="space-y-1.5 text-sm">
          <p className="font-medium text-foreground">How the voice agent works</p>
          <p className="text-muted-foreground leading-relaxed">
            Every spoken answer runs through your existing chatbot brain (the documents you've
            uploaded), then gets read aloud in the voice you pick. Turn it on, choose a voice, and
            optionally embed a speaker button in your chat widget so visitors can listen to replies.
          </p>
        </div>
      </div>

      {/* Enable */}
      <div className="glass-card rounded-2xl border-border overflow-hidden">
        <div className="px-6 py-5 flex items-center justify-between gap-4">
          <div className="min-w-0">
            <p className="font-medium">Enable voice agent</p>
            <p className="text-xs text-muted-foreground mt-0.5">
              When off, no spoken audio is generated and the widget shows no speaker control.
            </p>
          </div>
          <Toggle on={enabled} onClick={() => setEnabled((v) => !v)} />
        </div>
      </div>

      <AnimatePresence initial={false}>
        {enabled && (
          <motion.div
            initial={{ opacity: 0, height: 0 }}
            animate={{ opacity: 1, height: "auto" }}
            exit={{ opacity: 0, height: 0 }}
            transition={{ duration: 0.18 }}
            className="overflow-hidden space-y-6"
          >
            {/* Voice picker */}
            <div className="glass-card rounded-2xl border-border overflow-hidden">
              <div className="px-6 py-4 border-b border-border bg-muted/40">
                <h3 className="font-medium flex items-center gap-2"><Volume2 className="w-4 h-4 text-primary" /> Voice</h3>
                <p className="text-xs text-muted-foreground mt-0.5">
                  Pick the voice your agent speaks in. Press play to hear a sample.
                </p>
              </div>
              <div className="p-6 grid grid-cols-1 sm:grid-cols-2 gap-3">
                {VOICES.map((v) => {
                  const selected = voice === v.id;
                  return (
                    <div
                      key={v.id}
                      onClick={() => setVoice(v.id)}
                      className={`flex items-center gap-3 rounded-xl border px-4 py-3 cursor-pointer transition-colors ${
                        selected ? "border-primary bg-primary/5" : "border-border hover:border-primary/40 bg-background"
                      }`}
                    >
                      <div className={`w-2.5 h-2.5 rounded-full shrink-0 ${selected ? "bg-primary" : "bg-muted-foreground/30"}`} />
                      <div className="min-w-0 flex-1">
                        <p className="text-sm font-medium">{v.label}</p>
                        <p className="text-xs text-muted-foreground truncate">{v.blurb}</p>
                      </div>
                      <button
                        type="button"
                        onClick={(e) => { e.stopPropagation(); preview(v.id); }}
                        disabled={previewing !== null}
                        className="h-8 w-8 rounded-lg border border-border flex items-center justify-center text-muted-foreground hover:text-primary hover:border-primary/40 disabled:opacity-40 shrink-0"
                        title={`Preview ${v.label}`}
                        aria-label={`Preview ${v.label}`}
                      >
                        {previewing === v.id ? <Loader2 className="w-4 h-4 animate-spin" /> : <Play className="w-4 h-4" />}
                      </button>
                    </div>
                  );
                })}
              </div>
            </div>

            {/* Personality: tone + language */}
            <div className="glass-card rounded-2xl border-border overflow-hidden">
              <div className="px-6 py-4 border-b border-border bg-muted/40">
                <h3 className="font-medium flex items-center gap-2"><Sparkles className="w-4 h-4 text-primary" /> Personality</h3>
                <p className="text-xs text-muted-foreground mt-0.5">
                  How spoken answers are phrased. These keep replies short and natural for listening.
                </p>
              </div>
              <div className="p-6 space-y-5">
                <div>
                  <Label className="text-xs text-muted-foreground uppercase tracking-wide">Tone</Label>
                  <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 mt-2">
                    {TONES.map((t) => (
                      <button
                        key={t.id}
                        type="button"
                        onClick={() => setTone(t.id)}
                        className={`rounded-xl border px-3 py-2.5 text-left transition-colors ${
                          tone === t.id ? "border-primary bg-primary/5" : "border-border hover:border-primary/40 bg-background"
                        }`}
                      >
                        <p className="text-sm font-medium">{t.label}</p>
                        <p className="text-[11px] text-muted-foreground leading-tight mt-0.5">{t.blurb}</p>
                      </button>
                    ))}
                  </div>
                </div>

                <div>
                  <Label className="text-xs text-muted-foreground uppercase tracking-wide flex items-center gap-1.5">
                    <Globe className="w-3.5 h-3.5" /> Language
                  </Label>
                  <select
                    value={language}
                    onChange={(e) => setLanguage(e.target.value)}
                    className="w-full mt-2 bg-background border border-input rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary/50"
                  >
                    {LANGUAGES.map((l) => (
                      <option key={l.code} value={l.code}>{l.label}</option>
                    ))}
                  </select>
                  <p className="text-[10px] text-muted-foreground mt-1">
                    The voice adapts to whichever language your answer is in; this sets the preferred one.
                  </p>
                </div>
              </div>
            </div>

            {/* Greeting */}
            <div className="glass-card rounded-2xl border-border overflow-hidden">
              <div className="px-6 py-4 border-b border-border bg-muted/40">
                <h3 className="font-medium flex items-center gap-2"><MessageSquare className="w-4 h-4 text-primary" /> Greeting</h3>
                <p className="text-xs text-muted-foreground mt-0.5">
                  An optional opening line the agent speaks first. Leave blank to skip.
                </p>
              </div>
              <div className="p-6">
                <textarea
                  value={firstMessage}
                  onChange={(e) => setFirstMessage(e.target.value.slice(0, 500))}
                  rows={2}
                  maxLength={500}
                  placeholder="Hi! Thanks for calling. How can I help you today?"
                  className="w-full bg-background border border-input rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary/50 resize-y"
                />
                <p className="text-[10px] text-muted-foreground mt-1">{firstMessage.length}/500</p>
              </div>
            </div>

            {/* Embed in widget */}
            <div className="glass-card rounded-2xl border-border overflow-hidden">
              <div className="px-6 py-5 flex items-center justify-between gap-4">
                <div className="min-w-0">
                  <p className="font-medium">Embed in chat widget</p>
                  <p className="text-xs text-muted-foreground mt-0.5">
                    Show a speaker button on each reply in your chat widget so visitors can listen.
                    Turn off to keep voice on its own surface only.
                  </p>
                </div>
                <Toggle on={embedInWidget} onClick={() => setEmbedInWidget((v) => !v)} labelOn="Embedded" labelOff="Separate" />
              </div>
            </div>
          </motion.div>
        )}
      </AnimatePresence>

      {/* Save */}
      <div className="flex items-center gap-3">
        <Button onClick={save} disabled={saving} className="rounded-full gap-2 px-5">
          {saving ? <Loader2 className="w-4 h-4 animate-spin" /> : <Save className="w-4 h-4" />}
          {saving ? "Saving…" : "Save settings"}
        </Button>
        <p className="text-xs text-muted-foreground">Changes apply to new sessions immediately.</p>
      </div>
    </motion.div>
  );
}
