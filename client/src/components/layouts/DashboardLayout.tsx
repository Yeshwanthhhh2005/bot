import { Link, useLocation } from "wouter";
import { ErrorBoundary } from "@/components/ErrorBoundary";
import {
  Code, UploadCloud, BarChart, Zap, Palette, Brain, Mic,
  CreditCard, Settings as SettingsIcon, Settings, LogOut, Menu,
  MessageSquare, Key, PhoneForwarded, ChevronDown, Plus, Check,
  HelpCircle, BarChart2, User, Users, Webhook, LayoutTemplate, Plug,
  Lightbulb, TrendingUp, BotIcon, UserCheck, MessageCircleQuestion,
  MessageCircleHeart, Pencil, Trash2,
} from "lucide-react";
import { useState, useEffect, useRef } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { Button } from "@/components/ui/button";
import { ThemeToggle } from "@/components/theme-toggle";
import { AgenticToggle } from "@/components/AgenticToggle";
import { Sheet, SheetContent, SheetTrigger } from "@/components/ui/sheet";
import {
  Dialog, DialogContent, DialogHeader, DialogTitle, DialogFooter,
} from "@/components/ui/dialog";
import { useAuth } from "@/hooks/useAuth";
import { usePlan } from "@/hooks/usePlan";
import { LowQueryBanner } from "@/components/QueryCounter";
import { PlanUsageCard } from "@/components/PlanUsageCard";
import { AutoQueriesExhausted } from "@/components/QueriesExhaustedModal";
import OnboardingWizard from "@/components/OnboardingWizard";
import ProfileSetup from "@/components/ProfileSetup";
import { NotificationBell } from "@/components/NotificationBell";
import { isComingSoon, isComingSoonByHref } from "@/config/featureFlags";

// Items always visible regardless of bot_type.
// Order: the first 7 entries (Widget → Knowledge Gaps) are the curated
// "core" workflow; everything below stays in its prior relative position.
// Train (File Upload) and Knowledge Gaps were previously in RAG_NAV_ITEMS
// (rag_faq-only); they're now inlined here because agentic mode is gated
// behind FEATURE_FLAGS.agenticBot anyway, no functional change.
const BASE_NAV_ITEMS = [
  { name: "Embedded Widget",   href: "/app/widget",           icon: Code },
  { name: "Customization",     href: "/app/customization",    icon: Palette },
  { name: "Train (File Upload)", href: "/app/upload",         icon: UploadCloud },
  { name: "Behavior",          href: "/app/behavior",         icon: Brain },
  { name: "Voice Agent",       href: "/app/voice",            icon: Mic },
  { name: "Quick Questions",   href: "/app/quick-questions",  icon: MessageCircleQuestion },
  { name: "Query Analytics",   href: "/app/analytics",        icon: BarChart },
  { name: "Knowledge Gaps",    href: "/app/suggestions",      icon: Lightbulb },
  { name: "Agentic Bot",       href: "/app/agent",            icon: BotIcon },
  { name: "Templates",         href: "/app/templates",        icon: LayoutTemplate },
  { name: "Integrations",      href: "/app/integrations",     icon: Plug },
  { name: "Business Metrics",  href: "/app/business",         icon: TrendingUp },
  { name: "Performance",       href: "/app/performance",      icon: Zap },
  { name: "Usage",             href: "/app/usage",            icon: BarChart2 },
  { name: "Conversations",     href: "/app/conversations",    icon: MessageSquare },
  { name: "Leads",             href: "/app/leads",            icon: Users },
  { name: "Contacts",          href: "/app/contacts",         icon: User },
  { name: "Customers",         href: "/app/customers",        icon: UserCheck },
  { name: "Handoffs",          href: "/app/handoffs",         icon: PhoneForwarded },
  { name: "Webhooks",          href: "/app/webhooks",         icon: Webhook },
  { name: "Actions",           href: "/app/actions",          icon: Zap },
  { name: "API Keys",          href: "/app/api-keys",         icon: Key },
  { name: "Team",              href: "/app/team",             icon: Users },
  { name: "Plans & Billing",   href: "/app/pricing",          icon: CreditCard },
  { name: "Settings",          href: "/app/settings",         icon: SettingsIcon },
];

