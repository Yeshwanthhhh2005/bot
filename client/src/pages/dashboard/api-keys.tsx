import { useState, useEffect } from "react";
import { motion } from "framer-motion";
import { Key, Plus, Trash2, Copy, Check, Loader2, AlertCircle, Clock } from "lucide-react";
import { useAuth } from "@/hooks/useAuth";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { validate, apiKeySchema } from "@/lib/validation";

interface ApiKey {
  id: string;
  name: string;
  key_prefix: string;
  project_id: string | null;
  created_at: string;
  last_used: string | null;
}

function timeAgo(iso: string): string {
  const diff = Math.floor((Date.now() - new Date(iso).getTime()) / 1000);
  if (diff < 60) return "just now";
  if (diff < 3600) return `${Math.floor(diff / 60)}m ago`;
  if (diff < 86400) return `${Math.floor(diff / 3600)}h ago`;
  if (diff < 86400 * 30) return `${Math.floor(diff / 86400)}d ago`;
  return new Date(iso).toLocaleDateString();
}

export default function ApiKeys() {
  const { token } = useAuth();
  const [keys, setKeys] = useState<ApiKey[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [newName, setNewName] = useState("");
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

  const createKey = async () => {
    const { success, errors } = validate(apiKeySchema, { name: newName });
    if (!success) {
      setError(Object.values(errors!)[0]);
      return;
    }
    setCreating(true);
    setError(null);
    try {
      const res = await fetch("/api/keys", {
        method: "POST",
        headers,
        body: JSON.stringify({ name: newName.trim() }),
      });
      if (!res.ok) {
        const d = await res.json();
        throw new Error(d.detail || "Failed to create key");
      }
      const data = await res.json();
      setCreatedKey(data.key);
      setNewName("");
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
      await fetch(`/api/keys/${id}`, { method: "DELETE", headers });
      setKeys((prev) => prev.filter((k) => k.id !== id));
    } catch {
      setError("Failed to revoke key");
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
      <div className="glass-card rounded-2xl border-border p-6 space-y-4">
        <h2 className="text-lg font-medium">Create New Key</h2>
        <div className="flex gap-3">
          <Input
            placeholder="Key name (e.g. Production)"
            value={newName}
            onChange={(e) => setNewName(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && createKey()}
            className="flex-1"
          />
          <Button onClick={createKey} disabled={creating || !newName.trim()} className="gap-1">
            {creating ? <Loader2 className="w-4 h-4 animate-spin" /> : <Plus className="w-4 h-4" />}
            Create
          </Button>
        </div>
      </div>

      {/* Key list */}
      <div className="glass-card rounded-2xl border-border p-6 space-y-4">
        <h2 className="text-lg font-medium">Your Keys</h2>
        {loading ? (
          <div className="flex justify-center py-6">
            <Loader2 className="w-5 h-5 animate-spin text-muted-foreground" />
          </div>
        ) : keys.length === 0 ? (
          <p className="text-sm text-muted-foreground">No API keys yet.</p>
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
