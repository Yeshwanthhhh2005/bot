/**
 * Query balance UI. Two variants:
 *
 *   <QueryCounter />          — sidebar pill with "Queries Remaining: 342 / 700"
 *   <QueryCounter compact />  — small chat-input badge ("342 queries left")
 *
 * Auto-refreshes via React Query. Components elsewhere can force-refresh by
 * calling useQueryBalance().refresh() after a purchase webhook fires.
 */
import { Link } from "wouter";
import { Zap, AlertTriangle } from "lucide-react";

import { useQueryBalance } from "@/hooks/usePlan";

interface Props {
  compact?: boolean;
  className?: string;
}

export function QueryCounter({ compact = false, className = "" }: Props) {
  const { balance, isLoading } = useQueryBalance();
  if (isLoading || !balance) return null;

  const remaining = balance.remaining;
  const bundle = balance.current_bundle ?? 15;
  const isLow = remaining > 0 && remaining < 50;
  const isOut = remaining <= 0;

  // Colour ramps: green > 50, amber 1-49, red 0.
  const tone = isOut
    ? "text-rose-500 bg-rose-500/10 border-rose-500/30"
    : isLow
    ? "text-amber-500 bg-amber-500/10 border-amber-500/30"
    : "text-emerald-500 bg-emerald-500/10 border-emerald-500/30";

  if (compact) {
    return (
      <Link
        href="/app/pricing"
        className={`inline-flex items-center gap-1.5 px-2 py-1 rounded-full border text-xs font-medium ${tone} ${className}`}
        title={`${remaining} queries left`}
      >
        {isOut ? <AlertTriangle className="w-3 h-3" /> : <Zap className="w-3 h-3" />}
        <span>
          {isOut ? "0 queries" : `${remaining.toLocaleString()} left`}
        </span>
      </Link>
    );
  }

  return (
    <Link
      href="/app/pricing"
      className={`flex items-center gap-2 px-3 py-2 rounded-xl border text-sm font-medium transition-colors hover:opacity-90 ${tone} ${className}`}
    >
      {isOut ? (
        <AlertTriangle className="w-4 h-4 shrink-0" />
      ) : (
        <Zap className="w-4 h-4 shrink-0" />
      )}
      <span className="truncate">
        Queries Remaining:{" "}
        <span className="font-semibold tabular-nums">
          {remaining.toLocaleString()}
        </span>
        {bundle > 0 && (
          <span className="opacity-60">
            {" "}
            / {(balance.purchased + 15).toLocaleString()}
          </span>
        )}
      </span>
    </Link>
  );
}

/** Yellow banner shown when remaining queries < 50 but > 0. */
export function LowQueryBanner() {
  const { balance } = useQueryBalance();
  if (!balance) return null;
  const remaining = balance.remaining;
  if (remaining <= 0 || remaining >= 50) return null;

  return (
    <div className="flex items-start gap-3 px-4 py-3 mx-4 my-3 rounded-xl border border-amber-500/30 bg-amber-500/10 text-amber-700 dark:text-amber-300">
      <AlertTriangle className="w-5 h-5 shrink-0 mt-0.5" />
      <div className="flex-1 text-sm">
        <p className="font-semibold mb-0.5">Running low!</p>
        <p className="opacity-90">
          Only {remaining} {remaining === 1 ? "query" : "queries"} left.{" "}
          <Link
            href="/app/pricing"
            className="underline underline-offset-2 hover:text-amber-900 dark:hover:text-amber-100"
          >
            Top up to keep going.
          </Link>
        </p>
      </div>
    </div>
  );
}
