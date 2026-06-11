import { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { ComingSoonGate } from "@/components/ComingSoonGate";
import {
  Zap, Plus, Trash2, Edit2, Play, CheckCircle2, XCircle,
  Loader2, ChevronRight, ChevronLeft, ToggleLeft, ToggleRight,
  Plug, AlertCircle, X, Code,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Dialog, DialogContent, DialogHeader, DialogTitle, DialogFooter,
} from "@/components/ui/dialog";
import { useAuth } from "@/hooks/useAuth";
import { useToast } from "@/hooks/use-toast";
import { validate, customActionSchema } from "@/lib/validation";

// ── Types ──────────────────────────────────────────────────────────────────────

interface ParamDef {
  name: string;
  type: "string" | "number" | "boolean";
  description: string;
  required: boolean;
}

interface CustomAction {
  id: string;
  name: string;
  description: string;
  parameters_schema: Record<string, unknown>;
  action_type: "webhook" | "integration";
  webhook_url: string | null;
  webhook_method: string;
  webhook_headers: Record<string, string>;
  webhook_body_template: string | null;
  integration_id: string | null;
  integration_action: string | null;
  active: boolean;
  require_confirmation: boolean;
  success_message: string | null;
  error_message: string | null;
  execution_count: number;
  last_executed_at: string | null;
  created_at: string;
}

interface Integration {
  id: string;
  name: string;
  description: string;
  icon: string;
  auth_type: string;
  auth_fields: { key: string; label: string; placeholder?: string; multiline?: boolean }[];
  actions: { id: string; name: string; description: string }[];
}

interface ConnectedIntegration {
  integration_id: string;
  name: string;
  description: string;
  status: string;
  connected_at: string | null;
}

// ── Helpers ────────────────────────────────────────────────────────────────────

function authH(token: string | null) {
  return token ? { Authorization: `Bearer ${token}`, "Content-Type": "application/json" } : { "Content-Type": "application/json" };
}

function relativeTime(iso: string | null) {
  if (!iso) return "never";
  const diff = Date.now() - new Date(iso).getTime();
  const mins = Math.floor(diff / 60000);
  if (mins < 1) return "just now";
  if (mins < 60) return `${mins}m ago`;
  const hrs = Math.floor(mins / 60);
  if (hrs < 24) return `${hrs}h ago`;
  return `${Math.floor(hrs / 24)}d ago`;
}

function paramsToSchema(params: ParamDef[]): Record<string, unknown> {
  const properties: Record<string, unknown> = {};
  const required: string[] = [];
  for (const p of params) {
    if (!p.name.trim()) continue;
    properties[p.name] = { type: p.type, description: p.description };
    if (p.required) required.push(p.name);
  }
  return { type: "object", properties, ...(required.length ? { required } : {}) };
}

function schemaToParams(schema: Record<string, unknown>): ParamDef[] {
  const props = (schema.properties as Record<string, Record<string, string>>) || {};
  const req: string[] = (schema.required as string[]) || [];
  return Object.entries(props).map(([name, def]) => ({
    name,
    type: (def.type as ParamDef["type"]) || "string",
    description: def.description || "",
    required: req.includes(name),
  }));
}

function headersToRows(headers: Record<string, string>): { key: string; value: string }[] {
  return Object.entries(headers).map(([key, value]) => ({ key, value }));
}

// ── Action card ───────────────────────────────────────────────────────────────

function ActionCard({
  action,
  onEdit,
  onTest,
  onDelete,
  onToggle,
}: {
  action: CustomAction;
  onEdit: () => void;
  onTest: () => void;
  onDelete: () => void;
  onToggle: () => void;
}) {
  return (
    <div className={`rounded-xl border border-border bg-card p-4 flex flex-col gap-3 ${!action.active ? "opacity-60" : ""}`}>
      <div className="flex items-start justify-between gap-2">
        <div className="flex items-center gap-2 min-w-0">
          <div className="w-7 h-7 rounded-lg bg-primary/10 flex items-center justify-center shrink-0">
            {action.action_type === "integration" ? (
              <Plug className="w-3.5 h-3.5 text-primary" />
            ) : (
              <Zap className="w-3.5 h-3.5 text-primary" />
            )}
          </div>
          <div className="min-w-0">
            <p className="text-sm font-semibold truncate">{action.name}</p>
            <span className="text-[10px] px-1.5 py-0.5 rounded-full bg-muted text-muted-foreground border border-border">
              {action.action_type}
            </span>
          </div>
        </div>
        <button onClick={onToggle} className="shrink-0 mt-0.5">
          {action.active
            ? <ToggleRight className="w-5 h-5 text-primary" />
            : <ToggleLeft className="w-5 h-5 text-muted-foreground" />}
        </button>
      </div>

      <p className="text-xs text-muted-foreground leading-relaxed line-clamp-2">{action.description}</p>

      <p className="text-[10px] text-muted-foreground">
        Executed {action.execution_count} times
        {action.last_executed_at ? ` · Last: ${relativeTime(action.last_executed_at)}` : ""}
      </p>

      <div className="flex items-center gap-1.5 flex-wrap">
        <Button variant="outline" size="sm" className="text-xs h-7 px-2.5" onClick={onEdit}>
          <Edit2 className="w-3 h-3 mr-1" /> Edit
        </Button>
        <Button variant="outline" size="sm" className="text-xs h-7 px-2.5" onClick={onTest}>
          <Play className="w-3 h-3 mr-1" /> Test
        </Button>
        <Button
          variant="outline"
          size="sm"
          className="text-xs h-7 px-2.5 text-destructive hover:text-destructive border-destructive/30 hover:border-destructive/60"
          onClick={onDelete}
        >
          <Trash2 className="w-3 h-3 mr-1" /> Delete
        </Button>
      </div>
    </div>
  );
}

// ── Parameter builder ─────────────────────────────────────────────────────────

function ParamBuilder({ params, onChange }: { params: ParamDef[]; onChange: (p: ParamDef[]) => void }) {
  function update(i: number, field: keyof ParamDef, value: string | boolean) {
    const next = params.map((p, idx) => idx === i ? { ...p, [field]: value } : p);
    onChange(next);
  }
  function remove(i: number) { onChange(params.filter((_, idx) => idx !== i)); }
  function add() { onChange([...params, { name: "", type: "string", description: "", required: false }]); }

  return (
    <div className="space-y-2">
      {params.map((p, i) => (
        <div key={i} className="flex items-center gap-2 flex-wrap border border-border rounded-lg p-2">
          <Input
            placeholder="param_name"
            value={p.name}
            onChange={(e) => update(i, "name", e.target.value)}
            className="text-xs h-7 w-28 font-mono"
          />
          <select
            value={p.type}
            onChange={(e) => update(i, "type", e.target.value)}
            className="h-7 rounded-md border border-input bg-background px-2 text-xs"
          >
            <option value="string">string</option>
            <option value="number">number</option>
            <option value="boolean">boolean</option>
          </select>
          <Input
            placeholder="Description for the AI"
            value={p.description}
            onChange={(e) => update(i, "description", e.target.value)}
            className="text-xs h-7 flex-1 min-w-32"
          />
          <label className="flex items-center gap-1 text-xs text-muted-foreground cursor-pointer">
            <input
              type="checkbox"
              checked={p.required}
              onChange={(e) => update(i, "required", e.target.checked)}
              className="w-3 h-3"
            />
            required
          </label>
          <button onClick={() => remove(i)} className="p-1 rounded hover:bg-destructive/10 text-muted-foreground hover:text-destructive">
            <X className="w-3.5 h-3.5" />
          </button>
        </div>
      ))}
      <Button variant="outline" size="sm" className="text-xs h-7" onClick={add}>
        <Plus className="w-3 h-3 mr-1" /> Add Parameter
      </Button>
    </div>
  );
}

// ── Action builder modal ──────────────────────────────────────────────────────

const EMPTY_ACTION = {
  name: "",
  description: "",
  params: [] as ParamDef[],
  webhookUrl: "",
  webhookMethod: "POST",
  headers: [] as { key: string; value: string }[],
  bodyTemplate: "",
  successMessage: "",
  errorMessage: "",
  requireConfirmation: false,
};

function ActionModal({
  open,
  onClose,
  onSave,
  saving,
  initial,
}: {
  open: boolean;
  onClose: () => void;
  onSave: (data: Record<string, unknown>) => void;
  saving: boolean;
  initial?: CustomAction | null;
}) {
  const [step, setStep] = useState(0);
  const [form, setForm] = useState(() => {
    if (!initial) return EMPTY_ACTION;
    return {
      name: initial.name,
      description: initial.description,
      params: schemaToParams(initial.parameters_schema as Record<string, unknown>),
      webhookUrl: initial.webhook_url || "",
      webhookMethod: initial.webhook_method || "POST",
      headers: headersToRows(initial.webhook_headers || {}),
      bodyTemplate: initial.webhook_body_template || "",
      successMessage: initial.success_message || "",
      errorMessage: initial.error_message || "",
      requireConfirmation: initial.require_confirmation,
    };
  });

  const { toast } = useToast();
  const steps = ["Basic Info", "Parameters", "Webhook", "Messages"];

  function handleSave() {
    const { success, errors } = validate(customActionSchema, {
      name: form.name,
      description: form.description,
      webhook_url: form.webhookUrl,
    });
    if (!success) {
      toast({ title: Object.values(errors!)[0], variant: "destructive" });
      return;
    }
    const headersObj: Record<string, string> = {};
    for (const h of form.headers) {
      if (h.key.trim()) headersObj[h.key.trim()] = h.value;
    }
    onSave({
      name: form.name,
      description: form.description,
      parameters_schema: paramsToSchema(form.params),
      action_type: "webhook",
      webhook_url: form.webhookUrl,
      webhook_method: form.webhookMethod,
      webhook_headers: headersObj,
      webhook_body_template: form.bodyTemplate || null,
      success_message: form.successMessage || null,
      error_message: form.errorMessage || null,
      require_confirmation: form.requireConfirmation,
    });
  }

  if (!open) return null;

  return (
    <Dialog open={open} onOpenChange={onClose}>
      <DialogContent className="max-w-2xl max-h-[90vh] overflow-y-auto">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <Zap className="w-4 h-4 text-primary" />
            {initial ? "Edit Action" : "Create Custom Action"}
          </DialogTitle>
        </DialogHeader>

        {/* Step indicator */}
        <div className="flex items-center gap-1 mb-4">
          {steps.map((s, i) => (
            <div key={s} className="flex items-center gap-1">
              <button
                onClick={() => setStep(i)}
                className={`flex items-center gap-1.5 px-2 py-1 rounded-md text-xs font-medium transition-colors ${
                  step === i ? "bg-primary text-primary-foreground" : "bg-muted text-muted-foreground hover:text-foreground"
                }`}
              >
                <span className="w-4 h-4 rounded-full border text-[10px] flex items-center justify-center">
                  {i + 1}
                </span>
                {s}
              </button>
              {i < steps.length - 1 && <ChevronRight className="w-3 h-3 text-muted-foreground" />}
            </div>
          ))}
        </div>

        {/* Step 0: Basic Info */}
        {step === 0 && (
          <div className="space-y-4">
            <div className="space-y-1.5">
              <Label className="text-xs">Action Name</Label>
              <Input
                placeholder="e.g. Create Support Ticket"
                value={form.name}
                onChange={(e) => setForm((f) => ({ ...f, name: e.target.value }))}
                className="text-xs"
              />
            </div>
            <div className="space-y-1.5">
              <Label className="text-xs">Description (the AI reads this to decide when to call the action)</Label>
              <textarea
                className="w-full rounded-md border border-input bg-background px-3 py-2 text-xs min-h-[80px] resize-none focus:outline-none focus:ring-1 focus:ring-ring"
                placeholder="e.g. Create a support ticket when the user reports a bug or requests a feature. Collect the issue title and description first."
                value={form.description}
                onChange={(e) => setForm((f) => ({ ...f, description: e.target.value }))}
              />
              <p className="text-[10px] text-muted-foreground">Be specific — this determines when and how the AI uses this action.</p>
            </div>
          </div>
        )}

        {/* Step 1: Parameters */}
        {step === 1 && (
          <div className="space-y-3">
            <p className="text-xs text-muted-foreground">Define what information the AI should collect before calling this action.</p>
            <ParamBuilder params={form.params} onChange={(p) => setForm((f) => ({ ...f, params: p }))} />
            {form.params.length > 0 && (
              <div className="rounded-lg border border-border bg-muted/30 p-3">
                <p className="text-[10px] font-medium text-muted-foreground mb-1.5 flex items-center gap-1">
                  <Code className="w-3 h-3" /> Generated JSON Schema
                </p>
                <pre className="text-[10px] font-mono text-foreground overflow-auto">
                  {JSON.stringify(paramsToSchema(form.params), null, 2)}
                </pre>
              </div>
            )}
          </div>
        )}

        {/* Step 2: Webhook */}
        {step === 2 && (
          <div className="space-y-4">
            <div className="flex gap-2">
              <div className="space-y-1.5 flex-1">
                <Label className="text-xs">Webhook URL</Label>
                <Input
                  placeholder="https://api.example.com/webhook"
                  value={form.webhookUrl}
                  onChange={(e) => setForm((f) => ({ ...f, webhookUrl: e.target.value }))}
                  className="text-xs font-mono"
                />
              </div>
              <div className="space-y-1.5 w-24">
                <Label className="text-xs">Method</Label>
                <select
                  value={form.webhookMethod}
                  onChange={(e) => setForm((f) => ({ ...f, webhookMethod: e.target.value }))}
                  className="h-9 w-full rounded-md border border-input bg-background px-2 text-xs"
                >
                  <option>POST</option>
                  <option>PUT</option>
                  <option>PATCH</option>
                </select>
              </div>
            </div>

            <div className="space-y-1.5">
              <Label className="text-xs">Headers</Label>
              <div className="space-y-1.5">
                {form.headers.map((h, i) => (
                  <div key={i} className="flex gap-2 items-center">
                    <Input
                      placeholder="X-API-Key"
                      value={h.key}
                      onChange={(e) => {
                        const next = form.headers.map((r, j) => j === i ? { ...r, key: e.target.value } : r);
                        setForm((f) => ({ ...f, headers: next }));
                      }}
                      className="text-xs font-mono h-7 flex-1"
                    />
                    <Input
                      placeholder="value"
                      value={h.value}
                      onChange={(e) => {
                        const next = form.headers.map((r, j) => j === i ? { ...r, value: e.target.value } : r);
                        setForm((f) => ({ ...f, headers: next }));
                      }}
                      className="text-xs font-mono h-7 flex-1"
                    />
                    <button
                      onClick={() => setForm((f) => ({ ...f, headers: f.headers.filter((_, j) => j !== i) }))}
                      className="p-1 hover:text-destructive text-muted-foreground"
                    >
                      <X className="w-3.5 h-3.5" />
                    </button>
                  </div>
                ))}
                <Button
                  variant="outline"
                  size="sm"
                  className="text-xs h-7"
                  onClick={() => setForm((f) => ({ ...f, headers: [...f.headers, { key: "", value: "" }] }))}
                >
                  <Plus className="w-3 h-3 mr-1" /> Add Header
                </Button>
              </div>
            </div>

            <div className="space-y-1.5">
              <Label className="text-xs">Body Template <span className="text-muted-foreground font-normal">(optional, use {"{{param_name}}"} placeholders)</span></Label>
              <textarea
                className="w-full rounded-md border border-input bg-background px-3 py-2 text-xs font-mono min-h-[80px] resize-none focus:outline-none focus:ring-1 focus:ring-ring"
                placeholder={'{"subject": "{{subject}}", "email": "{{email}}"}'}
                value={form.bodyTemplate}
                onChange={(e) => setForm((f) => ({ ...f, bodyTemplate: e.target.value }))}
              />
              <p className="text-[10px] text-muted-foreground">Leave empty to send raw parameters as JSON.</p>
            </div>
          </div>
        )}

        {/* Step 3: Messages */}
        {step === 3 && (
          <div className="space-y-4">
            <div className="space-y-1.5">
              <Label className="text-xs">Success Message</Label>
              <Input
                placeholder="Your support ticket has been created. Our team will be in touch soon."
                value={form.successMessage}
                onChange={(e) => setForm((f) => ({ ...f, successMessage: e.target.value }))}
                className="text-xs"
              />
            </div>
            <div className="space-y-1.5">
              <Label className="text-xs">Error Message</Label>
              <Input
                placeholder="I couldn't complete that action right now. Please try again."
                value={form.errorMessage}
                onChange={(e) => setForm((f) => ({ ...f, errorMessage: e.target.value }))}
                className="text-xs"
              />
            </div>
            <label className="flex items-center gap-2 cursor-pointer">
              <input
                type="checkbox"
                checked={form.requireConfirmation}
                onChange={(e) => setForm((f) => ({ ...f, requireConfirmation: e.target.checked }))}
                className="w-4 h-4"
              />
              <span className="text-xs">Ask user to confirm before executing</span>
            </label>
          </div>
        )}

        <DialogFooter className="mt-4 flex items-center justify-between">
          <div className="flex gap-2">
            {step > 0 && (
              <Button variant="outline" size="sm" onClick={() => setStep((s) => s - 1)}>
                <ChevronLeft className="w-3.5 h-3.5 mr-1" /> Back
              </Button>
            )}
          </div>
          <div className="flex gap-2">
            <Button variant="outline" size="sm" onClick={onClose}>Cancel</Button>
            {step < steps.length - 1 ? (
              <Button size="sm" onClick={() => setStep((s) => s + 1)}>
                Next <ChevronRight className="w-3.5 h-3.5 ml-1" />
              </Button>
            ) : (
              <Button size="sm" onClick={handleSave} disabled={saving || !form.name.trim() || !form.description.trim()}>
                {saving ? <Loader2 className="w-3.5 h-3.5 mr-1.5 animate-spin" /> : null}
                {saving ? "Saving…" : initial ? "Update Action" : "Create Action"}
              </Button>
            )}
          </div>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

// ── Test modal ────────────────────────────────────────────────────────────────

function TestModal({
  open,
  action,
  token,
  projectId,
  onClose,
}: {
  open: boolean;
  action: CustomAction | null;
  token: string | null;
  projectId: string | null;
  onClose: () => void;
}) {
  const [args, setArgs] = useState("{}");
  const [result, setResult] = useState<Record<string, unknown> | null>(null);
  const [running, setRunning] = useState(false);
  const { toast } = useToast();

  if (!open || !action) return null;

  async function handleRun() {
    if (!projectId || !action) return;
    let parsed: Record<string, unknown>;
    try { parsed = JSON.parse(args); } catch {
      toast({ title: "Invalid JSON in arguments", variant: "destructive" });
      return;
    }
    setRunning(true);
    setResult(null);
    try {
      const res = await fetch(`/api/projects/${projectId}/actions/${action.id}/test`, {
        method: "POST",
        headers: authH(token),
        body: JSON.stringify({ test_arguments: parsed }),
      });
      const data = await res.json();
      setResult(data);
    } catch {
      toast({ title: "Test request failed", variant: "destructive" });
    } finally {
      setRunning(false);
    }
  }

  return (
    <Dialog open={open} onOpenChange={onClose}>
      <DialogContent className="max-w-lg">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <Play className="w-4 h-4 text-primary" /> Test: {action.name}
          </DialogTitle>
        </DialogHeader>
        <div className="space-y-3">
          <div className="space-y-1.5">
            <Label className="text-xs">Test Arguments (JSON)</Label>
            <textarea
              className="w-full rounded-md border border-input bg-background px-3 py-2 text-xs font-mono min-h-[100px] resize-none focus:outline-none focus:ring-1 focus:ring-ring"
              value={args}
              onChange={(e) => setArgs(e.target.value)}
            />
          </div>
          {result && (
            <div className={`rounded-lg border p-3 text-xs ${result.success ? "border-green-500/30 bg-green-500/5" : "border-destructive/30 bg-destructive/5"}`}>
              <div className="flex items-center gap-1.5 font-medium mb-1.5">
                {result.success
                  ? <><CheckCircle2 className="w-3.5 h-3.5 text-green-500" /> Success</>
                  : <><XCircle className="w-3.5 h-3.5 text-destructive" /> Failed</>}
                {result.response_code && <span className="ml-auto text-muted-foreground">HTTP {String(result.response_code)}</span>}
                {result.execution_time_ms && <span className="text-muted-foreground">{String(result.execution_time_ms)}ms</span>}
              </div>
              <pre className="text-[10px] font-mono overflow-auto max-h-40 text-foreground">
                {JSON.stringify(result.response_body, null, 2)}
              </pre>
            </div>
          )}
        </div>
        <DialogFooter>
          <Button variant="outline" size="sm" onClick={onClose}>Close</Button>
          <Button size="sm" onClick={handleRun} disabled={running}>
            {running ? <Loader2 className="w-3.5 h-3.5 mr-1.5 animate-spin" /> : <Play className="w-3.5 h-3.5 mr-1.5" />}
            {running ? "Running…" : "Run Test"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

// ── Integration card ──────────────────────────────────────────────────────────

function IntegrationHubCard({
  integration,
  connected,
  token,
  projectId,
  onRefetch,
}: {
  integration: Integration;
  connected: ConnectedIntegration | undefined;
  token: string | null;
  projectId: string | null;
  onRefetch: () => void;
}) {
  const { toast } = useToast();
  const [modalOpen, setModalOpen] = useState(false);
  const [creds, setCreds] = useState<Record<string, string>>({});
  const [saving, setSaving] = useState(false);
  const [disconnecting, setDisconnecting] = useState(false);

  async function handleConnect() {
    if (!projectId) return;
    setSaving(true);
    try {
      const res = await fetch(`/api/projects/${projectId}/integrations/connect`, {
        method: "POST",
        headers: authH(token),
        body: JSON.stringify({ integration_id: integration.id, credentials: creds }),
      });
      const data = await res.json();
      if (!res.ok) {
        toast({ title: "Connection failed", description: (data as { detail?: string }).detail, variant: "destructive" });
        return;
      }
      toast({ title: `${integration.name} connected!`, description: `Actions created: ${(data.actions_created as string[]).join(", ")}` });
      setModalOpen(false);
      setCreds({});
      onRefetch();
    } catch {
      toast({ title: "Connection failed", variant: "destructive" });
    } finally {
      setSaving(false);
    }
  }

  async function handleDisconnect() {
    if (!projectId) return;
    setDisconnecting(true);
    try {
      const res = await fetch(`/api/projects/${projectId}/integrations/${integration.id}/disconnect`, {
        method: "DELETE",
        headers: authH(token),
      });
      if (res.ok) {
        toast({ title: `${integration.name} disconnected` });
        onRefetch();
      }
    } catch {
      toast({ title: "Disconnect failed", variant: "destructive" });
    } finally {
      setDisconnecting(false);
    }
  }

  const isConnected = !!connected && connected.status !== "disconnected";

  return (
    <>
      <div className="rounded-xl border border-border bg-card p-5 flex flex-col gap-3">
        <div className="flex items-start justify-between gap-2">
          <div className="flex items-center gap-2.5">
            <div className="w-9 h-9 rounded-xl bg-muted flex items-center justify-center text-lg shrink-0">
              <Plug className="w-4 h-4 text-muted-foreground" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <span className="text-sm font-semibold">{integration.name}</span>
                {isConnected && (
                  <span className="flex items-center gap-1 text-[10px] font-medium px-1.5 py-0.5 rounded-full bg-green-500/15 text-green-600 border border-green-500/20">
                    <CheckCircle2 className="w-2.5 h-2.5" /> Connected
                  </span>
                )}
              </div>
            </div>
          </div>
        </div>
        <p className="text-xs text-muted-foreground leading-relaxed">{integration.description}</p>
        <div className="text-[10px] text-muted-foreground">
          Actions: {integration.actions.map((a) => a.name).join(", ")}
        </div>
        <div className="flex gap-2">
          {isConnected ? (
            <Button
              variant="outline"
              size="sm"
              className="text-xs text-destructive hover:text-destructive border-destructive/30 hover:border-destructive/60"
              onClick={handleDisconnect}
              disabled={disconnecting}
            >
              {disconnecting ? <Loader2 className="w-3.5 h-3.5 mr-1.5 animate-spin" /> : null}
              Disconnect
            </Button>
          ) : (
            <Button size="sm" className="text-xs" onClick={() => setModalOpen(true)}>
              <Plug className="w-3.5 h-3.5 mr-1.5" /> Connect
            </Button>
          )}
        </div>
      </div>

      <Dialog open={modalOpen} onOpenChange={setModalOpen}>
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2">
              <Plug className="w-4 h-4" /> Connect {integration.name}
            </DialogTitle>
          </DialogHeader>
          <div className="space-y-3 py-1">
            {integration.auth_fields.map((f) => (
              <div key={f.key} className="space-y-1.5">
                <Label className="text-xs">{f.label}</Label>
                {f.multiline ? (
                  <textarea
                    className="w-full rounded-md border border-input bg-background px-3 py-2 text-xs font-mono min-h-[80px] resize-none focus:outline-none focus:ring-1 focus:ring-ring"
                    placeholder={f.placeholder}
                    value={creds[f.key] || ""}
                    onChange={(e) => setCreds((c) => ({ ...c, [f.key]: e.target.value }))}
                  />
                ) : (
                  <Input
                    type={f.key.includes("token") || f.key.includes("key") || f.key.includes("secret") ? "password" : "text"}
                    placeholder={f.placeholder}
                    value={creds[f.key] || ""}
                    onChange={(e) => setCreds((c) => ({ ...c, [f.key]: e.target.value }))}
                    className="text-xs font-mono"
                  />
                )}
              </div>
            ))}
          </div>
          <DialogFooter>
            <Button variant="outline" size="sm" onClick={() => setModalOpen(false)} disabled={saving}>Cancel</Button>
            <Button size="sm" onClick={handleConnect} disabled={saving}>
              {saving ? <Loader2 className="w-3.5 h-3.5 mr-1.5 animate-spin" /> : null}
              {saving ? "Connecting…" : "Connect"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}

// ── Main page ─────────────────────────────────────────────────────────────────

function ActionsInner() {
  const { token, projectId } = useAuth();
  const { toast } = useToast();
  const qc = useQueryClient();
  const [tab, setTab] = useState<"actions" | "integrations">("actions");
  const [modalOpen, setModalOpen] = useState(false);
  const [editAction, setEditAction] = useState<CustomAction | null>(null);
  const [testAction, setTestAction] = useState<CustomAction | null>(null);

  // Actions
  const actionsKey = ["/api/projects/actions", projectId];
  const { data: actions = [], isLoading: actionsLoading } = useQuery<CustomAction[]>({
    queryKey: actionsKey,
    queryFn: async () => {
      if (!projectId) return [];
      const res = await fetch(`/api/projects/${projectId}/actions`, { headers: authH(token) });
      if (!res.ok) return [];
      return res.json();
    },
    enabled: !!projectId,
  });

  // Integrations available
  const { data: available = [] } = useQuery<Integration[]>({
    queryKey: ["/api/integrations/available"],
    queryFn: async () => {
      const res = await fetch("/api/integrations/available");
      return res.ok ? res.json() : [];
    },
  });

  // Bug 11: surface a banner when actions are configured but disabled at the
  // project level (chatbot_config.enable_actions defaults to FALSE so users
  // create actions, see them sit dead in the list, and don't realize why).
  const { data: chatbotConfig } = useQuery<{ enable_actions?: boolean }>({
    queryKey: ["/api/projects/chatbot-config", projectId],
    queryFn: async () => {
      if (!projectId) return {};
      const res = await fetch(`/api/projects/${projectId}/chatbot-config`, { headers: authH(token) });
      return res.ok ? res.json() : {};
    },
    enabled: !!projectId,
  });
  const actionsEnabled = chatbotConfig?.enable_actions === true;

  // Connected integrations
  const connectedKey = ["/api/projects/integrations", projectId];
  const { data: connected = [], refetch: refetchConnected } = useQuery<ConnectedIntegration[]>({
    queryKey: connectedKey,
    queryFn: async () => {
      if (!projectId) return [];
      const res = await fetch(`/api/projects/${projectId}/integrations`, { headers: authH(token) });
      return res.ok ? res.json() : [];
    },
    enabled: !!projectId,
  });

  const connectedMap = Object.fromEntries(connected.map((c) => [c.integration_id, c]));

  // Create / update
  const saveMutation = useMutation({
    mutationFn: async (data: Record<string, unknown>) => {
      const url = editAction
        ? `/api/projects/${projectId}/actions/${editAction.id}`
        : `/api/projects/${projectId}/actions`;
      const res = await fetch(url, {
        method: editAction ? "PUT" : "POST",
        headers: authH(token),
        body: JSON.stringify(data),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error((err as { detail?: string }).detail || "Save failed");
      }
      return res.json();
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: actionsKey });
      setModalOpen(false);
      setEditAction(null);
      toast({ title: editAction ? "Action updated" : "Action created" });
    },
    onError: (e: Error) => {
      toast({ title: "Error", description: e.message, variant: "destructive" });
    },
  });

  // Delete
  const deleteMutation = useMutation({
    mutationFn: async (id: string) => {
      const res = await fetch(`/api/projects/${projectId}/actions/${id}`, {
        method: "DELETE",
        headers: authH(token),
      });
      if (!res.ok && res.status !== 204) throw new Error("Delete failed");
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: actionsKey });
      toast({ title: "Action deleted" });
    },
    onError: () => toast({ title: "Delete failed", variant: "destructive" }),
  });

  // Toggle active
  const toggleMutation = useMutation({
    mutationFn: async ({ id, active }: { id: string; active: boolean }) => {
      const res = await fetch(`/api/projects/${projectId}/actions/${id}`, {
        method: "PUT",
        headers: authH(token),
        body: JSON.stringify({ active }),
      });
      if (!res.ok) throw new Error("Toggle failed");
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: actionsKey }),
    onError: () => toast({ title: "Toggle failed", variant: "destructive" }),
  });

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">Actions</h1>
          <p className="text-sm text-muted-foreground mt-1">
            Let the bot call APIs and integrations during conversations.
          </p>
        </div>
        {tab === "actions" && (
          <Button
            size="sm"
            className="text-xs shrink-0"
            onClick={() => { setEditAction(null); setModalOpen(true); }}
          >
            <Plus className="w-3.5 h-3.5 mr-1.5" /> Create Action
          </Button>
        )}
      </div>

      {/* Bug 11 fix: warn when actions exist but the bot won't call them */}
      {projectId && actions.length > 0 && !actionsEnabled && (
        <div className="flex items-start gap-3 rounded-xl border border-amber-500/30 bg-amber-500/10 p-4 text-sm">
          <AlertCircle className="w-4 h-4 text-amber-500 shrink-0 mt-0.5" />
          <div className="flex-1">
            <p className="font-medium text-amber-700 dark:text-amber-400">Actions are disabled for this project</p>
            <p className="text-xs text-muted-foreground mt-1">
              Your bot won't call any of these actions until you enable them on the{" "}
              <a href="/app/behavior" className="underline hover:text-foreground">Behavior</a> page
              ("Enable actions" toggle).
            </p>
          </div>
        </div>
      )}

      {/* Tabs */}
      <div className="flex gap-1 border-b border-border">
        {(["actions", "integrations"] as const).map((t) => (
          <button
            key={t}
            onClick={() => setTab(t)}
            className={`px-4 py-2 text-sm font-medium border-b-2 transition-colors ${
              tab === t
                ? "border-primary text-foreground"
                : "border-transparent text-muted-foreground hover:text-foreground"
            }`}
          >
            {t === "actions" ? (
              <span className="flex items-center gap-1.5"><Zap className="w-3.5 h-3.5" /> Custom Actions</span>
            ) : (
              <span className="flex items-center gap-1.5"><Plug className="w-3.5 h-3.5" /> Pre-built Integrations</span>
            )}
          </button>
        ))}
      </div>

      {/* Custom Actions tab */}
      {tab === "actions" && (
        <>
          {actionsLoading ? (
            <div className="flex items-center gap-2 text-muted-foreground text-sm py-8 justify-center">
              <Loader2 className="w-4 h-4 animate-spin" /> Loading actions…
            </div>
          ) : actions.length === 0 ? (
            <div className="rounded-xl border border-dashed border-border p-12 text-center">
              <Zap className="w-10 h-10 mx-auto mb-3 text-muted-foreground/40" />
              <p className="text-sm font-medium text-muted-foreground">No custom actions yet</p>
              <p className="text-xs text-muted-foreground mt-1 mb-4">
                Create an action to let the bot call external APIs during conversations.
              </p>
              <Button size="sm" className="text-xs" onClick={() => { setEditAction(null); setModalOpen(true); }}>
                <Plus className="w-3.5 h-3.5 mr-1.5" /> Create Your First Action
              </Button>
            </div>
          ) : (
            <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-3 gap-4">
              {actions.map((action) => (
                <ActionCard
                  key={action.id}
                  action={action}
                  onEdit={() => { setEditAction(action); setModalOpen(true); }}
                  onTest={() => setTestAction(action)}
                  onDelete={() => deleteMutation.mutate(action.id)}
                  onToggle={() => toggleMutation.mutate({ id: action.id, active: !action.active })}
                />
              ))}
            </div>
          )}
        </>
      )}

      {/* Pre-built Integrations tab */}
      {tab === "integrations" && (
        <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-3 gap-4">
          {available.map((integration) => (
            <IntegrationHubCard
              key={integration.id}
              integration={integration}
              connected={connectedMap[integration.id]}
              token={token}
              projectId={projectId}
              onRefetch={() => {
                refetchConnected();
                qc.invalidateQueries({ queryKey: actionsKey });
              }}
            />
          ))}
        </div>
      )}

      {/* Action builder modal */}
      <ActionModal
        open={modalOpen}
        onClose={() => { setModalOpen(false); setEditAction(null); }}
        onSave={(data) => saveMutation.mutate(data)}
        saving={saveMutation.isPending}
        initial={editAction}
      />

      {/* Test modal */}
      <TestModal
        open={!!testAction}
        action={testAction}
        token={token}
        projectId={projectId}
        onClose={() => setTestAction(null)}
      />
    </div>
  );
}

export default function Actions() {
  return (
    <ComingSoonGate flag="actions">
      <ActionsInner />
    </ComingSoonGate>
  );
}
