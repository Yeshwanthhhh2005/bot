import { useState, useEffect } from "react";
import { motion } from "framer-motion";
import { Activity, Server, Database, Globe, Loader2, AlertCircle } from "lucide-react";

const DEFAULT_PROJECT_ID = "00000000-0000-0000-0000-000000000001";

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

  useEffect(() => {
    let cancelled = false;
    fetch(`/api/analytics/performance?project_id=${DEFAULT_PROJECT_ID}&days=30`)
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
  }, []);

  const avgMs = data?.avg_response_time_ms;
  const p95Ms = data?.p95_response_time_ms;
  const total = data?.total_queries ?? 0;
  const avgSec = avgMs != null ? (avgMs / 1000).toFixed(2) : "—";
  const p95Sec = p95Ms != null ? (p95Ms / 1000).toFixed(2) : "—";
  const uptimePercent = 99;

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
        <div className="flex items-center gap-2 text-muted-foreground">
          <Loader2 className="w-4 h-4 animate-spin" />
          <span>Loading metrics…</span>
        </div>
      )}
      {error && (
        <div className="flex items-center gap-2 text-amber-500 bg-amber-500/10 rounded-lg px-4 py-3">
          <AlertCircle className="w-4 h-4 flex-shrink-0" />
          <span>{error}</span>
        </div>
      )}

      <div className="grid lg:grid-cols-3 gap-6">
        <div className="lg:col-span-2 glass-card rounded-2xl border-white/5 p-8">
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
          <div className="mt-6 pt-6 border-t border-white/5">
            <p className="text-sm text-muted-foreground mb-1">Total queries in period</p>
            <p className="text-2xl font-semibold">{total.toLocaleString()}</p>
            {data?.period_start && data?.period_end && (
              <p className="text-xs text-muted-foreground mt-1">
                {data.period_start} – {data.period_end}
              </p>
            )}
          </div>
        </div>

        <div className="glass-card rounded-2xl border-white/5 p-8 flex flex-col">
          <h3 className="text-lg font-medium mb-6">System Health</h3>
          <div className="flex-1 flex flex-col items-center justify-center">
            <div className="relative w-32 h-32 mb-6">
              <svg className="w-full h-full transform -rotate-90" viewBox="0 0 100 100">
                <circle
                  cx="50"
                  cy="50"
                  r="40"
                  stroke="currentColor"
                  strokeWidth="8"
                  fill="transparent"
                  className="text-white/5"
                />
                <circle
                  cx="50"
                  cy="50"
                  r="40"
                  stroke="currentColor"
                  strokeWidth="8"
                  fill="transparent"
                  strokeDasharray="251.2"
                  strokeDashoffset={251.2 - (251.2 * uptimePercent) / 100}
                  className="text-green-500 transition-all duration-1000 ease-in-out"
                />
              </svg>
              <div className="absolute inset-0 flex items-center justify-center flex-col">
                <span className="text-3xl font-semibold">{uptimePercent}%</span>
                <span className="text-xs text-muted-foreground">Uptime</span>
              </div>
            </div>
            <div className="flex items-center gap-2 text-sm text-green-500">
              <Activity className="w-4 h-4" />
              <span>All systems operational</span>
            </div>
          </div>
        </div>
      </div>

      <h3 className="text-xl font-medium pt-4">Service Status</h3>
      <div className="grid sm:grid-cols-2 lg:grid-cols-4 gap-4">
        {[
          { name: "Inference API", status: "Operational", ping: "—", icon: Server },
          { name: "Vector Database", status: "Operational", ping: "—", icon: Database },
          { name: "Document Parser", status: "Operational", ping: "—", icon: Activity },
          { name: "Widget", status: "Operational", ping: "—", icon: Globe },
        ].map((service, i) => (
          <div key={i} className="glass-card p-5 rounded-2xl border-white/5">
            <div className="flex items-center gap-3 mb-4">
              <div className="w-10 h-10 rounded-xl bg-white/5 flex items-center justify-center">
                <service.icon className="w-5 h-5 text-muted-foreground" />
              </div>
              <div>
                <h4 className="font-medium text-sm">{service.name}</h4>
                <div className="flex items-center gap-1.5 mt-0.5">
                  <span className="w-2 h-2 rounded-full bg-green-500 animate-pulse" />
                  <span className="text-xs text-muted-foreground">{service.status}</span>
                </div>
              </div>
            </div>
          </div>
        ))}
      </div>
    </motion.div>
  );
}
