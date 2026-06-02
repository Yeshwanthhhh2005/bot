import { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import {
  Search, User, Mail, Phone, Hash, Brain, MessageSquare,
  ChevronLeft, ChevronRight, Loader2, Trash2, RefreshCw,
  Eye, EyeOff, Copy, Check, ExternalLink, Key, X,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useAuth } from "@/hooks/useAuth";
import { useToast } from "@/hooks/use-toast";

// ── Types ──────────────────────────────────────────────────────────────────────

interface CustomerSummary {
  id: string;
  external_id: string | null;
  email: string | null;
  name: string | null;
  phone: string | null;
  metadata: Record<string, unknown>;
  created_at: string;
  last_seen_at: string;
  memory_count: number;
  session_count: number;
}

interface MemoryEntry {
  id: string;
  key: string;
  value: unknown;
  source: "tool_call" | "manual" | "summary";
  created_at: string;
}

interface Session {
  id: string;
  created_at: string;
  updated_at: string | null;
  msg_count: number;
}

interface CustomerDetail extends CustomerSummary {
  memory: MemoryEntry[];
  sessions: Session[];
}

interface CustomersPage {
  items: CustomerSummary[];
  total: number;
  page: number;
  limit: number;
}

// ── Helpers ────────────────────────────────────────────────────────────────────

function authHeaders(token: string | null) {
  return token ? { Authorization: `Bearer ${token}` } : {};
}

function relativeTime(iso: string) {
  const diff = Date.now() - new Date(iso).getTime();
  const mins = Math.floor(diff / 60000);
  if (mins < 1) return "just now";
  if (mins < 60) return `${mins}m ago`;
  const hrs = Math.floor(mins / 60);
  if (hrs < 24) return `${hrs}h ago`;
  const days = Math.floor(hrs / 24);
  if (days < 30) return `${days}d ago`;
  return new Date(iso).toLocaleDateString();
}

function Avatar({ name, email }: { name?: string | null; email?: string | null }) {
  const initials = name
    ? name.split(" ").map((w) => w[0]).join("").slice(0, 2).toUpperCase()
    : email
    ? email[0].toUpperCase()
    : "?";
  return (
    <div className="w-8 h-8 rounded-full bg-primary/10 text-primary flex items-center justify-center text-xs font-semibold shrink-0">
      {initials}
    </div>
  );
}

function SourceBadge({ source }: { source: string }) {
  const map: Record<string, string> = {
    tool_call: "bg-blue-500/10 text-blue-600 border-blue-500/20",
    manual:    "bg-muted text-muted-foreground border-border",
    summary:   "bg-purple-500/10 text-purple-600 border-purple-500/20",
  };
  return (
    <span className={`text-[10px] px-1.5 py-0.5 rounded-full border font-medium ${map[source] ?? map.manual}`}>
      {source}
    </span>
  );
}

function formatValue(v: unknown): string {
  if (v === null || v === undefined) return "—";
  if (typeof v === "string") return v;
  return JSON.stringify(v);
}

// ── Identity Secret Panel ─────────────────────────────────────────────────────

function IdentitySecretPanel({
  token,
  projectId,
}: {
  token: string | null;
  projectId: string | null;
}) {
  const { toast } = useToast();
  const queryClient = useQueryClient();
  const [revealed, setRevealed] = useState(false);
  const [copied, setCopied] = useState(false);

  const { data, isLoading } = useQuery<{ identity_secret: string | null }>({
    queryKey: ["/api/projects/identity-secret", projectId],
    queryFn: async () => {
      const res = await fetch(
        `/api/projects/${projectId}/identity-secret`,
        { headers: authHeaders(token) }
      );
      return res.ok ? res.json() : { identity_secret: null };
    },
    enabled: !!projectId,
  });

  const rotateMutation = useMutation({
    mutationFn: async () => {
      const res = await fetch(
        `/api/projects/${projectId}/identity-secret/rotate`,
        { method: "POST", headers: authHeaders(token) }
      );
      if (!res.ok) throw new Error("Failed to rotate");
      return res.json() as Promise<{ identity_secret: string }>;
    },
    onSuccess: (d) => {
      queryClient.setQueryData(["/api/projects/identity-secret", projectId], d);
      toast({ title: "Identity secret rotated" });
    },
    onError: () => toast({ title: "Rotation failed", variant: "destructive" }),
  });

  const secret = data?.identity_secret ?? null;

  async function handleCopy() {
    if (!secret) return;
    await navigator.clipboard.writeText(secret).catch(() => {});
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  }

  return (
    <div className="rounded-xl border border-border bg-card p-4 space-y-3">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2">
          <Key className="w-4 h-4 text-muted-foreground" />
          <p className="text-sm font-medium">Identity Secret</p>
        </div>
        <Button
          variant="outline"
          size="sm"
          className="text-xs h-7"
          onClick={() => rotateMutation.mutate()}
          disabled={rotateMutation.isPending}
        >
          <RefreshCw className={`w-3 h-3 mr-1 ${rotateMutation.isPending ? "animate-spin" : ""}`} />
          {secret ? "Rotate" : "Generate"}
        </Button>
      </div>

      {isLoading ? (
        <div className="h-8 w-full rounded-md bg-muted animate-pulse" />
      ) : secret ? (
        <div className="flex items-center gap-2">
          <code className="flex-1 text-xs font-mono bg-muted rounded-md px-3 py-2 overflow-hidden truncate">
            {revealed ? secret : "•".repeat(Math.min(secret.length, 40))}
          </code>
          <Button variant="ghost" size="icon" className="w-7 h-7 shrink-0" onClick={() => setRevealed(!revealed)}>
            {revealed ? <EyeOff className="w-3.5 h-3.5" /> : <Eye className="w-3.5 h-3.5" />}
          </Button>
          <Button variant="ghost" size="icon" className="w-7 h-7 shrink-0" onClick={handleCopy}>
            {copied ? <Check className="w-3.5 h-3.5 text-green-500" /> : <Copy className="w-3.5 h-3.5" />}
          </Button>
        </div>
      ) : (
        <p className="text-xs text-muted-foreground">
          No secret set. Click Generate to create one, then sign identity tokens with HMAC-SHA256.
        </p>
      )}

      <p className="text-[11px] text-muted-foreground">
        Sign customer JWTs with this secret and pass them via{" "}
        <code className="font-mono text-[10px] bg-muted px-1 rounded">BotPlexus.identify(&#123; signed_jwt: "..." &#125;)</code>
      </p>
    </div>
  );
}

// ── Customer detail panel ─────────────────────────────────────────────────────

function CustomerDetail({
  customerId,
  projectId,
  token,
  onClose,
}: {
  customerId: string;
  projectId: string;
  token: string | null;
  onClose: () => void;
}) {
  const { toast } = useToast();
  const queryClient = useQueryClient();

  const { data, isLoading } = useQuery<CustomerDetail>({
    queryKey: ["/api/projects/customers/detail", projectId, customerId],
    queryFn: async () => {
      const res = await fetch(
        `/api/projects/${projectId}/customers/${customerId}`,
        { headers: authHeaders(token) }
      );
      if (!res.ok) throw new Error("Failed to load customer");
      return res.json();
    },
  });

  const deleteMem = useMutation({
    mutationFn: async (key: string) => {
      const encoded = encodeURIComponent(key);
      const res = await fetch(
        `/api/projects/${projectId}/customers/${customerId}/memory/${encoded}`,
        { method: "DELETE", headers: authHeaders(token) }
      );
      if (!res.ok && res.status !== 204) throw new Error("Delete failed");
    },
    onSuccess: () => {
      queryClient.invalidateQueries({
        queryKey: ["/api/projects/customers/detail", projectId, customerId],
      });
      queryClient.invalidateQueries({ queryKey: ["/api/projects/customers", projectId] });
    },
    onError: () => toast({ title: "Failed to delete memory", variant: "destructive" }),
  });

  return (
    <div className="flex flex-col h-full overflow-hidden">
      {/* Header */}
      <div className="flex items-center gap-2 px-4 py-3 border-b border-border shrink-0">
        <Button variant="ghost" size="icon" className="w-7 h-7" onClick={onClose}>
          <X className="w-3.5 h-3.5" />
        </Button>
        {data ? (
          <div className="flex items-center gap-2 min-w-0">
            <Avatar name={data.name} email={data.email} />
            <div className="min-w-0">
              <p className="text-sm font-medium truncate">{data.name || "Unknown"}</p>
              <p className="text-xs text-muted-foreground truncate">{data.email || data.external_id || "—"}</p>
            </div>
          </div>
        ) : (
          <div className="h-8 w-40 rounded-md bg-muted animate-pulse" />
        )}
      </div>

      <div className="flex-1 overflow-y-auto p-4 space-y-5">
        {isLoading ? (
          <div className="space-y-3">
            {[...Array(4)].map((_, i) => (
              <div key={i} className="h-12 rounded-lg bg-muted animate-pulse" />
            ))}
          </div>
        ) : data ? (
          <>
            {/* Profile */}
            <section>
              <p className="text-xs font-semibold text-muted-foreground uppercase tracking-wide mb-2">Profile</p>
              <div className="rounded-lg border border-border divide-y divide-border text-xs">
                {[
                  ["Email", data.email, <Mail className="w-3 h-3" />],
                  ["Phone", data.phone, <Phone className="w-3 h-3" />],
                  ["External ID", data.external_id, <Hash className="w-3 h-3" />],
                  ["First seen", relativeTime(data.created_at), null],
                  ["Last seen", relativeTime(data.last_seen_at), null],
                ].map(([label, value, icon]) =>
                  value ? (
                    <div key={label as string} className="flex items-center justify-between px-3 py-2 gap-2">
                      <span className="text-muted-foreground flex items-center gap-1">
                        {icon as React.ReactNode}{label as string}
                      </span>
                      <span className="font-medium truncate max-w-[60%] text-right">{value as string}</span>
                    </div>
                  ) : null
                )}
                {Object.entries(data.metadata).map(([k, v]) => (
                  <div key={k} className="flex items-center justify-between px-3 py-2 gap-2">
                    <span className="text-muted-foreground">{k}</span>
                    <span className="font-medium truncate max-w-[60%] text-right">{formatValue(v)}</span>
                  </div>
                ))}
              </div>
            </section>

            {/* Memory */}
            <section>
              <div className="flex items-center justify-between mb-2">
                <p className="text-xs font-semibold text-muted-foreground uppercase tracking-wide flex items-center gap-1">
                  <Brain className="w-3 h-3" />
                  Memory ({data.memory.length})
                </p>
              </div>
              {data.memory.length === 0 ? (
                <p className="text-xs text-muted-foreground italic">
                  No memories yet. The agent stores facts here using the remember() tool.
                </p>
              ) : (
                <div className="rounded-lg border border-border divide-y divide-border">
                  {data.memory.map((m) => (
                    <div key={m.id} className="flex items-start gap-2 px-3 py-2">
                      <div className="flex-1 min-w-0">
                        <div className="flex items-center gap-1.5 flex-wrap">
                          <span className="text-xs font-medium font-mono">{m.key}</span>
                          <SourceBadge source={m.source} />
                        </div>
                        <p className="text-xs text-muted-foreground mt-0.5 break-all">{formatValue(m.value)}</p>
                      </div>
                      <Button
                        variant="ghost"
                        size="icon"
                        className="w-6 h-6 shrink-0 text-muted-foreground hover:text-destructive"
                        onClick={() => deleteMem.mutate(m.key)}
                        disabled={deleteMem.isPending}
                      >
                        <Trash2 className="w-3 h-3" />
                      </Button>
                    </div>
                  ))}
                </div>
              )}
            </section>

            {/* Sessions */}
            <section>
              <p className="text-xs font-semibold text-muted-foreground uppercase tracking-wide mb-2 flex items-center gap-1">
                <MessageSquare className="w-3 h-3" />
                Conversations ({data.sessions.length})
              </p>
              {data.sessions.length === 0 ? (
                <p className="text-xs text-muted-foreground italic">No conversations yet.</p>
              ) : (
                <div className="rounded-lg border border-border divide-y divide-border">
                  {data.sessions.map((s) => (
                    <div key={s.id} className="flex items-center justify-between px-3 py-2">
                      <div>
                        <p className="text-xs font-medium">{new Date(s.created_at).toLocaleDateString()}</p>
                        <p className="text-[11px] text-muted-foreground">{s.msg_count} messages</p>
                      </div>
                      <a
                        href={`/app/conversations?session=${s.id}`}
                        className="text-[11px] text-primary flex items-center gap-0.5 hover:underline"
                      >
                        View <ExternalLink className="w-2.5 h-2.5" />
                      </a>
                    </div>
                  ))}
                </div>
              )}
            </section>
          </>
        ) : null}
      </div>
    </div>
  );
}

// ── Main page ─────────────────────────────────────────────────────────────────

export default function Customers() {
  const { token, projectId } = useAuth();
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const LIMIT = 25;

  const queryKey = ["/api/projects/customers", projectId, search, page];

  const { data, isLoading } = useQuery<CustomersPage>({
    queryKey,
    queryFn: async () => {
      const params = new URLSearchParams();
      if (search) params.set("search", search);
      params.set("page", String(page));
      params.set("limit", String(LIMIT));
      const res = await fetch(
        `/api/projects/${projectId}/customers?${params}`,
        { headers: authHeaders(token) }
      );
      if (!res.ok) throw new Error("Failed to load customers");
      return res.json();
    },
    enabled: !!projectId,
    placeholderData: (prev) => prev,
  });

  const totalPages = data ? Math.ceil(data.total / LIMIT) : 1;

  function handleSearch(e: React.ChangeEvent<HTMLInputElement>) {
    setSearch(e.target.value);
    setPage(1);
  }

  return (
    <div className="flex h-full gap-0">
      {/* ── Left: list ── */}
      <div className={`flex flex-col min-w-0 flex-1 space-y-5 ${selectedId ? "hidden lg:flex" : ""}`}>
        {/* Header */}
        <div className="flex items-start justify-between gap-4">
          <div>
            <h1 className="text-2xl font-bold tracking-tight">Customers</h1>
            <p className="text-sm text-muted-foreground mt-1">
              Verified customer profiles with persistent memory.
            </p>
          </div>
          {data && (
            <div className="shrink-0 rounded-xl border border-border bg-card px-3 py-2 text-center">
              <p className="text-lg font-bold leading-none">{data.total}</p>
              <p className="text-[11px] text-muted-foreground mt-0.5">Total</p>
            </div>
          )}
        </div>

        {/* Identity secret */}
        {projectId && (
          <IdentitySecretPanel token={token} projectId={projectId} />
        )}

        {/* Search */}
        <div className="relative">
          <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 w-3.5 h-3.5 text-muted-foreground pointer-events-none" />
          <Input
            value={search}
            onChange={handleSearch}
            placeholder="Search by name, email or customer ID…"
            className="pl-8 text-xs h-8"
          />
        </div>

        {/* Table */}
        <div className="rounded-xl border border-border overflow-hidden">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-border bg-muted/40">
                <th className="text-left text-xs font-medium text-muted-foreground px-4 py-2.5">Customer</th>
                <th className="text-left text-xs font-medium text-muted-foreground px-4 py-2.5 hidden md:table-cell">
                  <Brain className="w-3 h-3 inline mr-1" />Memory
                </th>
                <th className="text-left text-xs font-medium text-muted-foreground px-4 py-2.5 hidden sm:table-cell">
                  <MessageSquare className="w-3 h-3 inline mr-1" />Chats
                </th>
                <th className="text-left text-xs font-medium text-muted-foreground px-4 py-2.5">Last seen</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {isLoading ? (
                <tr>
                  <td colSpan={4} className="text-center py-12 text-muted-foreground">
                    <Loader2 className="w-5 h-5 animate-spin mx-auto mb-2" />
                    <span className="text-xs">Loading customers…</span>
                  </td>
                </tr>
              ) : !data?.items.length ? (
                <tr>
                  <td colSpan={4} className="text-center py-12">
                    <User className="w-8 h-8 mx-auto mb-2 text-muted-foreground/40" />
                    <p className="text-sm font-medium text-muted-foreground">No customers yet</p>
                    <p className="text-xs text-muted-foreground mt-1 max-w-xs mx-auto">
                      Customers are created when the widget calls{" "}
                      <code className="font-mono text-[10px] bg-muted px-1 rounded">BotPlexus.identify()</code>
                    </p>
                  </td>
                </tr>
              ) : (
                data.items.map((c) => (
                  <tr
                    key={c.id}
                    className={`cursor-pointer hover:bg-muted/30 transition-colors ${
                      selectedId === c.id ? "bg-muted/50" : ""
                    }`}
                    onClick={() => setSelectedId(c.id === selectedId ? null : c.id)}
                  >
                    <td className="px-4 py-3">
                      <div className="flex items-center gap-2.5">
                        <Avatar name={c.name} email={c.email} />
                        <div className="min-w-0">
                          <p className="text-xs font-medium truncate">{c.name || "Unknown"}</p>
                          {c.email && (
                            <p className="text-[11px] text-muted-foreground flex items-center gap-1 truncate">
                              <Mail className="w-3 h-3 shrink-0" />{c.email}
                            </p>
                          )}
                          {!c.email && c.external_id && (
                            <p className="text-[11px] text-muted-foreground flex items-center gap-1 truncate">
                              <Hash className="w-3 h-3 shrink-0" />{c.external_id}
                            </p>
                          )}
                        </div>
                      </div>
                    </td>
                    <td className="px-4 py-3 hidden md:table-cell">
                      <span className="text-xs text-muted-foreground">
                        {c.memory_count > 0 ? (
                          <span className="font-medium text-foreground">{c.memory_count}</span>
                        ) : (
                          <span className="text-muted-foreground/40">0</span>
                        )}
                      </span>
                    </td>
                    <td className="px-4 py-3 hidden sm:table-cell">
                      <span className="text-xs text-muted-foreground">{c.session_count}</span>
                    </td>
                    <td className="px-4 py-3">
                      <span className="text-xs text-muted-foreground">{relativeTime(c.last_seen_at)}</span>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>

        {/* Pagination */}
        {data && data.total > LIMIT && (
          <div className="flex items-center justify-between text-xs text-muted-foreground">
            <span>
              {(page - 1) * LIMIT + 1}–{Math.min(page * LIMIT, data.total)} of {data.total}
            </span>
            <div className="flex items-center gap-1">
              <Button
                variant="outline" size="icon" className="w-7 h-7"
                onClick={() => setPage((p) => Math.max(1, p - 1))}
                disabled={page === 1}
              >
                <ChevronLeft className="w-3.5 h-3.5" />
              </Button>
              <span className="px-2">{page} / {totalPages}</span>
              <Button
                variant="outline" size="icon" className="w-7 h-7"
                onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
                disabled={page >= totalPages}
              >
                <ChevronRight className="w-3.5 h-3.5" />
              </Button>
            </div>
          </div>
        )}
      </div>

      {/* ── Right: detail panel ── */}
      {selectedId && projectId && (
        <div className="w-full lg:w-96 lg:ml-5 lg:border-l lg:border-border lg:pl-5 shrink-0 flex flex-col">
          <CustomerDetail
            customerId={selectedId}
            projectId={projectId}
            token={token}
            onClose={() => setSelectedId(null)}
          />
        </div>
      )}
    </div>
  );
}
