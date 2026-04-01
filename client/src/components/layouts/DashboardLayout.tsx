import { Link, useLocation } from "wouter";
import {
  Code, UploadCloud, BarChart, Zap, Palette, Brain,
  CreditCard, Settings as SettingsIcon, LogOut, Menu,
  MessageSquare, Key, PhoneForwarded, ChevronDown, Plus, Check,
  HelpCircle,
} from "lucide-react";
import { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { Button } from "@/components/ui/button";
import { ThemeToggle } from "@/components/theme-toggle";
import { Sheet, SheetContent, SheetTrigger } from "@/components/ui/sheet";
import {
  Dialog, DialogContent, DialogHeader, DialogTitle, DialogFooter,
} from "@/components/ui/dialog";
import { useAuth } from "@/hooks/useAuth";
import OnboardingWizard from "@/components/OnboardingWizard";

const NAV_ITEMS = [
  { name: "Embedded Widget", href: "/app/widget",        icon: Code },
  { name: "File Upload",     href: "/app/upload",        icon: UploadCloud },
  { name: "Query Analytics", href: "/app/analytics",     icon: BarChart },
  { name: "Conversations",   href: "/app/conversations", icon: MessageSquare },
  { name: "Handoffs",        href: "/app/handoffs",      icon: PhoneForwarded },
  { name: "Performance",     href: "/app/performance",   icon: Zap },
  { name: "Customization",   href: "/app/customization", icon: Palette },
  { name: "Behavior",        href: "/app/behavior",      icon: Brain },
  { name: "API Keys",        href: "/app/api-keys",      icon: Key },
  { name: "Pricing",         href: "/app/pricing",       icon: CreditCard },
  { name: "Settings",        href: "/app/settings",      icon: SettingsIcon },
];

const BOTTOM_NAV_ITEMS = [
  { name: "Help & Docs",     href: "/app/help",          icon: HelpCircle },
];

interface Project { id: string; name: string; }

function ProjectSwitcher({ token }: { token: string | null }) {
  const queryClient = useQueryClient();
  const { projectId, setProjectId } = useAuth();
  const [open, setOpen] = useState(false);
  const [createOpen, setCreateOpen] = useState(false);
  const [newName, setNewName] = useState("");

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
        body: JSON.stringify({ name }),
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
                <button
                  key={p.id}
                  onClick={() => handleSelect(p)}
                  className="w-full flex items-center gap-2.5 px-3 py-2 text-sm hover:bg-muted transition-colors text-left"
                >
                  <div className="w-5 h-5 rounded bg-primary/15 flex items-center justify-center shrink-0">
                    <span className="text-[10px] font-bold text-primary">{p.name[0].toUpperCase()}</span>
                  </div>
                  <span className="flex-1 truncate">{p.name}</span>
                  {p.id === projectId && <Check className="w-3.5 h-3.5 text-primary shrink-0" />}
                </button>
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

      <Dialog open={createOpen} onOpenChange={setCreateOpen}>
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
    </>
  );
}

