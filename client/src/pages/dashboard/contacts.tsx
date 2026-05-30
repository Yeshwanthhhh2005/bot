import { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import {
  Search, Download, Mail, Phone, MessageSquare,
  ChevronLeft, ChevronRight, Globe, Loader2,
  User, Hash, X, Edit2, Check,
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

interface ContactStats {
  total: number;
  this_week: number;
  channels_active: number;
}

interface SessionSummary {
  id: string;
  source: string;
  created_at: string;
  updated_at: string;
  message_count: number;
}

interface ContactDetailData extends Contact {
  recent_sessions: SessionSummary[];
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
  // Single backend call returns all three stats — replaces two limit=1 list
  // queries that just read `total` for the same numbers.
  const { data } = useQuery<ContactStats>({
    queryKey: ["/api/contacts/stats", projectId],
    queryFn: async () => {
      const res = await fetch(
        `/api/contacts/stats?project_id=${projectId}`,
        { headers: authHeaders(token) }
      );
      return res.ok ? res.json() : { total: 0, this_week: 0, channels_active: 0 };
    },
    enabled: !!projectId,
  });

  const stats = [
    { label: "Total Contacts", value: data?.total ?? "—", icon: User },
    { label: "Channels Active", value: data?.channels_active ?? "—", icon: Globe },
    { label: "This Week", value: data?.this_week ?? "—", icon: Hash },
  ];

  return (
    <div className="grid grid-cols-3 gap-4">
      {stats.map((s) => (
        <div key={s.label} className="rounded-xl border border-border bg-card p-4 flex items-center gap-3">
          <div className="w-8 h-8 rounded-lg bg-primary/10 flex items-center justify-center">
            <s.icon className="w-4 h-4 text-primary" />
          </div>
          <div>
            <p className="text-lg font-bold leading-none">{s.value}</p>
            <p className="text-xs text-muted-foreground mt-0.5">{s.label}</p>
          </div>
        </div>
      ))}
    </div>
  );
}

// ── Detail panel ──────────────────────────────────────────────────────────────

function ContactDetail({
  contactId,
  projectId,
  token,
  onClose,
}: {
  contactId: string;
  projectId: string;
  token: string | null;
  onClose: () => void;
}) {
  const queryClient = useQueryClient();
  const { toast } = useToast();
  const [editing, setEditing] = useState(false);
  const [draftName, setDraftName] = useState("");
  const [draftTags, setDraftTags] = useState("");

  const { data, isLoading } = useQuery<ContactDetailData>({
    queryKey: ["/api/contacts/detail", projectId, contactId],
    queryFn: async () => {
      const res = await fetch(
        `/api/contacts/${contactId}?project_id=${projectId}`,
        { headers: authHeaders(token) }
      );
      if (!res.ok) throw new Error("Failed to load contact");
      return res.json();
    },
  });

  const updateMutation = useMutation({
    mutationFn: async (patch: { name?: string; tags?: string[] }) => {
      const res = await fetch(
        `/api/contacts/${contactId}?project_id=${projectId}`,
        {
          method: "PUT",
          headers: { ...authHeaders(token), "Content-Type": "application/json" },
          body: JSON.stringify(patch),
        }
      );
      if (!res.ok) throw new Error(await res.text());
      return res.json();
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["/api/contacts/detail", projectId, contactId] });
      queryClient.invalidateQueries({ queryKey: ["/api/contacts", projectId] });
      setEditing(false);
      toast({ title: "Contact updated" });
    },
    onError: () => toast({ title: "Update failed", variant: "destructive" }),
  });

  function startEdit() {
    setDraftName(data?.name ?? "");
    setDraftTags((data?.tags ?? []).join(", "));
    setEditing(true);
  }

  function saveEdit() {
    const tags = draftTags
      .split(",")
      .map((t) => t.trim())
      .filter(Boolean);
    updateMutation.mutate({ name: draftName.trim() || undefined, tags });
  }

  return (
    <div className="flex flex-col h-full overflow-hidden">
      <div className="flex items-center gap-2 px-4 py-3 border-b border-border shrink-0">
        <Button variant="ghost" size="icon" className="w-7 h-7" onClick={onClose}>
          <X className="w-3.5 h-3.5" />
        </Button>
        {data ? (
          <div className="flex items-center gap-2 min-w-0 flex-1">
            <Avatar name={data.name} email={data.email} />
            <div className="min-w-0 flex-1">
              <p className="text-sm font-medium truncate">{data.name || "Unknown"}</p>
              <p className="text-xs text-muted-foreground truncate">{data.email || data.phone || "—"}</p>
            </div>
            {!editing && (
              <Button variant="ghost" size="sm" className="h-7 px-2 text-xs" onClick={startEdit}>
                <Edit2 className="w-3 h-3 mr-1" />Edit
              </Button>
            )}
          </div>
        ) : (
          <div className="h-8 w-40 rounded-md bg-muted animate-pulse" />
        )}
      </div>

      <div className="flex-1 overflow-y-auto p-4 space-y-5">
        {isLoading ? (
          <div className="space-y-3">
            {[...Array(3)].map((_, i) => (
              <div key={i} className="h-12 rounded-lg bg-muted animate-pulse" />
            ))}
          </div>
        ) : data ? (
          <>
            {editing ? (
              <section className="space-y-2">
                <p className="text-xs font-semibold text-muted-foreground uppercase tracking-wide">Edit</p>
                <Input
                  placeholder="Name"
                  value={draftName}
                  onChange={(e) => setDraftName(e.target.value)}
                  className="text-xs h-8"
                />
                <Input
                  placeholder="Tags (comma-separated)"
                  value={draftTags}
                  onChange={(e) => setDraftTags(e.target.value)}
                  className="text-xs h-8"
                />
                <div className="flex gap-2">
                  <Button
                    size="sm"
                    className="text-xs h-7"
                    onClick={saveEdit}
                    disabled={updateMutation.isPending}
                  >
                    {updateMutation.isPending
                      ? <Loader2 className="w-3 h-3 animate-spin" />
                      : <><Check className="w-3 h-3 mr-1" />Save</>}
                  </Button>
                  <Button
                    size="sm"
                    variant="ghost"
                    className="text-xs h-7"
                    onClick={() => setEditing(false)}
                  >
                    Cancel
                  </Button>
                </div>
              </section>
            ) : (
              <section>
                <p className="text-xs font-semibold text-muted-foreground uppercase tracking-wide mb-2">Profile</p>
                <div className="rounded-lg border border-border divide-y divide-border text-xs">
                  {[
                    ["Email", data.email],
                    ["Phone", data.phone],
                    ["First seen", relativeTime(data.first_seen_at)],
                    ["Last seen", relativeTime(data.last_seen_at)],
                    ["Conversations", String(data.conversation_count)],
                  ].map(([label, value]) =>
                    value ? (
                      <div key={label as string} className="flex items-center justify-between px-3 py-2 gap-2">
                        <span className="text-muted-foreground">{label as string}</span>
                        <span className="font-medium truncate max-w-[60%] text-right">{value as string}</span>
                      </div>
                    ) : null
                  )}
                </div>
              </section>
            )}

            <section>
              <p className="text-xs font-semibold text-muted-foreground uppercase tracking-wide mb-2">
                Tags ({data.tags.length})
              </p>
              {data.tags.length === 0 ? (
                <p className="text-xs text-muted-foreground italic">No tags. Click Edit to add some.</p>
              ) : (
                <div className="flex flex-wrap gap-1">
                  {data.tags.map((t) => (
                    <span key={t} className="text-[10px] px-1.5 py-0.5 rounded-full bg-muted text-muted-foreground border border-border">
                      {t}
                    </span>
                  ))}
                </div>
              )}
            </section>

            <section>
              <p className="text-xs font-semibold text-muted-foreground uppercase tracking-wide mb-2">Channels</p>
              {data.channels.length === 0 ? (
                <p className="text-xs text-muted-foreground italic">No channels yet.</p>
              ) : (
                <div className="flex flex-wrap gap-1">
                  {data.channels.map((ch) => <ChannelBadge key={ch} channel={ch} />)}
                </div>
              )}
            </section>

            <section>
              <p className="text-xs font-semibold text-muted-foreground uppercase tracking-wide mb-2 flex items-center gap-1">
                <MessageSquare className="w-3 h-3" />
                Recent conversations ({data.recent_sessions.length})
              </p>
              {data.recent_sessions.length === 0 ? (
                <p className="text-xs text-muted-foreground italic">No conversations yet.</p>
              ) : (
                <div className="rounded-lg border border-border divide-y divide-border">
                  {data.recent_sessions.map((s) => (
                    <a
                      key={s.id}
                      href={`/app/conversations?session=${s.id}`}
                      className="flex items-center justify-between px-3 py-2 hover:bg-muted/30 transition-colors"
                    >
                      <div className="min-w-0">
                        <p className="text-xs font-medium">{relativeTime(s.created_at)}</p>
                        <p className="text-[11px] text-muted-foreground">
                          {s.source} · {s.message_count} messages
                        </p>
                      </div>
                    </a>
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

export default function Contacts() {
  const { token, projectId } = useAuth();
  const { toast } = useToast();
  const [search, setSearch] = useState("");
  const [channelFilter, setChannelFilter] = useState("");
  const [page, setPage] = useState(1);
  const [selectedId, setSelectedId] = useState<string | null>(null);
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
    <div className="flex h-full gap-0">
      <div className={`flex flex-col min-w-0 flex-1 space-y-6 ${selectedId ? "hidden lg:flex" : ""}`}>
      {/* Header — matches the dashboard standard (title text-2xl→3xl,
          description text-sm→base mt-1.5, action as rounded-full pill). */}
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between sm:gap-4">
        <div>
          <h1 className="text-2xl sm:text-3xl font-semibold tracking-tight">Contacts</h1>
          <p className="text-sm sm:text-base text-muted-foreground mt-1.5">
            Unified contact profiles resolved across all channels.
          </p>
        </div>
        <Button variant="outline" onClick={handleExport} className="rounded-full gap-2 px-5 shrink-0 w-full sm:w-auto">
          <Download className="w-4 h-4" />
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

      {/* Right: detail panel */}
      {selectedId && projectId && (
        <div className="w-full lg:w-96 lg:ml-5 lg:border-l lg:border-border lg:pl-5 shrink-0 flex flex-col">
          <ContactDetail
            contactId={selectedId}
            projectId={projectId}
            token={token}
            onClose={() => setSelectedId(null)}
          />
        </div>
      )}
    </div>
  );
}
