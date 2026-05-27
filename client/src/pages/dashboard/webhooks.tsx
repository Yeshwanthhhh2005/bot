import { useState, useEffect, useCallback } from "react";
import { motion, AnimatePresence } from "framer-motion";
import { ComingSoonGate } from "@/components/ComingSoonGate";
import {
  Zap, Plus, Trash2, Edit2, Play, CheckCircle2, XCircle,
  Loader2, AlertCircle, ToggleLeft, ToggleRight, X, Info,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useAuth } from "@/hooks/useAuth";
import { useToast } from "@/hooks/use-toast";
import { validate, webhookSchema } from "@/lib/validation";

// ── Types ──────────────────────────────────────────────────────────────────────
interface Webhook {
  id: string;
  name: string;
  description: string | null;
  trigger_type: string;
  trigger_config: Record<string, unknown>;
  webhook_url: string;
  webhook_method: string;
  webhook_headers: Record<string, string>;
  active: boolean;
  last_triggered_at: string | null;
  trigger_count: number;
  last_error: string | null;
  created_at: string;
}

interface TestResult {
  success: boolean;
  status_code: number | null;
  response_time_ms: number | null;
  error: string | null;
}

// ── Constants ─────────────────────────────────────────────────────────────────
const TRIGGER_TYPES = [
  { value: "on_keyword",          label: "On Keyword",          color: "bg-green-500/15 text-green-600",  desc: "Fires when the user's message contains specific keywords" },
  { value: "on_low_confidence",   label: "On Low Confidence",   color: "bg-amber-500/15 text-amber-600",  desc: "Fires when the bot isn't confident in its answer" },
  { value: "on_handoff",          label: "On Handoff",          color: "bg-red-500/15 text-red-600",      desc: "Fires when a human handoff request is created" },
  { value: "on_new_conversation", label: "On New Conversation", color: "bg-blue-500/15 text-blue-600",    desc: "Fires when a new chat session starts" },
  { value: "on_negative_feedback",label: "On Negative Feedback",color: "bg-purple-500/15 text-purple-600",desc: "Fires when a user gives negative feedback" },
  { value: "on_conversation_end", label: "On Conversation End", color: "bg-slate-500/15 text-slate-600",  desc: "Fires when a conversation ends" },
];

function triggerMeta(type: string) {
  return TRIGGER_TYPES.find((t) => t.value === type) ?? { label: type, color: "bg-muted text-muted-foreground", desc: "" };
}

function timeAgo(iso: string | null): string {
  if (!iso) return "Never";
  const diff = Math.floor((Date.now() - new Date(iso).getTime()) / 1000);
  if (diff < 60) return "just now";
  if (diff < 3600) return `${Math.floor(diff / 60)}m ago`;
  if (diff < 86400) return `${Math.floor(diff / 3600)}h ago`;
  return `${Math.floor(diff / 86400)}d ago`;
}

// ── Blank form state ───────────────────────────────────────────────────────────
const blankForm = () => ({
  name: "",
  description: "",
  trigger_type: "on_keyword",
  keywords: "",
  match_mode: "any",
  threshold: "0.25",
  webhook_url: "",
  webhook_method: "POST",
  headers: [{ key: "", value: "" }] as { key: string; value: string }[],
});

