import { useState, useEffect } from "react";
import { motion } from "framer-motion";
import { Loader2, AlertCircle } from "lucide-react";
import { useAuth } from "@/hooks/useAuth";
import { StatCardsSkeleton, ChartSkeleton } from "@/components/skeletons";

interface PerformanceData {
  avg_response_time_ms: number | null;
  p95_response_time_ms: number | null;
  total_queries: number;
  period_start: string | null;
  period_end: string | null;
}

export default function Performance() {
  const [data, setData] = useState<PerformanceData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const { projectId, token } = useAuth();
  const pid = projectId ?? "";

  useEffect(() => {
    if (!pid) return;
    let cancelled = false;
    fetch(`/api/analytics/performance?project_id=${pid}&days=30`, {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    })
      .then((r) => {
        if (!r.ok) throw new Error(r.statusText);
        return r.json();
      })
      .then((raw: PerformanceData) => {
        if (cancelled) return;
        setData(raw);
      })
      .catch((e) => {
        if (cancelled) return;
        setError(e instanceof Error ? e.message : "Failed to load");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [pid, token]);

  const avgMs = data?.avg_response_time_ms;
  const p95Ms = data?.p95_response_time_ms;
  const total = data?.total_queries ?? 0;
  const avgSec = avgMs != null ? (avgMs / 1000).toFixed(2) : "—";
  const p95Sec = p95Ms != null ? (p95Ms / 1000).toFixed(2) : "—";

  return (
    <motion.div
      initial={{ opacity: 0, y: 10 }}
      animate={{ opacity: 1, y: 0 }}
      className="space-y-8 max-w-5xl"
    >
      <div>
        <h1 className="text-3xl font-semibold tracking-tight">System Performance</h1>
        <p className="text-muted-foreground mt-2">
          Average LLM response time, query volume, and system health.
        </p>
      </div>

      {loading && (
        <div className="space-y-6">
          <StatCardsSkeleton count={4} />
          <ChartSkeleton />
        </div>
      )}
      {error && (
        <div className="flex items-center gap-2 text-amber-500 bg-amber-500/10 rounded-lg px-4 py-3">
          <AlertCircle className="w-4 h-4 flex-shrink-0" />
          <span>Could not load performance data. Make sure the backend and database are running.</span>
        </div>
      )}

      {!loading && !error && (
        <div className="grid lg:grid-cols-3 gap-6">
          <div className="lg:col-span-2 glass-card rounded-2xl border-border p-8">
            <h3 className="text-lg font-medium mb-6">Response Times (last 30 days)</h3>
            <div className="grid sm:grid-cols-2 gap-6">
              <div>
                <p className="text-sm text-muted-foreground mb-1">Average LLM response time</p>
                <p className="text-2xl font-semibold">{avgSec}s</p>
                {data?.avg_response_time_ms != null && (
                  <p className="text-xs text-muted-foreground mt-1">
                    {data.avg_response_time_ms.toFixed(0)} ms
                  </p>
                )}
              </div>
              <div>
                <p className="text-sm text-muted-foreground mb-1">95th percentile</p>
                <p className="text-2xl font-semibold">{p95Sec}s</p>
                {data?.p95_response_time_ms != null && (
                  <p className="text-xs text-muted-foreground mt-1">
                    {data.p95_response_time_ms.toFixed(0)} ms
                  </p>
                )}
              </div>
            </div>
            <div className="mt-6 pt-6 border-t border-border">
              <p className="text-sm text-muted-foreground mb-1">Total queries in period</p>
              <p className="text-2xl font-semibold">{total.toLocaleString()}</p>
              {data?.period_start && data?.period_end && (
                <p className="text-xs text-muted-foreground mt-1">
                  {data.period_start}, {data.period_end}
                </p>
              )}
            </div>
          </div>

          <div className="glass-card rounded-2xl border-border p-8 flex flex-col">
            <h3 className="text-lg font-medium mb-6">Period</h3>
            <div className="flex-1 flex flex-col justify-center text-muted-foreground text-sm">
              {data?.period_start && data?.period_end ? (
                <p>{data.period_start}, {data.period_end}</p>
              ) : (
                <p>No data in the last 30 days.</p>
              )}
            </div>
          </div>
        </div>
      )}
    </motion.div>
  );
}
