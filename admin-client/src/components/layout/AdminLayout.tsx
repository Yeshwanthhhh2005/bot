import { useState, type ReactNode } from "react";
import { MobileSidebar, Sidebar } from "./Sidebar";
import { Header } from "./Header";
import { AnnouncementStrip } from "../AnnouncementStrip";

export function AdminLayout({
  title,
  subtitle,
  actions,
  children,
}: {
  title: string;
  subtitle?: string;
  actions?: ReactNode;
  children: ReactNode;
}) {
  // Drawer state lives at the layout level so Header (the hamburger trigger)
  // and MobileSidebar (the drawer body) can both reach it without a context.
  const [mobileNavOpen, setMobileNavOpen] = useState(false);

  return (
    <div className="flex min-h-screen bg-background">
      <Sidebar />
      <MobileSidebar open={mobileNavOpen} onClose={() => setMobileNavOpen(false)} />
      <div className="flex flex-1 flex-col min-w-0">
        <Header
          title={title}
          subtitle={subtitle}
          actions={actions}
          onOpenMobileNav={() => setMobileNavOpen(true)}
        />
        <AnnouncementStrip />
        <main className="flex-1 overflow-x-hidden">
          {/* Tighten padding on phones — p-6 (24px) eats too much of a 360 px
              viewport and pushes content edges off-screen on tight grids. */}
          <div className="mx-auto max-w-[1400px] p-4 sm:p-6">{children}</div>
        </main>
      </div>
    </div>
  );
}
