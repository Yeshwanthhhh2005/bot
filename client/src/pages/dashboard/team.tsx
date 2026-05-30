import { useState } from "react";
import { motion } from "framer-motion";
import {
  UserPlus, Loader2, Copy, Check, Trash2, Shield,
  Eye, Edit2, Crown, Users, FileText, ChevronLeft, ChevronRight,
} from "lucide-react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { Button } from "@/components/ui/button";
import { useToast } from "@/hooks/use-toast";
import { useAuth } from "@/hooks/useAuth";
import { validate, teamInviteSchema } from "@/lib/validation";

// ── Types ──────────────────────────────────────────────────────────────────────

interface Member {
  id: string;
  email: string;
  role: string;
  status: string;
  accepted_at: string | null;
  created_at: string | null;
  invited_by_email: string | null;
}

interface AuditEntry {
  id: string;
  action: string;
  resource_type: string;
  resource_id: string | null;
  details: Record<string, unknown>;
  ip_address: string | null;
  user_email: string | null;
  created_at: string;
}

interface AuditLogOut {
  items: AuditEntry[];
  total: number;
  page: number;
  limit: number;
}

// ── Helpers ───────────────────────────────────────────────────────────────────

const ROLE_CONFIG: Record<string, { label: string; icon: React.ComponentType<{ className?: string }>; color: string }> = {
  owner:  { label: "Owner",  icon: Crown,  color: "text-amber-500 bg-amber-50 border-amber-200 dark:bg-amber-900/20 dark:border-amber-800" },
  admin:  { label: "Admin",  icon: Shield, color: "text-violet-600 bg-violet-50 border-violet-200 dark:bg-violet-900/20 dark:border-violet-800" },
  editor: { label: "Editor", icon: Edit2,  color: "text-blue-600 bg-blue-50 border-blue-200 dark:bg-blue-900/20 dark:border-blue-800" },
  viewer: { label: "Viewer", icon: Eye,    color: "text-slate-600 bg-slate-50 border-slate-200 dark:bg-slate-900/20 dark:border-slate-700" },
};

const STATUS_BADGE: Record<string, string> = {
  active:  "text-emerald-700 bg-emerald-50 border-emerald-200 dark:bg-emerald-900/20 dark:border-emerald-800",
  pending: "text-amber-700 bg-amber-50 border-amber-200 dark:bg-amber-900/20 dark:border-amber-800",
  revoked: "text-red-700 bg-red-50 border-red-200 dark:bg-red-900/20 dark:border-red-800",
};

function RoleBadge({ role }: { role: string }) {
  const cfg = ROLE_CONFIG[role] ?? { label: role, icon: Users, color: "text-muted-foreground bg-muted" };
  const Icon = cfg.icon;
  return (
    <span className={`inline-flex items-center gap-1 text-xs font-medium px-2 py-0.5 rounded-full border ${cfg.color}`}>
      <Icon className="w-3 h-3" />
      {cfg.label}
    </span>
  );
}

function StatusBadge({ status }: { status: string }) {
  return (
    <span className={`inline-flex items-center text-xs font-medium px-2 py-0.5 rounded-full border ${STATUS_BADGE[status] ?? "text-muted-foreground bg-muted"}`}>
      {status.charAt(0).toUpperCase() + status.slice(1)}
    </span>
  );
}

// ── Invite modal ──────────────────────────────────────────────────────────────

