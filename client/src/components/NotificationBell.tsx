import { useEffect, useMemo, useRef, useState, type MouseEvent as ReactMouseEvent } from "react";
import { Link } from "wouter";
import {
  Bell, Check, Trash2, AlertCircle, CheckCircle2, AlertTriangle,
  Info, MessageSquare, Code, Palette, BookOpen, BarChart, PhoneForwarded,
} from "lucide-react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { apiRequest } from "@/lib/queryClient";

export type NotificationCategory =
  | "limits" | "widget" | "handoff" | "analytics"
  | "customization" | "training" | "system";

export type NotificationSeverity = "info" | "success" | "warning" | "error";

export interface Notification {
  id: string;
  project_id: string | null;
  category: NotificationCategory;
  severity: NotificationSeverity;
  title: string;
  description: string | null;
  link: string | null;
  metadata: Record<string, unknown>;
  read: boolean;
  read_at: string | null;
  created_at: string;
}

interface NotificationListResponse {
  notifications: Notification[];
  unread_count: number;
}

interface UnreadCountResponse {
  unread_count: number;
}

const POLL_MS = 30_000;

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

function severityIcon(sev: NotificationSeverity) {
  switch (sev) {
    case "success": return CheckCircle2;
    case "warning": return AlertTriangle;
    case "error":   return AlertCircle;
    default:        return Info;
  }
}

function severityClasses(sev: NotificationSeverity): string {
  switch (sev) {
    case "success": return "text-emerald-600 dark:text-emerald-400 bg-emerald-500/10";
    case "warning": return "text-amber-600  dark:text-amber-400  bg-amber-500/10";
    case "error":   return "text-rose-600   dark:text-rose-400   bg-rose-500/10";
    default:        return "text-sky-600    dark:text-sky-400    bg-sky-500/10";
  }
}

function relativeTime(iso: string): string {
  const then = new Date(iso).getTime();
  if (isNaN(then)) return "";
  const diff = Date.now() - then;
  const s = Math.floor(diff / 1000);
  if (s < 5) return "just now";
  if (s < 60) return `${s}s ago`;
  const m = Math.floor(s / 60);
  if (m < 60) return `${m} min ago`;
  const h = Math.floor(m / 60);
  if (h < 24) return `${h}h ago`;
  const d = Math.floor(h / 24);
  if (d < 7) return `${d}d ago`;
  return new Date(iso).toLocaleDateString();
}

