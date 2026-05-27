import { useState, useEffect } from "react";
import { motion } from "framer-motion";
import { Key, Plus, Trash2, Copy, Check, Loader2, AlertCircle, Clock } from "lucide-react";
import { useAuth } from "@/hooks/useAuth";
import { usePlan } from "@/hooks/usePlan";
import { PlanGate } from "@/components/PlanGate";
import { parseApiError } from "@/lib/api-error";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { validate, apiKeySchema } from "@/lib/validation";
import { ComingSoonGate } from "@/components/ComingSoonGate";

interface ApiKey {
  id: string;
  name: string;
  key_prefix: string;
  project_id: string | null;
  created_at: string;
  last_used: string | null;
}

interface Project {
  id: string;
  name: string;
}

function timeAgo(iso: string): string {
  const diff = Math.floor((Date.now() - new Date(iso).getTime()) / 1000);
  if (diff < 60) return "just now";
  if (diff < 3600) return `${Math.floor(diff / 60)}m ago`;
  if (diff < 86400) return `${Math.floor(diff / 3600)}h ago`;
  if (diff < 86400 * 30) return `${Math.floor(diff / 86400)}d ago`;
  return new Date(iso).toLocaleDateString();
}

function ApiKeysInner() {
  const { token } = useAuth();
  const { usage, isLoading: planLoading } = usePlan();
  const [keys, setKeys] = useState<ApiKey[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [newName, setNewName] = useState("");
  const [newProjectId, setNewProjectId] = useState<string>("");  // "" = account-wide
  const [projects, setProjects] = useState<Project[]>([]);
  const [creating, setCreating] = useState(false);
  const [createdKey, setCreatedKey] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);

  const headers = { Authorization: `Bearer ${token}`, "Content-Type": "application/json" };

  const fetchKeys = () => {
    if (!token) return;
    setLoading(true);
    fetch("/api/keys", { headers })
      .then((r) => {
        if (!r.ok) throw new Error(r.statusText || "Failed to load keys");
        return r.json();
      })
      .then((data) => setKeys(Array.isArray(data) ? data : []))
      .catch((e) => setError(e instanceof Error ? e.message : "Failed to load"))
      .finally(() => setLoading(false));
  };

  useEffect(() => { fetchKeys(); }, [token]);

  // Load projects for the project-binding picker on the create form
  useEffect(() => {
    if (!token) return;
    fetch("/api/projects", { headers })
      .then((r) => (r.ok ? r.json() : []))
      .then((data) => setProjects(Array.isArray(data) ? data : []))
      .catch(() => setProjects([]));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [token]);

  const createKey = async () => {
    const { success, errors } = validate(apiKeySchema, { name: newName });
    if (!success) {
      setError(Object.values(errors!)[0]);
      return;
    }
    setCreating(true);
    setError(null);
    try {
      const body: { name: string; project_id?: string } = { name: newName.trim() };
      if (newProjectId) body.project_id = newProjectId;
      const res = await fetch("/api/keys", {
        method: "POST",
        headers,
        body: JSON.stringify(body),
      });
      if (!res.ok) {
        const msg = await parseApiError(res);
        throw new Error(msg);
      }
      const data = await res.json();
      setCreatedKey(data.key);
      setNewName("");
      setNewProjectId("");
      fetchKeys();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to create key");
    } finally {
      setCreating(false);
    }
  };

  const revokeKey = async (id: string) => {
    if (!confirm("Revoke this API key? This cannot be undone.")) return;
    try {
      const res = await fetch(`/api/keys/${id}`, { method: "DELETE", headers });
      if (!res.ok) {
        const msg = await parseApiError(res);
        throw new Error(msg);
      }
      setKeys((prev) => prev.filter((k) => k.id !== id));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to revoke key");
    }
  };

  const copyKey = () => {
    if (!createdKey) return;
    navigator.clipboard.writeText(createdKey);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  };

  return (
    <motion.div initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} className="space-y-8 max-w-3xl">
      <div>
        <h1 className="text-3xl font-semibold tracking-tight">API Keys</h1>
        <p className="text-muted-foreground mt-1">
          Use API keys to authenticate requests from your own code or integrations.
        </p>
      </div>

      {error && (
        <div className="flex items-center gap-2 text-amber-500 bg-amber-500/10 rounded-lg px-4 py-3">
          <AlertCircle className="w-4 h-4" />
          <span>{error}</span>
        </div>
      )}

      {createdKey && (
        <div className="glass-card rounded-xl p-4 border border-green-500/20 bg-green-500/5 space-y-3">
          <p className="text-sm font-medium text-green-400">Key created — copy it now. It won't be shown again.</p>
          <div className="flex items-center gap-2">
            <code className="flex-1 bg-muted rounded-lg px-3 py-2 text-xs font-mono text-foreground break-all">
              {createdKey}
            </code>
            <Button variant="outline" size="sm" onClick={copyKey} className="gap-1 flex-shrink-0">
              {copied ? <Check className="w-3.5 h-3.5 text-green-400" /> : <Copy className="w-3.5 h-3.5" />}
              {copied ? "Copied" : "Copy"}
            </Button>
          </div>
          <Button variant="ghost" size="sm" onClick={() => setCreatedKey(null)} className="text-muted-foreground">
            Dismiss
          </Button>
        </div>
      )}

      {/* Create new key */}
      <PlanGate feature="api_keys">
        <div className="glass-card rounded-2xl border-border p-6 space-y-4">
          <h2 className="text-lg font-medium">Create New Key</h2>
          <div className="flex flex-col sm:flex-row gap-3">
            <Input
              placeholder="Key name (e.g. Production)"
              value={newName}
              onChange={(e) => setNewName(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && createKey()}
              maxLength={50}
              className="flex-1"
            />
            <select
              value={newProjectId}
              onChange={(e) => setNewProjectId(e.target.value)}
              className="border border-border rounded-md bg-background px-3 py-2 text-sm sm:w-56"
              title="Limit this key to one project (optional)"
            >
              <option value="">All projects (account-wide)</option>
              {projects.map((p) => (
                <option key={p.id} value={p.id}>{p.name}</option>
              ))}
            </select>
            <Button onClick={createKey} disabled={creating || !newName.trim()} className="gap-1">
              {creating ? <Loader2 className="w-4 h-4 animate-spin" /> : <Plus className="w-4 h-4" />}
              Create
            </Button>
          </div>
          <p className="text-xs text-muted-foreground">
            Tip: bind a key to a single project to limit blast radius if it leaks.
          </p>
        </div>
      </PlanGate>

      {/* Key list */}
      <div className="glass-card rounded-2xl border-border p-6 space-y-4">
        <h2 className="text-lg font-medium">Your Keys</h2>
        {loading ? (
          <div className="flex justify-center py-6">
            <Loader2 className="w-5 h-5 animate-spin text-muted-foreground" />
          </div>
        ) : keys.length === 0 ? (
          <p className="text-sm text-muted-foreground">
            {!planLoading && usage?.api_keys?.limit === 0
              ? "API keys are not available on your current plan. Upgrade to create API keys."
              : "No API keys yet."}
          </p>
        ) : (
          <div className="space-y-3">
            {keys.map((k) => (
              <div key={k.id} className="flex items-center justify-between gap-4 py-3 border-b border-border last:border-0">
                <div className="flex items-center gap-3 min-w-0">
                  <div className="w-8 h-8 rounded-lg bg-primary/10 flex items-center justify-center flex-shrink-0">
                    <Key className="w-4 h-4 text-primary" />
                  </div>
                  <div className="min-w-0">
                    <p className="text-sm font-medium truncate">{k.name}</p>
                    <p className="text-xs text-muted-foreground font-mono">{k.key_prefix}••••••••</p>
                    <p className="text-[11px] text-muted-foreground/80 mt-0.5">
                      {k.project_id
                        ? `Scope: ${projects.find((p) => p.id === k.project_id)?.name ?? "single project"}`
                        : "Scope: account-wide"}
                    </p>
                  </div>
                </div>
                <div className="flex items-center gap-4 flex-shrink-0">
                  <div className="text-right hidden sm:block">
                    <p className="text-xs text-muted-foreground">
                      Created {timeAgo(k.created_at)}
                    </p>
                    <p className="text-xs flex items-center justify-end gap-1 mt-0.5">
                      <Clock className="w-3 h-3 text-muted-foreground/60" />
                      <span className={k.last_used ? "text-muted-foreground" : "text-muted-foreground/40"}>
                        {k.last_used ? `Used ${timeAgo(k.last_used)}` : "Never used"}
                      </span>
                    </p>
                  </div>
                  <Button
                    variant="ghost"
                    size="icon"
                    onClick={() => revokeKey(k.id)}
                    className="text-muted-foreground hover:text-destructive"
                  >
                    <Trash2 className="w-4 h-4" />
                  </Button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      <div className="glass-card rounded-2xl border-border p-6 space-y-2">
        <h3 className="text-sm font-medium">Usage</h3>
        <p className="text-xs text-muted-foreground">Pass your key as a Bearer token in the Authorization header:</p>
        <code className="block bg-muted rounded-lg px-3 py-2 text-xs font-mono text-foreground">
          Authorization: Bearer sk-bg-your-key-here
        </code>
      </div>
    </motion.div>
  );
}

export default function ApiKeys() {
  return (
    <ComingSoonGate flag="apiKeys">
      <ApiKeysInner />
    </ComingSoonGate>
  );
}
