import { useState, useEffect, useRef } from "react";
import {
  Bot, Loader2, Plus, Trash2, Lock, Unlock,
  Wrench, KeyRound, AlertTriangle, X, ChevronDown,
} from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Switch } from "@/components/ui/switch";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import {
  Dialog, DialogContent, DialogHeader, DialogTitle, DialogFooter,
} from "@/components/ui/dialog";
import { useToast } from "@/hooks/use-toast";
import { ComingSoonBanner } from "@/components/ComingSoonGate";
import { isComingSoon } from "@/config/featureFlags";

type AgTab = "tools" | "secrets" | "guardrails";
interface AgTool { id: string; name: string; kind: string; requires_confirmation: boolean; }
interface AgSecret { name: string; created_at: string; }
interface AgGuardrail { id: string; name: string; pattern: string; action: string; }

interface Props {
  token: string | null;
  projectId: string | null;
}

export function AgenticToggle({ token, projectId }: Props) {
  const [open, setOpen] = useState(false);
  const [botType, setBotType] = useState<"rag_faq" | "agentic">("rag_faq");
  const [toggling, setToggling] = useState(false);
  const [typeLoading, setTypeLoading] = useState(true);
  const [tab, setTab] = useState<AgTab>("tools");
  const [tools, setTools] = useState<AgTool[]>([]);
  const [secrets, setSecrets] = useState<AgSecret[]>([]);
  const [guardrails, setGuardrails] = useState<AgGuardrail[]>([]);
  const [dataLoading, setDataLoading] = useState(false);

  // Tool dialog
  const [toolDialog, setToolDialog] = useState(false);
  const [toolName, setToolName] = useState("");
  const [toolSpec, setToolSpec] = useState('{"method":"GET","url_template":"https://"}');
  const [toolSchema, setToolSchema] = useState('{"type":"object","properties":{}}');
  const [toolConfirm, setToolConfirm] = useState(false);
  const [savingTool, setSavingTool] = useState(false);

  // Secret dialog
  const [secretDialog, setSecretDialog] = useState(false);
  const [secretName, setSecretName] = useState("");
  const [secretValue, setSecretValue] = useState("");
  const [savingSecret, setSavingSecret] = useState(false);

  // Guardrail dialog
  const [grDialog, setGrDialog] = useState(false);
  const [grName, setGrName] = useState("");
  const [grPattern, setGrPattern] = useState("");
  const [grAction, setGrAction] = useState<"block" | "warn">("block");
  const [grResponse, setGrResponse] = useState("I can't help with that.");
  const [savingGr, setSavingGr] = useState(false);

  const panelRef = useRef<HTMLDivElement>(null);
  const { toast } = useToast();

  const h: Record<string, string> = token ? { Authorization: `Bearer ${token}` } : {};
  const jh: Record<string, string> = { "Content-Type": "application/json", ...h };

  // Close on outside click
  useEffect(() => {
    const handler = (e: MouseEvent) => {
      if (panelRef.current && !panelRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    if (open) document.addEventListener("mousedown", handler);
    return () => document.removeEventListener("mousedown", handler);
  }, [open]);

  // Load bot type
  useEffect(() => {
    if (!projectId || !token) { setTypeLoading(false); return; }
    fetch("/api/projects", { headers: h })
      .then(r => r.json())
      .then((list: Array<{ id: string; bot_type: string }>) => {
        const p = list.find(x => x.id === projectId);
        if (p) setBotType(p.bot_type as "rag_faq" | "agentic");
      })
      .catch(() => {})
      .finally(() => setTypeLoading(false));
  }, [projectId, token]);

  const loadData = () => {
    if (!projectId) return;
    setDataLoading(true);
    Promise.all([
      fetch(`/api/projects/${projectId}/tools`, { headers: h }).then(r => r.ok ? r.json() : {}),
      fetch(`/api/projects/${projectId}/secrets`, { headers: h }).then(r => r.ok ? r.json() : {}),
      fetch(`/api/projects/${projectId}/guardrails`, { headers: h }).then(r => r.ok ? r.json() : {}),
    ]).then(([t, s, g]) => {
      setTools(t.tools ?? t ?? []);
      setSecrets(s.secrets ?? s ?? []);
      setGuardrails(g.guardrails ?? g ?? []);
    }).catch(() => {}).finally(() => setDataLoading(false));
  };

  useEffect(() => {
    if (botType === "agentic" && open && projectId) loadData();
  }, [botType, open, projectId]);

  const toggleBot = async () => {
    if (!projectId) return;
    // Belt-and-braces: the switch + button are already `disabled` while
    // the agentic feature is flagged off, but if a handler somehow fires
    // (e.g. programmatic click) refuse the network call here too. Once
    // FEATURE_FLAGS.agenticBot flips on this branch becomes dead code.
    if (isComingSoon("agenticBot")) {
      toast({
        title: "Coming Soon",
        description: "Agentic mode is launching very soon — stay tuned!",
      });
      return;
    }
    const newType = botType === "rag_faq" ? "agentic" : "rag_faq";
    setToggling(true);
    try {
      const res = await fetch(`/api/projects/${projectId}/bot-type`, {
        method: "PATCH", headers: jh, body: JSON.stringify({ bot_type: newType }),
      });
      if (res.ok) {
        setBotType(newType);
        toast({ title: newType === "agentic" ? "Agentic Bot activated!" : "Switched to FAQ mode" });
      } else {
        const e = await res.json().catch(() => ({}));
        toast({ title: "Error", description: (e as { detail?: string }).detail || "Failed", variant: "destructive" });
      }
    } finally { setToggling(false); }
  };

  const saveTool = async () => {
    if (!projectId) return;
    setSavingTool(true);
    try {
      let spec: unknown, schema: unknown;
      try { spec = JSON.parse(toolSpec); schema = JSON.parse(toolSchema); }
      catch { toast({ title: "Invalid JSON", variant: "destructive" }); return; }
      const res = await fetch(`/api/projects/${projectId}/tools`, {
        method: "POST", headers: jh,
        body: JSON.stringify({ name: toolName, kind: "http", spec, input_schema: schema, requires_confirmation: toolConfirm }),
      });
      if (res.ok) {
        setToolDialog(false); setToolName(""); loadData();
        toast({ title: "Tool added" });
      } else {
        const e = await res.json().catch(() => ({}));
        toast({ title: "Error", description: (e as { detail?: string }).detail, variant: "destructive" });
      }
    } finally { setSavingTool(false); }
  };

  const deleteTool = async (id: string) => {
    if (!projectId) return;
    await fetch(`/api/projects/${projectId}/tools/${id}`, { method: "DELETE", headers: h });
    setTools(t => t.filter(x => x.id !== id));
  };

  const saveSecret = async () => {
    if (!projectId) return;
    setSavingSecret(true);
    try {
      const res = await fetch(`/api/projects/${projectId}/secrets`, {
        method: "POST", headers: jh, body: JSON.stringify({ name: secretName, plaintext: secretValue }),
      });
      if (res.ok) {
        setSecretDialog(false); setSecretName(""); setSecretValue(""); loadData();
        toast({ title: "Secret saved" });
      } else {
        const e = await res.json().catch(() => ({}));
        toast({ title: "Error", description: (e as { detail?: string }).detail, variant: "destructive" });
      }
    } finally { setSavingSecret(false); }
  };

  const deleteSecret = async (name: string) => {
    if (!projectId) return;
    await fetch(`/api/projects/${projectId}/secrets/${name}`, { method: "DELETE", headers: h });
    setSecrets(s => s.filter(x => x.name !== name));
  };

  const saveGuardrail = async () => {
    if (!projectId) return;
    setSavingGr(true);
    try {
      const res = await fetch(`/api/projects/${projectId}/guardrails`, {
        method: "POST", headers: jh,
        body: JSON.stringify({ name: grName, pattern: grPattern, action: grAction, response_text: grResponse }),
      });
      if (res.ok) {
        setGrDialog(false); setGrName(""); setGrPattern(""); loadData();
        toast({ title: "Guardrail added" });
      } else {
        const e = await res.json().catch(() => ({}));
        toast({ title: "Error", description: (e as { detail?: string }).detail, variant: "destructive" });
      }
    } finally { setSavingGr(false); }
  };

  const deleteGuardrail = async (id: string) => {
    if (!projectId) return;
    await fetch(`/api/projects/${projectId}/guardrails/${id}`, { method: "DELETE", headers: h });
    setGuardrails(g => g.filter(x => x.id !== id));
  };

  const isActive = botType === "agentic";
  // Agentic feature is currently flagged off. The toggle is still visible so
  // users discover it, but the switch, "Activate" button, and the tool /
  // secret / guardrail editors inside the dropdown are all disabled while
  // the flag is false. Flipping FEATURE_FLAGS.agenticBot → true in
  // [config/featureFlags.ts](src/config/featureFlags.ts) restores everything.
  const agenticGated = isComingSoon("agenticBot");

  return (
    <div className="relative" ref={panelRef}>
      {/* Topbar button */}
      <button
        onClick={() => setOpen(v => !v)}
        className={`flex items-center gap-1.5 h-9 px-3 rounded-full border text-xs font-medium transition-all ${
          isActive
            ? "bg-primary/10 border-primary/40 text-primary hover:bg-primary/15"
            : "bg-muted/50 border-border text-muted-foreground hover:text-foreground hover:bg-muted"
        }`}
      >
        {typeLoading ? (
          <Loader2 size={13} className="animate-spin" />
        ) : (
          <Bot size={13} className={isActive ? "text-primary" : ""} />
        )}
        <span className="hidden sm:block">{isActive ? "Agentic" : "FAQ Bot"}</span>
        {agenticGated && (
          <span
            className="hidden sm:inline text-[9px] font-semibold uppercase tracking-wide px-1.5 py-0.5 rounded-md border border-amber-300/60 bg-amber-100 text-amber-700 dark:bg-amber-500/15 dark:text-amber-300 dark:border-amber-500/40"
            aria-label="Agentic mode coming soon"
          >
            Soon
          </span>
        )}
        <ChevronDown size={11} className={`transition-transform ${open ? "rotate-180" : ""}`} />
      </button>

      {/* Dropdown panel — on desktop the panel is anchored to the LEFT edge
          of the trigger button so it opens AWAY from the sidebar (previously
          used `right-0` which slid the panel under the fixed sidebar).
          On mobile the trigger sits next to the logo in a cramped top bar,
          so an `absolute w-80` would punch off-screen. We switch to a
          viewport-anchored `fixed` panel under the header on phones. */}
      {open && (
        <div className="fixed inset-x-2 top-[60px] w-auto max-w-[calc(100vw-1rem)] sm:absolute sm:inset-x-auto sm:left-0 sm:top-full sm:mt-2 sm:w-80 sm:max-w-none bg-popover border border-border rounded-2xl shadow-xl z-50 flex flex-col overflow-hidden">
          {agenticGated && (
            <div className="px-3 pt-3">
              <ComingSoonBanner />
            </div>
          )}
          {/* Header */}
          <div className={`px-4 py-3 border-b border-border flex items-center justify-between ${isActive ? "bg-primary/10" : "bg-muted/40"}`}>
            <div className="flex items-center gap-2">
              <div className={`w-7 h-7 rounded-lg flex items-center justify-center ${isActive ? "bg-primary text-white" : "bg-muted text-muted-foreground"}`}>
                <Bot size={14} />
              </div>
              <div>
                <p className="text-sm font-semibold leading-tight">Agentic Bot</p>
                <p className="text-[11px] text-muted-foreground">{isActive ? "Active — calls APIs & tools" : "Inactive — FAQ / RAG mode"}</p>
              </div>
            </div>
            <div className="flex items-center gap-2">
              {toggling ? (
                <Loader2 size={14} className="animate-spin text-muted-foreground" />
              ) : (
                <Switch
                  checked={isActive}
                  // While the feature is flagged off, the switch is purely a
                  // visual indicator — clicking it is suppressed at the
                  // handler level (toggleBot also bails out below) and the
                  // disabled attr stops keyboard activation.
                  onCheckedChange={agenticGated ? undefined : toggleBot}
                  disabled={toggling || agenticGated}
                  className="data-[state=checked]:bg-primary scale-90"
                />
              )}
              <button onClick={() => setOpen(false)} className="text-muted-foreground hover:text-foreground ml-1">
                <X size={14} />
              </button>
            </div>
          </div>

          {/* Inactive state */}
          {!isActive && (
            <div className="flex flex-col items-center justify-center p-6 gap-3 text-center">
              <div className="w-12 h-12 rounded-2xl bg-muted flex items-center justify-center">
                <Lock size={20} className="text-muted-foreground" />
              </div>
              <div>
                <p className="text-sm font-medium">Enable Agentic Mode</p>
                <p className="text-xs text-muted-foreground mt-1">Give your bot tools, API access, and the ability to take real actions.</p>
              </div>
              <Button
                size="sm"
                onClick={toggleBot}
                disabled={toggling || agenticGated}
                className="gap-2 rounded-full"
              >
                {toggling ? <Loader2 size={13} className="animate-spin" /> : <Unlock size={13} />}
                Activate Agentic Bot
              </Button>
            </div>
          )}

          {/* Active state — tabs */}
          {isActive && (
            <>
              <div className="flex border-b border-border px-2 pt-2 gap-0.5">
                {([
                  { id: "tools",      label: "Tools",   Icon: Wrench,        count: tools.length },
                  { id: "secrets",    label: "Secrets", Icon: KeyRound,      count: secrets.length },
                  { id: "guardrails", label: "Rules",   Icon: AlertTriangle, count: guardrails.length },
                ] as const).map(({ id, label, Icon, count }) => (
                  <button
                    key={id}
                    onClick={() => setTab(id)}
                    className={`flex items-center gap-1.5 px-3 py-1.5 text-xs rounded-t-lg font-medium transition-colors ${
                      tab === id ? "bg-background border border-b-background border-border -mb-px text-foreground" : "text-muted-foreground hover:text-foreground"
                    }`}
                  >
                    <Icon size={11} />
                    {label}
                    {count > 0 && (
                      <span className="bg-primary/15 text-primary text-[10px] rounded-full px-1.5 font-semibold">{count}</span>
                    )}
                  </button>
                ))}
              </div>

              <div className="p-3 space-y-1.5 max-h-60 overflow-y-auto">
                {dataLoading && (
                  <div className="flex items-center gap-2 text-muted-foreground text-xs py-4 justify-center">
                    <Loader2 size={12} className="animate-spin" /> Loading…
                  </div>
                )}

                {!dataLoading && tab === "tools" && (
                  <>
                    {tools.length === 0 && <p className="text-xs text-muted-foreground text-center py-3">No tools yet.</p>}
                    {tools.map(t => (
                      <div key={t.id} className="flex items-center gap-2 px-2.5 py-1.5 rounded-lg bg-muted/40 border border-border group">
                        <Wrench size={11} className="text-muted-foreground flex-shrink-0" />
                        <span className="text-xs font-mono flex-1 truncate">{t.name}</span>
                        <Badge variant="outline" className="text-[10px] px-1 py-0 h-4">{t.kind}</Badge>
                        {t.requires_confirmation && <Badge variant="outline" className="text-[10px] px-1 py-0 h-4 text-amber-500 border-amber-500/30">confirm</Badge>}
                        <button onClick={() => deleteTool(t.id)} className="opacity-0 group-hover:opacity-100 text-destructive transition-opacity">
                          <Trash2 size={11} />
                        </button>
                      </div>
                    ))}
                    <Button size="sm" variant="outline" onClick={() => setToolDialog(true)} className="w-full mt-1 gap-1.5 text-xs h-7 rounded-lg">
                      <Plus size={11} /> Add Tool
                    </Button>
                  </>
                )}

                {!dataLoading && tab === "secrets" && (
                  <>
                    {secrets.length === 0 && <p className="text-xs text-muted-foreground text-center py-3">No secrets yet.</p>}
                    {secrets.map(s => (
                      <div key={s.name} className="flex items-center gap-2 px-2.5 py-1.5 rounded-lg bg-muted/40 border border-border group">
                        <KeyRound size={11} className="text-muted-foreground flex-shrink-0" />
                        <span className="text-xs font-mono flex-1 truncate">{s.name}</span>
                        <span className="text-[10px] text-muted-foreground">••••••</span>
                        <button onClick={() => deleteSecret(s.name)} className="opacity-0 group-hover:opacity-100 text-destructive transition-opacity">
                          <Trash2 size={11} />
                        </button>
                      </div>
                    ))}
                    <Button size="sm" variant="outline" onClick={() => setSecretDialog(true)} className="w-full mt-1 gap-1.5 text-xs h-7 rounded-lg">
                      <Plus size={11} /> Add Secret
                    </Button>
                  </>
                )}

                {!dataLoading && tab === "guardrails" && (
                  <>
                    {guardrails.length === 0 && <p className="text-xs text-muted-foreground text-center py-3">No guardrails yet.</p>}
                    {guardrails.map(g => (
                      <div key={g.id} className="flex items-center gap-2 px-2.5 py-1.5 rounded-lg bg-muted/40 border border-border group">
                        <AlertTriangle size={11} className="text-muted-foreground flex-shrink-0" />
                        <span className="text-xs font-mono flex-1 truncate">{g.pattern}</span>
                        <Badge variant="outline" className={`text-[10px] px-1 py-0 h-4 ${g.action === "block" ? "text-red-500 border-red-500/30" : "text-amber-500 border-amber-500/30"}`}>
                          {g.action}
                        </Badge>
                        <button onClick={() => deleteGuardrail(g.id)} className="opacity-0 group-hover:opacity-100 text-destructive transition-opacity">
                          <Trash2 size={11} />
                        </button>
                      </div>
                    ))}
                    <Button size="sm" variant="outline" onClick={() => setGrDialog(true)} className="w-full mt-1 gap-1.5 text-xs h-7 rounded-lg">
                      <Plus size={11} /> Add Guardrail
                    </Button>
                  </>
                )}
              </div>
            </>
          )}
        </div>
      )}

      {/* Tool dialog */}
      <Dialog open={toolDialog} onOpenChange={setToolDialog}>
        <DialogContent className="max-w-md">
          <DialogHeader><DialogTitle>Add Tool</DialogTitle></DialogHeader>
          <div className="space-y-3 py-1">
            <div>
              <Label className="text-xs">Name (snake_case)</Label>
              <input value={toolName} onChange={e => setToolName(e.target.value)} placeholder="get_order_status"
                className="w-full mt-1.5 bg-background border border-input rounded-lg px-3 py-2 text-sm font-mono focus:outline-none focus:ring-1 focus:ring-primary/50" />
            </div>
            <div>
              <Label className="text-xs">Spec (JSON)</Label>
              <textarea value={toolSpec} onChange={e => setToolSpec(e.target.value)} rows={3}
                className="w-full mt-1.5 bg-background border border-input rounded-lg px-3 py-2 text-xs font-mono focus:outline-none focus:ring-1 focus:ring-primary/50 resize-none" />
            </div>
            <div>
              <Label className="text-xs">Input Schema (JSON Schema)</Label>
              <textarea value={toolSchema} onChange={e => setToolSchema(e.target.value)} rows={3}
                className="w-full mt-1.5 bg-background border border-input rounded-lg px-3 py-2 text-xs font-mono focus:outline-none focus:ring-1 focus:ring-primary/50 resize-none" />
            </div>
            <div className="flex items-center gap-3">
              <Switch checked={toolConfirm} onCheckedChange={setToolConfirm} />
              <Label className="text-xs">Requires confirmation before execution</Label>
            </div>
          </div>
          <DialogFooter>
            <Button variant="outline" size="sm" onClick={() => setToolDialog(false)}>Cancel</Button>
            <Button size="sm" onClick={saveTool} disabled={savingTool || !toolName.trim()} className="gap-1.5">
              {savingTool && <Loader2 size={13} className="animate-spin" />} Save Tool
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Secret dialog */}
      <Dialog open={secretDialog} onOpenChange={setSecretDialog}>
        <DialogContent className="max-w-sm">
          <DialogHeader><DialogTitle>Add Secret</DialogTitle></DialogHeader>
          <div className="space-y-3 py-1">
            <div>
              <Label className="text-xs">Name</Label>
              <input value={secretName} onChange={e => setSecretName(e.target.value)} placeholder="API_KEY"
                className="w-full mt-1.5 bg-background border border-input rounded-lg px-3 py-2 text-sm font-mono focus:outline-none focus:ring-1 focus:ring-primary/50" />
            </div>
            <div>
              <Label className="text-xs">Value</Label>
              <input type="password" value={secretValue} onChange={e => setSecretValue(e.target.value)} placeholder="••••••••"
                className="w-full mt-1.5 bg-background border border-input rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary/50" />
            </div>
          </div>
          <DialogFooter>
            <Button variant="outline" size="sm" onClick={() => setSecretDialog(false)}>Cancel</Button>
            <Button size="sm" onClick={saveSecret} disabled={savingSecret || !secretName.trim() || !secretValue.trim()} className="gap-1.5">
              {savingSecret && <Loader2 size={13} className="animate-spin" />} Save Secret
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Guardrail dialog */}
      <Dialog open={grDialog} onOpenChange={setGrDialog}>
        <DialogContent className="max-w-sm">
          <DialogHeader><DialogTitle>Add Guardrail</DialogTitle></DialogHeader>
          <div className="space-y-3 py-1">
            <div>
              <Label className="text-xs">Name</Label>
              <input value={grName} onChange={e => setGrName(e.target.value)} placeholder="Block profanity"
                className="w-full mt-1.5 bg-background border border-input rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary/50" />
            </div>
            <div>
              <Label className="text-xs">Pattern (regex)</Label>
              <input value={grPattern} onChange={e => setGrPattern(e.target.value)} placeholder="(bad|word)"
                className="w-full mt-1.5 bg-background border border-input rounded-lg px-3 py-2 text-sm font-mono focus:outline-none focus:ring-1 focus:ring-primary/50" />
            </div>
            <div>
              <Label className="text-xs">Action</Label>
              <div className="flex gap-2 mt-1.5">
                {(["block", "warn"] as const).map(a => (
                  <button key={a} onClick={() => setGrAction(a)}
                    className={`flex-1 py-1.5 text-xs rounded-lg border font-medium transition-colors ${grAction === a ? "bg-primary/10 border-primary text-primary" : "border-border text-muted-foreground"}`}>
                    {a.charAt(0).toUpperCase() + a.slice(1)}
                  </button>
                ))}
              </div>
            </div>
            <div>
              <Label className="text-xs">Response message</Label>
              <input value={grResponse} onChange={e => setGrResponse(e.target.value)}
                className="w-full mt-1.5 bg-background border border-input rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary/50" />
            </div>
          </div>
          <DialogFooter>
            <Button variant="outline" size="sm" onClick={() => setGrDialog(false)}>Cancel</Button>
            <Button size="sm" onClick={saveGuardrail} disabled={savingGr || !grName.trim() || !grPattern.trim()} className="gap-1.5">
              {savingGr && <Loader2 size={13} className="animate-spin" />} Save Rule
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