// ── Main component ─────────────────────────────────────────────────────────────
function WebhooksInner() {
  const { token, projectId } = useAuth();
  const { toast } = useToast();
  const [webhooks, setWebhooks] = useState<Webhook[]>([]);
  const [loading, setLoading] = useState(true);
  const [dialogOpen, setDialogOpen] = useState(false);
  const [editId, setEditId] = useState<string | null>(null);
  const [form, setForm] = useState(blankForm());
  const [saving, setSaving] = useState(false);
  const [testingId, setTestingId] = useState<string | null>(null);
  const [testResult, setTestResult] = useState<{ id: string; result: TestResult } | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);

  const headers = { Authorization: `Bearer ${token}` };

  const fetchWebhooks = useCallback(() => {
    if (!token || !projectId) return;
    setLoading(true);
    fetch(`/api/projects/${projectId}/webhooks`, { headers })
      .then((r) => r.ok ? r.json() : [])
      .then(setWebhooks)
      .catch(() => setWebhooks([]))
      .finally(() => setLoading(false));
  }, [token, projectId]);

  useEffect(() => { fetchWebhooks(); }, [fetchWebhooks]);

  // ── Open dialog ──────────────────────────────────────────────────────────────
  const openCreate = () => {
    setEditId(null);
    setForm(blankForm());
    setDialogOpen(true);
  };

  const openEdit = (wh: Webhook) => {
    setEditId(wh.id);
    const kws = (wh.trigger_config.keywords as string[] | undefined) ?? [];
    const headerPairs = Object.entries(wh.webhook_headers).map(([k, v]) => ({ key: k, value: v }));
    setForm({
      name: wh.name,
      description: wh.description ?? "",
      trigger_type: wh.trigger_type,
      keywords: kws.join(", "),
      match_mode: (wh.trigger_config.match_mode as string) ?? "any",
      threshold: String(wh.trigger_config.threshold ?? "0.25"),
      webhook_url: wh.webhook_url,
      webhook_method: wh.webhook_method,
      headers: headerPairs.length ? headerPairs : [{ key: "", value: "" }],
    });
    setDialogOpen(true);
  };

  // ── Build request body ────────────────────────────────────────────────────────
  const buildBody = () => {
    const trigger_config: Record<string, unknown> = {};
    if (form.trigger_type === "on_keyword") {
      trigger_config.keywords = form.keywords.split(",").map((k) => k.trim()).filter(Boolean);
      trigger_config.match_mode = form.match_mode;
    }
    if (form.trigger_type === "on_low_confidence") {
      trigger_config.threshold = parseFloat(form.threshold) || 0.25;
    }
    const webhook_headers: Record<string, string> = {};
    form.headers.forEach(({ key, value }) => { if (key.trim()) webhook_headers[key.trim()] = value; });
    return {
      name: form.name.trim(),
      description: form.description.trim() || undefined,
      trigger_type: form.trigger_type,
      trigger_config,
      webhook_url: form.webhook_url.trim(),
      webhook_method: form.webhook_method,
      webhook_headers,
    };
  };

  // ── Save ─────────────────────────────────────────────────────────────────────
  const handleSave = async () => {
    const { success, errors } = validate(webhookSchema, {
      name: form.name,
      url: form.webhook_url,
      trigger: form.trigger_type,
    });
    if (!success) {
      toast({ title: Object.values(errors!)[0], variant: "destructive" });
      return;
    }
    setSaving(true);
    try {
      const url = editId
        ? `/api/projects/${projectId}/webhooks/${editId}`
        : `/api/projects/${projectId}/webhooks`;
      const res = await fetch(url, {
        method: editId ? "PUT" : "POST",
        headers: { ...headers, "Content-Type": "application/json" },
        body: JSON.stringify(buildBody()),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error((err as { detail?: string }).detail || "Failed to save");
      }
      toast({ title: editId ? "Webhook updated" : "Webhook created" });
      setDialogOpen(false);
      fetchWebhooks();
    } catch (e) {
      toast({ title: "Error", description: e instanceof Error ? e.message : "Failed", variant: "destructive" });
    } finally {
      setSaving(false);
    }
  };

  // ── Toggle active ─────────────────────────────────────────────────────────────
  const toggleActive = async (wh: Webhook) => {
    try {
      const res = await fetch(`/api/projects/${projectId}/webhooks/${wh.id}`, {
        method: "PUT",
        headers: { ...headers, "Content-Type": "application/json" },
        body: JSON.stringify({ active: !wh.active }),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        toast({ title: "Error", description: (err as { detail?: string }).detail || "Failed to update webhook", variant: "destructive" });
      }
    } catch {
      toast({ title: "Error", description: "Failed to update webhook", variant: "destructive" });
    } finally {
      fetchWebhooks();
    }
  };

  // ── Delete ────────────────────────────────────────────────────────────────────
  const handleDelete = async (id: string) => {
    setDeletingId(id);
    try {
      const res = await fetch(`/api/projects/${projectId}/webhooks/${id}`, { method: "DELETE", headers });
      if (!res.ok && res.status !== 404) {
        const err = await res.json().catch(() => ({}));
        toast({ title: "Error", description: (err as { detail?: string }).detail || "Failed to delete webhook", variant: "destructive" });
      }
      fetchWebhooks();
    } catch {
      toast({ title: "Error", description: "Failed to delete webhook", variant: "destructive" });
    } finally {
      setDeletingId(null);
    }
  };

  // ── Test ──────────────────────────────────────────────────────────────────────
  const handleTest = async (id: string) => {
    setTestingId(id);
    setTestResult(null);
    try {
      const res = await fetch(`/api/projects/${projectId}/webhooks/${id}/test`, { method: "POST", headers });
      const data: TestResult = await res.json();
      setTestResult({ id, result: data });
    } catch {
      setTestResult({ id, result: { success: false, status_code: null, response_time_ms: null, error: "Request failed" } });
    } finally {
      setTestingId(null);
    }
  };

  // ── Render ────────────────────────────────────────────────────────────────────
  return (
    <motion.div initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} className="space-y-6 max-w-4xl">
      {/* Header */}
      <div className="flex items-center justify-between flex-wrap gap-3">
        <div>
          <h1 className="text-3xl font-semibold tracking-tight">Webhooks</h1>
          <p className="text-muted-foreground mt-1">
            Fire HTTP requests to external tools when events happen in conversations.
          </p>
        </div>
        <Button onClick={openCreate} className="gap-2 rounded-full px-5">
          <Plus className="w-4 h-4" /> Create Webhook
        </Button>
      </div>

      {loading ? (
        <div className="flex justify-center py-16">
          <Loader2 className="w-5 h-5 animate-spin text-muted-foreground" />
        </div>
      ) : webhooks.length === 0 ? (
        <div className="glass-card rounded-2xl border-border p-12 text-center">
          <div className="w-14 h-14 rounded-2xl bg-primary/10 flex items-center justify-center mx-auto mb-4">
            <Zap className="w-7 h-7 text-primary" />
          </div>
          <h3 className="font-semibold text-lg mb-1">No webhooks yet</h3>
          <p className="text-sm text-muted-foreground max-w-sm mx-auto mb-6">
            Connect your chatbot to Zapier, Make, Slack, CRMs, and more. Trigger HTTP requests when events happen in conversations.
          </p>
          <Button onClick={openCreate} className="gap-2 rounded-full px-5">
            <Plus className="w-4 h-4" /> Create your first webhook
          </Button>
        </div>
      ) : (
        <div className="space-y-3">
          {webhooks.map((wh) => {
            const meta = triggerMeta(wh.trigger_type);
            const tr = testResult?.id === wh.id ? testResult.result : null;
            return (
              <div key={wh.id} className="glass-card rounded-2xl border-border p-5 space-y-3">
                <div className="flex items-start justify-between gap-3 flex-wrap">
                  <div className="flex-1 min-w-0">
                    <div className="flex items-center gap-2 flex-wrap">
                      <span className="font-semibold">{wh.name}</span>
                      <span className={`text-xs px-2 py-0.5 rounded-full font-medium ${meta.color}`}>{meta.label}</span>
                      {wh.last_error && (
                        <span className="text-xs px-2 py-0.5 rounded-full bg-red-500/10 text-red-500 font-medium flex items-center gap-1">
                          <AlertCircle className="w-3 h-3" /> Last call failed
                        </span>
                      )}
                    </div>
                    <p className="text-xs text-muted-foreground mt-1 truncate">{wh.webhook_url}</p>
                    <p className="text-xs text-muted-foreground mt-0.5">
                      Triggered {wh.trigger_count} times · Last: {timeAgo(wh.last_triggered_at)}
                    </p>
                    {wh.last_error && (
                      <p className="text-xs text-red-500 mt-1 truncate">Error: {wh.last_error}</p>
                    )}
                  </div>
                  <div className="flex items-center gap-1 flex-shrink-0">
                    <button
                      onClick={() => toggleActive(wh)}
                      className="p-2 rounded-lg hover:bg-muted transition-colors"
                      title={wh.active ? "Disable" : "Enable"}
                    >
                      {wh.active
                        ? <ToggleRight className="w-5 h-5 text-primary" />
                        : <ToggleLeft className="w-5 h-5 text-muted-foreground" />
                      }
                    </button>
                    <button onClick={() => openEdit(wh)} className="p-2 rounded-lg hover:bg-muted transition-colors" title="Edit">
                      <Edit2 className="w-4 h-4" />
                    </button>
                    <button
                      onClick={() => handleTest(wh.id)}
                      disabled={testingId === wh.id}
                      className="p-2 rounded-lg hover:bg-muted transition-colors"
                      title="Send test"
                    >
                      {testingId === wh.id
                        ? <Loader2 className="w-4 h-4 animate-spin" />
                        : <Play className="w-4 h-4" />
                      }
                    </button>
                    <button
                      onClick={() => handleDelete(wh.id)}
                      disabled={deletingId === wh.id}
                      className="p-2 rounded-lg hover:bg-red-500/10 hover:text-red-500 transition-colors"
                      title="Delete"
                    >
                      {deletingId === wh.id
                        ? <Loader2 className="w-4 h-4 animate-spin" />
                        : <Trash2 className="w-4 h-4" />
                      }
                    </button>
                  </div>
                </div>

                {/* Test result */}
                <AnimatePresence>
                  {tr && (
                    <motion.div
                      initial={{ opacity: 0, height: 0 }}
                      animate={{ opacity: 1, height: "auto" }}
                      exit={{ opacity: 0, height: 0 }}
                      className={`flex items-center gap-2 text-sm rounded-lg px-3 py-2 ${
                        tr.success ? "bg-green-500/10 text-green-600" : "bg-red-500/10 text-red-600"
                      }`}
                    >
                      {tr.success
                        ? <CheckCircle2 className="w-4 h-4 flex-shrink-0" />
                        : <XCircle className="w-4 h-4 flex-shrink-0" />
                      }
                      <span>
                        {tr.success
                          ? `${tr.status_code} OK · ${tr.response_time_ms}ms`
                          : tr.error || `HTTP ${tr.status_code}`
                        }
                      </span>
                    </motion.div>
                  )}
                </AnimatePresence>
              </div>
            );
          })}
        </div>
      )}

      {/* ── Create / Edit dialog ─────────────────────────────────────────────── */}
      <AnimatePresence>
        {dialogOpen && (
          <div
            className="fixed inset-0 z-[9999] flex items-center justify-center p-4"
            style={{ background: "rgba(0,0,0,0.6)", backdropFilter: "blur(4px)" }}
            onClick={(e) => { if (e.target === e.currentTarget) setDialogOpen(false); }}
          >
            <motion.div
              initial={{ opacity: 0, scale: 0.96, y: 8 }}
              animate={{ opacity: 1, scale: 1, y: 0 }}
              exit={{ opacity: 0, scale: 0.96, y: 8 }}
              transition={{ duration: 0.15 }}
              className="bg-card border border-border rounded-2xl w-full max-w-lg shadow-2xl flex flex-col overflow-hidden"
              style={{ maxHeight: "90vh" }}
            >
              {/* Dialog header */}
              <div className="flex items-center justify-between px-5 py-4 border-b border-border flex-shrink-0">
                <h3 className="font-semibold">{editId ? "Edit Webhook" : "Create Webhook"}</h3>
                <button onClick={() => setDialogOpen(false)} className="w-7 h-7 rounded-lg hover:bg-muted flex items-center justify-center transition-colors">
                  <X size={15} />
                </button>
              </div>

              <div className="overflow-y-auto flex-1 p-5 space-y-4">
                {/* Name */}
                <div>
                  <Label className="text-xs uppercase tracking-wide text-muted-foreground">Name *</Label>
                  <Input
                    className="mt-1"
                    placeholder="e.g. Notify Slack on Handoff"
                    value={form.name}
                    onChange={(e) => setForm((f) => ({ ...f, name: e.target.value }))}
                  />
                </div>

                {/* Description */}
                <div>
                  <Label className="text-xs uppercase tracking-wide text-muted-foreground">Description</Label>
                  <Input
                    className="mt-1"
                    placeholder="Optional"
                    value={form.description}
                    onChange={(e) => setForm((f) => ({ ...f, description: e.target.value }))}
                  />
                </div>

                {/* Trigger type */}
                <div>
                  <Label className="text-xs uppercase tracking-wide text-muted-foreground">Trigger</Label>
                  <div className="mt-1 grid grid-cols-1 gap-2">
                    {TRIGGER_TYPES.map((t) => (
                      <button
                        key={t.value}
                        type="button"
                        onClick={() => setForm((f) => ({ ...f, trigger_type: t.value }))}
                        className={`text-left px-3 py-2.5 rounded-xl border text-sm transition-all ${
                          form.trigger_type === t.value
                            ? "border-primary bg-primary/8"
                            : "border-border bg-background hover:bg-muted/50"
                        }`}
                      >
                        <span className="font-medium">{t.label}</span>
                        <span className="text-muted-foreground text-xs ml-2">{t.desc}</span>
                      </button>
                    ))}
                  </div>
                </div>

                {/* Trigger config */}
                {form.trigger_type === "on_keyword" && (
                  <div className="space-y-2">
                    <Label className="text-xs uppercase tracking-wide text-muted-foreground">Keywords (comma-separated) *</Label>
                    <Input
                      placeholder="e.g. pricing, demo, buy"
                      value={form.keywords}
                      onChange={(e) => setForm((f) => ({ ...f, keywords: e.target.value }))}
                    />
                    <div className="flex gap-3">
                      {["any", "all"].map((m) => (
                        <label key={m} className="flex items-center gap-1.5 text-sm cursor-pointer">
                          <input
                            type="radio" name="match_mode" value={m}
                            checked={form.match_mode === m}
                            onChange={() => setForm((f) => ({ ...f, match_mode: m }))}
                          />
                          Match {m === "any" ? "any keyword" : "all keywords"}
                        </label>
                      ))}
                    </div>
                  </div>
                )}
                {form.trigger_type === "on_low_confidence" && (
                  <div>
                    <Label className="text-xs uppercase tracking-wide text-muted-foreground">
                      Confidence threshold: {form.threshold}
                    </Label>
                    <input
                      type="range" min="0.1" max="0.5" step="0.05"
                      value={form.threshold}
                      onChange={(e) => setForm((f) => ({ ...f, threshold: e.target.value }))}
                      className="w-full mt-1 accent-primary"
                    />
                    <div className="flex justify-between text-xs text-muted-foreground">
                      <span>0.1 (very low)</span><span>0.5 (lenient)</span>
                    </div>
                  </div>
                )}

                {/* Webhook URL */}
                <div>
                  <Label className="text-xs uppercase tracking-wide text-muted-foreground">Webhook URL *</Label>
                  <Input
                    className="mt-1"
                    placeholder="https://hooks.zapier.com/..."
                    value={form.webhook_url}
                    onChange={(e) => setForm((f) => ({ ...f, webhook_url: e.target.value }))}
                  />
                  {form.webhook_url && !form.webhook_url.startsWith("https://") && (
                    <p className="text-xs text-red-500 mt-1 flex items-center gap-1">
                      <Info className="w-3 h-3" /> URL must start with https://
                    </p>
                  )}
                </div>

                {/* Method */}
                <div>
                  <Label className="text-xs uppercase tracking-wide text-muted-foreground">HTTP Method</Label>
                  <div className="flex gap-3 mt-1">
                    {["POST", "PUT"].map((m) => (
                      <label key={m} className="flex items-center gap-1.5 text-sm cursor-pointer">
                        <input
                          type="radio" name="method" value={m}
                          checked={form.webhook_method === m}
                          onChange={() => setForm((f) => ({ ...f, webhook_method: m }))}
                        />
                        {m}
                      </label>
                    ))}
                  </div>
                </div>

                {/* Headers */}
                <div>
                  <Label className="text-xs uppercase tracking-wide text-muted-foreground">Custom Headers</Label>
                  <div className="mt-1 space-y-1.5">
                    {form.headers.map((h, i) => (
                      <div key={i} className="flex gap-1.5">
                        <Input
                          placeholder="Header name"
                          value={h.key}
                          onChange={(e) => setForm((f) => {
                            const hs = [...f.headers];
                            hs[i] = { ...hs[i], key: e.target.value };
                            return { ...f, headers: hs };
                          })}
                          className="flex-1"
                        />
                        <Input
                          placeholder="Value"
                          value={h.value}
                          onChange={(e) => setForm((f) => {
                            const hs = [...f.headers];
                            hs[i] = { ...hs[i], value: e.target.value };
                            return { ...f, headers: hs };
                          })}
                          className="flex-1"
                        />
                        <button
                          onClick={() => setForm((f) => ({ ...f, headers: f.headers.filter((_, j) => j !== i) }))}
                          className="p-2 rounded-lg hover:bg-muted transition-colors text-muted-foreground"
                        >
                          <X size={14} />
                        </button>
                      </div>
                    ))}
                    <button
                      type="button"
                      onClick={() => setForm((f) => ({ ...f, headers: [...f.headers, { key: "", value: "" }] }))}
                      className="text-xs text-primary hover:underline"
                    >
                      + Add header
                    </button>
                  </div>
                </div>
              </div>

              {/* Dialog footer */}
              <div className="px-5 py-4 border-t border-border flex justify-end gap-2 flex-shrink-0">
                <Button variant="outline" onClick={() => setDialogOpen(false)}>Cancel</Button>
                <Button onClick={handleSave} disabled={saving} className="gap-2">
                  {saving && <Loader2 className="w-4 h-4 animate-spin" />}
                  {editId ? "Save changes" : "Create webhook"}
                </Button>
              </div>
            </motion.div>
          </div>
        )}
      </AnimatePresence>
    </motion.div>
  );
}

export default function Webhooks() {
  return (
    <ComingSoonGate flag="webhooks">
      <WebhooksInner />
    </ComingSoonGate>
  );
}
