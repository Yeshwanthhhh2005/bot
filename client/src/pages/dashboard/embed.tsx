import { useState, useEffect } from "react";
import { motion } from "framer-motion";
import { Copy, CheckCircle2, Globe, Sparkles, MessageSquare, Loader2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { useToast } from "@/hooks/use-toast";

const DEFAULT_PROJECT_ID = "00000000-0000-0000-0000-000000000001";

interface WidgetConfig {
  bot_name: string;
  avatar_url: string;
  theme_color: string;
  welcome_message: string;
}

const defaultConfig: WidgetConfig = {
  bot_name: "Assistant",
  avatar_url: "",
  theme_color: "#6366f1",
  welcome_message: "Hi! How can I help you today?",
};

export default function EmbedWidget() {
  const [copied, setCopied] = useState(false);
  const [saving, setSaving] = useState(false);
  const [loading, setLoading] = useState(true);
  const [projects, setProjects] = useState<{ id: string; name: string }[]>([]);
  const [projectId, setProjectId] = useState(DEFAULT_PROJECT_ID);
  const [config, setConfig] = useState<WidgetConfig>(defaultConfig);
  const [apiBaseUrl, setApiBaseUrl] = useState("");
  const { toast } = useToast();

  // Default API base: same origin (production) or localhost:5000 when on Vite dev
  useEffect(() => {
    const origin = typeof window !== "undefined" ? window.location.origin : "";
    const isDev = origin.includes("5173") || origin.includes("3000");
    setApiBaseUrl((prev) => prev || (isDev ? "http://localhost:5000" : origin));
  }, []);

  useEffect(() => {
    let cancelled = false;
    async function load() {
      try {
        const [projRes, configRes] = await Promise.all([
          fetch("/api/projects"),
          fetch(`/api/projects/${projectId}/widget-config`).catch(() => null),
        ]);
        if (cancelled) return;
        if (projRes.ok) {
          const list = await projRes.json();
          setProjects(Array.isArray(list) ? list : []);
          if (list?.length && !list.some((p: { id: string }) => p.id === projectId)) {
            setProjectId(list[0].id);
          }
        }
        if (configRes?.ok) {
          const data = await configRes.json();
          setConfig({
            bot_name: data.bot_name ?? defaultConfig.bot_name,
            avatar_url: data.avatar_url ?? "",
            theme_color: data.theme_color ?? defaultConfig.theme_color,
            welcome_message: data.welcome_message ?? defaultConfig.welcome_message,
          });
        }
      } catch (_) {
        // keep defaults
      } finally {
        if (!cancelled) setLoading(false);
      }
    }
    load();
    return () => {
      cancelled = true;
    };
  }, [projectId]);

  useEffect(() => {
    if (loading || !projectId) return;
    let cancelled = false;
    fetch(`/api/projects/${projectId}/widget-config`)
      .then((r) => r.ok ? r.json() : null)
      .then((data) => {
        if (cancelled || !data) return;
        setConfig({
          bot_name: data.bot_name ?? defaultConfig.bot_name,
          avatar_url: data.avatar_url ?? "",
          theme_color: data.theme_color ?? defaultConfig.theme_color,
          welcome_message: data.welcome_message ?? defaultConfig.welcome_message,
        });
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [projectId, loading]);

  const handleSave = async () => {
    setSaving(true);
    try {
      const res = await fetch(`/api/projects/${projectId}/widget-config`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(config),
      });
      if (res.ok) {
        toast({ title: "Saved", description: "Widget customization saved." });
      } else {
        const err = await res.json().catch(() => ({}));
        toast({ title: "Error", description: (err as { detail?: string }).detail || "Failed to save", variant: "destructive" });
      }
    } catch {
      toast({ title: "Error", description: "Failed to save", variant: "destructive" });
    } finally {
      setSaving(false);
    }
  };

  const embedSnippet = apiBaseUrl
    ? `<script src="${apiBaseUrl.replace(/\/$/, "")}/widget.js" data-project-id="${projectId}" data-api-base="${apiBaseUrl.replace(/\/$/, "")}"></script>`
    : `<script src="https://YOUR-BACKEND-URL/widget.js" data-project-id="${projectId}" data-api-base="https://YOUR-BACKEND-URL"></script>`;

  const previewUrl = apiBaseUrl
    ? `${apiBaseUrl.replace(/\/$/, "")}/widget-preview?project_id=${projectId}`
    : "#";

  const handleCopy = () => {
    navigator.clipboard.writeText(embedSnippet);
    setCopied(true);
    toast({ title: "Copied", description: "Embed code copied to clipboard." });
    setTimeout(() => setCopied(false), 2000);
  };

  if (loading) {
    return (
      <motion.div
        initial={{ opacity: 0 }}
        animate={{ opacity: 1 }}
        className="flex items-center justify-center min-h-[320px]"
      >
        <Loader2 className="w-8 h-8 animate-spin text-muted-foreground" />
      </motion.div>
    );
  }

  return (
    <motion.div
      initial={{ opacity: 0, y: 10 }}
      animate={{ opacity: 1, y: 0 }}
      className="space-y-8 max-w-5xl"
    >
      <div>
        <h1 className="text-3xl font-semibold tracking-tight">Embed Widget</h1>
        <p className="text-muted-foreground mt-2">
          Customize the chatbot look and feel, then copy the embed code to add the chat widget to your website.
        </p>
      </div>

      <div className="grid lg:grid-cols-2 gap-8">
        {/* Customization + Code Snippet */}
        <div className="space-y-6">
          {/* Customization (Phase 5: color picker, avatar, welcome message) */}
          <div className="glass-card rounded-2xl border-white/10 overflow-hidden">
            <div className="px-4 py-3 border-b border-white/5 bg-white/[0.02] flex items-center gap-2">
              <Sparkles className="w-4 h-4 text-muted-foreground" />
              <span className="text-sm font-medium">Chatbot Customization</span>
            </div>
            <div className="p-6 space-y-4">
              {projects.length > 1 && (
                <div>
                  <label className="text-sm text-muted-foreground block mb-1">Project</label>
                  <select
                    value={projectId}
                    onChange={(e) => setProjectId(e.target.value)}
                    className="w-full bg-black/40 border border-white/10 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary/50"
                  >
                    {projects.map((p) => (
                      <option key={p.id} value={p.id}>{p.name}</option>
                    ))}
                  </select>
                </div>
              )}
              <div>
                <label className="text-sm text-muted-foreground block mb-1">Bot name</label>
                <input
                  type="text"
                  value={config.bot_name}
                  onChange={(e) => setConfig((c) => ({ ...c, bot_name: e.target.value }))}
                  className="w-full bg-black/40 border border-white/10 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary/50"
                  placeholder="Assistant"
                />
              </div>
              <div>
                <label className="text-sm text-muted-foreground block mb-1">Avatar URL</label>
                <input
                  type="url"
                  value={config.avatar_url}
                  onChange={(e) => setConfig((c) => ({ ...c, avatar_url: e.target.value }))}
                  className="w-full bg-black/40 border border-white/10 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary/50"
                  placeholder="https://..."
                />
              </div>
              <div>
                <label className="text-sm text-muted-foreground block mb-1">Theme color</label>
                <div className="flex gap-2 items-center">
                  <input
                    type="color"
                    value={config.theme_color}
                    onChange={(e) => setConfig((c) => ({ ...c, theme_color: e.target.value }))}
                    className="w-10 h-10 rounded border border-white/10 cursor-pointer bg-transparent"
                  />
                  <input
                    type="text"
                    value={config.theme_color}
                    onChange={(e) => setConfig((c) => ({ ...c, theme_color: e.target.value }))}
                    className="flex-1 bg-black/40 border border-white/10 rounded-lg px-3 py-2 text-sm font-mono focus:outline-none focus:ring-1 focus:ring-primary/50"
                  />
                </div>
              </div>
              <div>
                <label className="text-sm text-muted-foreground block mb-1">Welcome message</label>
                <textarea
                  value={config.welcome_message}
                  onChange={(e) => setConfig((c) => ({ ...c, welcome_message: e.target.value }))}
                  rows={2}
                  className="w-full bg-black/40 border border-white/10 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary/50 resize-none"
                  placeholder="Hi! How can I help you today?"
                />
              </div>
              <Button onClick={handleSave} disabled={saving} className="w-full">
                {saving ? <Loader2 className="w-4 h-4 animate-spin mr-2" /> : null}
                {saving ? "Saving…" : "Save customization"}
              </Button>
            </div>
          </div>

          {/* Backend URL for embed code */}
          <div className="glass-card rounded-2xl border-white/10 p-6">
            <label className="text-sm font-medium text-muted-foreground block mb-2">Backend URL (for embed code)</label>
            <input
              type="url"
              value={apiBaseUrl}
              onChange={(e) => setApiBaseUrl(e.target.value)}
              placeholder="https://your-backend.com"
              className="w-full bg-black/40 border border-white/10 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary/50"
            />
          </div>

          {/* Installation Snippet */}
          <div className="glass-card rounded-2xl border-white/10 overflow-hidden">
            <div className="flex items-center justify-between px-4 py-3 border-b border-white/5 bg-white/[0.02]">
              <div className="flex items-center gap-2">
                <Globe className="w-4 h-4 text-muted-foreground" />
                <span className="text-sm font-medium">Installation Snippet</span>
              </div>
              <Button variant="ghost" size="sm" onClick={handleCopy} className="h-8 text-xs hover:bg-white/10">
                {copied ? <CheckCircle2 className="w-4 h-4 mr-2 text-green-500" /> : <Copy className="w-4 h-4 mr-2" />}
                {copied ? "Copied" : "Copy Code"}
              </Button>
            </div>
            <div className="p-4 bg-black/40">
              <pre className="text-sm text-blue-300/80 font-mono overflow-x-auto leading-relaxed whitespace-pre-wrap break-all">
                <code>{embedSnippet}</code>
              </pre>
            </div>
          </div>

          <div className="glass-card rounded-2xl border-white/10 p-6">
            <h3 className="font-medium flex items-center gap-2 mb-4">
              <Sparkles className="w-4 h-4 text-primary" />
              Allowed origins (CORS)
            </h3>
            <p className="text-sm text-muted-foreground mb-4">
              For the widget to work on your site, add your site’s domain to the backend <code className="text-xs bg-black/40 px-1 rounded">CORS_ORIGINS</code> env (or set to <code className="text-xs bg-black/40 px-1 rounded">*</code> to allow any origin).
            </p>
          </div>
        </div>

        {/* Test Chat iframe (Phase 5) */}
        <div className="relative">
          <div className="absolute inset-0 bg-gradient-to-br from-primary/5 to-transparent blur-2xl -z-10 rounded-3xl" />
          <div className="glass-card rounded-2xl border-white/10 flex flex-col overflow-hidden relative shadow-2xl min-h-[520px]">
            <div className="px-4 py-3 border-b border-white/5 bg-white/[0.02] flex items-center justify-between">
              <span className="text-sm font-medium flex items-center gap-2">
                <MessageSquare className="w-4 h-4" />
                Test Chat
              </span>
              {previewUrl !== "#" && (
                <a
                  href={previewUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="text-xs text-primary hover:underline"
                >
                  Open in new tab
                </a>
              )}
            </div>
            <div className="flex-1 min-h-[480px] bg-muted/20">
              {previewUrl !== "#" ? (
                <iframe
                  title="Widget preview"
                  src={previewUrl}
                  className="w-full h-full min-h-[480px] border-0 rounded-b-2xl"
                />
              ) : (
                <div className="flex items-center justify-center h-full text-muted-foreground text-sm">
                  Set Backend URL to see preview
                </div>
              )}
            </div>
          </div>
        </div>
      </div>
    </motion.div>
  );
}
