import { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import {
  Search, Download, Mail, Phone, MessageSquare,
  ChevronLeft, ChevronRight, Tag, Globe, Loader2,
  User, Hash,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useAuth } from "@/hooks/useAuth";
import { useToast } from "@/hooks/use-toast";

// ── Types ──────────────────────────────────────────────────────────────────────

interface Contact {
  id: string;
  email: string | null;
  phone: string | null;
  name: string | null;
  tags: string[];
  channels: string[];
  conversation_count: number;
  first_seen_at: string;
  last_seen_at: string;
}

interface ContactsPage {
  items: Contact[];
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

const CHANNEL_COLORS: Record<string, string> = {
  widget:    "bg-blue-500/15 text-blue-600 border-blue-500/20",
  whatsapp:  "bg-green-500/15 text-green-600 border-green-500/20",
  slack:     "bg-purple-500/15 text-purple-600 border-purple-500/20",
  email:     "bg-amber-500/15 text-amber-600 border-amber-500/20",
  telegram:  "bg-sky-500/15 text-sky-600 border-sky-500/20",
  discord:   "bg-indigo-500/15 text-indigo-600 border-indigo-500/20",
};

function ChannelBadge({ channel }: { channel: string }) {
  const cls = CHANNEL_COLORS[channel] ?? "bg-muted text-muted-foreground border-border";
  return (
    <span className={`inline-flex items-center gap-1 text-[10px] font-medium px-1.5 py-0.5 rounded-full border ${cls}`}>
      {channel}
    </span>
  );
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

// ── Stats bar ─────────────────────────────────────────────────────────────────

function StatsBar({ token, projectId }: { token: string | null; projectId: string | null }) {
  const { data } = useQuery<ContactsPage>({
    queryKey: ["/api/contacts/stats", projectId],
    queryFn: async () => {
      const res = await fetch(
        `/api/contacts?project_id=${projectId}&limit=1`,
        { headers: authHeaders(token) }
      );
      return res.ok ? res.json() : { items: [], total: 0, page: 1, limit: 1 };
    },
    enabled: !!projectId,
  });

  const { data: activeData } = useQuery<ContactsPage>({
    queryKey: ["/api/contacts/active", projectId],
    queryFn: async () => {
      const since = new Date(Date.now() - 7 * 86400000).toISOString();
      // We approximate "active this week" by total; backend could add a filter later
      const res = await fetch(
        `/api/contacts?project_id=${projectId}&limit=1`,
        { headers: authHeaders(token) }
      );
      return res.ok ? res.json() : { items: [], total: 0, page: 1, limit: 1 };
    },
    enabled: !!projectId,
  });

  const stats = [
    { label: "Total Contacts", value: data?.total ?? "—", icon: User },
    { label: "Channels Active", value: "—", icon: Globe },
    { label: "This Week", value: "—", icon: Hash },
  ];

  return (
    <div className="grid grid-cols-3 gap-4">
      {stats.map((s) => (
        <div key={s.label} className="rounded-xl border border-border bg-card p-4 flex items-center gap-3">
          <div className="w-8 h-8 rounded-lg bg-primary/10 flex items-center justify-center">
            <s.icon className="w-4 h-4 text-primary" />
          </div>
          <div>
            <p className="text-lg font-bold leading-none">{s.label === "Total Contacts" ? (data?.total ?? "—") : "—"}</p>
            <p className="text-xs text-muted-foreground mt-0.5">{s.label}</p>
          </div>
        </div>
      ))}
    </div>
  );
}

// ── Main page ─────────────────────────────────────────────────────────────────

export default function Contacts() {
  const { token, projectId } = useAuth();
  const { toast } = useToast();
  const [search, setSearch] = useState("");
  const [channelFilter, setChannelFilter] = useState("");
  const [page, setPage] = useState(1);
  const LIMIT = 25;

  const queryKey = ["/api/contacts", projectId, search, channelFilter, page];

  const { data, isLoading } = useQuery<ContactsPage>({
    queryKey,
    queryFn: async () => {
      const params = new URLSearchParams();
      if (projectId) params.set("project_id", projectId);
      if (search) params.set("search", search);
      if (channelFilter) params.set("channel", channelFilter);
      params.set("page", String(page));
      params.set("limit", String(LIMIT));
      const res = await fetch(`/api/contacts?${params}`, { headers: authHeaders(token) });
      if (!res.ok) throw new Error("Failed to load contacts");
      return res.json();
    },
    enabled: !!projectId,
    placeholderData: (prev) => prev,
  });

  const totalPages = data ? Math.ceil(data.total / LIMIT) : 1;

  async function handleExport() {
    if (!projectId) return;
    try {
      const res = await fetch(
        `/api/contacts/export?project_id=${projectId}`,
        { headers: authHeaders(token) }
      );
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        toast({ title: "Export failed", description: (err as { detail?: string }).detail, variant: "destructive" });
        return;
      }
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "contacts.csv";
      a.click();
      URL.revokeObjectURL(url);
    } catch {
      toast({ title: "Export failed", variant: "destructive" });
    }
  }

  function handleSearch(e: React.ChangeEvent<HTMLInputElement>) {
    setSearch(e.target.value);
    setPage(1);
  }

  const channels = ["", "widget", "whatsapp", "slack", "email", "telegram", "discord"];

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">Contacts</h1>
          <p className="text-sm text-muted-foreground mt-1">
            Unified contact profiles resolved across all channels.
          </p>
        </div>
        <Button variant="outline" size="sm" onClick={handleExport} className="text-xs shrink-0">
          <Download className="w-3.5 h-3.5 mr-1.5" />
          Export CSV
        </Button>
      </div>

      {/* Stats */}
      <StatsBar token={token} projectId={projectId} />

      {/* Filters */}
      <div className="flex items-center gap-3 flex-wrap">
        <div className="relative flex-1 min-w-48">
          <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 w-3.5 h-3.5 text-muted-foreground pointer-events-none" />
          <Input
            value={search}
            onChange={handleSearch}
            placeholder="Search by name, email or phone…"
            className="pl-8 text-xs h-8"
          />
        </div>
        <select
          value={channelFilter}
          onChange={(e) => { setChannelFilter(e.target.value); setPage(1); }}
          className="h-8 rounded-md border border-input bg-background px-2.5 text-xs text-foreground focus:outline-none focus:ring-1 focus:ring-ring"
        >
          <option value="">All channels</option>
          {channels.slice(1).map((c) => (
            <option key={c} value={c}>{c.charAt(0).toUpperCase() + c.slice(1)}</option>
          ))}
        </select>
      </div>

      {/* Table */}
      <div className="rounded-xl border border-border overflow-hidden">
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-border bg-muted/40">
              <th className="text-left text-xs font-medium text-muted-foreground px-4 py-2.5">Contact</th>
              <th className="text-left text-xs font-medium text-muted-foreground px-4 py-2.5 hidden md:table-cell">Phone</th>
              <th className="text-left text-xs font-medium text-muted-foreground px-4 py-2.5 hidden sm:table-cell">Channels</th>
              <th className="text-left text-xs font-medium text-muted-foreground px-4 py-2.5 hidden lg:table-cell">Conversations</th>
              <th className="text-left text-xs font-medium text-muted-foreground px-4 py-2.5">Last seen</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {isLoading ? (
              <tr>
                <td colSpan={5} className="text-center py-12 text-muted-foreground">
                  <Loader2 className="w-5 h-5 animate-spin mx-auto mb-2" />
                  <span className="text-xs">Loading contacts…</span>
                </td>
              </tr>
            ) : !data?.items.length ? (
              <tr>
                <td colSpan={5} className="text-center py-12">
                  <User className="w-8 h-8 mx-auto mb-2 text-muted-foreground/40" />
                  <p className="text-sm font-medium text-muted-foreground">No contacts yet</p>
                  <p className="text-xs text-muted-foreground mt-1">
                    Contacts are created automatically when users interact with your bot.
                  </p>
                </td>
              </tr>
            ) : (
              data.items.map((c) => (
                <tr key={c.id} className="hover:bg-muted/30 transition-colors">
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
                        {c.tags.length > 0 && (
                          <div className="flex gap-1 mt-0.5 flex-wrap">
                            {c.tags.slice(0, 3).map((t) => (
                              <span key={t} className="text-[10px] px-1.5 py-0.5 rounded-full bg-muted text-muted-foreground border border-border">
                                {t}
                              </span>
                            ))}
                          </div>
                        )}
                      </div>
                    </div>
                  </td>
                  <td className="px-4 py-3 hidden md:table-cell">
                    <span className="text-xs text-muted-foreground flex items-center gap-1">
                      {c.phone ? (
                        <><Phone className="w-3 h-3 shrink-0" />{c.phone}</>
                      ) : (
                        <span className="text-muted-foreground/40">—</span>
                      )}
                    </span>
                  </td>
                  <td className="px-4 py-3 hidden sm:table-cell">
                    <div className="flex gap-1 flex-wrap">
                      {c.channels.length ? (
                        c.channels.map((ch) => <ChannelBadge key={ch} channel={ch} />)
                      ) : (
                        <span className="text-xs text-muted-foreground/40">—</span>
                      )}
                    </div>
                  </td>
                  <td className="px-4 py-3 hidden lg:table-cell">
                    <span className="text-xs flex items-center gap-1 text-muted-foreground">
                      <MessageSquare className="w-3 h-3" />
                      {c.conversation_count}
                    </span>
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
            {(page - 1) * LIMIT + 1}–{Math.min(page * LIMIT, data.total)} of {data.total} contacts
          </span>
          <div className="flex items-center gap-1">
            <Button
              variant="outline"
              size="icon"
              className="w-7 h-7"
              onClick={() => setPage((p) => Math.max(1, p - 1))}
              disabled={page === 1}
            >
              <ChevronLeft className="w-3.5 h-3.5" />
            </Button>
            <span className="px-2">{page} / {totalPages}</span>
            <Button
              variant="outline"
              size="icon"
              className="w-7 h-7"
              onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
              disabled={page >= totalPages}
            >
              <ChevronRight className="w-3.5 h-3.5" />
            </Button>
          </div>
        </div>
      )}
    </div>
  );
}
