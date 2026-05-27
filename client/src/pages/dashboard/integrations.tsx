import { useEffect, useState } from "react";
import { CheckCircle2, XCircle, Loader2, ExternalLink, AlertCircle, Copy, Check, Send } from "lucide-react";
import { ComingSoonGate } from "@/components/ComingSoonGate";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Dialog, DialogContent, DialogHeader, DialogTitle, DialogFooter,
} from "@/components/ui/dialog";
import { useAuth } from "@/hooks/useAuth";
import { useToast } from "@/hooks/use-toast";

// ── Types ──────────────────────────────────────────────────────────────────────

interface SlackStatus {
  connected: boolean;
  workspace_name?: string;
  workspace_id?: string;
  status?: string;
  connected_at?: string;
}

interface SimpleStatus {
  connected: boolean;
  status?: string;
  connected_at?: string;
  [key: string]: unknown;
}

// ── Helpers ────────────────────────────────────────────────────────────────────

function authHeaders(token: string | null): Record<string, string> {
  return token ? { Authorization: `Bearer ${token}` } : {};
}

function authJsonHeaders(token: string | null): Record<string, string> {
  return token
    ? { Authorization: `Bearer ${token}`, "Content-Type": "application/json" }
    : { "Content-Type": "application/json" };
}

// ── CopyButton ─────────────────────────────────────────────────────────────────

function CopyButton({ value }: { value: string }) {
  const [copied, setCopied] = useState(false);
  function handleCopy() {
    navigator.clipboard.writeText(value).then(() => {
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    });
  }
  return (
    <button
      onClick={handleCopy}
      className="ml-1 p-1 rounded hover:bg-muted transition-colors"
      title="Copy"
    >
      {copied ? <Check className="w-3.5 h-3.5 text-green-500" /> : <Copy className="w-3.5 h-3.5 text-muted-foreground" />}
    </button>
  );
}

// ── IntegrationCard base ──────────────────────────────────────────────────────

function IntegrationCard({
  logo, name, description, loading, connected,
  workspaceName, statusLabel,
  onConnect, onDisconnect, connecting, disconnecting, extraContent,
}: {
  logo: React.ReactNode;
  name: string;
  description: string;
  loading: boolean;
  connected: boolean;
  workspaceName?: string;
  statusLabel?: string;
  onConnect: () => void;
  onDisconnect: () => void;
  connecting: boolean;
  disconnecting: boolean;
  extraContent?: React.ReactNode;
}) {
  return (
    <div className="rounded-2xl border border-border bg-card p-6 flex flex-col gap-4">
      <div className="flex items-start justify-between gap-3">
        <div className="flex items-center gap-3">
          <div className="w-10 h-10 rounded-xl bg-muted flex items-center justify-center shrink-0">
            {logo}
          </div>
          <div>
            <div className="flex items-center gap-2">
              <span className="font-semibold text-sm">{name}</span>
              {loading ? (
                <Loader2 className="w-3 h-3 animate-spin text-muted-foreground" />
              ) : connected ? (
                <span className="flex items-center gap-1 text-[10px] font-medium px-1.5 py-0.5 rounded-full bg-green-500/15 text-green-600 border border-green-500/20">
                  <CheckCircle2 className="w-2.5 h-2.5" /> Connected
                </span>
              ) : (
                <span className="flex items-center gap-1 text-[10px] font-medium px-1.5 py-0.5 rounded-full bg-muted text-muted-foreground border border-border">
                  <XCircle className="w-2.5 h-2.5" /> Not connected
                </span>
              )}
            </div>
            {connected && workspaceName && (
              <p className="text-xs text-muted-foreground mt-0.5">{workspaceName}</p>
            )}
          </div>
        </div>
        {!loading && statusLabel && statusLabel !== "active" && (
          <span className="flex items-center gap-1 text-[10px] text-amber-600">
            <AlertCircle className="w-3 h-3" /> {statusLabel}
          </span>
        )}
      </div>

      <p className="text-xs text-muted-foreground leading-relaxed">{description}</p>

      {extraContent}

      <div className="flex items-center gap-2 flex-wrap">
        {loading ? (
          <Button variant="outline" size="sm" disabled className="text-xs">
            <Loader2 className="w-3.5 h-3.5 mr-1.5 animate-spin" /> Loading…
          </Button>
        ) : connected ? (
          <Button
            variant="outline" size="sm" onClick={onDisconnect} disabled={disconnecting}
            className="text-xs text-destructive hover:text-destructive border-destructive/30 hover:border-destructive/60"
          >
            {disconnecting ? <Loader2 className="w-3.5 h-3.5 mr-1.5 animate-spin" /> : null}
            {disconnecting ? "Disconnecting…" : "Disconnect"}
          </Button>
        ) : (
          <Button size="sm" onClick={onConnect} disabled={connecting} className="text-xs">
            {connecting ? <Loader2 className="w-3.5 h-3.5 mr-1.5 animate-spin" /> : <ExternalLink className="w-3.5 h-3.5 mr-1.5" />}
            {connecting ? "Connecting…" : `Connect ${name}`}
          </Button>
        )}
      </div>
    </div>
  );
}

// ── Webhook URL row ────────────────────────────────────────────────────────────

function WebhookRow({ label, url }: { label: string; url: string }) {
  return (
    <div className="mt-1">
      <p className="text-[10px] text-muted-foreground mb-1 font-medium">{label}</p>
      <div className="flex items-center gap-1 bg-muted rounded-md px-2 py-1">
        <span className="text-[10px] font-mono text-foreground truncate flex-1">{url}</span>
        <CopyButton value={url} />
      </div>
    </div>
  );
}

// ── Slack ─────────────────────────────────────────────────────────────────────

function SlackCard({ token, projectId, refreshKey = 0 }: { token: string | null; projectId: string | null; refreshKey?: number }) {
  const { toast } = useToast();
  const [status, setStatus] = useState<SlackStatus | null>(null);
  const [loading, setLoading] = useState(true);
  const [connecting, setConnecting] = useState(false);
  const [disconnecting, setDisconnecting] = useState(false);

  useEffect(() => {
    if (!projectId) return;
    setLoading(true);
    fetch(`/api/integrations/slack/status?project_id=${projectId}`, { headers: authHeaders(token) })
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => setStatus(d ?? { connected: false }))
      .catch(() => setStatus({ connected: false }))
      .finally(() => setLoading(false));
  }, [projectId, token, refreshKey]);

  async function handleConnect() {
    if (!projectId) return;
    setConnecting(true);
    try {
      const res = await fetch(`/api/integrations/slack/install?project_id=${projectId}`, { headers: authHeaders(token) });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        toast({ title: "Error", description: (err as { detail?: string }).detail ?? "Failed to get install URL", variant: "destructive" });
        return;
      }
      const { install_url } = await res.json();
      window.open(install_url, "_blank", "noopener,noreferrer");
    } catch {
      toast({ title: "Error", description: "Unable to start Slack connection", variant: "destructive" });
    } finally {
      setConnecting(false);
    }
  }

  async function handleDisconnect() {
    if (!projectId) return;
    setDisconnecting(true);
    try {
      const res = await fetch(`/api/integrations/slack/disconnect?project_id=${projectId}`, { method: "DELETE", headers: authHeaders(token) });
      if (res.ok) { setStatus({ connected: false }); toast({ title: "Slack disconnected" }); }
      else { const err = await res.json().catch(() => ({})); toast({ title: "Error", description: (err as { detail?: string }).detail ?? "Failed to disconnect", variant: "destructive" }); }
    } catch { toast({ title: "Error", description: "Unable to disconnect Slack", variant: "destructive" }); }
    finally { setDisconnecting(false); }
  }

  return (
    <IntegrationCard
      logo={<SlackLogo />} name="Slack"
      description="Let your team ask questions directly in Slack channels and DMs. The bot responds in threads using your knowledge base."
      loading={loading} connected={status?.connected ?? false}
      workspaceName={status?.workspace_name} statusLabel={status?.status}
           onConnect={handleConnect} onDisconnect={handleDisconnect}
      connecting={connecting} disconnecting={disconnecting}
    />
  );
}

// ── WhatsApp ──────────────────────────────────────────────────────────────────

interface WhatsAppStatus { connected: boolean; phone_number?: string; status?: string; connected_at?: string; webhook_url?: string; }

