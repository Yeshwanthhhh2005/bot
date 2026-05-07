import { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { motion, AnimatePresence } from "framer-motion";
import {
  PhoneForwarded, CheckCircle2, XCircle, Clock, Mail,
  MessageSquare, Loader2, AlertCircle, RefreshCcw,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { useAuth } from "@/hooks/useAuth";
import { PlanGate } from "@/components/PlanGate";
import { parseApiError } from "@/lib/api-error";

const API = "/api/handoff-requests";

type HandoffStatus = "pending" | "resolved" | "dismissed";

interface HandoffRow {
  id: string;
  project_id: string | null;
  session_id: string | null;
  user_email: string | null;
  user_message: string | null;
  status: HandoffStatus;
  created_at: string;
}

function relativeTime(isoStr: string): string {
  const diff = Date.now() - new Date(isoStr).getTime();
  const m = Math.floor(diff / 60000);
  if (m < 1) return "just now";
  if (m < 60) return `${m}m ago`;
  const h = Math.floor(m / 60);
  if (h < 24) return `${h}h ago`;
  return `${Math.floor(h / 24)}d ago`;
}

function StatusBadge({ status }: { status: HandoffStatus }) {
  const map: Record<HandoffStatus, { label: string; className: string }> = {
    pending:   { label: "Pending",   className: "bg-amber-500/15 text-amber-400 border-amber-500/20" },
    resolved:  { label: "Resolved",  className: "bg-emerald-500/15 text-emerald-400 border-emerald-500/20" },
    dismissed: { label: "Dismissed", className: "bg-muted text-muted-foreground border-border" },
  };
  const { label, className } = map[status] ?? map.pending;
  return (
    <span className={`text-[11px] font-semibold px-2 py-0.5 rounded-full border ${className}`}>
      {label}
    </span>
  );
}

export default function Handoffs() {
  const queryClient = useQueryClient();
  const { projectId, token } = useAuth();
  const [statusFilter, setStatusFilter] = useState<string>("pending");

  const headers = token ? { Authorization: `Bearer ${token}` } : {};

  const { data, isLoading, isError } = useQuery<HandoffRow[]>({
    queryKey: [API, projectId, statusFilter],
    enabled: !!projectId,
    queryFn: async () => {
      const params = new URLSearchParams({ status: statusFilter });
      if (projectId) params.set("project_id", projectId);
      const res = await fetch(`${API}?${params}`, { headers });
      if (!res.ok) throw new Error(res.statusText);
      return res.json();
    },
    refetchInterval: statusFilter === "pending" ? 15000 : false,
  });

  const rows = data ?? [];

  const actionMutation = useMutation({
    mutationFn: async ({ id, action }: { id: string; action: "resolve" | "dismiss" }) => {
      const res = await fetch(`${API}/${id}/${action}`, { method: "POST", headers });
      if (!res.ok) throw new Error(await parseApiError(res));
    },
    onSuccess: () => queryClient.invalidateQueries({ queryKey: [API] }),
  });

  return (
    <motion.div initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} className="space-y-8 max-w-4xl">
      {/* Header */}
      <div>
        <h1 className="text-3xl font-semibold tracking-tight">Handoff Requests</h1>
        <p className="text-muted-foreground mt-2">
          Users who requested human support after a low-confidence AI response.
        </p>
      </div>

      <PlanGate feature="handoff">

      {/* Filter tabs */}
      <div className="flex gap-2">
        {(["pending", "resolved", "dismissed"] as const).map((s) => (
          <button
            key={s}
            onClick={() => setStatusFilter(s)}
            className={`px-4 py-1.5 rounded-full text-sm font-medium transition-colors ${
              statusFilter === s
                ? "bg-primary text-primary-foreground"
                : "bg-muted text-muted-foreground hover:bg-muted/80"
            }`}
          >
            {s.charAt(0).toUpperCase() + s.slice(1)}
          </button>
        ))}
      </div>

      {/* List */}
      {isLoading && (
        <div className="flex items-center gap-2 text-muted-foreground py-12 justify-center">
          <Loader2 className="w-5 h-5 animate-spin" />
          <span className="text-sm">Loading handoffs…</span>
        </div>
      )}

      {isError && (
        <div className="flex items-center gap-3 py-6 px-5 rounded-xl border border-destructive/20 bg-destructive/5 text-destructive">
          <AlertCircle className="w-5 h-5 shrink-0" />
          <p className="text-sm font-medium">Failed to load handoff requests</p>
        </div>
      )}

      <AnimatePresence>
        {!isLoading && !isError && rows.length === 0 && (
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            className="flex flex-col items-center justify-center py-20 text-center"
          >
            <div className="w-16 h-16 rounded-2xl bg-muted/20 border border-border flex items-center justify-center mb-4">
              <PhoneForwarded className="w-7 h-7 text-muted-foreground opacity-40" />
            </div>
            <p className="text-muted-foreground text-sm font-medium">No {statusFilter} handoffs</p>
            <p className="text-xs text-muted-foreground/60 mt-1">
              Handoff requests appear here when users ask to speak with your team.
            </p>
          </motion.div>
        )}

        {!isLoading && !isError && rows.map((row, i) => (
          <motion.div
            key={row.id}
            initial={{ opacity: 0, y: 8 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, x: -16, height: 0, marginBottom: 0 }}
            transition={{ delay: i * 0.04 }}
            className="glass-card rounded-xl border-border p-5 space-y-3"
          >
            <div className="flex items-start justify-between gap-4">
              <div className="flex items-center gap-3 min-w-0">
                <div className="w-9 h-9 rounded-lg bg-primary/10 flex items-center justify-center shrink-0">
                  <PhoneForwarded className="w-4 h-4 text-primary" />
                </div>
                <div className="min-w-0">
                  <div className="flex items-center gap-2 flex-wrap">
                    <StatusBadge status={row.status} />
                    <span className="text-xs text-muted-foreground">{relativeTime(row.created_at)}</span>
                  </div>
                  {row.user_email && (
                    <div className="flex items-center gap-1.5 mt-1 text-sm text-foreground">
                      <Mail className="w-3.5 h-3.5 text-muted-foreground shrink-0" />
                      <span className="truncate">{row.user_email}</span>
                    </div>
                  )}
                </div>
              </div>

              {row.status === "pending" && (
                <div className="flex gap-2 shrink-0">
                  <Button
                    size="sm"
                    variant="outline"
                    className="h-8 text-xs gap-1.5 text-emerald-400 border-emerald-500/30 hover:bg-emerald-500/10"
                    onClick={() => actionMutation.mutate({ id: row.id, action: "resolve" })}
                    disabled={actionMutation.isPending}
                  >
                    <CheckCircle2 className="w-3.5 h-3.5" /> Resolve
                  </Button>
                  <Button
                    size="sm"
                    variant="ghost"
                    className="h-8 text-xs gap-1.5 text-muted-foreground"
                    onClick={() => actionMutation.mutate({ id: row.id, action: "dismiss" })}
                    disabled={actionMutation.isPending}
                  >
                    <XCircle className="w-3.5 h-3.5" /> Dismiss
                  </Button>
                </div>
              )}
            </div>

            {row.user_message && (
              <div className="flex items-start gap-2 bg-muted/30 rounded-lg px-3 py-2.5">
                <MessageSquare className="w-3.5 h-3.5 text-muted-foreground shrink-0 mt-0.5" />
                <p className="text-sm text-foreground/80 leading-relaxed">{row.user_message}</p>
              </div>
            )}

            {row.session_id && (
              <div className="flex items-center gap-1.5">
                <Clock className="w-3 h-3 text-muted-foreground" />
                <a
                  href={`/app/conversations?session=${row.session_id}`}
                  className="text-xs text-primary/70 hover:text-primary transition-colors"
                >
                  View conversation →
                </a>
              </div>
            )}
          </motion.div>
        ))}
      </AnimatePresence>
      </PlanGate>
    </motion.div>
  );
}
