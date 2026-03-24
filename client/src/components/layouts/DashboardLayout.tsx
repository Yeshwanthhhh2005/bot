import { Link, useLocation } from "wouter";
import {
  Bot,
  Code,
  UploadCloud,
  BarChart,
  Zap,
  Palette,
  Brain,
  CreditCard,
  Settings as SettingsIcon,
  LogOut,
  Menu,
  MessageSquare,
  Key,
} from "lucide-react";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { ThemeToggle } from "@/components/theme-toggle";
import { Sheet, SheetContent, SheetTrigger } from "@/components/ui/sheet";
import { useAuth } from "@/hooks/useAuth";

const NAV_ITEMS = [
  { name: "Embedded Widget", href: "/app/widget", icon: Code },
  { name: "File Upload", href: "/app/upload", icon: UploadCloud },
  { name: "Query Analytics", href: "/app/analytics", icon: BarChart },
  { name: "Conversations", href: "/app/conversations", icon: MessageSquare },
  { name: "Performance", href: "/app/performance", icon: Zap },
  { name: "Customization", href: "/app/customization", icon: Palette },
  { name: "Behavior", href: "/app/behavior", icon: Brain },
  { name: "API Keys", href: "/app/api-keys", icon: Key },
  { name: "Pricing", href: "/app/pricing", icon: CreditCard },
  { name: "Settings", href: "/app/settings", icon: SettingsIcon },
];

export default function DashboardLayout({ children }: { children: React.ReactNode }) {
  const [location] = useLocation();
  const [isMobileOpen, setIsMobileOpen] = useState(false);
  const { user, logout } = useAuth();

  const NavContent = () => (
    <div className="flex flex-col h-full">
      <div className="p-6 flex items-center gap-3">
        <div className="w-8 h-8 rounded-lg bg-primary flex items-center justify-center">
          <Bot className="w-5 h-5 text-primary-foreground" />
        </div>
        <span className="font-semibold tracking-tight text-lg">botGPT</span>
      </div>

      <nav className="flex-1 px-3 space-y-1">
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
                    : "text-muted-foreground hover:bg-white/5 hover:text-foreground"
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

      <div className="p-4 mt-auto border-t border-white/5 space-y-1">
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
          className="flex items-center gap-3 px-3 py-3 rounded-lg hover:bg-white/5 cursor-pointer text-muted-foreground hover:text-destructive transition-colors"
        >
          <LogOut className="w-5 h-5" />
          <span className="text-sm font-medium">Log out</span>
        </div>
      </div>
    </div>
  );

  return (
    <div className="min-h-screen bg-background flex selection:bg-primary/20">
      {/* Desktop Sidebar */}
      <aside className="hidden lg:flex w-64 flex-col fixed inset-y-0 border-r border-white/5 bg-card/30 backdrop-blur-xl z-20">
        <NavContent />
      </aside>

      {/* Mobile Header */}
      <div className="lg:hidden fixed top-0 left-0 right-0 h-16 border-b border-white/5 bg-background/80 backdrop-blur-md z-30 flex items-center justify-between px-4">
        <div className="flex items-center gap-2">
          <div className="w-8 h-8 rounded-lg bg-primary flex items-center justify-center">
            <Bot className="w-5 h-5 text-primary-foreground" />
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