function WhatsAppCard({ token, projectId }: { token: string | null; projectId: string | null }) {
  const { toast } = useToast();
  const [status, setStatus] = useState<WhatsAppStatus | null>(null);
  const [loading, setLoading] = useState(true);
  const [modalOpen, setModalOpen] = useState(false);
  const [disconnecting, setDisconnecting] = useState(false);
  const [saving, setSaving] = useState(false);
  const [form, setForm] = useState({ account_sid: "", auth_token: "", phone_number: "" });

  function loadStatus() {
    if (!projectId) return;
    setLoading(true);
    fetch(`/api/integrations/whatsapp/status?project_id=${projectId}`, { headers: authJsonHeaders(token) })
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => setStatus(d ?? { connected: false }))
      .catch(() => setStatus({ connected: false }))
      .finally(() => setLoading(false));
  }

  useEffect(() => { loadStatus(); }, [projectId, token]);

  async function handleSave() {
    if (!projectId) return;
    if (!form.account_sid.trim() || !form.auth_token.trim() || !form.phone_number.trim()) {
      toast({ title: "All fields are required", variant: "destructive" }); return;
    }
    setSaving(true);
    try {
      const res = await fetch(`/api/integrations/whatsapp/configure?project_id=${projectId}`, { method: "POST", headers: authJsonHeaders(token), body: JSON.stringify(form) });
      if (!res.ok) { const err = await res.json().catch(() => ({})); toast({ title: "Error", description: (err as { detail?: string }).detail ?? "Failed to configure", variant: "destructive" }); return; }
      const data = await res.json();
      setStatus({ connected: true, phone_number: data.phone_number, webhook_url: data.webhook_url });
      setModalOpen(false); setForm({ account_sid: "", auth_token: "", phone_number: "" });
      toast({ title: "WhatsApp connected!", description: "Set the webhook URL in your Twilio console." });
    } catch { toast({ title: "Error", description: "Unable to configure WhatsApp", variant: "destructive" }); }
    finally { setSaving(false); }
  }

  async function handleDisconnect() {
    if (!projectId) return;
    setDisconnecting(true);
    try {
      const res = await fetch(`/api/integrations/whatsapp/disconnect?project_id=${projectId}`, { method: "DELETE", headers: authJsonHeaders(token) });
      if (res.ok) { setStatus({ connected: false }); toast({ title: "WhatsApp disconnected" }); }
      else { const err = await res.json().catch(() => ({})); toast({ title: "Error", description: (err as { detail?: string }).detail ?? "Failed to disconnect", variant: "destructive" }); }
    } catch { toast({ title: "Error", description: "Unable to disconnect WhatsApp", variant: "destructive" }); }
    finally { setDisconnecting(false); }
  }

  return (
    <>
      <IntegrationCard
        logo={<WhatsAppLogo />} name="WhatsApp"
        description="Support customers on WhatsApp Business. Respond to messages automatically using your knowledge base via Twilio."
        loading={loading} connected={status?.connected ?? false}
        workspaceName={status?.phone_number} statusLabel={status?.status}
               onConnect={() => setModalOpen(true)} onDisconnect={handleDisconnect}
        connecting={false} disconnecting={disconnecting}
        extraContent={status?.connected && status.webhook_url
          ? <WebhookRow label="Twilio Webhook URL" url={status.webhook_url} />
          : null}
      />
      <Dialog open={modalOpen} onOpenChange={setModalOpen}>
        <DialogContent className="max-w-md">
          <DialogHeader><DialogTitle className="flex items-center gap-2"><WhatsAppLogo /> Connect WhatsApp</DialogTitle></DialogHeader>
          <div className="space-y-4 py-2">
            <p className="text-xs text-muted-foreground">Enter your Twilio credentials. Find them in the <span className="font-medium">Twilio Console</span> under Account Info.</p>
            <div className="space-y-1.5"><Label className="text-xs">Account SID</Label><Input placeholder="ACxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx" value={form.account_sid} onChange={(e) => setForm((f) => ({ ...f, account_sid: e.target.value }))} className="text-xs font-mono" /></div>
            <div className="space-y-1.5"><Label className="text-xs">Auth Token</Label><Input type="password" placeholder="Your Twilio Auth Token" value={form.auth_token} onChange={(e) => setForm((f) => ({ ...f, auth_token: e.target.value }))} className="text-xs font-mono" /></div>
            <div className="space-y-1.5"><Label className="text-xs">WhatsApp Phone Number</Label><Input placeholder="+14155238886" value={form.phone_number} onChange={(e) => setForm((f) => ({ ...f, phone_number: e.target.value }))} className="text-xs font-mono" /><p className="text-[10px] text-muted-foreground">E.164 format. Must be a Twilio WhatsApp-enabled number.</p></div>
          </div>
          <DialogFooter>
            <Button variant="outline" size="sm" onClick={() => setModalOpen(false)} disabled={saving}>Cancel</Button>
            <Button size="sm" onClick={handleSave} disabled={saving}>{saving ? <Loader2 className="w-3.5 h-3.5 mr-1.5 animate-spin" /> : null}{saving ? "Connecting…" : "Connect WhatsApp"}</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}

// ── Telegram ──────────────────────────────────────────────────────────────────

