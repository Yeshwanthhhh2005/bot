import { useEffect, useState } from "react";
import { motion } from "framer-motion";
import { Link } from "wouter";
import { StatCardsSkeleton, ChartSkeleton } from "@/components/skeletons";
import {
  BarChart2, Zap, FileText, FolderOpen, Key,
  CheckCircle2, XCircle, ArrowUpRight, Loader2,
  AlertTriangle,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { useAuth } from "@/hooks/useAuth";
import { supportLabel } from "@/lib/plans";

interface QueryBalance {
  remaining: number;
  purchased: number;
  used: number;
  current_bundle?: number;
}

interface UsageData {
  plan: string;
  plan_name: string;
  status: string;
  queries: QueryBalance;
  features: {
    streaming: boolean;
    handoff: boolean;
    export: boolean;
    remove_branding: boolean;
    url_scraping: boolean;
    max_file_size_mb: number;
    max_scrape_pages: number;
    rate_limit_per_min: number;
    themes: string;
    support: string;
    api_keys?: number;
  };
}

function FeatureRow({ label, value }: { label: string; value: React.ReactNode }) {
  return (
    <div className="flex items-center justify-between py-2.5 border-b border-border last:border-0">
      <span className="text-sm text-muted-foreground">{label}</span>
      <span className="text-sm font-medium text-right">{value}</span>
    </div>
  );
}

function BoolFeature({ enabled }: { enabled: boolean }) {
  return enabled ? (
    <span className="flex items-center gap-1 text-emerald-600">
      <CheckCircle2 className="w-4 h-4" /> Included
    </span>
  ) : (
    <span className="flex items-center gap-1 text-muted-foreground">
      <XCircle className="w-4 h-4" /> Not included
    </span>
  );
}

export default function Usage() {
  const { token } = useAuth();
  const [data, setData] = useState<UsageData | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    if (!token) return;
    fetch("/api/billing/usage", {
      headers: { Authorization: `Bearer ${token}` },
    })
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => { if (d) setData(d); })
      .catch(() => {})
      .finally(() => setLoading(false));
  }, [token]);

  const balance = data?.queries;
  // Total available this cycle = top-ups purchased + the plan's base quota
  // (current_bundle, e.g. 25 free / 1000 starter). Was hardcoded to 15, which
  // was both stale (free is 25) and wrong for paid plans.
  const totalEver = balance ? balance.purchased + (balance.current_bundle ?? 25) : 25;
  const percentUsed = totalEver > 0 ? Math.min(100, (balance?.used ?? 0) / totalEver * 100) : 0;
  const lowBalance = !!balance && balance.remaining > 0 && balance.remaining < 50;
  const noBalance = !!balance && balance.remaining <= 0;

  return (
    <motion.div
      initial={{ opacity: 0, y: 10 }}
      animate={{ opacity: 1, y: 0 }}
      className="space-y-8 max-w-4xl"
    >
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div className="flex items-center gap-3">
          <div className="w-10 h-10 rounded-xl bg-muted border border-border flex items-center justify-center">
            <BarChart2 className="w-5 h-5 text-muted-foreground" />
          </div>
          <div>
            <h1 className="text-3xl font-semibold tracking-tight">Usage</h1>
            <p className="text-muted-foreground mt-1 text-sm">
              Your query balance and plan features. Queries never expire.
            </p>
          </div>
        </div>
        <Link href="/app/pricing">
          <Button size="sm" className="rounded-full gap-1.5">
            Buy More Queries
            <ArrowUpRight className="w-4 h-4" />
          </Button>
        </Link>
      </div>

      {loading ? (
        <div className="space-y-6">
          <StatCardsSkeleton count={3} />
          <ChartSkeleton />
        </div>
      ) : !data ? (
        <p className="text-muted-foreground text-sm">Failed to load usage data.</p>
      ) : (
        <>
          {/* Headline balance card */}
          <div
            className={`rounded-2xl border p-6 ${
              noBalance
                ? "border-rose-500/30 bg-rose-500/5"
                : lowBalance
                ? "border-amber-500/30 bg-amber-500/5"
                : "border-border bg-card"
            }`}
          >
            <div className="flex items-start justify-between mb-4">
              <div>
                <div className="flex items-center gap-2 text-muted-foreground text-xs uppercase tracking-wider font-semibold">
                  <Zap className="w-3.5 h-3.5" />
                  Query Balance
                </div>
                <div className="mt-2 flex items-baseline gap-2">
                  <span className="text-5xl font-extrabold tracking-tight tabular-nums">
                    {balance?.remaining.toLocaleString() ?? 0}
                  </span>
                  <span className="text-muted-foreground text-sm">
                    queries left
                  </span>
                </div>
                <p className="text-xs text-muted-foreground mt-2">
                  Current plan:{" "}
                  <span className="font-semibold text-foreground">
                    {data.plan_name}
                  </span>{" "}
                  · {balance?.purchased.toLocaleString() ?? 0} purchased lifetime
                  · {balance?.used.toLocaleString() ?? 0} used
                </p>
              </div>
              {(noBalance || lowBalance) && (
                <AlertTriangle
                  className={`w-6 h-6 ${
                    noBalance ? "text-rose-500" : "text-amber-500"
                  }`}
                />
              )}
            </div>

            {/* Lifetime usage bar */}
            <div className="space-y-1.5">
              <div className="w-full bg-muted rounded-full h-2 overflow-hidden">
                <div
                  className={`h-full rounded-full transition-all duration-500 ${
                    noBalance
                      ? "bg-rose-500"
                      : lowBalance
                      ? "bg-amber-500"
                      : "bg-emerald-500"
                  }`}
                  style={{ width: `${percentUsed}%` }}
                />
              </div>
              <p className="text-xs text-muted-foreground tabular-nums">
                {(balance?.used ?? 0).toLocaleString()} of {totalEver.toLocaleString()} used
              </p>
            </div>

            {noBalance && (
              <div className="mt-4 flex items-center gap-3">
                <Link href="/app/pricing">
                  <Button size="sm" className="rounded-full">
                    Buy More Queries
                  </Button>
                </Link>
                <span className="text-xs text-rose-600">
                  Querying is paused until you top up.
                </span>
              </div>
            )}
            {lowBalance && (
              <p className="text-xs text-amber-700 dark:text-amber-300 mt-3">
                Running low, top up to avoid an interruption.
              </p>
            )}
          </div>

          {/* Plan features */}
          <div>
            <h2 className="text-sm font-semibold text-muted-foreground uppercase tracking-wider mb-4">
              Plan Features & Limits
            </h2>
            <div className="rounded-2xl border border-border bg-card px-5 divide-y divide-border">
              <FeatureRow label="Max file size" value={`${data.features.max_file_size_mb} MB`} />
              <FeatureRow label="Rate limit" value={`${data.features.rate_limit_per_min} requests/min`} />
              <FeatureRow label="Streaming responses" value={<BoolFeature enabled={data.features.streaming} />} />
              <FeatureRow label="Human handoff" value={<BoolFeature enabled={data.features.handoff} />} />
              <FeatureRow label="Analytics export" value={<BoolFeature enabled={data.features.export} />} />
              <FeatureRow label="Remove branding" value={<BoolFeature enabled={data.features.remove_branding} />} />
              <FeatureRow
                label="URL scraping"
                value={
                  data.features.url_scraping ? (
                    <span className="flex items-center gap-1 text-emerald-600">
                      <CheckCircle2 className="w-4 h-4" />
                      {data.features.max_scrape_pages >= 99999
                        ? "Unlimited pages"
                        : `${data.features.max_scrape_pages} pages`}
                    </span>
                  ) : (
                    <BoolFeature enabled={false} />
                  )
                }
              />
              <FeatureRow
                label="Themes"
                value={
                  data.features.themes === "all_custom"
                    ? "All + Custom"
                    : data.features.themes === "all"
                    ? "All themes"
                    : "Limited themes"
                }
              />
              <FeatureRow
                label="Support"
                value={supportLabel(data.features.support) || "Community"}
              />
              {typeof data.features.api_keys === "number" && (
                <FeatureRow
                  label="API keys"
                  value={
                    data.features.api_keys === 0
                      ? "Not included"
                      : data.features.api_keys >= 9999
                      ? "Unlimited"
                      : String(data.features.api_keys)
                  }
                />
              )}
            </div>
          </div>
        </>
      )}
    </motion.div>
  );
}
