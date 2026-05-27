import { Badge } from "@/components/ui/badge";
import type { AccountStatus, PlanTier, TicketPriority, TicketStatus } from "@/lib/types";

export function AccountStatusPill({ status }: { status: AccountStatus }) {
  const v = status === "active" ? "success" : status === "suspended" ? "warning" : "destructive";
  return <Badge variant={v}>{status}</Badge>;
}

export function TicketStatusPill({ status }: { status: TicketStatus }) {
  const map: Record<TicketStatus, "secondary" | "warning" | "success" | "outline"> = {
    open: "warning",
    in_progress: "secondary",
    resolved: "success",
    closed: "outline",
  };
  return <Badge variant={map[status]}>{status.replace("_", " ")}</Badge>;
}

export function PriorityPill({ priority }: { priority: TicketPriority }) {
  const map: Record<TicketPriority, "outline" | "secondary" | "warning" | "destructive"> = {
    low: "outline",
    medium: "secondary",
    high: "warning",
    urgent: "destructive",
  };
  return <Badge variant={map[priority]}>{priority}</Badge>;
}

export function PlanPill({ plan }: { plan: PlanTier }) {
  const lbl = plan.charAt(0).toUpperCase() + plan.slice(1);
  return <Badge variant={plan === "free" ? "outline" : "secondary"}>{lbl}</Badge>;
}