function TelegramCard({ token, projectId }: { token: string | null; projectId: string | null }) {
  const { toast } = useToast();
  const [status, setStatus] = useState<SimpleStatus | null>(null);
  const [loading, setLoading] = useState(true);
  const [modalOpen, setModalOpen] = useState(false);
  const [disconnecting, setDisconnecting] = useState(false);
  const [saving, setSaving] = useState(false);
  const [botToken, setBotToken] = useState("");

  function loadStatus() {
    if (!projectId) return;
    setLoading(true);
    fetch(`/api/integrations/telegram/status?project_id=${projectId}`, { headers: authHeaders(token) })
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => setStatus(d ?? { connected: false }))
      .catch(() => setStatus({ connected: false }))
      .finally(() => setLoading(false));
  }

  useEffect(() => { loadStatus(); }, [projectId, token]);

  async function handleSave() {
    if (!projectId) return;
    if (!botToken.trim()) { toast({ title: "Bot token is required", variant: "destructive" }); return; }
    setSaving(true);
    try {
      const res = await fetch(`/api/integrations/telegram/configure?project_id=${projectId}`, {
        method: "POST", headers: authJsonHeaders(token),
        body: JSON.stringify({ bot_token: botToken }),
      });
      if (!res.ok) { const err = await res.json().catch(() => ({})); toast({ title: "Error", description: (err as { detail?: string }).detail ?? "Failed to configure", variant: "destructive" }); return; }
      const data = await res.json();
      setStatus({ connected: true, ...(data as object) });
      setModalOpen(false); setBotToken("");
      toast({ title: "Telegram connected!", description: data.webhook_registered ? "Webhook registered automatically." : "Set BASE_URL in .env to auto-register webhook." });
      loadStatus();
    } catch { toast({ title: "Error", description: "Unable to configure Telegram", variant: "destructive" }); }
    finally { setSaving(false); }
  }

  async function handleDisconnect() {
    if (!projectId) return;
    setDisconnecting(true);
    try {
      const res = await fetch(`/api/integrations/telegram/disconnect?project_id=${projectId}`, { method: "DELETE", headers: authHeaders(token) });
      if (res.ok) { setStatus({ connected: false }); toast({ title: "Telegram disconnected" }); }
      else { const err = await res.json().catch(() => ({})); toast({ title: "Error", description: (err as { detail?: string }).detail ?? "Failed to disconnect", variant: "destructive" }); }
    } catch { toast({ title: "Error", description: "Unable to disconnect Telegram", variant: "destructive" }); }
    finally { setDisconnecting(false); }
  }

  const webhookUrl = (status as { webhook_url?: string })?.webhook_url;
  const botUsername = (status as { bot_username?: string })?.bot_username;

  return (
    <>
      <IntegrationCard
        logo={<TelegramLogo />} name="Telegram"
        description="Deploy your bot as a Telegram bot. Users can DM the bot or add it to groups to get instant AI-powered answers."
        loading={loading} connected={status?.connected ?? false}
        workspaceName={botUsername ? `@${botUsername}` : undefined}
        statusLabel={status?.status}        onConnect={() => setModalOpen(true)} onDisconnect={handleDisconnect}
        connecting={false} disconnecting={disconnecting}
        extraContent={status?.connected && webhookUrl
          ? <WebhookRow label="Telegram Webhook URL" url={webhookUrl} />
          : null}
      />
      <Dialog open={modalOpen} onOpenChange={setModalOpen}>
        <DialogContent className="max-w-md">
          <DialogHeader><DialogTitle className="flex items-center gap-2"><TelegramLogo /> Connect Telegram</DialogTitle></DialogHeader>
          <div className="space-y-4 py-2">
            <div className="bg-muted/50 rounded-lg p-3 space-y-1">
              <p className="text-xs font-medium">How to get your bot token:</p>
              <ol className="text-[11px] text-muted-foreground space-y-0.5 list-decimal list-inside">
                <li>Open Telegram and message <span className="font-mono font-medium">@BotFather</span></li>
                <li>Send <span className="font-mono">/newbot</span> and follow the prompts</li>
                <li>Copy the API token BotFather gives you</li>
              </ol>
            </div>
            <div className="space-y-1.5">
              <Label className="text-xs">Bot Token</Label>
              <Input
                placeholder="1234567890:ABCDEFxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx"
                value={botToken}
                onChange={(e) => setBotToken(e.target.value)}
                className="text-xs font-mono"
              />
            </div>
          </div>
          <DialogFooter>
            <Button variant="outline" size="sm" onClick={() => setModalOpen(false)} disabled={saving}>Cancel</Button>
            <Button size="sm" onClick={handleSave} disabled={saving}>
              {saving ? <Loader2 className="w-3.5 h-3.5 mr-1.5 animate-spin" /> : null}
              {saving ? "Connecting…" : "Connect Telegram"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}

// ── Discord ───────────────────────────────────────────────────────────────────

function DiscordCard({ token, projectId }: { token: string | null; projectId: string | null }) {
  const { toast } = useToast();
  const [status, setStatus] = useState<SimpleStatus | null>(null);
  const [loading, setLoading] = useState(true);
  const [modalOpen, setModalOpen] = useState(false);
  const [disconnecting, setDisconnecting] = useState(false);
  const [saving, setSaving] = useState(false);
  const [form, setForm] = useState({ bot_token: "", application_id: "", public_key: "" });

  function loadStatus() {
    if (!projectId) return;
    setLoading(true);
    fetch(`/api/integrations/discord/status?project_id=${projectId}`, { headers: authHeaders(token) })
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => setStatus(d ?? { connected: false }))
      .catch(() => setStatus({ connected: false }))
      .finally(() => setLoading(false));
  }

  useEffect(() => { loadStatus(); }, [projectId, token]);

  async function handleSave() {
    if (!projectId) return;
    if (!form.bot_token.trim() || !form.application_id.trim() || !form.public_key.trim()) {
      toast({ title: "All fields are required", variant: "destructive" }); return;
    }
    setSaving(true);
    try {
      const res = await fetch(`/api/integrations/discord/configure?project_id=${projectId}`, {
        method: "POST", headers: authJsonHeaders(token), body: JSON.stringify(form),
      });
      if (!res.ok) { const err = await res.json().catch(() => ({})); toast({ title: "Error", description: (err as { detail?: string }).detail ?? "Failed to configure", variant: "destructive" }); return; }
      const data = await res.json();
      setModalOpen(false); setForm({ bot_token: "", application_id: "", public_key: "" });
      toast({ title: "Discord connected!", description: "Paste the Interactions Endpoint URL into your Discord Developer Portal." });
      loadStatus();
      if (data.interactions_url) {
        toast({ title: "Interactions URL", description: data.interactions_url, duration: 8000 });
      }
    } catch { toast({ title: "Error", description: "Unable to configure Discord", variant: "destructive" }); }
    finally { setSaving(false); }
  }

  async function handleDisconnect() {
    if (!projectId) return;
    setDisconnecting(true);
    try {
      const res = await fetch(`/api/integrations/discord/disconnect?project_id=${projectId}`, { method: "DELETE", headers: authHeaders(token) });
      if (res.ok) { setStatus({ connected: false }); toast({ title: "Discord disconnected" }); }
      else { const err = await res.json().catch(() => ({})); toast({ title: "Error", description: (err as { detail?: string }).detail ?? "Failed to disconnect", variant: "destructive" }); }
    } catch { toast({ title: "Error", description: "Unable to disconnect Discord", variant: "destructive" }); }
    finally { setDisconnecting(false); }
  }

  const interactionsUrl = (status as { interactions_url?: string })?.interactions_url;
  const botUsername = (status as { bot_username?: string })?.bot_username;

  return (
    <>
      <IntegrationCard
        logo={<DiscordLogo />} name="Discord"
        description="Add your bot to a Discord server. Members use the /ask slash command to get instant AI-powered answers from your knowledge base."
        loading={loading} connected={status?.connected ?? false}
        workspaceName={botUsername || undefined}
        statusLabel={status?.status}        onConnect={() => setModalOpen(true)} onDisconnect={handleDisconnect}
        connecting={false} disconnecting={disconnecting}
        extraContent={status?.connected && interactionsUrl
          ? <WebhookRow label="Interactions Endpoint URL (paste in Discord Developer Portal)" url={interactionsUrl} />
          : null}
      />
      <Dialog open={modalOpen} onOpenChange={setModalOpen}>
        <DialogContent className="max-w-md">
          <DialogHeader><DialogTitle className="flex items-center gap-2"><DiscordLogo /> Connect Discord</DialogTitle></DialogHeader>
          <div className="space-y-4 py-2">
            <div className="bg-muted/50 rounded-lg p-3 space-y-1">
              <p className="text-xs font-medium">Setup steps:</p>
              <ol className="text-[11px] text-muted-foreground space-y-0.5 list-decimal list-inside">
                <li>Go to <span className="font-medium">discord.com/developers/applications</span></li>
                <li>Create an app → Bot → copy the <span className="font-medium">Bot Token</span></li>
                <li>From General Info copy <span className="font-medium">Application ID</span> and <span className="font-medium">Public Key</span></li>
                <li>After saving, paste the Interactions URL into your app settings</li>
              </ol>
            </div>
            <div className="space-y-1.5"><Label className="text-xs">Bot Token</Label><Input type="password" placeholder="Your bot token" value={form.bot_token} onChange={(e) => setForm((f) => ({ ...f, bot_token: e.target.value }))} className="text-xs font-mono" /></div>
            <div className="space-y-1.5"><Label className="text-xs">Application ID</Label><Input placeholder="1234567890123456789" value={form.application_id} onChange={(e) => setForm((f) => ({ ...f, application_id: e.target.value }))} className="text-xs font-mono" /></div>
            <div className="space-y-1.5"><Label className="text-xs">Public Key</Label><Input placeholder="a1b2c3d4e5f6..." value={form.public_key} onChange={(e) => setForm((f) => ({ ...f, public_key: e.target.value }))} className="text-xs font-mono" /></div>
          </div>
          <DialogFooter>
            <Button variant="outline" size="sm" onClick={() => setModalOpen(false)} disabled={saving}>Cancel</Button>
            <Button size="sm" onClick={handleSave} disabled={saving}>
              {saving ? <Loader2 className="w-3.5 h-3.5 mr-1.5 animate-spin" /> : null}
              {saving ? "Connecting…" : "Connect Discord"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}

// ── Email ─────────────────────────────────────────────────────────────────────

function EmailCard({ token, projectId }: { token: string | null; projectId: string | null }) {
  const { toast } = useToast();
  const [status, setStatus] = useState<SimpleStatus | null>(null);
  const [loading, setLoading] = useState(true);
  const [modalOpen, setModalOpen] = useState(false);
  const [disconnecting, setDisconnecting] = useState(false);
  const [saving, setSaving] = useState(false);
  const [testingSend, setTestingSend] = useState(false);
  const [testEmail, setTestEmail] = useState("");
  const [form, setForm] = useState({
    smtp_host: "", smtp_port: "587", smtp_username: "",
    smtp_password: "", from_email: "", from_name: "Support Bot", use_tls: true,
  });

  function loadStatus() {
    if (!projectId) return;
    setLoading(true);
    fetch(`/api/integrations/email/status?project_id=${projectId}`, { headers: authHeaders(token) })
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => setStatus(d ?? { connected: false }))
      .catch(() => setStatus({ connected: false }))
      .finally(() => setLoading(false));
  }

  useEffect(() => { loadStatus(); }, [projectId, token]);

  async function handleSave() {
    if (!projectId) return;
    if (!form.smtp_host.trim() || !form.smtp_username.trim() || !form.smtp_password.trim() || !form.from_email.trim()) {
      toast({ title: "SMTP host, username, password and from email are required", variant: "destructive" }); return;
    }
    setSaving(true);
    try {
      const res = await fetch(`/api/integrations/email/configure?project_id=${projectId}`, {
        method: "POST", headers: authJsonHeaders(token),
        body: JSON.stringify({ ...form, smtp_port: parseInt(form.smtp_port, 10) || 587 }),
      });
      if (!res.ok) { const err = await res.json().catch(() => ({})); toast({ title: "Error", description: (err as { detail?: string }).detail ?? "Failed to configure", variant: "destructive" }); return; }
      setModalOpen(false);
      toast({ title: "Email connected!", description: "SMTP connection verified successfully." });
      loadStatus();
    } catch { toast({ title: "Error", description: "Unable to configure Email", variant: "destructive" }); }
    finally { setSaving(false); }
  }

  async function handleSendTest() {
    if (!projectId || !testEmail.trim()) { toast({ title: "Enter an email address to test", variant: "destructive" }); return; }
    setTestingSend(true);
    try {
      const res = await fetch(`/api/integrations/email/send-test?project_id=${projectId}`, {
        method: "POST", headers: authJsonHeaders(token),
        body: JSON.stringify({ to_email: testEmail }),
      });
      if (!res.ok) { const err = await res.json().catch(() => ({})); toast({ title: "Error", description: (err as { detail?: string }).detail ?? "Failed to send test email", variant: "destructive" }); return; }
      toast({ title: "Test email sent!", description: `Check ${testEmail} for the test message.` });
      setTestEmail("");
    } catch { toast({ title: "Error", description: "Unable to send test email", variant: "destructive" }); }
    finally { setTestingSend(false); }
  }

  async function handleDisconnect() {
    if (!projectId) return;
    setDisconnecting(true);
    try {
      const res = await fetch(`/api/integrations/email/disconnect?project_id=${projectId}`, { method: "DELETE", headers: authHeaders(token) });
      if (res.ok) { setStatus({ connected: false }); toast({ title: "Email disconnected" }); }
      else { const err = await res.json().catch(() => ({})); toast({ title: "Error", description: (err as { detail?: string }).detail ?? "Failed to disconnect", variant: "destructive" }); }
    } catch { toast({ title: "Error", description: "Unable to disconnect Email", variant: "destructive" }); }
    finally { setDisconnecting(false); }
  }

  const inboundUrl = (status as { inbound_url?: string })?.inbound_url;
  const fromEmail = (status as { from_email?: string })?.from_email;

  return (
    <>
      <IntegrationCard
        logo={<EmailLogo />} name="Email"
        description="Receive support emails and reply automatically with AI-generated answers via SMTP. Configure an inbound webhook for Mailgun, SendGrid, or Postmark."
        loading={loading} connected={status?.connected ?? false}
        workspaceName={fromEmail || undefined}
        statusLabel={status?.status}        onConnect={() => setModalOpen(true)} onDisconnect={handleDisconnect}
        connecting={false} disconnecting={disconnecting}
        extraContent={
          status?.connected ? (
            <div className="space-y-2">
              {inboundUrl && <WebhookRow label="Inbound Email Webhook (Mailgun / SendGrid / Postmark)" url={inboundUrl} />}
              <div className="flex items-center gap-2 mt-1">
                <Input
                  placeholder="test@example.com"
                  value={testEmail}
                  onChange={(e) => setTestEmail(e.target.value)}
                  className="text-xs h-7 flex-1"
                />
                <Button size="sm" variant="outline" onClick={handleSendTest} disabled={testingSend} className="text-xs h-7 shrink-0">
                  {testingSend ? <Loader2 className="w-3 h-3 mr-1 animate-spin" /> : <Send className="w-3 h-3 mr-1" />}
                  Send Test
                </Button>
              </div>
            </div>
          ) : null
        }
      />
      <Dialog open={modalOpen} onOpenChange={setModalOpen}>
        <DialogContent className="max-w-md">
          <DialogHeader><DialogTitle className="flex items-center gap-2"><EmailLogo /> Connect Email (SMTP)</DialogTitle></DialogHeader>
          <div className="space-y-3 py-2">
            <p className="text-xs text-muted-foreground">Supports Gmail, Outlook, SendGrid, Mailgun SMTP, and any standard SMTP server. Credentials are validated on save.</p>
            <div className="grid grid-cols-2 gap-3">
              <div className="space-y-1.5 col-span-2 sm:col-span-1">
                <Label className="text-xs">SMTP Host</Label>
                <Input placeholder="smtp.gmail.com" value={form.smtp_host} onChange={(e) => setForm((f) => ({ ...f, smtp_host: e.target.value }))} className="text-xs" />
              </div>
              <div className="space-y-1.5">
                <Label className="text-xs">Port</Label>
                <Input placeholder="587" value={form.smtp_port} onChange={(e) => setForm((f) => ({ ...f, smtp_port: e.target.value }))} className="text-xs" />
              </div>
            </div>
            <div className="space-y-1.5"><Label className="text-xs">SMTP Username</Label><Input placeholder="you@example.com" value={form.smtp_username} onChange={(e) => setForm((f) => ({ ...f, smtp_username: e.target.value }))} className="text-xs" /></div>
            <div className="space-y-1.5"><Label className="text-xs">SMTP Password / App Password</Label><Input type="password" placeholder="Your SMTP password" value={form.smtp_password} onChange={(e) => setForm((f) => ({ ...f, smtp_password: e.target.value }))} className="text-xs" /></div>
            <div className="grid grid-cols-2 gap-3">
              <div className="space-y-1.5 col-span-2 sm:col-span-1">
                <Label className="text-xs">From Email</Label>
                <Input placeholder="support@company.com" value={form.from_email} onChange={(e) => setForm((f) => ({ ...f, from_email: e.target.value }))} className="text-xs" />
              </div>
              <div className="space-y-1.5 col-span-2 sm:col-span-1">
                <Label className="text-xs">From Name</Label>
                <Input placeholder="Support Bot" value={form.from_name} onChange={(e) => setForm((f) => ({ ...f, from_name: e.target.value }))} className="text-xs" />
              </div>
            </div>
            <div className="flex items-center gap-2">
              <input
                type="checkbox"
                id="use-tls"
                checked={form.use_tls}
                onChange={(e) => setForm((f) => ({ ...f, use_tls: e.target.checked }))}
                className="rounded"
              />
              <Label htmlFor="use-tls" className="text-xs cursor-pointer">Use STARTTLS (port 587) — uncheck for SSL (port 465)</Label>
            </div>
          </div>
          <DialogFooter>
            <Button variant="outline" size="sm" onClick={() => setModalOpen(false)} disabled={saving}>Cancel</Button>
            <Button size="sm" onClick={handleSave} disabled={saving}>
              {saving ? <Loader2 className="w-3.5 h-3.5 mr-1.5 animate-spin" /> : null}
              {saving ? "Verifying…" : "Connect Email"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}

// ── Tool Integration Hub ──────────────────────────────────────────────────────

interface AvailableIntegration {
  id: string;
  name: string;
  description: string;
  icon: string;
  auth_fields: { key: string; label: string; placeholder?: string; secret?: boolean; multiline?: boolean }[];
  actions: { id: string; name: string; description: string }[];
}

const INTEGRATION_CATEGORIES: { label: string; ids: string[] }[] = [
  { label: "Helpdesk & Support", ids: ["zendesk", "freshdesk", "intercom"] },
  { label: "CRM & Sales",        ids: ["hubspot", "pipedrive", "salesforce"] },
  { label: "E-commerce",         ids: ["shopify", "woocommerce", "stripe"] },
  { label: "Project Management", ids: ["jira", "notion", "asana", "linear", "monday"] },
  { label: "Marketing",          ids: ["klaviyo", "mailchimp", "typeform"] },
  { label: "Productivity",       ids: ["calendly", "google_sheets"] },
  { label: "SMS & Messaging",    ids: ["twilio_sms"] },
];

// ── Brand SVG logos ───────────────────────────────────────────────────────────

function ZendeskLogo() {
  return (
    <svg viewBox="0 0 24 24" className="w-6 h-6" fill="none">
      <path d="M20 2H4C2.9 2 2 2.9 2 4v16l4-4h14c1.1 0 2-.9 2-2V4c0-1.1-.9-2-2-2z" fill="#03363D"/>
      <path d="M7 9h10M7 12h7" stroke="white" strokeWidth="1.5" strokeLinecap="round"/>
    </svg>
  );
}

function FreshdeskLogo() {
  return (
    <svg viewBox="0 0 24 24" className="w-6 h-6" fill="#264F8F">
      <path d="M12 2a9 9 0 0 0-9 9v2h2v-1a7 7 0 0 1 14 0v1h2v-2a9 9 0 0 0-9-9z"/>
      <rect x="3" y="13" width="2.5" height="4" rx="1.25"/>
      <rect x="18.5" y="13" width="2.5" height="4" rx="1.25"/>
      <path d="M19 17a7 7 0 0 1-7 6h-1v-2h1a5 5 0 0 0 5-4.5"/>
    </svg>
  );
}

function JiraLogo() {
  return (
    <svg viewBox="0 0 24 24" className="w-6 h-6">
      <defs>
        <linearGradient id="jira-g1" x1="0%" y1="0%" x2="100%" y2="100%">
          <stop offset="0%" stopColor="#2684FF"/>
          <stop offset="100%" stopColor="#0052CC"/>
        </linearGradient>
      </defs>
      <path d="M11.53 2c0 2.4 1.97 4.35 4.35 4.35H17.9v1.96c0 2.4 1.96 4.34 4.35 4.34V2.85a.85.85 0 0 0-.85-.85z" fill="url(#jira-g1)"/>
      <path d="M7.18 6.35c0 2.4 1.97 4.35 4.35 4.35h2.02v1.96c0 2.4 1.97 4.35 4.35 4.35V7.2a.85.85 0 0 0-.85-.85z" fill="url(#jira-g1)"/>
      <path d="M2.83 10.7c0 2.4 1.97 4.35 4.35 4.35h2.02v1.97c0 2.4 1.96 4.34 4.35 4.34v-9.81a.85.85 0 0 0-.85-.85z" fill="url(#jira-g1)"/>
    </svg>
  );
}

function HubspotLogo() {
  return (
    <svg viewBox="0 0 24 24" className="w-6 h-6" fill="#FF7A59">
      <circle cx="12" cy="12" r="3"/>
      <path d="M12 2v4M12 18v4M2 12h4M18 12h4" stroke="#FF7A59" strokeWidth="2.5" strokeLinecap="round"/>
      <path d="M5.64 5.64l2.83 2.83M15.54 15.54l2.83 2.83M18.36 5.64l-2.83 2.83M8.46 15.54l-2.83 2.83" stroke="#FF7A59" strokeWidth="2" strokeLinecap="round"/>
    </svg>
  );
}

function PipedriveLogo() {
  return (
    <svg viewBox="0 0 24 24" className="w-6 h-6" fill="#1A73E8">
      <path d="M4 4h16l-3 5H7L4 4zm3 5h10l-2.5 4H9.5L7 9zm2.5 4h5L12 18l-2.5-5z"/>
    </svg>
  );
}

function SalesforceLogo() {
  return (
    <svg viewBox="0 0 24 24" className="w-6 h-6" fill="#00A1E0">
      <path d="M10.5 5.5a4 4 0 0 1 3.38 1.87A3.5 3.5 0 0 1 19 11a3.5 3.5 0 0 1-3.5 3.5H7A4 4 0 0 1 7 7a4.07 4.07 0 0 1 .76.07A4 4 0 0 1 10.5 5.5z"/>
      <path d="M17.5 14.5a2.5 2.5 0 1 0 0 3.5" stroke="#00A1E0" strokeWidth="1.5" fill="none" strokeLinecap="round"/>
      <circle cx="19" cy="17" r="2" fill="#00A1E0"/>
    </svg>
  );
}

function IntercomLogo() {
  return (
    <svg viewBox="0 0 24 24" className="w-6 h-6" fill="none">
      <rect x="2" y="3" width="20" height="15" rx="3" fill="#1F8EED"/>
      <circle cx="7.5" cy="10.5" r="1.5" fill="white"/>
      <circle cx="12" cy="10.5" r="1.5" fill="white"/>
      <circle cx="16.5" cy="10.5" r="1.5" fill="white"/>
      <path d="M8 21l4-3 4 3" fill="#1F8EED" stroke="#1F8EED" strokeLinejoin="round"/>
    </svg>
  );
}

function ShopifyLogo() {
  return (
    <svg viewBox="0 0 24 24" className="w-6 h-6" fill="#95BF47">
      <path d="M20.5 6.5c-.1-.7-.7-1-1.2-1.1l-1.3-.1c-.1-.4-.5-2.3-1.8-2.8-.4-.1-.8-.1-1.1.1-.6.4-.9 1.1-1.1 1.8l-.8.1c-.5 0-1 .3-1 .9L11.5 20l8.5 1.5L21 7.5c0-.3-.2-.9-.5-1zm-5.7-2.9c.6.3.9 1.1 1 1.7l-2 .2c.1-.7.5-1.6 1-1.9zm1.2 4.9-4.5.5.3-2.5 4.5-.5-.3 2.5zM9.5 7l-.3 2.5-1-.1.3-2.5 1 .1zm-.5 3.5 4.5-.5L13 19l-5.5-1 1.5-7.5z"/>
    </svg>
  );
}

function WoocommerceLogo() {
  return (
    <svg viewBox="0 0 24 24" className="w-6 h-6" fill="none">
      <rect x="2" y="4" width="20" height="13" rx="2.5" fill="#7F54B3"/>
      <path d="M4 7.5l2.5 6 2.5-4 2.5 4 2.5-6M16 7.5c1 0 2.5.5 2.5 2.5s-1.5 2.5-2.5 2.5" stroke="white" strokeWidth="1.3" strokeLinecap="round" strokeLinejoin="round"/>
      <circle cx="7" cy="20" r="1.5" fill="#7F54B3"/>
      <circle cx="15" cy="20" r="1.5" fill="#7F54B3"/>
    </svg>
  );
}

function StripeLogo() {
  return (
    <svg viewBox="0 0 24 24" className="w-6 h-6" fill="#635BFF">
      <path d="M13.976 9.15c-2.172-.806-3.356-1.426-3.356-2.409 0-.831.683-1.305 1.901-1.305 2.227 0 4.515.858 6.09 1.631l.89-5.494C18.252.975 15.697 0 12.165 0 9.667 0 7.589.654 6.104 1.872 4.56 3.147 3.757 4.992 3.757 7.218c0 4.039 2.467 5.76 6.476 7.219 2.585.92 3.445 1.574 3.445 2.583 0 .98-.84 1.545-2.354 1.545-1.875 0-4.965-.921-6.99-2.109l-.9 5.555C5.175 22.99 8.385 24 11.714 24c2.641 0 4.843-.624 6.328-1.813 1.664-1.305 2.525-3.236 2.525-5.732 0-4.128-2.524-5.851-6.594-7.305h.003z"/>
    </svg>
  );
}

function NotionLogo() {
  return (
    <svg viewBox="0 0 24 24" className="w-6 h-6" fill="#000000">
      <path d="M4.459 4.208c.746.606 1.026.56 2.428.466l13.215-.793c.28 0 .047-.28-.046-.326L17.86 1.968c-.42-.326-.981-.7-2.055-.607L3.01 2.295c-.466.046-.56.28-.374.466zm.793 3.08v13.904c0 .747.373 1.027 1.214.98l14.523-.84c.841-.046.935-.56.935-1.167V6.354c0-.606-.233-.933-.748-.887l-15.177.887c-.56.047-.747.327-.747.933zm14.337.745c.093.42 0 .84-.42.888l-.7.14v10.264c-.608.327-1.168.514-1.635.514-.748 0-.935-.234-1.495-.933l-4.577-7.186v6.952L12.21 19s0 .84-1.168.84l-3.222.186c-.093-.186 0-.653.327-.746l.84-.233V9.854L7.822 9.76c-.094-.42.14-1.026.793-1.073l3.456-.233 4.764 7.279v-6.44l-1.215-.139c-.093-.514.28-.887.747-.933zM1.936 1.035l13.31-.98c1.634-.14 2.055-.047 3.082.7l4.249 2.986c.7.513.934.653.934 1.213v16.378c0 1.026-.373 1.634-1.68 1.726l-15.458.934c-.98.047-1.448-.093-1.962-.747l-3.129-4.06c-.56-.747-.793-1.306-.793-1.96V2.667c0-.839.374-1.54 1.447-1.632z"/>
    </svg>
  );
}

function AsanaLogo() {
  return (
    <svg viewBox="0 0 24 24" className="w-6 h-6">
      <circle cx="12" cy="6.5" r="4" fill="#F06A6A"/>
      <circle cx="5.5" cy="17" r="4" fill="#F06A6A"/>
      <circle cx="18.5" cy="17" r="4" fill="#F06A6A"/>
    </svg>
  );
}

function LinearLogo() {
  return (
    <svg viewBox="0 0 24 24" className="w-6 h-6" fill="#5E6AD2">
      <path d="M0 14.233l9.768 9.768H1.232L0 22.768v-8.535zM0 6.374l17.626 17.626L14.232 24H11.1L0 12.9V6.374zm0-6.374l24 24H21.232L0 2.768V0z"/>
    </svg>
  );
}

function MondayLogo() {
  return (
    <svg viewBox="0 0 24 24" className="w-6 h-6">
      <ellipse cx="4.5" cy="12" rx="3.5" ry="4.5" fill="#FF3D57"/>
      <ellipse cx="12" cy="12" rx="3.5" ry="4.5" fill="#FFCC00"/>
      <ellipse cx="19.5" cy="12" rx="3.5" ry="4.5" fill="#00CA72"/>
    </svg>
  );
}

function CalendlyLogo() {
  return (
    <svg viewBox="0 0 24 24" className="w-6 h-6" fill="none">
      <rect x="3" y="4" width="18" height="17" rx="2" stroke="#006BFF" strokeWidth="2"/>
      <path d="M3 9h18" stroke="#006BFF" strokeWidth="2"/>
      <path d="M8 2v4M16 2v4" stroke="#006BFF" strokeWidth="2" strokeLinecap="round"/>
      <rect x="7" y="12.5" width="3" height="3" rx="0.5" fill="#006BFF"/>
      <rect x="10.5" y="12.5" width="3" height="3" rx="0.5" fill="#006BFF"/>
      <rect x="14" y="12.5" width="3" height="3" rx="0.5" fill="#006BFF"/>
      <rect x="7" y="16.5" width="3" height="2" rx="0.5" fill="#006BFF"/>
    </svg>
  );
}

function GoogleSheetsLogo() {
  return (
    <svg viewBox="0 0 24 24" className="w-6 h-6" fill="none">
      <path d="M5 2h10l5 5v15a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V3a1 1 0 0 1 1-1z" fill="#34A853"/>
      <path d="M15 2l5 5h-4a1 1 0 0 1-1-1V2z" fill="#1E7E34"/>
      <path d="M8 10h8M8 13h8M8 16h5" stroke="white" strokeWidth="1.2" strokeLinecap="round"/>
    </svg>
  );
}

function KlaviyoLogo() {
  return (
    <svg viewBox="0 0 24 24" className="w-6 h-6" fill="#231F20">
      <path d="M5 4h4v16H5V4zm4 8 7-8h4l-7 8 7 8h-4l-7-8z"/>
    </svg>
  );
}

function MailchimpLogo() {
  return (
    <svg viewBox="0 0 24 24" className="w-6 h-6" fill="none">
      <rect x="2" y="5" width="20" height="14" rx="2.5" fill="#FFE01B"/>
      <path d="M2 9.5l10 5.5 10-5.5" stroke="#241C15" strokeWidth="1.5" fill="none"/>
    </svg>
  );
}

function TypeformLogo() {
  return (
    <svg viewBox="0 0 24 24" className="w-6 h-6" fill="none">
      <rect x="2" y="2" width="20" height="20" rx="4" fill="#262627"/>
      <path d="M7 8h10M12 8v8" stroke="white" strokeWidth="2" strokeLinecap="round"/>
    </svg>
  );
}

function TwilioLogo() {
  return (
    <svg viewBox="0 0 24 24" className="w-6 h-6" fill="#F22F46">
      <path d="M12 0C5.373 0 0 5.373 0 12s5.373 12 12 12 12-5.373 12-12S18.627 0 12 0zm0 20a8 8 0 1 1 0-16 8 8 0 0 1 0 16zm-3.14-9.342a2.077 2.077 0 1 0 0 4.154 2.077 2.077 0 0 0 0-4.154zm6.28 0a2.077 2.077 0 1 0 0 4.154 2.077 2.077 0 0 0 0-4.154z"/>
    </svg>
  );
}

const INTEGRATION_LOGOS: Record<string, () => React.ReactElement> = {
  zendesk: ZendeskLogo, freshdesk: FreshdeskLogo, jira: JiraLogo,
  hubspot: HubspotLogo, pipedrive: PipedriveLogo, salesforce: SalesforceLogo,
  intercom: IntercomLogo, shopify: ShopifyLogo, woocommerce: WoocommerceLogo,
  stripe: StripeLogo, notion: NotionLogo, asana: AsanaLogo,
  linear: LinearLogo, monday: MondayLogo, calendly: CalendlyLogo,
  google_sheets: GoogleSheetsLogo, klaviyo: KlaviyoLogo, mailchimp: MailchimpLogo,
  typeform: TypeformLogo, twilio_sms: TwilioLogo,
};

function IntegrationIcon({ icon }: { icon: string }) {
  const Logo = INTEGRATION_LOGOS[icon];
  return Logo ? <Logo /> : <span className="text-sm font-bold text-muted-foreground">{icon[0].toUpperCase()}</span>;
}

function ToolIntegrationsSection({ token, projectId }: { token: string | null; projectId: string | null }) {
  const { toast } = useToast();
  const [available, setAvailable] = useState<AvailableIntegration[]>([]);
  const [connected, setConnected] = useState<Record<string, boolean>>({});
  const [loading, setLoading] = useState(true);
  const [disconnectingId, setDisconnectingId] = useState<string | null>(null);
  const [modalIntegration, setModalIntegration] = useState<AvailableIntegration | null>(null);
  const [formValues, setFormValues] = useState<Record<string, string>>({});
  const [saving, setSaving] = useState(false);

  async function loadAll() {
    if (!projectId) return;
    setLoading(true);
    try {
      const [avRes, conRes] = await Promise.all([
        fetch("/api/integrations/available"),
        fetch(`/api/projects/${projectId}/integrations`, { headers: authHeaders(token) }),
      ]);
      const avData: AvailableIntegration[] = avRes.ok ? await avRes.json() : [];
      const conData: { integration_id: string }[] = conRes.ok ? await conRes.json() : [];
      setAvailable(avData);
      const map: Record<string, boolean> = {};
      for (const c of conData) map[c.integration_id] = true;
      setConnected(map);
    } catch {
      // ignore
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => { loadAll(); }, [projectId, token]);

  function openModal(integ: AvailableIntegration) {
    const defaults: Record<string, string> = {};
    for (const f of integ.auth_fields) defaults[f.key] = "";
    setFormValues(defaults);
    setModalIntegration(integ);
  }

  async function handleConnect() {
    if (!modalIntegration || !projectId) return;
    setSaving(true);
    try {
      const res = await fetch(`/api/projects/${projectId}/integrations/connect`, {
        method: "POST",
        headers: authJsonHeaders(token),
        body: JSON.stringify({ integration_id: modalIntegration.id, credentials: formValues }),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        toast({ title: "Connection failed", description: (err as { detail?: string }).detail ?? "Check your credentials.", variant: "destructive" });
        return;
      }
      const data = await res.json();
      setConnected((prev) => ({ ...prev, [modalIntegration.id]: true }));
      setModalIntegration(null);
      toast({ title: `${modalIntegration.name} connected!`, description: `${(data.actions_created as string[] | undefined)?.length ?? 0} AI actions enabled.` });
    } catch {
      toast({ title: "Error", description: "Unable to connect", variant: "destructive" });
    } finally {
      setSaving(false);
    }
  }

  async function handleDisconnect(integId: string, integName: string) {
    if (!projectId) return;
    setDisconnectingId(integId);
    try {
      const res = await fetch(`/api/projects/${projectId}/integrations/${integId}/disconnect`, {
        method: "DELETE", headers: authHeaders(token),
      });
      if (res.ok) {
        setConnected((prev) => { const n = { ...prev }; delete n[integId]; return n; });
        toast({ title: `${integName} disconnected` });
      } else {
        toast({ title: "Error", description: "Failed to disconnect", variant: "destructive" });
      }
    } catch {
      toast({ title: "Error", description: "Unable to disconnect", variant: "destructive" });
    } finally {
      setDisconnectingId(null);
    }
  }

  if (loading) {
    return (
      <div className="flex items-center gap-2 text-sm text-muted-foreground py-4">
        <Loader2 className="w-4 h-4 animate-spin" /> Loading integrations…
      </div>
    );
  }

  const byId = Object.fromEntries(available.map((i) => [i.id, i]));

  function IntegCard({ integ }: { integ: AvailableIntegration }) {
    const isConnected = !!connected[integ.id];
    const isDisconnecting = disconnectingId === integ.id;
    return (
      <div className="rounded-2xl border border-border bg-card p-6 flex flex-col gap-4">
        <div className="flex items-center gap-3">
          <div className="w-10 h-10 rounded-xl bg-muted flex items-center justify-center shrink-0">
            <IntegrationIcon icon={integ.icon} />
          </div>
          <div className="flex items-center gap-2 flex-wrap">
            <span className="font-semibold text-sm">{integ.name}</span>
            {isConnected ? (
              <span className="flex items-center gap-1 text-[10px] font-medium px-1.5 py-0.5 rounded-full bg-green-500/15 text-green-600 border border-green-500/20">
                <CheckCircle2 className="w-2.5 h-2.5" /> Connected
              </span>
            ) : (
              <span className="flex items-center gap-1 text-[10px] font-medium px-1.5 py-0.5 rounded-full bg-muted text-muted-foreground border border-border">
                <XCircle className="w-2.5 h-2.5" /> Not connected
              </span>
            )}
          </div>
        </div>
        <p className="text-xs text-muted-foreground leading-relaxed">{integ.description}</p>
        {integ.actions.length > 0 && (
          <div className="flex flex-wrap gap-1">
            {integ.actions.slice(0, 3).map((a) => (
              <span key={a.id} className="text-[10px] px-1.5 py-0.5 rounded bg-muted text-muted-foreground border border-border">
                {a.name}
              </span>
            ))}
            {integ.actions.length > 3 && (
              <span className="text-[10px] px-1.5 py-0.5 rounded bg-muted text-muted-foreground border border-border">
                +{integ.actions.length - 3} more
              </span>
            )}
          </div>
        )}
        <div className="flex items-center gap-2 flex-wrap mt-auto">
          {isConnected ? (
            <Button
              variant="outline" size="sm"
              onClick={() => handleDisconnect(integ.id, integ.name)}
              disabled={isDisconnecting}
              className="text-xs text-destructive hover:text-destructive border-destructive/30 hover:border-destructive/60"
            >
              {isDisconnecting ? <Loader2 className="w-3.5 h-3.5 mr-1.5 animate-spin" /> : null}
              {isDisconnecting ? "Disconnecting…" : "Disconnect"}
            </Button>
          ) : (
            <Button size="sm" onClick={() => openModal(integ)} className="text-xs">
              <ExternalLink className="w-3.5 h-3.5 mr-1.5" /> Connect {integ.name}
            </Button>
          )}
        </div>
      </div>
    );
  }

  return (
    <>
      <div className="space-y-8">
        {INTEGRATION_CATEGORIES.map((cat) => {
          const catItems = cat.ids.map((id) => byId[id]).filter(Boolean) as AvailableIntegration[];
          if (!catItems.length) return null;
          return (
            <div key={cat.label} className="space-y-3">
              <h3 className="text-xs font-semibold text-muted-foreground uppercase tracking-wide">{cat.label}</h3>
              <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-3 gap-4">
                {catItems.map((integ) => <IntegCard key={integ.id} integ={integ} />)}
              </div>
            </div>
          );
        })}
      </div>

      <Dialog open={!!modalIntegration} onOpenChange={(o) => { if (!o) setModalIntegration(null); }}>
        {modalIntegration && (
          <DialogContent className="max-w-md">
            <DialogHeader>
              <DialogTitle className="flex items-center gap-2">
                <IntegrationIcon icon={modalIntegration.icon} />
                Connect {modalIntegration.name}
              </DialogTitle>
            </DialogHeader>
            <div className="space-y-3 py-2">
              <p className="text-xs text-muted-foreground">{modalIntegration.description}</p>
              {modalIntegration.auth_fields.map((field) => (
                <div key={field.key} className="space-y-1.5">
                  <Label className="text-xs">{field.label}</Label>
                  {field.multiline || field.key === "service_account_json" ? (
                    <textarea
                      rows={4}
                      placeholder={field.placeholder ?? field.label}
                      value={formValues[field.key] ?? ""}
                      onChange={(e) => setFormValues((prev) => ({ ...prev, [field.key]: e.target.value }))}
                      className="w-full rounded-md border border-input bg-background px-3 py-2 text-xs font-mono resize-none focus:outline-none focus:ring-2 focus:ring-ring"
                    />
                  ) : (
                    <Input
                      type={field.secret ? "password" : "text"}
                      placeholder={field.placeholder ?? field.label}
                      value={formValues[field.key] ?? ""}
                      onChange={(e) => setFormValues((prev) => ({ ...prev, [field.key]: e.target.value }))}
                      className="text-xs font-mono"
                    />
                  )}
                </div>
              ))}
            </div>
            <DialogFooter>
              <Button variant="outline" size="sm" onClick={() => setModalIntegration(null)} disabled={saving}>
                Cancel
              </Button>
              <Button size="sm" onClick={handleConnect} disabled={saving}>
                {saving ? <Loader2 className="w-3.5 h-3.5 mr-1.5 animate-spin" /> : null}
                {saving ? "Connecting…" : `Connect ${modalIntegration.name}`}
              </Button>
            </DialogFooter>
          </DialogContent>
        )}
      </Dialog>
    </>
  );
}

// ── SVG logos ─────────────────────────────────────────────────────────────────

function SlackLogo() {
  return (
    <svg viewBox="0 0 24 24" className="w-6 h-6" fill="none">
      <path d="M5.042 15.165a2.528 2.528 0 0 1-2.52 2.523A2.528 2.528 0 0 1 0 15.165a2.527 2.527 0 0 1 2.522-2.52h2.52v2.52z" fill="#E01E5A"/>
      <path d="M6.313 15.165a2.527 2.527 0 0 1 2.521-2.52 2.527 2.527 0 0 1 2.521 2.52v6.313A2.528 2.528 0 0 1 8.834 24a2.528 2.528 0 0 1-2.521-2.522v-6.313z" fill="#E01E5A"/>
      <path d="M8.834 5.042a2.528 2.528 0 0 1-2.521-2.52A2.528 2.528 0 0 1 8.834 0a2.528 2.528 0 0 1 2.521 2.522v2.52H8.834z" fill="#36C5F0"/>
      <path d="M8.834 6.313a2.528 2.528 0 0 1 2.521 2.521 2.528 2.528 0 0 1-2.521 2.521H2.522A2.528 2.528 0 0 1 0 8.834a2.528 2.528 0 0 1 2.522-2.521h6.312z" fill="#36C5F0"/>
      <path d="M18.956 8.834a2.528 2.528 0 0 1 2.522-2.521A2.528 2.528 0 0 1 24 8.834a2.528 2.528 0 0 1-2.522 2.521h-2.522V8.834z" fill="#2EB67D"/>
      <path d="M17.688 8.834a2.528 2.528 0 0 1-2.523 2.521 2.527 2.527 0 0 1-2.52-2.521V2.522A2.527 2.527 0 0 1 15.165 0a2.528 2.528 0 0 1 2.523 2.522v6.312z" fill="#2EB67D"/>
      <path d="M15.165 18.956a2.528 2.528 0 0 1 2.523 2.522A2.528 2.528 0 0 1 15.165 24a2.527 2.527 0 0 1-2.52-2.522v-2.522h2.52z" fill="#ECB22E"/>
      <path d="M15.165 17.688a2.527 2.527 0 0 1-2.52-2.523 2.526 2.526 0 0 1 2.52-2.52h6.313A2.527 2.527 0 0 1 24 15.165a2.528 2.528 0 0 1-2.522 2.523h-6.313z" fill="#ECB22E"/>
    </svg>
  );
}

function WhatsAppLogo() {
  return (
    <svg viewBox="0 0 24 24" className="w-6 h-6" fill="#25D366">
      <path d="M17.472 14.382c-.297-.149-1.758-.867-2.03-.967-.273-.099-.471-.148-.67.15-.197.297-.767.966-.94 1.164-.173.199-.347.223-.644.075-.297-.15-1.255-.463-2.39-1.475-.883-.788-1.48-1.761-1.653-2.059-.173-.297-.018-.458.13-.606.134-.133.298-.347.446-.52.149-.174.198-.298.298-.497.099-.198.05-.371-.025-.52-.075-.149-.669-1.612-.916-2.207-.242-.579-.487-.5-.669-.51-.173-.008-.371-.01-.57-.01-.198 0-.52.074-.792.372-.272.297-1.04 1.016-1.04 2.479 0 1.462 1.065 2.875 1.213 3.074.149.198 2.096 3.2 5.077 4.487.709.306 1.262.489 1.694.625.712.227 1.36.195 1.871.118.571-.085 1.758-.719 2.006-1.413.248-.694.248-1.289.173-1.413-.074-.124-.272-.198-.57-.347m-5.421 7.403h-.004a9.87 9.87 0 01-5.031-1.378l-.361-.214-3.741.982.998-3.648-.235-.374a9.86 9.86 0 01-1.51-5.26c.001-5.45 4.436-9.884 9.888-9.884 2.64 0 5.122 1.03 6.988 2.898a9.825 9.825 0 012.893 6.994c-.003 5.45-4.437 9.884-9.885 9.884m8.413-18.297A11.815 11.815 0 0012.05 0C5.495 0 .16 5.335.157 11.892c0 2.096.547 4.142 1.588 5.945L.057 24l6.305-1.654a11.882 11.882 0 005.683 1.448h.005c6.554 0 11.89-5.335 11.893-11.893a11.821 11.821 0 00-3.48-8.413z"/>
    </svg>
  );
}

function DiscordLogo() {
  return (
    <svg viewBox="0 0 24 24" className="w-6 h-6" fill="#5865F2">
      <path d="M20.317 4.37a19.791 19.791 0 0 0-4.885-1.515.074.074 0 0 0-.079.037c-.21.375-.444.864-.608 1.25a18.27 18.27 0 0 0-5.487 0 12.64 12.64 0 0 0-.617-1.25.077.077 0 0 0-.079-.037A19.736 19.736 0 0 0 3.677 4.37a.07.07 0 0 0-.032.027C.533 9.046-.32 13.58.099 18.057c.001.022.015.04.036.052a19.97 19.97 0 0 0 5.993 3.03.078.078 0 0 0 .084-.028 14.09 14.09 0 0 0 1.226-1.994.076.076 0 0 0-.041-.106 13.201 13.201 0 0 1-1.872-.892.077.077 0 0 1-.008-.128 10.2 10.2 0 0 0 .372-.292.074.074 0 0 1 .077-.01c3.928 1.793 8.18 1.793 12.062 0a.074.074 0 0 1 .078.01c.12.098.246.198.373.292a.077.077 0 0 1-.006.127 12.299 12.299 0 0 1-1.873.892.077.077 0 0 0-.041.107c.36.698.772 1.362 1.225 1.993a.076.076 0 0 0 .084.028 19.839 19.839 0 0 0 6.002-3.03.077.077 0 0 0 .032-.054c.5-5.177-.838-9.674-3.549-13.66a.061.061 0 0 0-.031-.03zM8.02 15.33c-1.183 0-2.157-1.085-2.157-2.419 0-1.333.956-2.419 2.157-2.419 1.21 0 2.176 1.096 2.157 2.42 0 1.333-.956 2.418-2.157 2.418zm7.975 0c-1.183 0-2.157-1.085-2.157-2.419 0-1.333.955-2.419 2.157-2.419 1.21 0 2.176 1.096 2.157 2.42 0 1.333-.946 2.418-2.157 2.418z"/>
    </svg>
  );
}

function TelegramLogo() {
  return (
    <svg viewBox="0 0 24 24" className="w-6 h-6" fill="#26A5E4">
      <path d="M11.944 0A12 12 0 0 0 0 12a12 12 0 0 0 12 12 12 12 0 0 0 12-12A12 12 0 0 0 12 0a12 12 0 0 0-.056 0zm4.962 7.224c.1-.002.321.023.465.14a.506.506 0 0 1 .171.325c.016.093.036.306.02.472-.18 1.898-.962 6.502-1.36 8.627-.168.9-.499 1.201-.82 1.23-.696.065-1.225-.46-1.9-.902-1.056-.693-1.653-1.124-2.678-1.8-1.185-.78-.417-1.21.258-1.91.177-.184 3.247-2.977 3.307-3.23.007-.032.014-.15-.056-.212s-.174-.041-.249-.024c-.106.024-1.793 1.14-5.061 3.345-.48.33-.913.49-1.302.48-.428-.008-1.252-.241-1.865-.44-.752-.245-1.349-.374-1.297-.789.027-.216.325-.437.893-.663 3.498-1.524 5.83-2.529 6.998-3.014 3.332-1.386 4.025-1.627 4.476-1.635z"/>
    </svg>
  );
}

function EmailLogo() {
  return (
    <svg viewBox="0 0 24 24" className="w-6 h-6" fill="none" stroke="currentColor" strokeWidth="1.5">
      <rect x="2" y="4" width="20" height="16" rx="2" className="stroke-muted-foreground"/>
      <path d="m2 7 10 6 10-6" className="stroke-muted-foreground"/>
    </svg>
  );
}

// ── Coming Soon card ──────────────────────────────────────────────────────────

function ComingSoonCard({ logo, name, description }: {
  logo: React.ReactNode;
  name: string;
  description: string;
}) {
  const { toast } = useToast();
  return (
    <div className="rounded-2xl border border-border bg-card p-6 flex flex-col gap-4 opacity-75">
      <div className="flex items-center gap-3">
        <div className="w-10 h-10 rounded-xl bg-muted flex items-center justify-center shrink-0">
          {logo}
        </div>
        <div className="flex items-center gap-2">
          <span className="font-semibold text-sm">{name}</span>
          <span className="text-[10px] font-medium px-1.5 py-0.5 rounded-full bg-amber-500/15 text-amber-600 border border-amber-500/20">
            Coming Soon
          </span>
        </div>
      </div>
      <p className="text-xs text-muted-foreground leading-relaxed">{description}</p>
      <div className="flex items-center gap-2">
        <Button size="sm" disabled className="text-xs">
          Connect {name}
        </Button>
        <Button
          size="sm"
          variant="ghost"
          className="text-xs text-muted-foreground hover:text-foreground"
          onClick={() =>
            toast({
              title: "Got it!",
              description: `We'll notify you when ${name} integration is available.`,
            })
          }
        >
          Notify me
        </Button>
      </div>
    </div>
  );
}

// ── Main page ─────────────────────────────────────────────────────────────────

function IntegrationsInner() {
  const { token, projectId } = useAuth();
  const { toast } = useToast();
  const [slackRefreshKey, setSlackRefreshKey] = useState(0);

  // Handle return from Slack OAuth — refetch status so the card updates immediately
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const slack = params.get("slack");
    if (slack === "connected") {
      toast({ title: "Slack connected!", description: "Your workspace is now linked." });
      window.history.replaceState({}, "", "/app/integrations");
      setSlackRefreshKey((k) => k + 1);
    } else if (slack === "error") {
      toast({ title: "Slack connection failed", description: "Please try again.", variant: "destructive" });
      window.history.replaceState({}, "", "/app/integrations");
    }
  }, []);

  return (
    <div className="space-y-8">
      {/* Header */}
      <div>
        <h1 className="text-2xl font-bold tracking-tight">Integrations</h1>
        <p className="text-sm text-muted-foreground mt-1">
          Connect your bot to other platforms and let users ask questions anywhere.
        </p>
      </div>

      {/* Messaging Channels */}
      <div className="space-y-3">
        <h2 className="text-sm font-semibold text-muted-foreground uppercase tracking-wide">Messaging Channels</h2>
        <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-3 gap-4">
          <SlackCard token={token} projectId={projectId} refreshKey={slackRefreshKey} />
          <WhatsAppCard token={token} projectId={projectId} />
          <TelegramCard token={token} projectId={projectId} />
          <DiscordCard token={token} projectId={projectId} />
          <EmailCard token={token} projectId={projectId} />
        </div>
      </div>

      {/* Tool Integrations */}
      <div className="space-y-3">
        <div>
          <h2 className="text-sm font-semibold text-muted-foreground uppercase tracking-wide">Tool Integrations</h2>
          <p className="text-xs text-muted-foreground mt-1">
            Connect CRM, helpdesk, e-commerce, and productivity tools. The AI will use these to take actions and answer questions in real time.
          </p>
        </div>
        <ToolIntegrationsSection token={token} projectId={projectId} />
      </div>
    </div>
  );
}

export default function Integrations() {
  return (
    <ComingSoonGate flag="integrations">
      <IntegrationsInner />
    </ComingSoonGate>
  );
}