function InviteModal({
  projectId, token, onClose, onInvited,
}: {
  projectId: string;
  token: string;
  onClose: () => void;
  onInvited: (url: string) => void;
}) {
  const [email, setEmail] = useState("");
  const [role, setRole] = useState("editor");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const { toast } = useToast();

  const handleSubmit = async () => {
    const { success, errors } = validate(teamInviteSchema, { email: email.trim(), role });
    if (!success) {
      setError(Object.values(errors!)[0]);
      return;
    }
    setLoading(true);
    setError("");
    try {
      const res = await fetch(`/api/projects/${projectId}/team/invite`, {
        method: "POST",
        headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
        body: JSON.stringify({ email: email.trim(), role }),
      });
      const data = await res.json();
      if (!res.ok) {
        setError(data.detail || "Failed to send invite");
        return;
      }
      toast({ title: "Invite sent", description: `${email} has been invited as ${role}.` });
      onInvited(data.invite_url);
      onClose();
    } catch {
      setError("Network error. Please try again.");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 backdrop-blur-sm">
      <motion.div
        initial={{ opacity: 0, scale: 0.95 }}
        animate={{ opacity: 1, scale: 1 }}
        className="bg-card border border-border rounded-2xl shadow-2xl w-full max-w-md mx-4"
      >
        <div className="px-6 py-5 border-b border-border">
          <h2 className="text-lg font-semibold">Invite Team Member</h2>
          <p className="text-sm text-muted-foreground mt-0.5">They'll receive an invite link to join this project.</p>
        </div>
        <div className="p-6 space-y-4">
          <div>
            <label className="text-xs text-muted-foreground uppercase tracking-wide block mb-1">Email address</label>
            <input
              type="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && handleSubmit()}
              placeholder="colleague@company.com"
              className="w-full bg-background border border-input rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary/50"
            />
          </div>
          <div>
            <label className="text-xs text-muted-foreground uppercase tracking-wide block mb-1">Role</label>
            <select
              value={role}
              onChange={(e) => setRole(e.target.value)}
              className="w-full bg-background border border-input rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary/50"
            >
              <option value="admin">Admin — everything except billing & delete</option>
              <option value="editor">Editor — manage docs & config, view analytics</option>
              <option value="viewer">Viewer — view analytics & conversations only</option>
            </select>
          </div>
          {error && <p className="text-sm text-destructive">{error}</p>}
        </div>
        <div className="px-6 py-4 border-t border-border flex gap-3 justify-end">
          <Button variant="outline" onClick={onClose} className="rounded-full px-4">Cancel</Button>
          <Button onClick={handleSubmit} disabled={loading} className="rounded-full px-5 gap-2">
            {loading ? <Loader2 className="w-4 h-4 animate-spin" /> : <UserPlus className="w-4 h-4" />}
            {loading ? "Sending…" : "Send Invite"}
          </Button>
        </div>
      </motion.div>
    </div>
  );
}

// ── Audit log tab ─────────────────────────────────────────────────────────────

function AuditLogTab({ projectId, token }: { projectId: string; token: string }) {
  const [page, setPage] = useState(1);
  const limit = 20;

  const { data, isLoading } = useQuery<AuditLogOut>({
    queryKey: ["audit-log", projectId, page],
    queryFn: async () => {
      const res = await fetch(
        `/api/projects/${projectId}/audit-log?page=${page}&limit=${limit}`,
        { headers: { Authorization: `Bearer ${token}` } },
      );
      if (!res.ok) throw new Error("Failed to load audit log");
      return res.json();
    },
    enabled: !!projectId && !!token,
  });

  const totalPages = Math.ceil((data?.total ?? 0) / limit);

  if (isLoading) {
    return (
      <div className="flex items-center gap-2 text-muted-foreground py-8">
        <Loader2 className="w-5 h-5 animate-spin" />
        <span>Loading audit log…</span>
      </div>
    );
  }

  if (!data || data.items.length === 0) {
    return (
      <div className="text-center py-12 text-muted-foreground">
        <FileText className="w-10 h-10 mx-auto mb-3 opacity-30" />
        <p className="text-sm">No audit log entries yet.</p>
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <div className="text-xs text-muted-foreground">{data.total} total entries</div>
      <div className="rounded-xl border border-border overflow-hidden">
        <table className="w-full text-sm">
          <thead>
            <tr className="bg-muted/40 text-left">
              <th className="px-4 py-3 text-xs font-medium text-muted-foreground">Action</th>
              <th className="px-4 py-3 text-xs font-medium text-muted-foreground">User</th>
              <th className="px-4 py-3 text-xs font-medium text-muted-foreground hidden md:table-cell">Details</th>
              <th className="px-4 py-3 text-xs font-medium text-muted-foreground">When</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {data.items.map((entry) => (
              <tr key={entry.id} className="hover:bg-muted/20 transition-colors">
                <td className="px-4 py-3 font-mono text-xs">{entry.action}</td>
                <td className="px-4 py-3 text-muted-foreground text-xs">{entry.user_email ?? "—"}</td>
                <td className="px-4 py-3 text-muted-foreground text-xs hidden md:table-cell">
                  {Object.keys(entry.details).length > 0
                    ? Object.entries(entry.details)
                        .slice(0, 3)
                        .map(([k, v]) => `${k}: ${String(v)}`)
                        .join(", ")
                    : "—"}
                </td>
                <td className="px-4 py-3 text-muted-foreground text-xs whitespace-nowrap">
                  {new Date(entry.created_at).toLocaleString()}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {totalPages > 1 && (
        <div className="flex items-center justify-between text-sm text-muted-foreground">
          <span>Page {page} of {totalPages}</span>
          <div className="flex gap-2">
            <Button size="sm" variant="outline" onClick={() => setPage((p) => p - 1)} disabled={page <= 1} className="rounded-full px-3">
              <ChevronLeft className="w-4 h-4" />
            </Button>
            <Button size="sm" variant="outline" onClick={() => setPage((p) => p + 1)} disabled={page >= totalPages} className="rounded-full px-3">
              <ChevronRight className="w-4 h-4" />
            </Button>
          </div>
        </div>
      )}
    </div>
  );
}

// ── Main component ─────────────────────────────────────────────────────────────

export default function Team() {
  const { projectId, token } = useAuth();
  const pid = projectId ?? "";
  const tk = token ?? "";
  const [tab, setTab] = useState<"members" | "audit">("members");
  const [showInvite, setShowInvite] = useState(false);
  const [lastInviteUrl, setLastInviteUrl] = useState<string | null>(null);
  const [copiedInvite, setCopiedInvite] = useState(false);
  const [roleChanging, setRoleChanging] = useState<string | null>(null);
  const [removing, setRemoving] = useState<string | null>(null);
  const { toast } = useToast();
  const queryClient = useQueryClient();

  const { data: members, isLoading } = useQuery<Member[]>({
    queryKey: ["team", pid],
    queryFn: async () => {
      const res = await fetch(`/api/projects/${pid}/team`, {
        headers: { Authorization: `Bearer ${tk}` },
      });
      if (!res.ok) throw new Error("Failed to load team");
      return res.json();
    },
    enabled: !!pid && !!tk,
  });

  const changeRole = async (memberId: string, newRole: string) => {
    setRoleChanging(memberId);
    try {
      const res = await fetch(`/api/projects/${pid}/team/${memberId}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json", Authorization: `Bearer ${tk}` },
        body: JSON.stringify({ role: newRole }),
      });
      if (!res.ok) {
        const data = await res.json();
        toast({ title: "Error", description: data.detail || "Failed to change role", variant: "destructive" });
        return;
      }
      await queryClient.invalidateQueries({ queryKey: ["team", pid] });
      toast({ title: "Role updated", description: `Role changed to ${newRole}.` });
    } catch {
      toast({ title: "Error", description: "Network error", variant: "destructive" });
    } finally {
      setRoleChanging(null);
    }
  };

  const removeMember = useMutation({
    mutationFn: async (memberId: string) => {
      setRemoving(memberId);
      const res = await fetch(`/api/projects/${pid}/team/${memberId}`, {
        method: "DELETE",
        headers: { Authorization: `Bearer ${tk}` },
      });
      if (!res.ok) {
        const data = await res.json();
        throw new Error(data.detail || "Failed to remove member");
      }
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["team", pid] });
      toast({ title: "Member removed" });
    },
    onError: (err: Error) => {
      toast({ title: "Error", description: err.message, variant: "destructive" });
    },
    onSettled: () => setRemoving(null),
  });

  const copyInviteLink = async (url: string) => {
    const full = `${window.location.origin}${url}`;
    await navigator.clipboard.writeText(full).catch(() => {});
    setCopiedInvite(true);
    setTimeout(() => setCopiedInvite(false), 2000);
  };

  return (
    <motion.div initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} className="max-w-4xl space-y-6">

      {/* Header — stacks on mobile so the Invite Member button doesn't
          collide with the title block. */}
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-2xl sm:text-3xl font-semibold tracking-tight">Team</h1>
          <p className="text-sm sm:text-base text-muted-foreground mt-1.5">
            Invite collaborators and manage their access to this project.
          </p>
        </div>
        <Button onClick={() => setShowInvite(true)} className="rounded-full gap-2 px-5 w-full sm:w-auto">
          <UserPlus className="w-4 h-4" />
          Invite Member
        </Button>
      </div>

      {/* Last invite link */}
      {lastInviteUrl && (
        <div className="flex items-center gap-3 p-4 rounded-xl border border-primary/30 bg-primary/5">
          <div className="flex-1 min-w-0">
            <p className="text-xs text-muted-foreground mb-0.5">Last invite link</p>
            <p className="text-sm font-mono truncate">{window.location.origin}{lastInviteUrl}</p>
          </div>
          <Button
            size="sm"
            variant="outline"
            onClick={() => copyInviteLink(lastInviteUrl)}
            className="rounded-full px-3 gap-1.5 flex-shrink-0"
          >
            {copiedInvite ? <Check className="w-3.5 h-3.5 text-emerald-500" /> : <Copy className="w-3.5 h-3.5" />}
            {copiedInvite ? "Copied!" : "Copy"}
          </Button>
        </div>
      )}

      {/* Tabs */}
      <div className="flex gap-1 border-b border-border">
        {(["members", "audit"] as const).map((t) => (
          <button
            key={t}
            onClick={() => setTab(t)}
            className={`px-4 py-2 text-sm font-medium transition-colors border-b-2 -mb-px ${
              tab === t
                ? "border-primary text-primary"
                : "border-transparent text-muted-foreground hover:text-foreground"
            }`}
          >
            {t === "members" ? "Members" : "Audit Log"}
          </button>
        ))}
      </div>

      {/* Members tab */}
      {tab === "members" && (
        <>
          {isLoading ? (
            <div className="flex items-center gap-2 text-muted-foreground py-8">
              <Loader2 className="w-5 h-5 animate-spin" />
              <span>Loading team…</span>
            </div>
          ) : !members || members.length === 0 ? (
            <div className="text-center py-12 text-muted-foreground">
              <Users className="w-10 h-10 mx-auto mb-3 opacity-30" />
              <p className="text-sm">No team members yet. Invite someone to collaborate.</p>
            </div>
          ) : (
            <div className="glass-card rounded-2xl border-border overflow-hidden">
              <table className="w-full text-sm">
                <thead>
                  <tr className="bg-muted/40 text-left">
                    <th className="px-5 py-3 text-xs font-medium text-muted-foreground">Member</th>
                    <th className="px-5 py-3 text-xs font-medium text-muted-foreground">Role</th>
                    <th className="px-5 py-3 text-xs font-medium text-muted-foreground hidden sm:table-cell">Status</th>
                    <th className="px-5 py-3 text-xs font-medium text-muted-foreground hidden md:table-cell">Joined</th>
                    <th className="px-5 py-3 text-xs font-medium text-muted-foreground text-right">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {members.map((m) => (
                    <tr key={m.id} className="hover:bg-muted/20 transition-colors">
                      <td className="px-5 py-4">
                        <p className="font-medium">{m.email}</p>
                        {m.invited_by_email && (
                          <p className="text-xs text-muted-foreground mt-0.5">Invited by {m.invited_by_email}</p>
                        )}
                      </td>
                      <td className="px-5 py-4">
                        {m.role === "owner" ? (
                          <RoleBadge role="owner" />
                        ) : (
                          <select
                            value={m.role}
                            disabled={roleChanging === m.id || m.status === "revoked"}
                            onChange={(e) => changeRole(m.id, e.target.value)}
                            className="text-xs bg-background border border-input rounded-lg px-2 py-1 focus:outline-none focus:ring-1 focus:ring-primary/50 disabled:opacity-50"
                          >
                            <option value="admin">Admin</option>
                            <option value="editor">Editor</option>
                            <option value="viewer">Viewer</option>
                          </select>
                        )}
                      </td>
                      <td className="px-5 py-4 hidden sm:table-cell">
                        <StatusBadge status={m.status} />
                      </td>
                      <td className="px-5 py-4 text-muted-foreground text-xs hidden md:table-cell">
                        {m.accepted_at
                          ? new Date(m.accepted_at).toLocaleDateString()
                          : m.created_at
                          ? new Date(m.created_at).toLocaleDateString()
                          : "—"}
                      </td>
                      <td className="px-5 py-4 text-right">
                        {m.role !== "owner" && m.status !== "revoked" && (
                          <Button
                            size="sm"
                            variant="ghost"
                            disabled={removing === m.id}
                            onClick={() => removeMember.mutate(m.id)}
                            className="rounded-full px-2.5 text-muted-foreground hover:text-destructive"
                          >
                            {removing === m.id
                              ? <Loader2 className="w-3.5 h-3.5 animate-spin" />
                              : <Trash2 className="w-3.5 h-3.5" />}
                          </Button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}

      {/* Audit log tab */}
      {tab === "audit" && <AuditLogTab projectId={pid} token={tk} />}

      {/* Invite modal */}
      {showInvite && (
        <InviteModal
          projectId={pid}
          token={tk}
          onClose={() => setShowInvite(false)}
          onInvited={(url) => setLastInviteUrl(url)}
        />
      )}
    </motion.div>
  );
}
