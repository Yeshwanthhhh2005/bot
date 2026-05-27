import { useState, useEffect } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { motion, AnimatePresence } from "framer-motion";
import {
  PhoneForwarded, CheckCircle2, XCircle, Clock, Mail,
  MessageSquare, Loader2, AlertCircle, Plus, Trash2, Save,
  Inbox, Settings as SettingsIcon, Info, ToggleLeft, ToggleRight,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { useAuth } from "@/hooks/useAuth";
import { useToast } from "@/hooks/use-toast";
import { PlanGate } from "@/components/PlanGate";
import { parseApiError } from "@/lib/api-error";

const INBOX_API = "/api/handoff-requests";
const SETTINGS_API = (pid: string) => `/api/projects/${pid}/handoff-settings`;

type HandoffStatus = "pending" | "resolved" | "dismissed";

interface HandoffRow {
  id: string;
  project_id: string | null;
  session_id: string | null;
  user_email: string | null;
  user_message: string | null;
  status: HandoffStatus;
  created_at: string;
}

interface HandoffSettings {
  enabled: boolean;
  triggers: string[];
  fallback_message: string | null;
}

const DEFAULT_FALLBACK_PLACEHOLDER =
  "Let me connect you with our support team. No agents are available right now — please share your email and we'll get back to you shortly.";

const TRIGGER_PRESETS = [
  "User asks for a refund",
  "User is angry or frustrated",
  "User asks about billing or legal matters",
  "Bot fails to answer the same question twice",
  "User explicitly asks to speak with a human",
];

function relativeTime(isoStr: string): string {
  const diff = Date.now() - new Date(isoStr).getTime();
  const m = Math.floor(diff / 60000);
  if (m < 1) return "just now";
  if (m < 60) return `${m}m ago`;
  const h = Math.floor(m / 60);
  if (h < 24) return `${h}h ago`;
  return `${Math.floor(h / 24)}d ago`;
}

function StatusBadge({ status }: { status: HandoffStatus }) {
  const map: Record<HandoffStatus, { label: string; className: string }> = {
    pending:   { label: "Pending",   className: "bg-amber-500/15 text-amber-400 border-amber-500/20" },
    resolved:  { label: "Resolved",  className: "bg-emerald-500/15 text-emerald-400 border-emerald-500/20" },
    dismissed: { label: "Dismissed", className: "bg-muted text-muted-foreground border-border" },
  };
  const { label, className } = map[status] ?? map.pending;
  return (
    <span className={`text-[11px] font-semibold px-2 py-0.5 rounded-full border ${className}`}>
      {label}
    </span>
  );
}

// ── Settings tab ─────────────────────────────────────────────────────────────
function SettingsTab() {
  const { projectId, token } = useAuth();
  const { toast } = useToast();
  const pid = projectId ?? "";
  const headers: Record<string, string> = token ? { Authorization: `Bearer ${token}` } : {};

  const [enabled, setEnabled] = useState(false);
  const [triggers, setTriggers] = useState<string[]>([]);
  const [fallback, setFallback] = useState("");
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (!pid) return;
    let cancelled = false;
    fetch(SETTINGS_API(pid), { headers })
      .then((r) => (r.ok ? r.json() : null))
      .then((data: HandoffSettings | null) => {
        if (cancelled || !data) return;
        setEnabled(!!data.enabled);
        setTriggers(Array.isArray(data.triggers) ? data.triggers : []);
        setFallback(data.fallback_message || "");
      })
      .catch(() => {})
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pid]);

  const updateTrigger = (idx: number, value: string) =>
    setTriggers((arr) => arr.map((t, i) => (i === idx ? value : t)));
  const removeTrigger = (idx: number) =>
    setTriggers((arr) => arr.filter((_, i) => i !== idx));
  const addTrigger = (value = "") => {
    if (triggers.length >= 20) return;
    setTriggers((arr) => [...arr, value]);
  };

  async function save() {
    if (!pid) return;
    setSaving(true);
    try {
      const payload = {
        enabled,
        triggers: triggers.map((t) => t.trim()).filter(Boolean),
        fallback_message: fallback.trim() || null,
      };
      const res = await fetch(SETTINGS_API(pid), {
        method: "PUT",
        headers: { "Content-Type": "application/json", ...headers },
        body: JSON.stringify(payload),
      });
      if (res.ok) {
        const data = (await res.json()) as HandoffSettings;
        setEnabled(!!data.enabled);
        setTriggers(Array.isArray(data.triggers) ? data.triggers : []);
        setFallback(data.fallback_message || "");
        toast({ title: "Saved", description: "Handoff settings updated." });
      } else {
        const detail = await parseApiError(res);
        toast({ title: "Error", description: detail, variant: "destructive" });
      }
    } catch {
      toast({ title: "Error", description: "Failed to save settings.", variant: "destructive" });
    } finally {
      setSaving(false);
    }
  }

  if (loading) {
    return (
      <div className="flex items-center gap-2 text-muted-foreground py-12 justify-center">
        <Loader2 className="w-5 h-5 animate-spin" />
        <span className="text-sm">Loading settings…</span>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      {/* Intro */}
      <div className="rounded-xl border border-border bg-muted/30 p-5 flex items-start gap-3">
        <Info className="w-5 h-5 text-primary shrink-0 mt-0.5" />
        <div className="space-y-1.5 text-sm">
          <p className="font-medium text-foreground">What are handoffs?</p>
          <p className="text-muted-foreground leading-relaxed">
            Handoffs let your chatbot smoothly transfer a conversation to a human when it can't help —
            for example when a user asks for a refund, gets frustrated, or has a question outside the
            bot's scope. The chatbot detects these moments automatically based on the trigger
            use-cases you define below. Leave handoffs off if your business doesn't have humans to
            follow up.
          </p>
        </div>
      </div>

      {/* Enable toggle */}
      <div className="glass-card rounded-2xl border-border overflow-hidden">
        <div className="px-6 py-5 flex items-center justify-between gap-4">
          <div className="min-w-0">
            <p className="font-medium">Enable handoffs</p>
            <p className="text-xs text-muted-foreground mt-0.5">
              When off, the chatbot never transfers a conversation. When on, the trigger list below
              is added to the bot's instructions and matches will start the handoff flow.
            </p>
          </div>
          <button
            type="button"
            onClick={() => setEnabled((v) => !v)}
            className="flex items-center gap-2 shrink-0"
            aria-pressed={enabled}
          >
            {enabled ? (
              <ToggleRight className="w-9 h-9 text-primary" />
            ) : (
              <ToggleLeft className="w-9 h-9 text-muted-foreground" />
            )}
            <span className={`text-sm font-medium ${enabled ? "text-primary" : "text-muted-foreground"}`}>
              {enabled ? "On" : "Off"}
            </span>
          </button>
        </div>
      </div>

      {/* Triggers + fallback (only visible when enabled) */}
      <AnimatePresence initial={false}>
        {enabled && (
          <motion.div
            initial={{ opacity: 0, height: 0 }}
            animate={{ opacity: 1, height: "auto" }}
            exit={{ opacity: 0, height: 0 }}
            transition={{ duration: 0.18 }}
            className="overflow-hidden space-y-6"
          >
            {/* Triggers */}
            <div className="glass-card rounded-2xl border-border overflow-hidden">
              <div className="px-6 py-4 border-b border-border bg-muted/40">
                <h3 className="font-medium">When should handoff be triggered?</h3>
                <p className="text-xs text-muted-foreground mt-0.5">
                  Describe each situation in plain English. The chatbot evaluates every message
                  against this list and starts the handoff flow as soon as a clear match is detected.
                  Up to 20 triggers.
                </p>
              </div>
              <div className="p-6 space-y-3">
                {triggers.length === 0 && (
                  <div className="rounded-lg border border-dashed border-border px-4 py-6 text-center text-sm text-muted-foreground">
                    No triggers yet. Add one below or pick a starting preset.
                  </div>
                )}

                {triggers.map((t, idx) => (
                  <div key={idx} className="flex gap-2 items-start">
                    <input
                      value={t}
                      onChange={(e) => updateTrigger(idx, e.target.value.slice(0, 200))}
                      placeholder="e.g. User asks for a refund"
                      maxLength={200}
                      className="flex-1 bg-background border border-input rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary/50"
                    />
                    <button
                      type="button"
                      onClick={() => removeTrigger(idx)}
                      className="h-9 w-9 rounded-lg border border-border text-muted-foreground hover:text-destructive hover:border-destructive/40 flex items-center justify-center shrink-0"
                      title="Remove trigger"
                      aria-label="Remove trigger"
                    >
                      <Trash2 className="w-4 h-4" />
                    </button>
                  </div>
                ))}

                <div className="flex flex-wrap gap-2 pt-2">
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    className="gap-2"
                    onClick={() => addTrigger("")}
                    disabled={triggers.length >= 20}
                  >
                    <Plus className="w-4 h-4" /> Add trigger
                  </Button>
                  {TRIGGER_PRESETS.filter(
                    (p) => !triggers.some((t) => t.trim().toLowerCase() === p.toLowerCase()),
                  ).slice(0, 5).map((p) => (
                    <button
                      key={p}
                      type="button"
                      onClick={() => addTrigger(p)}
                      disabled={triggers.length >= 20}
                      className="text-xs px-3 py-1.5 rounded-full border border-border bg-background hover:border-primary/50 hover:text-foreground text-muted-foreground transition-colors disabled:opacity-40 disabled:cursor-not-allowed"
                    >
                      + {p}
                    </button>
                  ))}
                </div>
                <p className="text-[10px] text-muted-foreground pt-1">{triggers.length}/20 triggers</p>
              </div>
            </div>

            {/* Fallback message */}
            <div className="glass-card rounded-2xl border-border overflow-hidden">
              <div className="px-6 py-4 border-b border-border bg-muted/40">
                <h3 className="font-medium">Fallback message</h3>
                <p className="text-xs text-muted-foreground mt-0.5">
                  What the bot says when a trigger matches and no live agent is available. Users are
                  then prompted for an email so your team can follow up.
                </p>
              </div>
              <div className="p-6">
                <Label className="text-xs text-muted-foreground uppercase tracking-wide">Message</Label>
                <textarea
                  value={fallback}
                  onChange={(e) => setFallback(e.target.value.slice(0, 500))}
                  rows={3}
                  maxLength={500}
                  placeholder={DEFAULT_FALLBACK_PLACEHOLDER}
                  className="w-full mt-2 bg-background border border-input rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary/50 resize-y"
                />
                <p className="text-[10px] text-muted-foreground mt-1">
                  {fallback.length}/500 — leave blank to use the default.
                </p>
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
        <p className="text-xs text-muted-foreground">
          Changes apply to new chat sessions immediately.
        </p>
      </div>
    </div>
  );
}

// ── Inbox tab (the original handoff list) ────────────────────────────────────
function InboxTab() {
  const queryClient = useQueryClient();
  const { projectId, token } = useAuth();
  const [statusFilter, setStatusFilter] = useState<HandoffStatus>("pending");
  const headers: Record<string, string> = token ? { Authorization: `Bearer ${token}` } : {};

  const { data, isLoading, isError } = useQuery<HandoffRow[]>({
    queryKey: [INBOX_API, projectId, statusFilter],
    enabled: !!projectId,
    queryFn: async () => {
      const params = new URLSearchParams({ status: statusFilter });
      if (projectId) params.set("project_id", projectId);
      const res = await fetch(`${INBOX_API}?${params}`, { headers });
      if (!res.ok) throw new Error(res.statusText);
      return res.json();
    },
    refetchInterval: statusFilter === "pending" ? 15000 : false,
  });

  const rows = data ?? [];

  const actionMutation = useMutation({
    mutationFn: async ({ id, action }: { id: string; action: "resolve" | "dismiss" }) => {
      const res = await fetch(`${INBOX_API}/${id}/${action}`, { method: "POST", headers });
      if (!res.ok) throw new Error(await parseApiError(res));
    },
    onSuccess: () => queryClient.invalidateQueries({ queryKey: [INBOX_API] }),
  });

  return (
    <div className="space-y-6">
      <div className="flex gap-2">
        {(["pending", "resolved", "dismissed"] as const).map((s) => (
          <button
            key={s}
            onClick={() => setStatusFilter(s)}
            className={`px-4 py-1.5 rounded-full text-sm font-medium transition-colors ${
              statusFilter === s
                ? "bg-primary text-primary-foreground"
                : "bg-muted text-muted-foreground hover:bg-muted/80"
            }`}
          >
            {s.charAt(0).toUpperCase() + s.slice(1)}
          </button>
        ))}
      </div>

      {isLoading && (
        <div className="flex items-center gap-2 text-muted-foreground py-12 justify-center">
          <Loader2 className="w-5 h-5 animate-spin" />
          <span className="text-sm">Loading handoffs…</span>
        </div>
      )}

      {isError && (
        <div className="flex items-center gap-3 py-6 px-5 rounded-xl border border-destructive/20 bg-destructive/5 text-destructive">
          <AlertCircle className="w-5 h-5 shrink-0" />
          <p className="text-sm font-medium">Failed to load handoff requests</p>
        </div>
      )}

      <AnimatePresence>
        {!isLoading && !isError && rows.length === 0 && (
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            className="flex flex-col items-center justify-center py-20 text-center"
          >
            <div className="w-16 h-16 rounded-2xl bg-muted/20 border border-border flex items-center justify-center mb-4">
              <PhoneForwarded className="w-7 h-7 text-muted-foreground opacity-40" />
            </div>
            <p className="text-muted-foreground text-sm font-medium">No {statusFilter} handoffs</p>
            <p className="text-xs text-muted-foreground/60 mt-1">
              Handoff requests appear here when users ask to speak with your team.
            </p>
          </motion.div>
        )}

        {!isLoading && !isError && rows.map((row, i) => (
          <motion.div
            key={row.id}
            initial={{ opacity: 0, y: 8 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, x: -16, height: 0, marginBottom: 0 }}
            transition={{ delay: i * 0.04 }}
            className="glass-card rounded-xl border-border p-5 space-y-3"
          >
            <div className="flex items-start justify-between gap-4">
              <div className="flex items-center gap-3 min-w-0">
                <div className="w-9 h-9 rounded-lg bg-primary/10 flex items-center justify-center shrink-0">
                  <PhoneForwarded className="w-4 h-4 text-primary" />
                </div>
                <div className="min-w-0">
                  <div className="flex items-center gap-2 flex-wrap">
                    <StatusBadge status={row.status} />
                    <span className="text-xs text-muted-foreground">{relativeTime(row.created_at)}</span>
                  </div>
                  {row.user_email && (
                    <div className="flex items-center gap-1.5 mt-1 text-sm text-foreground">
                      <Mail className="w-3.5 h-3.5 text-muted-foreground shrink-0" />
                      <span className="truncate">{row.user_email}</span>
                    </div>
                  )}
                </div>
              </div>

              {row.status === "pending" && (
                <div className="flex gap-2 shrink-0">
                  <Button
                    size="sm"
                    variant="outline"
                    className="h-8 text-xs gap-1.5 text-emerald-400 border-emerald-500/30 hover:bg-emerald-500/10"
                    onClick={() => actionMutation.mutate({ id: row.id, action: "resolve" })}
                    disabled={actionMutation.isPending}
                  >
                    <CheckCircle2 className="w-3.5 h-3.5" /> Resolve
                  </Button>
                  <Button
                    size="sm"
                    variant="ghost"
                    className="h-8 text-xs gap-1.5 text-muted-foreground"
                    onClick={() => actionMutation.mutate({ id: row.id, action: "dismiss" })}
                    disabled={actionMutation.isPending}
                  >
                    <XCircle className="w-3.5 h-3.5" /> Dismiss
                  </Button>
                </div>
              )}
            </div>

            {row.user_message && (
              <div className="flex items-start gap-2 bg-muted/30 rounded-lg px-3 py-2.5">
                <MessageSquare className="w-3.5 h-3.5 text-muted-foreground shrink-0 mt-0.5" />
                <p className="text-sm text-foreground/80 leading-relaxed">{row.user_message}</p>
              </div>
            )}

            {row.session_id && (
              <div className="flex items-center gap-1.5">
                <Clock className="w-3 h-3 text-muted-foreground" />
                <a
                  href={`/app/conversations?session=${row.session_id}`}
                  className="text-xs text-primary/70 hover:text-primary transition-colors"
                >
                  View conversation →
                </a>
              </div>
            )}
          </motion.div>
        ))}
      </AnimatePresence>
    </div>
  );
}

// ── Page wrapper with tab switcher ───────────────────────────────────────────
export default function Handoffs() {
  const [tab, setTab] = useState<"settings" | "inbox">("settings");

  return (
    <motion.div initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} className="space-y-6 max-w-4xl">
      <div>
        <h1 className="text-3xl font-semibold tracking-tight">Handoffs</h1>
        <p className="text-muted-foreground mt-2">
          Configure how the chatbot escalates conversations to a human, and review incoming requests.
        </p>
      </div>

      <PlanGate feature="handoff">
        <div className="flex gap-1 p-1 rounded-full bg-muted/40 border border-border w-fit">
          <button
            type="button"
            onClick={() => setTab("settings")}
            className={`flex items-center gap-1.5 px-4 py-1.5 rounded-full text-sm font-medium transition-colors ${
              tab === "settings"
                ? "bg-background text-foreground shadow-sm"
                : "text-muted-foreground hover:text-foreground"
            }`}
          >
            <SettingsIcon className="w-3.5 h-3.5" /> Settings
          </button>
          <button
            type="button"
            onClick={() => setTab("inbox")}
            className={`flex items-center gap-1.5 px-4 py-1.5 rounded-full text-sm font-medium transition-colors ${
              tab === "inbox"
                ? "bg-background text-foreground shadow-sm"
                : "text-muted-foreground hover:text-foreground"
            }`}
          >
            <Inbox className="w-3.5 h-3.5" /> Inbox
          </button>
        </div>

        {tab === "settings" ? <SettingsTab /> : <InboxTab />}
      </PlanGate>
    </motion.div>
  );
}
