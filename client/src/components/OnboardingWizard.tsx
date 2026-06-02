import { useState, useRef, useEffect } from "react";
import { motion, AnimatePresence } from "framer-motion";
import { UploadCloud, Palette, Code, CheckCircle, X, ChevronRight, Loader2, Copy, Check, Sparkles, Headphones, TrendingUp, Map, Users, BookOpen, ShoppingCart, Target, Code2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { useAuth } from "@/hooks/useAuth";

const ICON_MAP: Record<string, React.ElementType> = {
  "headphones":    Headphones,
  "trending-up":   TrendingUp,
  "map":           Map,
  "users":         Users,
  "book-open":     BookOpen,
  "shopping-cart": ShoppingCart,
  "target":        Target,
  "code":          Code2,
};

interface WizardTemplate { id: string; name: string; icon: string; category: string; }

interface Step {
  id: number;
  icon: React.ElementType;
  title: string;
  subtitle: string;
}

const STEPS: Step[] = [
  { id: 1, icon: CheckCircle, title: "Welcome to BotPlexus!", subtitle: "Let's set up your first chatbot in 3 quick steps." },
  { id: 2, icon: UploadCloud, title: "Upload your first document", subtitle: "Your bot learns from the files you upload." },
  { id: 3, icon: Palette, title: "Customize your bot", subtitle: "Give your bot a name and a welcome message." },
  { id: 4, icon: Code, title: "You're all set!", subtitle: "Copy the embed code and paste it on your website." },
];

interface OnboardingWizardProps {
  onDone: () => void;
}

export default function OnboardingWizard({ onDone }: OnboardingWizardProps) {
  const { projectId, token, markOnboardingComplete } = useAuth();
  const [step, setStep] = useState(1);
  const [uploading, setUploading] = useState(false);
  const [uploadDone, setUploadDone] = useState(false);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [botName, setBotName] = useState("Assistant");
  const [welcomeMessage, setWelcomeMessage] = useState("Hi! How can I help you today?");
  const [saving, setSaving] = useState(false);
  const [copied, setCopied] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);

  const headers: Record<string, string> = token ? { Authorization: `Bearer ${token}` } : {};
  const pid = projectId ?? "";
  const [wizardTemplates, setWizardTemplates] = useState<WizardTemplate[]>([]);
  const [selectedTemplate, setSelectedTemplate] = useState<string | null>(null);
  const [applyingTemplate, setApplyingTemplate] = useState(false);

  useEffect(() => {
    if (!pid) return;
    fetch("/api/templates", { headers })
      .then(r => r.ok ? r.json() : [])
      .then((list: WizardTemplate[]) => setWizardTemplates(list.slice(0, 8)))
      .catch(() => {});
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pid]);

  const applyTemplate = async (templateId: string) => {
    if (!pid || applyingTemplate) return;
    setApplyingTemplate(true);
    setSelectedTemplate(templateId);
    try {
      await fetch(`/api/projects/${pid}/apply-template?template_id=${encodeURIComponent(templateId)}`, {
        method: "POST", headers,
      });
    } catch (_) {
      // non-fatal — user can adjust in Behavior later
    } finally {
      setApplyingTemplate(false);
    }
  };

  const embedCode = `<script src="${window.location.origin}/widget.js" data-project-id="${pid}"></script>`;

  // ── Step 2: file upload ────────────────────────────────────────────────────
  const handleUpload = async (files: FileList | null) => {
    if (!files || files.length === 0 || !pid) return;
    setUploading(true);
    setUploadError(null);
    const formData = new FormData();
    Array.from(files).forEach(f => formData.append("files", f));
    try {
      const res = await fetch(`/api/documents/upload?project_id=${pid}`, {
        method: "POST",
        headers,
        body: formData,
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error((err as { detail?: string }).detail || "Upload failed");
      }
      setUploadDone(true);
    } catch (e) {
      setUploadError(e instanceof Error ? e.message : "Upload failed");
    } finally {
      setUploading(false);
    }
  };

  // ── Step 3: save bot config ────────────────────────────────────────────────
  const handleSaveConfig = async () => {
    if (!pid) { setStep(4); return; }
    setSaving(true);
    try {
      await fetch(`/api/projects/${pid}/widget-config`, {
        method: "PUT",
        headers: { ...headers, "Content-Type": "application/json" } as Record<string, string>,
        body: JSON.stringify({ bot_name: botName, welcome_message: welcomeMessage }),
      });
    } catch (_) {
      // non-fatal
    } finally {
      setSaving(false);
      setStep(4);
    }
  };

  // ── Copy embed code ────────────────────────────────────────────────────────
  const handleCopy = () => {
    navigator.clipboard.writeText(embedCode).then(() => {
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    });
  };

  // ── Finish ────────────────────────────────────────────────────────────────
  const handleFinish = async () => {
    await markOnboardingComplete();
    onDone();
  };

  const handleNext = async () => {
    if (step === 3) {
      await handleSaveConfig();
    } else {
      setStep(s => Math.min(s + 1, 4));
    }
  };

  const progressPct = ((step - 1) / (STEPS.length - 1)) * 100;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm p-4">
      <motion.div
        initial={{ opacity: 0, scale: 0.95, y: 16 }}
        animate={{ opacity: 1, scale: 1, y: 0 }}
        exit={{ opacity: 0, scale: 0.95, y: 16 }}
        transition={{ type: "spring", damping: 20, stiffness: 280 }}
        className="w-full max-w-lg bg-card border border-border rounded-2xl shadow-2xl overflow-hidden"
      >
        {/* Header */}
        <div className="flex items-center justify-between px-6 pt-5 pb-4">
          <div className="flex items-center gap-3">
            <img src="/favicon.svg" alt="BotPlexus" className="w-7 h-7 rounded-lg" />
            <span className="font-semibold text-sm text-muted-foreground">
              Step {step} of {STEPS.length}
            </span>
          </div>
          <button
            onClick={handleFinish}
            className="text-muted-foreground hover:text-foreground transition-colors p-1 rounded"
            aria-label="Skip onboarding"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {/* Progress bar */}
        <div className="mx-6 h-1 bg-muted rounded-full overflow-hidden mb-6">
          <motion.div
            className="h-full bg-primary rounded-full"
            animate={{ width: `${progressPct}%` }}
            transition={{ type: "spring", stiffness: 200, damping: 25 }}
          />
        </div>

        {/* Step content */}
        <div className="px-6 pb-6 min-h-[280px]">
          <AnimatePresence mode="wait">
            <motion.div
              key={step}
              initial={{ opacity: 0, x: 20 }}
              animate={{ opacity: 1, x: 0 }}
              exit={{ opacity: 0, x: -20 }}
              transition={{ duration: 0.2 }}
            >
              {/* Step icon + title */}
              {(() => {
                const current = STEPS[step - 1];
                const StepIcon = current.icon;
                return (
                  <div className="flex flex-col items-center text-center mb-6">
                    <div className="w-14 h-14 rounded-2xl bg-primary/10 flex items-center justify-center mb-4">
                      <StepIcon className="w-7 h-7 text-primary" />
                    </div>
                    <h2 className="text-xl font-semibold mb-1">{current.title}</h2>
                    <p className="text-sm text-muted-foreground">{current.subtitle}</p>
                  </div>
                );
              })()}

              {/* Step 1: Welcome */}
              {step === 1 && (
                <div className="grid grid-cols-3 gap-3 text-center">
                  {[
                    { emoji: "📄", text: "Upload your docs" },
                    { emoji: "🎨", text: "Style your bot" },
                    { emoji: "🚀", text: "Embed anywhere" },
                  ].map(({ emoji, text }) => (
                    <div key={text} className="bg-muted/40 rounded-xl p-3">
                      <div className="text-2xl mb-1">{emoji}</div>
                      <p className="text-xs text-muted-foreground">{text}</p>
                    </div>
                  ))}
                </div>
              )}

              {/* Step 2: Upload */}
              {step === 2 && (
                <div className="space-y-3">
                  <input
                    ref={fileRef}
                    type="file"
                    multiple
                    accept=".pdf,.docx,.csv,.txt,.xlsx,.md,.html,.htm,.json"
                    className="hidden"
                    onChange={e => handleUpload(e.target.files)}
                  />
                  {!uploadDone ? (
                    <button
                      onClick={() => fileRef.current?.click()}
                      disabled={uploading}
                      className="w-full border-2 border-dashed border-border hover:border-primary/50 rounded-xl px-4 py-8 flex flex-col items-center gap-2 transition-colors group disabled:opacity-60"
                    >
                      {uploading ? (
                        <Loader2 className="w-8 h-8 animate-spin text-primary" />
                      ) : (
                        <UploadCloud className="w-8 h-8 text-muted-foreground group-hover:text-primary transition-colors" />
                      )}
                      <span className="text-sm text-muted-foreground">
                        {uploading ? "Uploading…" : "Click to select files"}
                      </span>
                      <span className="text-xs text-muted-foreground/60">PDF, DOCX, CSV, TXT, XLSX and more</span>
                    </button>
                  ) : (
                    <div className="flex items-center gap-3 bg-green-500/10 text-green-600 dark:text-green-400 rounded-xl px-4 py-4">
                      <CheckCircle className="w-5 h-5 shrink-0" />
                      <div>
                        <p className="text-sm font-medium">Files uploaded successfully!</p>
                        <p className="text-xs opacity-75">Processing happens in the background.</p>
                      </div>
                    </div>
                  )}
                  {uploadError && (
                    <p className="text-xs text-destructive bg-destructive/10 rounded-lg px-3 py-2">{uploadError}</p>
                  )}
                  <p className="text-xs text-center text-muted-foreground">
                    You can skip this and upload documents later from File Upload.
                  </p>
                </div>
              )}

              {/* Step 3: Customize */}
              {step === 3 && (
                <div className="space-y-4">
                  {/* Template picker */}
                  {wizardTemplates.length > 0 && (
                    <div>
                      <p className="text-xs font-medium text-muted-foreground mb-2 flex items-center gap-1.5">
                        <Sparkles className="w-3 h-3" />Start from a template (optional)
                      </p>
                      <div className="grid grid-cols-4 gap-1.5">
                        {wizardTemplates.map(t => {
                          const Icon = ICON_MAP[t.icon] ?? Sparkles;
                          const isSelected = selectedTemplate === t.id;
                          return (
                            <button
                              key={t.id}
                              onClick={() => applyTemplate(t.id)}
                              disabled={applyingTemplate}
                              className={`flex flex-col items-center gap-1 p-2 rounded-xl border text-center transition-all
                                ${isSelected
                                  ? "border-primary bg-primary/10 text-primary"
                                  : "border-border bg-muted/30 text-muted-foreground hover:border-primary/40 hover:text-foreground"}`}
                            >
                              <Icon className="w-4 h-4" />
                              <span className="text-[9px] font-medium leading-tight">{t.name}</span>
                            </button>
                          );
                        })}
                      </div>
                      {selectedTemplate && (
                        <p className="text-[10px] text-emerald-400 mt-1.5 flex items-center gap-1">
                          <CheckCircle className="w-3 h-3" />Template applied — you can still adjust these fields.
                        </p>
                      )}
                    </div>
                  )}
                  <div>
                    <label className="block text-xs font-medium text-foreground mb-1.5">Bot Name</label>
                    <input
                      type="text"
                      value={botName}
                      onChange={e => setBotName(e.target.value)}
                      placeholder="e.g. SupportBot"
                      maxLength={64}
                      className="w-full bg-background border border-input rounded-xl px-3 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-primary/40 transition"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-medium text-foreground mb-1.5">Welcome Message</label>
                    <textarea
                      value={welcomeMessage}
                      onChange={e => setWelcomeMessage(e.target.value)}
                      rows={2}
                      maxLength={500}
                      className="w-full bg-background border border-input rounded-xl px-3 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-primary/40 transition resize-none"
                    />
                  </div>
                </div>
              )}

              {/* Step 4: Embed code */}
              {step === 4 && (
                <div className="space-y-4">
                  <div className="bg-muted/50 rounded-xl p-4">
                    <p className="text-xs text-muted-foreground mb-2">Paste this before the <code className="font-mono">&lt;/body&gt;</code> tag on your website:</p>
                    <pre className="text-xs text-foreground/90 font-mono break-all whitespace-pre-wrap leading-relaxed">
                      {embedCode}
                    </pre>
                  </div>
                  <Button className="w-full" onClick={handleCopy} variant={copied ? "outline" : "default"}>
                    {copied ? (
                      <><Check className="w-4 h-4 mr-2" /> Copied!</>
                    ) : (
                      <><Copy className="w-4 h-4 mr-2" /> Copy embed code</>
                    )}
                  </Button>
                  <p className="text-xs text-center text-muted-foreground">
                    You can always find this code on the <strong>Embedded Widget</strong> page.
                  </p>
                </div>
              )}
            </motion.div>
          </AnimatePresence>
        </div>

        {/* Footer buttons */}
        <div className="flex items-center justify-between px-6 py-4 border-t border-border bg-muted/20">
          <button
            onClick={handleFinish}
            className="text-xs text-muted-foreground hover:text-foreground transition-colors"
          >
            Skip setup
          </button>
          <div className="flex items-center gap-2">
            {step > 1 && (
              <Button variant="outline" size="sm" onClick={() => setStep(s => s - 1)} disabled={saving}>
                Back
              </Button>
            )}
            {step < 4 ? (
              <Button size="sm" onClick={handleNext} disabled={saving || (step === 3 && !botName.trim())}>
                {saving ? <Loader2 className="w-4 h-4 animate-spin mr-1" /> : null}
                Next
                <ChevronRight className="w-4 h-4 ml-1" />
              </Button>
            ) : (
              <Button size="sm" onClick={handleFinish}>
                Go to dashboard
                <ChevronRight className="w-4 h-4 ml-1" />
              </Button>
            )}
          </div>
        </div>
      </motion.div>
    </div>
  );
}
