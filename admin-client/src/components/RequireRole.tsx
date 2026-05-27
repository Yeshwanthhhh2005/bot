import type { ReactNode } from "react";
import { useAuth } from "@/hooks/useAuth";
import { ShieldAlert } from "lucide-react";
import type { AdminRole } from "@/lib/types";

export function RequireRole({ roles, children }: { roles: AdminRole[]; children: ReactNode }) {
  const { can } = useAuth();
  if (!can(roles)) {
    return (
      <div className="flex flex-col items-center justify-center py-20 text-center">
        <ShieldAlert className="h-10 w-10 text-muted-foreground mb-3" />
        <h2 className="text-lg font-semibold">Access denied</h2>
        <p className="text-sm text-muted-foreground max-w-sm">
          This section is restricted. Ask a Super Admin to grant the required role.
        </p>
      </div>
    );
  }
  return <>{children}</>;
}