// RAG_NAV_ITEMS is intentionally empty, Train and Knowledge Gaps now live
// in BASE_NAV_ITEMS above. Kept around so the existing render code (which
// concatenates type-specific items) stays untouched.
const RAG_NAV_ITEMS: typeof BASE_NAV_ITEMS = [];

// Only for agentic projects
const AGENTIC_NAV_ITEMS: typeof RAG_NAV_ITEMS = [];

// Sidebar drawer bottom section, stays empty because Help / Feedback /
// Settings / Logout / Upgrade Plan all live inside the ProfileMenu
// dropdown now (accessed via the profile icon in the top bar on both
// desktop and mobile). Kept as an array so NavContent's existing .map()
// over it remains a no-op without conditional branching.
const BOTTOM_NAV_ITEMS: { name: string; href: string; icon: typeof HelpCircle }[] = [];

interface Project { id: string; name: string; bot_type: string; }

function ProjectSwitcher({ token }: { token: string | null }) {
  const queryClient = useQueryClient();
  const { projectId, setProjectId } = useAuth();
  const { features } = usePlan();
  const [open, setOpen] = useState(false);
  const [createOpen, setCreateOpen] = useState(false);
  const [newName, setNewName] = useState("");
  const [botType, setBotType] = useState<"rag_faq" | "agentic">("rag_faq");
  // Rename + delete dialogs (per-project actions).
  const [renameOpen, setRenameOpen] = useState(false);
  const [renameTarget, setRenameTarget] = useState<Project | null>(null);
  const [renameName, setRenameName] = useState("");
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [deleteTarget, setDeleteTarget] = useState<Project | null>(null);
  // canUseAgentic is the *plan-level* check (Pro+ unlocks agentic).
  // agenticGated is the *temporary feature flag*, when true the picker
  // tile is shown but click-disabled regardless of plan, with a yellow
  // "Coming Soon" tag instead of the "Upgrade" tag. Flip
  // FEATURE_FLAGS.agenticBot in config/featureFlags.ts to release.
  const agenticGated = isComingSoon("agenticBot");
  const canUseAgentic = features?.agentic === true && !agenticGated;

  const { data: projects = [] } = useQuery<Project[]>({
    queryKey: ["/api/projects"],
    queryFn: async () => {
      const res = await fetch("/api/projects", {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
      });
      return res.ok ? res.json() : [];
    },
  });

  const { data: settings } = useQuery<{ plan?: { project_limit?: number } }>({
    queryKey: ["/api/settings/usage"],
    queryFn: async () => {
      const res = await fetch("/api/settings/usage", {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
      });
      return res.ok ? res.json() : {};
    },
  });
  const projectLimit = settings?.plan?.project_limit ?? null;

  const createMutation = useMutation({
    mutationFn: async (name: string) => {
      const res = await fetch("/api/projects", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          ...(token ? { Authorization: `Bearer ${token}` } : {}),
        },
        body: JSON.stringify({ name, bot_type: botType }),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error((err as { detail?: string }).detail || "Failed to create project");
      }
      return res.json() as Promise<Project>;
    },
    onSuccess: (proj) => {
      queryClient.invalidateQueries({ queryKey: ["/api/projects"] });
      queryClient.invalidateQueries();
      setProjectId(proj.id);
      setCreateOpen(false);
      setNewName("");
      setBotType("rag_faq");
    },
  });

  const renameMutation = useMutation({
    mutationFn: async ({ id, name }: { id: string; name: string }) => {
      const res = await fetch(`/api/projects/${id}`, {
        method: "PUT",
        headers: {
          "Content-Type": "application/json",
          ...(token ? { Authorization: `Bearer ${token}` } : {}),
        },
        body: JSON.stringify({ name }),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error((err as { detail?: string }).detail || "Failed to rename project");
      }
      return res.json() as Promise<Project>;
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["/api/projects"] });
      setRenameOpen(false);
      setRenameTarget(null);
      setRenameName("");
    },
  });

  const deleteMutation = useMutation({
    mutationFn: async (id: string) => {
      const res = await fetch(`/api/projects/${id}`, {
        method: "DELETE",
        headers: token ? { Authorization: `Bearer ${token}` } : {},
      });
      if (!res.ok && res.status !== 204) {
        const err = await res.json().catch(() => ({}));
        throw new Error((err as { detail?: string }).detail || "Failed to delete project");
      }
      return id;
    },
    onSuccess: (deletedId) => {
      // If the active project was deleted, switch to a remaining one so the
      // dashboard isn't left pointing at a dead project (setProjectId also
      // clears the query cache + remounts pages). The backend blocks deleting
      // the last project, so a remaining project always exists here.
      if (deletedId === projectId) {
        const next = projects.find((p) => p.id !== deletedId);
        if (next) setProjectId(next.id);
      }
      queryClient.invalidateQueries({ queryKey: ["/api/projects"] });
      setDeleteOpen(false);
      setDeleteTarget(null);
    },
  });

  const current = projects.find((p) => p.id === projectId) ?? projects[0];

  const handleSelect = (proj: Project) => {
    setProjectId(proj.id);
    queryClient.invalidateQueries();
    setOpen(false);
  };

  if (projects.length === 0) return null;

  return (
    <>
      <div className="px-3 mb-2 relative">
        <button
          onClick={() => setOpen((v) => !v)}
          className="w-full flex items-center gap-2 px-3 py-2 rounded-lg bg-muted/50 hover:bg-muted transition-colors text-sm"
        >
          <div className="w-5 h-5 rounded bg-primary/20 flex items-center justify-center shrink-0">
            <span className="text-[10px] font-bold text-primary">
              {(current?.name ?? "P")[0].toUpperCase()}
            </span>
          </div>
          <span className="flex-1 text-left font-medium truncate text-xs">
            {current?.name ?? "Select project"}
          </span>
          {projectLimit !== null && (
            <span className="text-[10px] text-muted-foreground shrink-0">
              {projects.length}/{projectLimit}
            </span>
          )}
          <ChevronDown className={`w-3.5 h-3.5 text-muted-foreground shrink-0 transition-transform ${open ? "rotate-180" : ""}`} />
        </button>

        {open && (
          <div className="absolute left-3 right-3 top-full mt-1 z-50 bg-popover border border-border rounded-lg shadow-xl overflow-hidden">
            <div className="max-h-48 overflow-y-auto py-1">
              {projects.map((p) => (
                <div
                  key={p.id}
                  className="flex items-center gap-0.5 pr-1.5 hover:bg-muted transition-colors"
                >
                  <button
                    onClick={() => handleSelect(p)}
                    className="flex-1 min-w-0 flex items-center gap-2.5 pl-3 py-2 text-sm text-left"
                  >
                    <div className="w-5 h-5 rounded bg-primary/15 flex items-center justify-center shrink-0">
                      <span className="text-[10px] font-bold text-primary">{p.name[0].toUpperCase()}</span>
                    </div>
                    <span className="flex-1 truncate">{p.name}</span>
                    {p.id === projectId && <Check className="w-3.5 h-3.5 text-primary shrink-0" />}
                  </button>
                  <button
                    title="Rename"
                    aria-label={`Rename ${p.name}`}
                    onClick={(e) => { e.stopPropagation(); setOpen(false); setRenameTarget(p); setRenameName(p.name); setRenameOpen(true); }}
                    className="p-1.5 rounded text-muted-foreground hover:text-foreground hover:bg-background transition-colors shrink-0"
                  >
                    <Pencil className="w-3.5 h-3.5" />
                  </button>
                  {projects.length > 1 && (
                    <button
                      title="Delete"
                      aria-label={`Delete ${p.name}`}
                      onClick={(e) => { e.stopPropagation(); setOpen(false); setDeleteTarget(p); setDeleteOpen(true); }}
                      className="p-1.5 rounded text-muted-foreground hover:text-destructive hover:bg-background transition-colors shrink-0"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
                  )}
                </div>
              ))}
            </div>
            <div className="border-t border-border">
              <button
                onClick={() => { setOpen(false); setCreateOpen(true); }}
                className="w-full flex items-center gap-2 px-3 py-2 text-sm text-primary hover:bg-primary/5 transition-colors"
              >
                <Plus className="w-3.5 h-3.5" /> Create project
              </button>
            </div>
          </div>
        )}
      </div>

      <Dialog open={createOpen} onOpenChange={(v) => { setCreateOpen(v); if (!v) { setNewName(""); setBotType("rag_faq"); } }}>
        <DialogContent className="sm:max-w-sm">
          <DialogHeader>
            <DialogTitle>New project</DialogTitle>
          </DialogHeader>

          <input
            autoFocus
            type="text"
            placeholder="Project name"
            value={newName}
            onChange={(e) => setNewName(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter" && newName.trim()) createMutation.mutate(newName.trim()); }}
            className="w-full bg-background border border-input rounded-xl px-3 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-primary/40 transition"
          />

          {/* Bot type selector */}
          <div className="grid grid-cols-2 gap-2 mt-1">
            {/* FAQ Bot card */}
            <button
              type="button"
              onClick={() => setBotType("rag_faq")}
              className={`flex flex-col gap-1 rounded-xl border px-3 py-2.5 text-left transition ${
                botType === "rag_faq"
                  ? "border-primary bg-primary/5 ring-1 ring-primary/40"
                  : "border-border hover:bg-muted"
              }`}
            >
              <span className="text-xs font-semibold">FAQ Bot</span>
              <span className="text-[11px] text-muted-foreground leading-tight">
                Answers questions from your uploaded docs. Fast, cheap, great for support.
              </span>
            </button>

            {/* Agentic Bot card */}
            <button
              type="button"
              onClick={() => canUseAgentic && setBotType("agentic")}
              disabled={!canUseAgentic}
              className={`relative flex flex-col gap-1 rounded-xl border px-3 py-2.5 text-left transition ${
                botType === "agentic"
                  ? "border-primary bg-primary/5 ring-1 ring-primary/40"
                  : canUseAgentic
                    ? "border-border hover:bg-muted"
                    : "border-border opacity-50 cursor-not-allowed"
              }`}
            >
              <div className="flex items-center gap-1.5">
                <span className="text-xs font-semibold">Agentic Bot</span>
                {agenticGated ? (
                  <span className="text-[9px] font-bold uppercase tracking-wide bg-amber-100 text-amber-700 dark:bg-amber-900/40 dark:text-amber-400 rounded px-1 py-0.5">
                    Coming Soon
                  </span>
                ) : !canUseAgentic ? (
                  <span className="text-[9px] font-bold uppercase tracking-wide bg-amber-100 text-amber-700 dark:bg-amber-900/40 dark:text-amber-400 rounded px-1 py-0.5">
                    Upgrade
                  </span>
                ) : null}
              </div>
              <span className="text-[11px] text-muted-foreground leading-tight">
                Takes actions on your APIs, book refunds, look up orders, automate workflows. Pro plan required.
              </span>
            </button>
          </div>

          {createMutation.isError && (
            <p className="text-xs text-destructive">{(createMutation.error as Error).message}</p>
          )}
          <DialogFooter>
            <Button variant="ghost" onClick={() => setCreateOpen(false)}>Cancel</Button>
            <Button
              onClick={() => newName.trim() && createMutation.mutate(newName.trim())}
              disabled={!newName.trim() || createMutation.isPending}
            >
              {createMutation.isPending ? "Creating…" : "Create"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Rename project */}
      <Dialog open={renameOpen} onOpenChange={(v) => { setRenameOpen(v); if (!v) { setRenameTarget(null); setRenameName(""); } }}>
        <DialogContent className="sm:max-w-sm">
          <DialogHeader>
            <DialogTitle>Rename project</DialogTitle>
          </DialogHeader>
          <input
            autoFocus
            type="text"
            placeholder="Project name"
            value={renameName}
            maxLength={100}
            onChange={(e) => setRenameName(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter" && renameName.trim() && renameTarget) renameMutation.mutate({ id: renameTarget.id, name: renameName.trim() }); }}
            className="w-full bg-background border border-input rounded-xl px-3 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-primary/40 transition"
          />
          {renameMutation.isError && (
            <p className="text-xs text-destructive">{(renameMutation.error as Error).message}</p>
          )}
          <DialogFooter>
            <Button variant="ghost" onClick={() => setRenameOpen(false)}>Cancel</Button>
            <Button
              onClick={() => renameTarget && renameName.trim() && renameMutation.mutate({ id: renameTarget.id, name: renameName.trim() })}
              disabled={!renameName.trim() || renameMutation.isPending}
            >
              {renameMutation.isPending ? "Saving…" : "Save"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Delete project — permanent */}
      <Dialog open={deleteOpen} onOpenChange={(v) => { setDeleteOpen(v); if (!v) setDeleteTarget(null); }}>
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2 text-destructive">
              <Trash2 className="w-4 h-4" /> Delete this chatbot?
            </DialogTitle>
          </DialogHeader>
          <p className="text-sm text-muted-foreground leading-relaxed">
            The chatbot <span className="font-semibold text-foreground">&ldquo;{deleteTarget?.name}&rdquo;</span> will be
            permanently deleted, along with all of its data: uploaded documents, conversations, leads, contacts,
            analytics, and embed settings. This action cannot be undone.
          </p>
          {deleteMutation.isError && (
            <p className="text-xs text-destructive">{(deleteMutation.error as Error).message}</p>
          )}
          <DialogFooter>
            <Button variant="ghost" onClick={() => setDeleteOpen(false)}>Cancel</Button>
            <Button
              variant="destructive"
              onClick={() => deleteTarget && deleteMutation.mutate(deleteTarget.id)}
              disabled={deleteMutation.isPending}
            >
              {deleteMutation.isPending ? "Deleting…" : "Delete permanently"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}

// Hoisted out of DashboardLayout so React preserves the same component
// identity across route changes, otherwise the <nav> scroll container is
// unmounted/remounted on every navigation and the scrollbar jumps to the top.
type NavItem = { name: string; href: string; icon: typeof Code };

function NavContent({
  token,
  location,
  navItems,
  bottomNavItems,
  onSelect,
}: {
  token: string | null;
  location: string;
  navItems: NavItem[];
  bottomNavItems: NavItem[];
  onSelect: () => void;
}) {
  return (
    <div className="flex flex-col h-full">
      <div className="p-6 pb-4 flex items-center gap-3">
        <div className="w-8 h-8 flex items-center justify-center">
          <img src="/favicon.svg" alt="BotPlexus logo" className="w-8 h-8 rounded-lg" />
        </div>
        <span className="font-semibold tracking-tight text-lg">BotPlexus</span>
      </div>

      <ProjectSwitcher token={token} />

      <nav className="flex-1 px-3 space-y-1 overflow-y-auto">
        {navItems.map((item) => {
          const isActive =
            location === item.href ||
            (item.href === "/app/widget" && (location === "/app" || location === "/app/"));
          const comingSoon = isComingSoonByHref(item.href);
          return (
            <Link key={item.name} href={item.href}>
              <div
                className={`flex items-center gap-3 px-3 py-2.5 min-h-[44px] lg:min-h-0 rounded-lg cursor-pointer transition-all duration-200 ${
                  isActive
                    ? "bg-primary/10 text-primary font-medium"
                    : "text-muted-foreground hover:bg-muted hover:text-foreground"
                }`}
                onClick={onSelect}
              >
                <item.icon className={`w-5 h-5 ${isActive ? "text-primary" : "opacity-70"}`} />
                <span className="text-sm">{item.name}</span>
                {comingSoon && (
                  <span
                    className="ml-auto text-[10px] font-semibold uppercase tracking-wide px-1.5 py-0.5 rounded-md border border-amber-300/60 bg-amber-100 text-amber-700 dark:bg-amber-500/15 dark:text-amber-300 dark:border-amber-500/40"
                    aria-label="Coming soon"
                  >
                    Coming Soon
                  </span>
                )}
              </div>
            </Link>
          );
        })}
      </nav>

      <div className="p-4 mt-auto border-t border-border space-y-2">
        {/* Live plan + usage summary card; replaces the prior plain
            "Queries Remaining" pill that sat above the Help & Docs link.
            Pulls fresh from /api/billing/usage; see
            [PlanUsageCard.tsx](../PlanUsageCard.tsx). */}
        <PlanUsageCard />
        {bottomNavItems.map((item) => {
          const isActive = location === item.href;
          const comingSoon = isComingSoonByHref(item.href);
          return (
            <Link key={item.name} href={item.href}>
              <div
                className={`flex items-center gap-3 px-3 py-2.5 rounded-lg cursor-pointer transition-all duration-200 ${
                  isActive
                    ? "bg-primary/10 text-primary font-medium"
                    : "text-muted-foreground hover:bg-muted hover:text-foreground"
                }`}
                onClick={onSelect}
              >
                <item.icon className={`w-5 h-5 ${isActive ? "text-primary" : "opacity-70"}`} />
                <span className="text-sm">{item.name}</span>
                {comingSoon && (
                  <span
                    className="ml-auto text-[10px] font-semibold uppercase tracking-wide px-1.5 py-0.5 rounded-md border border-amber-300/60 bg-amber-100 text-amber-700 dark:bg-amber-500/15 dark:text-amber-300 dark:border-amber-500/40"
                    aria-label="Coming soon"
                  >
                    Coming Soon
                  </span>
                )}
              </div>
            </Link>
          );
        })}
      </div>
    </div>
  );
}

// Profile dropdown, shared between desktop top bar and mobile top bar.
// Self-contained state (open / planName / outside-click ref) so two
// instances on the page don't fight over a single shared ref. The two
// instances live behind responsive `hidden` classes anyway, so only one
// is interactive at a time, but giving each its own state keeps the
// outside-click handler honest.
function ProfileMenu({
  user, logout, token, variant,
}: {
  user: { name: string; email: string } | null;
  logout: () => void;
  token: string | null;
  variant: "desktop" | "mobile";
}) {
  const [open, setOpen] = useState(false);
  const [planName, setPlanName] = useState<string | null>(null);
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open || !token || planName !== null) return;
    fetch("/api/billing/usage", { headers: { Authorization: `Bearer ${token}` } })
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => { if (d?.plan_name) setPlanName(d.plan_name); })
      .catch(() => {});
  }, [open, token, planName]);

  useEffect(() => {
    if (!open) return;
    function handler(e: MouseEvent) {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    }
    document.addEventListener("mousedown", handler);
    return () => document.removeEventListener("mousedown", handler);
  }, [open]);

  if (!user) return null;
  const close = () => setOpen(false);

  return (
    <div className="relative" ref={ref}>
      {/* Trigger, desktop shows avatar + name; mobile is a 9×9 avatar-only
          button so it sits in the icon row next to the bell / hamburger. */}
      {variant === "desktop" ? (
        <button
          onClick={() => setOpen((v) => !v)}
          className="flex items-center gap-2.5 px-3 py-1.5 rounded-lg hover:bg-muted transition-colors"
        >
          <div className="w-7 h-7 rounded-full bg-primary/20 border border-primary/30 flex items-center justify-center shrink-0">
            <span className="text-xs font-bold text-primary">{user.name[0]?.toUpperCase()}</span>
          </div>
          <span className="text-sm font-medium truncate max-w-[160px]">{user.name}</span>
        </button>
      ) : (
        <button
          onClick={() => setOpen((v) => !v)}
          aria-label="Account menu"
          className="w-9 h-9 rounded-full bg-primary/20 border border-primary/30 flex items-center justify-center hover:bg-primary/30 transition-colors"
        >
          <span className="text-xs font-bold text-primary">{user.name[0]?.toUpperCase()}</span>
        </button>
      )}

      {open && (
        <div className="absolute right-0 top-full mt-1.5 w-64 max-w-[calc(100vw-1rem)] bg-popover border border-border rounded-xl shadow-xl z-50 overflow-hidden">
          {/* Avatar + name + email */}
          <div className="px-4 py-4 border-b border-border flex items-center gap-3">
            <div className="w-10 h-10 rounded-full bg-primary/20 border border-primary/30 flex items-center justify-center shrink-0">
              <span className="text-sm font-bold text-primary">{user.name[0]?.toUpperCase()}</span>
            </div>
            <div className="min-w-0">
              <p className="text-sm font-semibold truncate">{user.name}</p>
              <p className="text-xs text-muted-foreground truncate">{user.email}</p>
            </div>
          </div>
          {/* Plan tier */}
          <div className="px-4 py-3 border-b border-border flex items-center justify-between gap-2">
            <div className="flex items-center gap-2 text-xs text-muted-foreground">
              <CreditCard className="w-3.5 h-3.5 shrink-0" />
              Current Plan
            </div>
            <span className="text-xs font-semibold px-2 py-0.5 rounded-full bg-primary/10 text-primary border border-primary/20">
              {planName ?? "…"}
            </span>
          </div>
          {/* Account links */}
          <div className="py-1">
            <Link href="/app/settings">
              <div onClick={close} className="flex items-center gap-2.5 px-4 py-2.5 text-sm text-muted-foreground hover:text-foreground hover:bg-muted cursor-pointer transition-colors">
                <Settings className="w-4 h-4" /> Account Settings
              </div>
            </Link>
            <Link href="/app/pricing">
              <div onClick={close} className="flex items-center gap-2.5 px-4 py-2.5 text-sm text-muted-foreground hover:text-foreground hover:bg-muted cursor-pointer transition-colors">
                <CreditCard className="w-4 h-4" /> Upgrade Plan
              </div>
            </Link>
          </div>
          {/* Feedback + Help, moved out of the top bar / sidebar drawer
              into this dropdown so the chrome stays uncluttered. Visually
              grouped just above Log out because they're "secondary"
              actions that don't fit either the account or app sections. */}
          <div className="py-1 border-t border-border">
            <Link href="/app/feedback">
              <div onClick={close} className="flex items-center gap-2.5 px-4 py-2.5 text-sm text-muted-foreground hover:text-foreground hover:bg-muted cursor-pointer transition-colors">
                <MessageCircleHeart className="w-4 h-4" /> Share Feedback
              </div>
            </Link>
            <Link href="/app/help">
              <div onClick={close} className="flex items-center gap-2.5 px-4 py-2.5 text-sm text-muted-foreground hover:text-foreground hover:bg-muted cursor-pointer transition-colors">
                <HelpCircle className="w-4 h-4" /> Help & Docs
              </div>
            </Link>
          </div>
          {/* Logout */}
          <div className="border-t border-border">
            <div
              onClick={() => { close(); logout(); }}
              className="flex items-center gap-2.5 px-4 py-2.5 text-sm text-muted-foreground hover:text-destructive hover:bg-muted cursor-pointer transition-colors"
            >
              <LogOut className="w-4 h-4" /> Log out
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

export default function DashboardLayout({ children }: { children: React.ReactNode }) {
  const [location] = useLocation();
  const [isMobileOpen, setIsMobileOpen] = useState(false);
  const [showOnboarding, setShowOnboarding] = useState(false);
  const { user, logout, token, projectId, isNewUser, onboardingCompleted, needsProfile, markProfileComplete } = useAuth();

  // Show onboarding wizard for new users who haven't completed it yet
  const shouldShowOnboarding = (isNewUser || !onboardingCompleted) && isNewUser;

  const { data: projects = [] } = useQuery<Project[]>({
    queryKey: ["/api/projects"],
    queryFn: async () => {
      const res = await fetch("/api/projects", {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
      });
      return res.ok ? res.json() : [];
    },
    staleTime: 30_000,
  });
  const currentProject = projects.find((p) => p.id === projectId);
  const botType = currentProject?.bot_type ?? "rag_faq";

  const typeNavItems = botType === "agentic" ? AGENTIC_NAV_ITEMS : RAG_NAV_ITEMS;
  // Insert type-specific items after Behavior (index 2 in BASE_NAV_ITEMS)
  const NAV_ITEMS = [
    ...BASE_NAV_ITEMS.slice(0, 3),
    ...typeNavItems,
    ...BASE_NAV_ITEMS.slice(3),
  ];

  const closeMobile = () => setIsMobileOpen(false);

  return (
    <div className="min-h-screen bg-background flex selection:bg-primary/20">
      {/* Profile step for Google/GitHub users (collects what the signup form would).
          Shows first; the product onboarding wizard follows once it's done. */}
      {needsProfile && <ProfileSetup onDone={markProfileComplete} />}

      {/* Onboarding wizard (shown once on first login) */}
      {!needsProfile && (shouldShowOnboarding || showOnboarding) && (
        <OnboardingWizard onDone={() => setShowOnboarding(false)} />
      )}

      {/* Desktop Sidebar */}
      <aside className="hidden lg:flex w-64 flex-col fixed inset-y-0 border-r border-border bg-card/30 backdrop-blur-xl z-20">
        <NavContent
          token={token}
          location={location}
          navItems={NAV_ITEMS}
          bottomNavItems={BOTTOM_NAV_ITEMS}
          onSelect={closeMobile}
        />
      </aside>

      {/* Desktop Top Bar, bot-type toggle on the LEFT,
          notifications / theme / profile on the RIGHT.
          Feedback + Help moved INSIDE the ProfileMenu dropdown to keep
          the top bar uncluttered (and to match mobile, which has no room
          for separate pills). */}
      <div className="hidden lg:flex fixed top-0 left-64 right-0 h-14 border-b border-border bg-background/80 backdrop-blur-md z-10 items-center justify-between px-6 gap-3">
        {/* Left cluster */}
        <div className="flex items-center gap-3">
          <AgenticToggle token={token} projectId={projectId} />
        </div>

        {/* Right cluster */}
        <div className="flex items-center gap-3">
          <NotificationBell />
          <ThemeToggle />
          <ProfileMenu user={user} logout={logout} token={token} variant="desktop" />
        </div>
      </div>

      {/* Mobile Header, packing everything onto a 360 px phone means
          dropping the "BotPlexus" wordmark below sm (logo alone is enough
          for brand recognition) and using minimal padding / gaps.
          Help + Feedback are NOT in this bar, they live at the bottom of
          the slide-out drawer (MOBILE_BOTTOM_NAV_ITEMS). */}
      <div className="lg:hidden fixed top-0 left-0 right-0 h-14 border-b border-border bg-background/80 backdrop-blur-md z-30 flex items-center gap-1.5 px-2">
        {/* Left cluster, logo + (optional) wordmark + agentic toggle */}
        <Link href="/app/widget">
          <div className="w-9 h-9 flex items-center justify-center rounded-lg flex-shrink-0 cursor-pointer">
            <img src="/favicon.svg" alt="BotPlexus logo" className="w-8 h-8 rounded-lg" />
          </div>
        </Link>
        {/* Wordmark hidden on mobile, logo alone is recognizable enough
            and dropping the text leaves room for the AgenticToggle plus
            the 3-icon right cluster on a 320 px iPhone SE. */}
        <div className="flex-shrink min-w-0">
          <AgenticToggle token={token} projectId={projectId} />
        </div>

        {/* Spacer pushes the right cluster to the edge */}
        <div className="flex-1" />

        {/* Right cluster, gap-0.5 keeps the 4 icons fitting on a 320 px
            iPhone SE. Profile sits at the far right (per the spec: "top
            right most, even before the 3 lines", interpreted as "rightmost
            position"); Help / Feedback / Settings / Logout all live inside
            its dropdown so the cluster only needs 4 round icons. */}
        <div className="flex items-center gap-0.5 flex-shrink-0">
          <NotificationBell />
          <ThemeToggle />
          <Sheet open={isMobileOpen} onOpenChange={setIsMobileOpen}>
            <SheetTrigger asChild>
              <Button variant="ghost" size="icon" className="w-9 h-9">
                <Menu className="w-5 h-5" />
              </Button>
            </SheetTrigger>
            <SheetContent side="left" className="p-0 w-64 bg-card border-r-white/10">
              <NavContent
                token={token}
                location={location}
                navItems={NAV_ITEMS}
                bottomNavItems={BOTTOM_NAV_ITEMS}
                onSelect={closeMobile}
              />
            </SheetContent>
          </Sheet>
          <ProfileMenu user={user} logout={logout} token={token} variant="mobile" />
        </div>
      </div>

      {/* Main Content Area
          min-w-0 on <main> is load-bearing: flex items default to
          min-width:auto, which lets any wide child grow <main> past the
          viewport. When that happens the document gets a horizontal
          scrollbar but the sidebar/header (position:fixed) stay locked to
          the viewport, so the visible page looks "zoomed in" and shifted.
          Setting min-w-0 lets flex shrink <main> back to the available
          width; overflow-x-hidden on the inner wrapper makes any
          legitimately-wide content (wide tables, long unbreakable strings)
          clip at the page rather than horizontally scrolling the whole app. */}
      <main className="flex-1 min-w-0 lg:pl-64 pt-14">
        <LowQueryBanner />
        <div className="max-w-6xl mx-auto p-6 lg:p-10 min-h-[calc(100vh-3.5rem)] overflow-x-hidden">
          {/* key={projectId} remounts the active page whenever the user switches
              projects, so every page re-initializes its data for the newly
              selected chatbot (paired with queryClient.clear() in setProjectId). */}
          {/* Keyed by project + route: a crash is isolated to the current page and
              navigating to another page (or switching project) resets the boundary
              so one broken page can't get the dashboard stuck on the error screen. */}
          <ErrorBoundary key={(projectId ?? "none") + ":" + location}>
            {children}
          </ErrorBoundary>
        </div>
      </main>

      {/* Auto modal, opens when balance hits 0 */}
      <AutoQueriesExhausted />
    </div>
  );
}
