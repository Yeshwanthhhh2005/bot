import type { ReactNode } from "react";
import { ArrowDownRight, ArrowUpRight } from "lucide-react";
import { Card } from "@/components/ui/card";
import { cn } from "@/lib/utils";

export function MetricCard({
  label,
  value,
  delta,
  hint,
  icon,
  loading,
}: {
  label: string;
  value: ReactNode;
  delta?: number;
  hint?: string;
  icon?: ReactNode;
  loading?: boolean;
}) {
  const up = (delta ?? 0) >= 0;
  return (
    <Card className="p-5 flex flex-col gap-2 hover:shadow-md transition-shadow">
      <div className="flex items-start justify-between">
        <span className="text-xs uppercase tracking-wider text-muted-foreground font-medium">{label}</span>
        {icon && <span className="text-muted-foreground">{icon}</span>}
      </div>
      <div className="text-2xl font-bold leading-none tracking-tight tabular-nums">
        {loading ? <span className="inline-block h-7 w-24 rounded bg-muted animate-pulse" /> : value}
      </div>
      <div className="flex items-center justify-between text-xs">
        {delta !== undefined ? (
          <span className={cn("inline-flex items-center gap-1 font-medium", up ? "text-[hsl(var(--success))]" : "text-destructive")}>
            {up ? <ArrowUpRight className="h-3 w-3" /> : <ArrowDownRight className="h-3 w-3" />}
            {up ? "+" : ""}
            {delta}%
          </span>
        ) : (
          <span />
        )}
        {hint && <span className="text-muted-foreground">{hint}</span>}
      </div>
    </Card>
  );
}
