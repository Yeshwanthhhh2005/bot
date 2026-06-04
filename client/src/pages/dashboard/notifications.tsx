import { useMemo, useState } from "react";
import { Link } from "wouter";
import { ListSkeleton } from "@/components/skeletons";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import {
  Bell, Check, Trash2, AlertCircle, CheckCircle2, AlertTriangle, Info,
  Code, Palette, BookOpen, BarChart, PhoneForwarded, MessageSquare,
  Inbox, Filter,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { apiRequest } from "@/lib/queryClient";
import type { Notification, NotificationCategory } from "@/components/NotificationBell";

const CATEGORIES: { value: "all" | NotificationCategory; label: string }[] = [
  { value: "all",           label: "All" },
  { value: "limits",        label: "Limits & Usage" },
  { value: "widget",        label: "Widget" },
  { value: "handoff",       label: "Handoffs" },
  { value: "analytics",     label: "Analytics" },
  { value: "customization", label: "Customization" },
  { value: "training",      label: "Training" },
  { value: "system",        label: "System" },
];

function categoryIcon(cat: NotificationCategory) {
  switch (cat) {
    case "limits":        return AlertCircle;
    case "widget":        return Code;
    case "handoff":       return PhoneForwarded;
    case "analytics":     return BarChart;
    case "customization": return Palette;
    case "training":      return BookOpen;
    default:              return MessageSquare;
  }
}

function severityIcon(sev: Notification["severity"]) {
  switch (sev) {
    case "success": return CheckCircle2;
    case "warning": return AlertTriangle;
    case "error":   return AlertCircle;
    default:        return Info;
  }
}

function severityClasses(sev: Notification["severity"]): string {
  switch (sev) {
    case "success": return "text-emerald-600 dark:text-emerald-400 bg-emerald-500/10";
    case "warning": return "text-amber-600  dark:text-amber-400  bg-amber-500/10";
    case "error":   return "text-rose-600   dark:text-rose-400   bg-rose-500/10";
    default:        return "text-sky-600    dark:text-sky-400    bg-sky-500/10";
  }
}

function formatWhen(iso: string): string {
  const d = new Date(iso);
  if (isNaN(d.getTime())) return iso;
  const diff = Date.now() - d.getTime();
  const day = 86400000;
  if (diff < day) {
    const m = Math.floor(diff / 60000);
    if (m < 1) return "just now";
    if (m < 60) return `${m} min ago`;
    return `${Math.floor(m / 60)}h ago`;
  }
  return d.toLocaleString();
}

interface NotificationListResponse {
  notifications: Notification[];
  unread_count: number;
}

export default function NotificationsPage() {
  const [filter, setFilter] = useState<"all" | NotificationCategory>("all");
  const [unreadOnly, setUnreadOnly] = useState(false);
  const queryClient = useQueryClient();

  const { data, isLoading } = useQuery<NotificationListResponse>({
    queryKey: ["/api/notifications?limit=200"],
    refetchInterval: 30_000,
  });

  const refresh = () => {
    queryClient.invalidateQueries({ queryKey: ["/api/notifications?limit=200"] });
    queryClient.invalidateQueries({ queryKey: ["/api/notifications?limit=20"] });
    queryClient.invalidateQueries({ queryKey: ["/api/notifications/unread-count"] });
  };

  const markOneRead = useMutation({
    mutationFn: async (id: string) => apiRequest("POST", `/api/notifications/${id}/read`),
    onSuccess: refresh,
  });
  const deleteOne = useMutation({
    mutationFn: async (id: string) => apiRequest("DELETE", `/api/notifications/${id}`),
    onSuccess: refresh,
  });
  const markAllRead = useMutation({
    mutationFn: async () => apiRequest("POST", "/api/notifications/read-all"),
    onSuccess: refresh,
  });
  const clearAll = useMutation({
    mutationFn: async () => apiRequest("DELETE", "/api/notifications"),
    onSuccess: refresh,
  });

  const filtered = useMemo<Notification[]>(() => {
    const items = data?.notifications ?? [];
    return items.filter((n) => {
      if (filter !== "all" && n.category !== filter) return false;
      if (unreadOnly && n.read) return false;
      return true;
    });
  }, [data, filter, unreadOnly]);

  const unreadCount = data?.unread_count ?? 0;

  return (
    <div className="space-y-6">
      <div className="flex items-start justify-between gap-4 flex-wrap">
        <div>
          <h1 className="text-2xl font-bold tracking-tight flex items-center gap-2">
            <Bell className="w-6 h-6" />
            Notifications
          </h1>
          <p className="text-sm text-muted-foreground mt-1">
            Everything happening across your projects, limits, widget, handoffs, training & more.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Button
            variant="outline"
            size="sm"
            onClick={() => markAllRead.mutate()}
            disabled={markAllRead.isPending || unreadCount === 0}
          >
            <Check className="w-4 h-4 mr-1.5" />
            Mark all read
          </Button>
          <Button
            variant="outline"
            size="sm"
            onClick={() => {
              if (window.confirm("Clear all notifications? This cannot be undone.")) {
                clearAll.mutate();
              }
            }}
            disabled={clearAll.isPending || (data?.notifications ?? []).length === 0}
          >
            <Trash2 className="w-4 h-4 mr-1.5" />
            Clear all
          </Button>
        </div>
      </div>

      {/* Filters */}
      <div className="flex items-center gap-2 flex-wrap">
        <Filter className="w-4 h-4 text-muted-foreground" />
        {CATEGORIES.map((c) => (
          <button
            key={c.value}
            onClick={() => setFilter(c.value)}
            className={`text-xs px-3 py-1.5 rounded-full border transition-colors ${
              filter === c.value
                ? "bg-primary text-primary-foreground border-primary"
                : "bg-background text-muted-foreground border-border hover:bg-muted"
            }`}
          >
            {c.label}
          </button>
        ))}
        <label className="flex items-center gap-1.5 text-xs text-muted-foreground ml-2 cursor-pointer select-none">
          <input
            type="checkbox"
            checked={unreadOnly}
            onChange={(e) => setUnreadOnly(e.target.checked)}
            className="rounded"
          />
          Unread only
        </label>
      </div>

      {/* List */}
      <div className="border border-border rounded-xl bg-card overflow-hidden">
        {isLoading ? (
          <div className="p-2"><ListSkeleton rows={5} /></div>
        ) : filtered.length === 0 ? (
          <div className="p-12 text-center">
            <Inbox className="w-10 h-10 text-muted-foreground/50 mx-auto mb-2" />
            <p className="text-sm font-medium text-muted-foreground">
              {unreadOnly || filter !== "all"
                ? "No notifications match this filter."
                : "You're all caught up, nothing to show."}
            </p>
          </div>
        ) : (
          <ul className="divide-y divide-border">
            {filtered.map((n) => {
              const CatIcon = categoryIcon(n.category);
              const SevIcon = severityIcon(n.severity);
              const sevClasses = severityClasses(n.severity);
              return (
                <li
                  key={n.id}
                  className={`px-5 py-4 transition-colors ${
                    !n.read ? "bg-primary/5" : "hover:bg-muted/40"
                  }`}
                >
                  <div className="flex items-start gap-4">
                    <div className={`w-10 h-10 rounded-lg flex items-center justify-center shrink-0 ${sevClasses}`}>
                      <CatIcon className="w-5 h-5" />
                    </div>
                    <div className="flex-1 min-w-0">
                      <div className="flex items-center gap-2">
                        {!n.read && (
                          <span className="w-2 h-2 rounded-full bg-primary shrink-0" aria-hidden />
                        )}
                        <SevIcon className={`w-3.5 h-3.5 shrink-0 ${sevClasses.split(" ")[0]}`} />
                        <p className={`text-sm ${!n.read ? "font-semibold" : "font-medium"}`}>
                          {n.title}
                        </p>
                        <span className="text-[11px] uppercase tracking-wide text-muted-foreground/70 ml-1">
                          {n.category}
                        </span>
                      </div>
                      {n.description && (
                        <p className="text-sm text-muted-foreground mt-1">{n.description}</p>
                      )}
                      <div className="flex items-center justify-between gap-2 mt-2">
                        <span className="text-xs text-muted-foreground/70">
                          {formatWhen(n.created_at)}
                        </span>
                        <div className="flex items-center gap-3">
                          {n.link && (
                            <Link href={n.link}>
                              <span
                                onClick={() => { if (!n.read) markOneRead.mutate(n.id); }}
                                className="text-xs font-medium text-primary hover:underline cursor-pointer"
                              >
                                View
                              </span>
                            </Link>
                          )}
                          {!n.read && (
                            <button
                              onClick={() => markOneRead.mutate(n.id)}
                              className="text-xs text-muted-foreground hover:text-foreground"
                            >
                              Mark read
                            </button>
                          )}
                          <button
                            onClick={() => deleteOne.mutate(n.id)}
                            className="text-xs text-muted-foreground hover:text-destructive"
                            aria-label="Delete notification"
                          >
                            <Trash2 className="w-3.5 h-3.5" />
                          </button>
                        </div>
                      </div>
                    </div>
                  </div>
                </li>
              );
            })}
          </ul>
        )}
      </div>
    </div>
  );
}
