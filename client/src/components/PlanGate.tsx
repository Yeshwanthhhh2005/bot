import { ReactNode } from "react";
import { Link } from "wouter";
import { Sparkles } from "lucide-react";
import { usePlan } from "@/hooks/usePlan";
import { Skeleton } from "@/components/ui/skeleton";

interface PlanGateProps {
  feature: string;
  children: ReactNode;
  fallback?: ReactNode;
}

function DefaultFallback() {
  return (
    <div className="glass-card rounded-2xl border-border p-10 flex flex-col items-center justify-center text-center gap-4">
      <div className="w-12 h-12 rounded-2xl bg-primary/10 flex items-center justify-center">
        <Sparkles className="w-6 h-6 text-primary" />
      </div>
      <div className="space-y-1">
        <p className="font-medium text-foreground">This feature requires a paid plan</p>
        <p className="text-sm text-muted-foreground">Upgrade your plan to unlock this feature.</p>
      </div>
      <Link href="/app/pricing">
        <a className="inline-flex items-center gap-1.5 px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm font-medium hover:bg-primary/90 transition-colors">
          View Plans
        </a>
      </Link>
    </div>
  );
}

export function PlanGate({ feature, children, fallback }: PlanGateProps) {
  const { canUse, isLoading } = usePlan();

  if (isLoading) {
    return <Skeleton className="h-32 w-full rounded-2xl" />;
  }

  if (!canUse(feature)) {
    return <>{fallback ?? <DefaultFallback />}</>;
  }

  return <>{children}</>;
}