export default function DashboardLayout({ children }: { children: React.ReactNode }) {
  const [location] = useLocation();
  const [isMobileOpen, setIsMobileOpen] = useState(false);
  const [showOnboarding, setShowOnboarding] = useState(false);
  const { user, logout, token, isNewUser, onboardingCompleted } = useAuth();

  // Show onboarding wizard for new users who haven't completed it yet
  const shouldShowOnboarding = (isNewUser || !onboardingCompleted) && isNewUser;

  const NavContent = () => (
    <div className="flex flex-col h-full">
      <div className="p-6 pb-4 flex items-center gap-3">
        <div className="w-8 h-8 flex items-center justify-center">
          <img src="/favicon.svg" alt="botGPT logo" className="w-8 h-8 rounded-lg" />
        </div>
        <span className="font-semibold tracking-tight text-lg">botGPT</span>
      </div>

      <ProjectSwitcher token={token} />

      <nav className="flex-1 px-3 space-y-1 overflow-y-auto">
        {NAV_ITEMS.map((item) => {
          const isActive =
            location === item.href ||
            (item.href === "/app/widget" && (location === "/app" || location === "/app/"));
          return (
            <Link key={item.name} href={item.href}>
              <div
                className={`flex items-center gap-3 px-3 py-2.5 rounded-lg cursor-pointer transition-all duration-200 ${
                  isActive
                    ? "bg-primary/10 text-primary font-medium"
                    : "text-muted-foreground hover:bg-muted hover:text-foreground"
                }`}
                onClick={() => setIsMobileOpen(false)}
              >
                <item.icon className={`w-5 h-5 ${isActive ? "text-primary" : "opacity-70"}`} />
                <span className="text-sm">{item.name}</span>
              </div>
            </Link>
          );
        })}
      </nav>

      <div className="p-4 mt-auto border-t border-border space-y-1">
        {/* Bottom nav items (Help) */}
        {BOTTOM_NAV_ITEMS.map((item) => {
          const isActive = location === item.href;
          return (
            <Link key={item.name} href={item.href}>
              <div
                className={`flex items-center gap-3 px-3 py-2.5 rounded-lg cursor-pointer transition-all duration-200 ${
                  isActive
                    ? "bg-primary/10 text-primary font-medium"
                    : "text-muted-foreground hover:bg-muted hover:text-foreground"
                }`}
                onClick={() => setIsMobileOpen(false)}
              >
                <item.icon className={`w-5 h-5 ${isActive ? "text-primary" : "opacity-70"}`} />
                <span className="text-sm">{item.name}</span>
              </div>
            </Link>
          );
        })}

        {user && (
          <div className="px-3 py-2">
            <p className="text-xs text-muted-foreground truncate">{user.email}</p>
          </div>
        )}
        <div className="flex items-center justify-between px-3 py-2">
          <span className="text-xs text-muted-foreground">Theme</span>
          <ThemeToggle />
        </div>
        <div
          onClick={logout}
          className="flex items-center gap-3 px-3 py-3 rounded-lg hover:bg-muted cursor-pointer text-muted-foreground hover:text-destructive transition-colors"
        >
          <LogOut className="w-5 h-5" />
          <span className="text-sm font-medium">Log out</span>
        </div>
      </div>
    </div>
  );

  return (
    <div className="min-h-screen bg-background flex selection:bg-primary/20">
      {/* Onboarding wizard (shown once on first login) */}
      {(shouldShowOnboarding || showOnboarding) && (
        <OnboardingWizard onDone={() => setShowOnboarding(false)} />
      )}

      {/* Desktop Sidebar */}
      <aside className="hidden lg:flex w-64 flex-col fixed inset-y-0 border-r border-border bg-card/30 backdrop-blur-xl z-20">
        <NavContent />
      </aside>

      {/* Mobile Header */}
      <div className="lg:hidden fixed top-0 left-0 right-0 h-16 border-b border-border bg-background/80 backdrop-blur-md z-30 flex items-center justify-between px-4">
        <div className="flex items-center gap-2">
          <div className="w-8 h-8 flex items-center justify-center">
            <img src="/favicon.svg" alt="botGPT logo" className="w-8 h-8 rounded-lg" />
          </div>
          <span className="font-semibold tracking-tight text-lg">botGPT</span>
        </div>
        <div className="flex items-center gap-2">
          <ThemeToggle />
          <Sheet open={isMobileOpen} onOpenChange={setIsMobileOpen}>
            <SheetTrigger asChild>
              <Button variant="ghost" size="icon">
                <Menu className="w-5 h-5" />
              </Button>
            </SheetTrigger>
            <SheetContent side="left" className="p-0 w-64 bg-card border-r-white/10">
              <NavContent />
            </SheetContent>
          </Sheet>
        </div>
      </div>

      {/* Main Content Area */}
      <main className="flex-1 lg:pl-64 pt-16 lg:pt-0">
        <div className="max-w-6xl mx-auto p-6 lg:p-10 min-h-[calc(100vh-4rem)] lg:min-h-screen">
          {children}
        </div>
      </main>
    </div>
  );
}
