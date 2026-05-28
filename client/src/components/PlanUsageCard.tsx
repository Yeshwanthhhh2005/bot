/**
 * Plan & Usage Summary Card — compact variant sized for the dashboard
 * sidebar slot above the "Help & Docs" link.
 *
 * Pulls live data from `/api/billing/usage` via the `usePlan()` hook (30 s
 * stale window, refetches on window focus). Displays:
 *   - Current plan name ("Free Plan", "Pro Plan", …)
 *   - Queries used / total
 *   - Remaining queries
 *   - A color-coded progress bar (green < 60%, amber 60-85%, red > 85%)
 *
 * Sized for a ~224 px sidebar column. The container is the parent's full
 * width; the card adapts its inner spacing to stay readable when narrow.
 * No hardcoded numbers — every value is derived from the API response.
 */
import { Link } from "wouter";
import { Package, Zap, LogIn, AlertCircle } from "lucide-react";
import { useAuth } from "@/hooks/useAuth";
import { usePlan } from "@/hooks/usePlan";

interface PlanUsageCardProps {
  className?: string;
}

function _formatNumber(n: number): string {
  return n.toLocaleString();
}

function _barColour(percent: number): { bar: string; text: string } {
  if (percent >= 85) {
    return { bar: "bg-rose-500",    text: "text-rose-600    dark:text-rose-400" };
  }
  if (percent >= 60) {
    return { bar: "bg-amber-500",   text: "text-amber-600   dark:text-amber-400" };
  }
  return   { bar: "bg-emerald-500", text: "text-emerald-600 dark:text-emerald-400" };
}

export function PlanUsageCard({ className = "" }: PlanUsageCardProps) {
  const { token } = useAuth();
  const { planName, usage, isLoading } = usePlan();

  // Skeleton while the query is in flight. Same shape as the real card so
  // there's no layout shift when data arrives.
  if (isLoading) {
    return (
      <div
        className={`rounded-xl border border-border bg-card p-3 animate-pulse ${className}`}
        aria-busy="true"
      >
        <div className="h-3 w-20 bg-muted rounded mb-2" />
        <div className="h-3 w-28 bg-muted rounded mb-3" />
        <div className="h-1.5 w-full bg-muted rounded mb-2" />
        <div className="h-2.5 w-24 bg-muted rounded" />
      </div>
    );
  }

  // Three "empty" branches — each renders SOMETHING visible instead of null,
  // so a missing card is never silently invisible. (We learned this the hard
  // way: returning null made the slot vanish with no feedback, which looked
  // identical to "feature is broken" vs "you're not signed in".)

  if (!token) {
    // Not signed in — link to the login page so the slot is still useful.
    return (
      <Link
        href="/login"
        className={`block rounded-xl border border-border bg-card p-3 hover:bg-muted/40 transition-colors ${className}`}
      >
        <div className="flex items-center gap-2">
          <div className="w-6 h-6 rounded-md bg-muted flex items-center justify-center shrink-0">
            <LogIn className="w-3.5 h-3.5 text-muted-foreground" />
          </div>
          <div className="min-w-0 flex-1">
            <p className="text-[10px] uppercase tracking-wide text-muted-foreground font-medium leading-none">
              Plan & Usage
            </p>
            <p className="text-sm font-medium leading-tight mt-0.5">Sign in</p>
          </div>
        </div>
        <p className="text-[11px] text-muted-foreground mt-2">
          Log in to see your remaining queries.
        </p>
      </Link>
    );
  }

  if (!usage?.queries) {
    // Token present but the usage endpoint didn't return data — most likely
    // a transient 401/500 or a new account where the subscription row hasn't
    // been seeded yet. Render a "loading state" prompt so the user knows the
    // slot exists and can refresh if needed.
    return (
      <div
        className={`rounded-xl border border-border bg-card p-3 ${className}`}
        title="Usage data unavailable — try refreshing the page."
      >
        <div className="flex items-center gap-2">
          <div className="w-6 h-6 rounded-md bg-amber-500/10 flex items-center justify-center shrink-0">
            <AlertCircle className="w-3.5 h-3.5 text-amber-500" />
          </div>
          <div className="min-w-0 flex-1">
            <p className="text-[10px] uppercase tracking-wide text-muted-foreground font-medium leading-none">
              Plan & Usage
            </p>
            <p className="text-sm font-medium leading-tight mt-0.5">
              {planName ? `${planName} Plan` : "Loading…"}
            </p>
          </div>
        </div>
        <p className="text-[11px] text-muted-foreground mt-2">
          Usage info loading — refresh if it doesn't appear.
        </p>
      </div>
    );
  }

  const { used, limit, remaining, percent } = usage.queries;
  const safePercent = Math.min(100, Math.max(0, percent ?? 0));
  const { bar, text } = _barColour(safePercent);

  const displayPlanName = planName
    ? planName.toLowerCase().endsWith("plan")
      ? planName
      : `${planName} Plan`
    : "Free Plan";

  return (
    <Link
      href="/app/pricing"
      title={`${displayPlanName} — ${_formatNumber(remaining)} queries remaining`}
      className={`block rounded-xl border border-border bg-card p-3 hover:bg-muted/40 transition-colors ${className}`}
      aria-label={`${displayPlanName}, ${Math.round(safePercent)} percent of quota used, ${_formatNumber(remaining)} queries remaining`}
    >
      {/* Plan header */}
      <div className="flex items-center gap-2">
        <div className="w-6 h-6 rounded-md bg-primary/10 flex items-center justify-center shrink-0">
          <Package className="w-3.5 h-3.5 text-primary" />
        </div>
        <div className="min-w-0 flex-1">
          <p className="text-[10px] uppercase tracking-wide text-muted-foreground font-medium leading-none">
            Current Plan
          </p>
          <p className="text-sm font-semibold leading-tight truncate mt-0.5">
            {displayPlanName}
          </p>
        </div>
      </div>

      {/* Usage line */}
      <div className="mt-3 flex items-center justify-between text-xs">
        <div className="flex items-center gap-1.5 text-muted-foreground">
          <Zap className="w-3 h-3 text-muted-foreground/70" />
          <span>Queries</span>
        </div>
        <span className="font-semibold tabular-nums">
          {_formatNumber(used)} / {_formatNumber(limit)}
        </span>
      </div>

      {/* Progress bar */}
      <div
        role="progressbar"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={Math.round(safePercent)}
        className="mt-1.5 h-1.5 w-full bg-muted rounded-full overflow-hidden"
      >
        <div
          className={`h-full ${bar} transition-all duration-300`}
          style={{ width: `${safePercent}%` }}
        />
      </div>

      {/* Bottom: percent + remaining */}
      <div className="mt-1.5 flex items-center justify-between text-[10px] leading-tight">
        <span className={`font-semibold ${text}`}>
          {Math.round(safePercent)}% used
        </span>
        <span className="text-muted-foreground">
          <span className="font-semibold text-foreground tabular-nums">
            {_formatNumber(remaining)}
          </span>{" "}
          left
        </span>
      </div>
    </Link>
  );
}

export default PlanUsageCard;