export function NotificationBell() {
  const [open, setOpen] = useState(false);
  // Which notification (if any) has its inline detail panel expanded.
  // Spec says clicking View should expand the notification in-place + auto-
  // mark it read, NOT navigate away from the dropdown.
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const panelRef = useRef<HTMLDivElement>(null);
  const queryClient = useQueryClient();

  // Lightweight badge poll — runs always (even when dropdown is closed).
  const { data: countData } = useQuery<UnreadCountResponse>({
    queryKey: ["/api/notifications/unread-count"],
    refetchInterval: POLL_MS,
    refetchOnWindowFocus: true,
    staleTime: 10_000,
  });

  // Full list — fetched only when the dropdown opens, then kept fresh while open.
  const { data: listData, isFetching } = useQuery<NotificationListResponse>({
    queryKey: ["/api/notifications?limit=20"],
    enabled: open,
    refetchInterval: open ? POLL_MS : false,
    staleTime: 5_000,
  });

  // Optimistic refresh of both queries after a mutation.
  const refresh = () => {
    queryClient.invalidateQueries({ queryKey: ["/api/notifications?limit=20"] });
    queryClient.invalidateQueries({ queryKey: ["/api/notifications/unread-count"] });
  };

  const markOneRead = useMutation({
    mutationFn: async (id: string) => apiRequest("POST", `/api/notifications/${id}/read`),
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

  // Close on outside click.
  useEffect(() => {
    if (!open) return;
    function handler(e: MouseEvent) {
      if (panelRef.current && !panelRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    }
    document.addEventListener("mousedown", handler);
    return () => document.removeEventListener("mousedown", handler);
  }, [open]);

  // Prefer the freshly-fetched list count when the dropdown is open;
  // otherwise fall back to the polled badge endpoint.
  const unreadCount = open
    ? (listData?.unread_count ?? countData?.unread_count ?? 0)
    : (countData?.unread_count ?? 0);

  const items = useMemo<Notification[]>(() => listData?.notifications ?? [], [listData]);

  return (
    <div className="relative" ref={panelRef}>
      <button
        onClick={() => setOpen((v) => !v)}
        className="relative w-9 h-9 flex items-center justify-center rounded-lg hover:bg-muted transition-colors"
        aria-label="Notifications"
      >
        <Bell className="w-5 h-5 text-muted-foreground" />
        {unreadCount > 0 && (
          <span
            className="absolute -top-0.5 -right-0.5 min-w-[18px] h-[18px] px-1 rounded-full bg-rose-500 text-white text-[10px] font-bold flex items-center justify-center border-2 border-background"
            aria-label={`${unreadCount} unread notifications`}
          >
            {unreadCount > 99 ? "99+" : unreadCount}
          </span>
        )}
      </button>

      {open && (
        // On phones the bell sits in a tight top-bar cluster, so anchoring
        // the panel with `right-0` to the bell button can clip the panel
        // against the viewport edge. Switch to a viewport-anchored `fixed`
        // panel below the header on mobile; revert to the bell-anchored
        // dropdown from sm+ where there's room.
        <div className="fixed inset-x-2 top-[60px] w-auto max-w-[calc(100vw-1rem)] sm:absolute sm:inset-x-auto sm:right-0 sm:top-full sm:mt-1.5 sm:w-[380px] sm:max-w-[calc(100vw-2rem)] bg-popover border border-border rounded-xl shadow-xl z-50 overflow-hidden">
          {/* Header */}
          <div className="px-4 py-3 border-b border-border flex items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <Bell className="w-4 h-4 text-muted-foreground" />
              <span className="text-sm font-semibold">Notifications</span>
              {unreadCount > 0 && (
                <span className="text-[10px] font-bold uppercase tracking-wide bg-rose-500/10 text-rose-600 dark:text-rose-400 rounded px-1.5 py-0.5">
                  {unreadCount} new
                </span>
              )}
            </div>
            <div className="flex items-center gap-1">
              <button
                onClick={() => markAllRead.mutate()}
                disabled={markAllRead.isPending || unreadCount === 0}
                className="text-xs text-muted-foreground hover:text-foreground disabled:opacity-40 px-2 py-1 rounded hover:bg-muted transition-colors flex items-center gap-1"
                title="Mark all as read"
              >
                <Check className="w-3 h-3" /> Read all
              </button>
              <button
                onClick={() => {
                  if (window.confirm("Clear all notifications?")) clearAll.mutate();
                }}
                disabled={clearAll.isPending || items.length === 0}
                className="text-xs text-muted-foreground hover:text-destructive disabled:opacity-40 px-2 py-1 rounded hover:bg-muted transition-colors flex items-center gap-1"
                title="Clear all"
              >
                <Trash2 className="w-3 h-3" /> Clear
              </button>
            </div>
          </div>

          {/* List */}
          <div className="max-h-[420px] overflow-y-auto">
            {isFetching && items.length === 0 ? (
              <div className="p-6 text-center text-xs text-muted-foreground">Loading…</div>
            ) : items.length === 0 ? (
              <div className="p-8 text-center">
                <Bell className="w-8 h-8 text-muted-foreground/50 mx-auto mb-2" />
                <p className="text-sm font-medium text-muted-foreground">You're all caught up</p>
                <p className="text-xs text-muted-foreground/70 mt-1">
                  We'll let you know when something new happens.
                </p>
              </div>
            ) : (
              <ul className="divide-y divide-border">
                {items.map((n) => {
                  const CatIcon = categoryIcon(n.category);
                  const SevIcon = severityIcon(n.severity);
                  const sevClasses = severityClasses(n.severity);
                  const isExpanded = expandedId === n.id;

                  // Toggle the inline detail view. Spec requirements covered
                  // here: (1) e.stopPropagation so the outside-click handler
                  // doesn't fire; (2) panel stays open (no setOpen(false));
                  // (3) auto-mark-read on first open so the bell badge ticks
                  // down immediately via the markOneRead → refresh chain.
                  const onViewClick = (e: ReactMouseEvent) => {
                    e.stopPropagation();
                    e.preventDefault();
                    const opening = !isExpanded;
                    setExpandedId(opening ? n.id : null);
                    if (opening && !n.read) {
                      markOneRead.mutate(n.id);
                    }
                  };

                  return (
                    <li
                      key={n.id}
                      className={`px-4 py-3 hover:bg-muted/50 transition-colors ${
                        !n.read ? "bg-primary/5" : ""
                      }`}
                    >
                      <div className="flex items-start gap-3">
                        <div className={`w-8 h-8 rounded-lg flex items-center justify-center shrink-0 ${sevClasses}`}>
                          <CatIcon className="w-4 h-4" />
                        </div>
                        <div className="flex-1 min-w-0">
                          <div className="flex items-center gap-1.5">
                            {!n.read && (
                              <span className="w-1.5 h-1.5 rounded-full bg-primary shrink-0" aria-hidden />
                            )}
                            <SevIcon className={`w-3 h-3 shrink-0 ${sevClasses.split(" ")[0]}`} />
                            <p className={`text-sm truncate ${!n.read ? "font-semibold text-foreground" : "font-medium text-foreground/90"}`}>
                              {n.title}
                            </p>
                          </div>
                          {n.description && !isExpanded && (
                            <p className="text-xs text-muted-foreground mt-0.5 line-clamp-2">
                              {n.description}
                            </p>
                          )}
                          <div className="flex items-center justify-between gap-2 mt-1.5">
                            <span className="text-[11px] text-muted-foreground/70">
                              {relativeTime(n.created_at)}
                            </span>
                            <div className="flex items-center gap-1">
                              <button
                                type="button"
                                onClick={onViewClick}
                                className="text-[11px] font-medium text-primary hover:underline cursor-pointer bg-transparent border-0 p-0"
                                aria-expanded={isExpanded}
                              >
                                {isExpanded ? "Hide" : "View"}
                              </button>
                              {!n.read && !isExpanded && (
                                <button
                                  onClick={(e) => {
                                    e.stopPropagation();
                                    markOneRead.mutate(n.id);
                                  }}
                                  className="text-[11px] text-muted-foreground hover:text-foreground"
                                  title="Mark as read"
                                >
                                  Mark read
                                </button>
                              )}
                            </div>
                          </div>

                          {/* Inline detail view — shown only when this row is
                              expanded. Renders the full title (un-truncated),
                              full description, formatted timestamp, category
                              tag, and a "Go to" link if a link was supplied
                              (so the route-navigation behaviour is preserved
                              but as a SECONDARY action, not the View button). */}
                          {isExpanded && (
                            <div className="mt-3 pt-3 border-t border-border/60 space-y-2">
                              <p className="text-sm font-semibold text-foreground break-words">
                                {n.title}
                              </p>
                              {n.description && (
                                <p className="text-xs text-foreground/80 whitespace-pre-wrap break-words leading-relaxed">
                                  {n.description}
                                </p>
                              )}
                              <div className="flex flex-wrap items-center gap-2 text-[11px] text-muted-foreground">
                                <span className="capitalize px-1.5 py-0.5 rounded bg-muted">
                                  {n.category}
                                </span>
                                <span className={`capitalize px-1.5 py-0.5 rounded ${sevClasses}`}>
                                  {n.severity}
                                </span>
                                <span>•</span>
                                <span>{new Date(n.created_at).toLocaleString()}</span>
                              </div>
                              {n.link && (
                                <Link href={n.link}>
                                  <span
                                    onClick={(e) => {
                                      e.stopPropagation();
                                      setOpen(false);
                                    }}
                                    className="inline-block text-[11px] font-medium text-primary hover:underline cursor-pointer"
                                  >
                                    Go to {n.link} →
                                  </span>
                                </Link>
                              )}
                            </div>
                          )}
                        </div>
                      </div>
                    </li>
                  );
                })}
              </ul>
            )}
          </div>

          {/* Footer */}
          <div className="border-t border-border">
            <Link href="/app/notifications">
              <div
                onClick={() => setOpen(false)}
                className="block text-center text-xs font-medium text-primary hover:bg-muted px-4 py-2.5 cursor-pointer transition-colors"
              >
                View all notifications
              </div>
            </Link>
          </div>
        </div>
      )}
    </div>
  );
}

export default NotificationBell;
