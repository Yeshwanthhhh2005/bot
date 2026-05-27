import { Link, useLocation } from "wouter";
import {
  LayoutDashboard,
  Users,
  CreditCard,
  BarChart3,
  Star,
  LifeBuoy,
  Bell,
  Settings as SettingsIcon,
  ScrollText,
  ShieldCheck,
} from "lucide-react";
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
  { href: "/analytics", label: "Platform Analytics", icon: BarChart3 },
  { href: "/reviews", label: "Reviews & Feedback", icon: Star, roles: ["super_admin", "support_admin"] },
  { href: "/complaints", label: "Complaints & Tickets", icon: LifeBuoy, roles: ["super_admin", "support_admin"] },
  { href: "/notifications", label: "Notifications", icon: Bell, roles: ["super_admin", "support_admin"] },
  { href: "/settings", label: "Platform Settings", icon: SettingsIcon, roles: ["super_admin"] },
  { href: "/audit", label: "Audit Logs", icon: ScrollText, roles: ["super_admin"] },
];

export function Sidebar() {
  const [location] = useLocation();
  const { user, can } = useAuth();

  const visible = NAV.filter((n) => !n.roles || can(n.roles));

  return (
    <aside className="hidden md:flex w-64 shrink-0 flex-col border-r border-border bg-card">
      <div className="flex h-16 items-center gap-2 px-6 border-b border-border">
        <div className="flex h-8 w-8 items-center justify-center rounded-md bg-primary text-primary-foreground">
          <ShieldCheck className="h-4 w-4" />
        </div>
        <div className="flex flex-col leading-tight">
          <span className="text-sm font-semibold">BotGPT</span>
          <span className="text-[10px] uppercase tracking-wider text-muted-foreground">Admin Console</span>
        </div>
      </div>

      <nav className="flex-1 overflow-y-auto p-3 space-y-1">
        {visible.map((item) => {
          const active = location === item.href || (item.href !== "/" && location.startsWith(item.href));
          const Icon = item.icon;
          return (
            <Link
              key={item.href}
              href={item.href}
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
    </aside>
  );
}
