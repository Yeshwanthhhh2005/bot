import { Link, useLocation } from "wouter";
import {
  LayoutDashboard,
  Users,
  CreditCard,
  BarChart3,
  Star,
  LifeBuoy,
  Sparkles,
  DollarSign,
  Bell,
  Settings as SettingsIcon,
  ScrollText,
  ShieldCheck,
  Database,
  Mail,
  Tag,
  X,
} from "lucide-react";
import { useEffect } from "react";
import { cn } from "@/lib/utils";
import { useAuth } from "@/hooks/useAuth";
import type { AdminRole } from "@/lib/types";

type NavItem = {
  href: string;
  label: string;
  icon: React.ComponentType<{ className?: string }>;
  roles?: AdminRole[];
};

const NAV: NavItem[] = [
  { href: "/", label: "Overview", icon: LayoutDashboard },
  { href: "/users", label: "User Management", icon: Users, roles: ["super_admin", "support_admin"] },
  { href: "/subscriptions", label: "Subscriptions & Revenue", icon: CreditCard, roles: ["super_admin", "finance_admin"] },
  { href: "/pricing", label: "Pricing & Plans", icon: Tag, roles: ["super_admin", "finance_admin"] },
  { href: "/analytics", label: "Platform Analytics", icon: BarChart3 },
  { href: "/reviews", label: "Reviews & Feedback", icon: Star, roles: ["super_admin", "support_admin"] },
  { href: "/complaints", label: "Complaints & Tickets", icon: LifeBuoy, roles: ["super_admin", "support_admin"] },
  { href: "/custom-plans", label: "Custom Plans", icon: Sparkles, roles: ["super_admin", "finance_admin", "support_admin"] },
  { href: "/llm-usage", label: "LLM Cost & Usage", icon: DollarSign, roles: ["super_admin", "finance_admin", "analytics_admin"] },
  { href: "/database", label: "Database Health", icon: Database, roles: ["super_admin", "finance_admin", "analytics_admin"] },
  { href: "/marketing", label: "Email Marketing", icon: Mail, roles: ["super_admin"] },
  { href: "/notifications", label: "Notifications", icon: Bell, roles: ["super_admin", "support_admin"] },
  { href: "/settings", label: "Platform Settings", icon: SettingsIcon, roles: ["super_admin"] },
  { href: "/audit", label: "Audit Logs", icon: ScrollText, roles: ["super_admin"] },
];

// Shared body — used by both the desktop sidebar and the mobile drawer so
// nav stays in one place. `onNavigate` lets the mobile drawer auto-close
// when the user taps a link.
function NavBody({ onNavigate }: { onNavigate?: () => void }) {
  const [location] = useLocation();
  const { user, can } = useAuth();

  const visible = NAV.filter((n) => !n.roles || can(n.roles));

  return (
    <>
      <nav className="flex-1 overflow-y-auto p-3 space-y-1">
        {visible.map((item) => {
          const active = location === item.href || (item.href !== "/" && location.startsWith(item.href));
          const Icon = item.icon;
          return (
            <Link
              key={item.href}
              href={item.href}
              onClick={onNavigate}
              className={cn(
                "flex items-center gap-3 rounded-md px-3 py-2 text-sm font-medium transition-colors",
                active
                  ? "bg-primary text-primary-foreground"
                  : "text-muted-foreground hover:bg-accent hover:text-accent-foreground"
              )}
            >
              <Icon className="h-4 w-4" />
              <span>{item.label}</span>
            </Link>
          );
        })}
      </nav>

      <div className="border-t border-border p-3 text-xs text-muted-foreground">
        <div className="flex items-center justify-between">
          <span>Signed in as</span>
          <span className="text-[10px] uppercase font-semibold tracking-wider px-1.5 py-0.5 rounded bg-secondary text-secondary-foreground">
            {user?.role.replace("_", " ")}
          </span>
        </div>
        <div className="mt-1 truncate font-medium text-foreground">{user?.name}</div>
      </div>
    </>
  );
}

// Brand header — same on desktop sidebar and mobile drawer.
function SidebarBrand({ onClose }: { onClose?: () => void }) {
  return (
    <div className="flex h-16 items-center gap-2 px-6 border-b border-border">
      <div className="flex h-8 w-8 items-center justify-center rounded-md bg-primary text-primary-foreground">
        <ShieldCheck className="h-4 w-4" />
      </div>
      <div className="flex flex-col leading-tight flex-1 min-w-0">
        <span className="text-sm font-semibold">BotPlexus</span>
        <span className="text-[10px] uppercase tracking-wider text-muted-foreground">Admin Console</span>
      </div>
      {onClose && (
        <button
          onClick={onClose}
          aria-label="Close menu"
          className="md:hidden h-8 w-8 flex items-center justify-center rounded-md text-muted-foreground hover:bg-accent hover:text-accent-foreground"
        >
          <X className="h-4 w-4" />
        </button>
      )}
    </div>
  );
}

// Desktop sidebar — unchanged from the original visual; just refactored to
// share its body with the mobile drawer.
export function Sidebar() {
  return (
    <aside className="hidden md:flex w-64 shrink-0 flex-col border-r border-border bg-card">
      <SidebarBrand />
      <NavBody />
    </aside>
  );
}

// Mobile drawer — fixed overlay + sliding panel from the left. Closes when
// the user taps the backdrop, presses Escape, or selects a nav item.
export function MobileSidebar({ open, onClose }: { open: boolean; onClose: () => void }) {
  // Lock body scroll while the drawer is open so the page underneath doesn't
  // scroll behind the overlay (common mobile annoyance).
  useEffect(() => {
    if (!open) return;
    const prev = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", onKey);
    return () => {
      document.body.style.overflow = prev;
      window.removeEventListener("keydown", onKey);
    };
  }, [open, onClose]);

  return (
    <div
      className={cn(
        "md:hidden fixed inset-0 z-50",
        open ? "pointer-events-auto" : "pointer-events-none"
      )}
      aria-hidden={!open}
    >
      {/* Backdrop */}
      <div
        onClick={onClose}
        className={cn(
          "absolute inset-0 bg-black/50 backdrop-blur-sm transition-opacity duration-200",
          open ? "opacity-100" : "opacity-0"
        )}
      />
      {/* Panel */}
      <div
        className={cn(
          "absolute inset-y-0 left-0 w-72 max-w-[85vw] bg-card border-r border-border flex flex-col shadow-xl transition-transform duration-200",
          open ? "translate-x-0" : "-translate-x-full"
        )}
        role="dialog"
        aria-modal="true"
        aria-label="Navigation menu"
      >
        <SidebarBrand onClose={onClose} />
        <NavBody onNavigate={onClose} />
      </div>
    </div>
  );
}
