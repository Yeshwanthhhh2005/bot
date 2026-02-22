import { useState, useEffect } from "react";
import { motion } from "framer-motion";
import { User, Key, CreditCard, ShieldAlert, Trash2, Loader2, CheckCircle2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

interface SettingsStatus {
  openai_configured: boolean;
  environment: string;
}

export default function Settings() {
  const [status, setStatus] = useState<SettingsStatus | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let cancelled = false;
    fetch("/api/settings/status")
      .then((r) => (r.ok ? r.json() : null))
      .then((data: SettingsStatus | null) => {
        if (cancelled) return;
        setStatus(data || { openai_configured: false, environment: "development" });
      })
      .catch(() => {
        if (!cancelled) setStatus({ openai_configured: false, environment: "development" });
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  return (
    <motion.div
      initial={{ opacity: 0, y: 10 }}
      animate={{ opacity: 1, y: 0 }}
      className="space-y-8 max-w-4xl"
    >
      <div>
        <h1 className="text-3xl font-semibold tracking-tight">Settings</h1>
        <p className="text-muted-foreground mt-2">
          Manage API keys, environment, and account. (Authentication not in scope — placeholder.)
        </p>
      </div>

      <div className="space-y-6">
        <div className="glass-card rounded-2xl border-white/5 overflow-hidden">
          <div className="p-6 border-b border-white/5 flex items-center gap-3 bg-white/[0.02]">
            <Key className="w-5 h-5 text-muted-foreground" />
            <h3 className="font-medium">OpenAI API Key</h3>
          </div>
          <div className="p-6 space-y-4">
            <p className="text-sm text-muted-foreground">
              The backend uses <code className="text-xs bg-black/40 px-1 rounded">OPENAI_API_KEY</code> from the server environment (e.g. <code className="text-xs bg-black/40 px-1 rounded">.env</code>). Never commit keys to the repo.
            </p>
            <div className="flex flex-wrap items-center gap-3">
              {loading ? (
                <Loader2 className="w-4 h-4 animate-spin text-muted-foreground" />
              ) : status?.openai_configured ? (
                <span className="inline-flex items-center gap-2 text-sm text-green-500 bg-green-500/10 px-3 py-1.5 rounded-lg">
                  <CheckCircle2 className="w-4 h-4" />
                  Configured
                </span>
              ) : (
                <span className="inline-flex items-center gap-2 text-sm text-amber-500 bg-amber-500/10 px-3 py-1.5 rounded-lg">
                  Not set — set <code className="text-xs">OPENAI_API_KEY</code> in server .env
                </span>
              )}
              {status?.environment && (
                <span className="text-xs text-muted-foreground bg-white/5 px-2 py-1 rounded">
                  Environment: {status.environment}
                </span>
              )}
            </div>
          </div>
        </div>

        <div className="glass-card rounded-2xl border-white/5 overflow-hidden">
          <div className="p-6 border-b border-white/5 flex items-center gap-3 bg-white/[0.02]">
            <User className="w-5 h-5 text-muted-foreground" />
            <h3 className="font-medium">Profile (placeholder)</h3>
          </div>
          <div className="p-6 space-y-6">
            <p className="text-sm text-muted-foreground">
              User authentication and profile management are not in scope for this phase. Use this section when you add auth.
            </p>
            <div className="grid sm:grid-cols-2 gap-6">
              <div>
                <Label className="text-muted-foreground">Full Name</Label>
                <Input placeholder="—" disabled className="mt-2 bg-black/20 border-white/5 text-muted-foreground" />
              </div>
              <div>
                <Label className="text-muted-foreground">Email</Label>
                <Input placeholder="—" disabled className="mt-2 bg-black/20 border-white/5 text-muted-foreground" />
              </div>
            </div>
          </div>
        </div>

        <div className="glass-card rounded-2xl border-white/5 overflow-hidden">
          <div className="p-6 border-b border-white/5 flex items-center gap-3 bg-white/[0.02]">
            <CreditCard className="w-5 h-5 text-muted-foreground" />
            <h3 className="font-medium">Billing & Plan (placeholder)</h3>
          </div>
          <div className="p-6">
            <p className="text-sm text-muted-foreground mb-4">
              Billing integration is not in scope. Shown for future use.
            </p>
            <div className="flex items-center justify-between p-4 rounded-xl border border-white/10 bg-white/5">
              <div>
                <div className="font-medium text-primary mb-1">Free / Self-hosted</div>
                <div className="text-sm text-muted-foreground">Configure OpenAI usage in your own account.</div>
              </div>
            </div>
          </div>
        </div>

        <div className="glass-card rounded-2xl border-red-500/20 overflow-hidden relative">
          <div className="absolute inset-0 bg-red-500/5 pointer-events-none" />
          <div className="p-6 border-b border-red-500/10 flex items-center gap-3">
            <ShieldAlert className="w-5 h-5 text-red-500" />
            <h3 className="font-medium text-red-500">Danger Zone (placeholder)</h3>
          </div>
          <div className="p-6 space-y-4 relative z-10">
            <p className="text-sm text-muted-foreground">
              Account deletion is not implemented. Placeholder for future use.
            </p>
            <Button
              variant="outline"
              disabled
              className="border-red-500/20 text-red-500/70 cursor-not-allowed"
            >
              <Trash2 className="w-4 h-4 mr-2" />
              Delete Account (not implemented)
            </Button>
          </div>
        </div>
      </div>
    </motion.div>
  );
}
