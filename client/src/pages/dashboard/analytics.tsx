import { useState, useEffect } from "react";
import { motion } from "framer-motion";
import {
  AreaChart,
  Area,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  ResponsiveContainer,
} from "recharts";
import { MessageSquare, Clock, Loader2, AlertCircle } from "lucide-react";

const DEFAULT_PROJECT_ID = "00000000-0000-0000-0000-000000000001";

type DateRange = "7" | "30" | "90";

function formatDate(d: Date): string {
  return d.toISOString().slice(0, 10);
}

function formatDayLabel(dateStr: string): string {
  const d = new Date(dateStr);
  return d.toLocaleDateString("en-US", { month: "short", day: "numeric" });
}

interface AnalyticsData {
  queries_by_day: { date: string; count: number }[];
  top_questions: { question: string; count: number }[];
  total_queries: number;
  avg_response_time_ms: number | null;
}

const SAMPLE_DATA: AnalyticsData = {
  queries_by_day: [
    { date: "2025-01-01", count: 40 },
    { date: "2025-01-02", count: 55 },
    { date: "2025-01-03", count: 38 },
    { date: "2025-01-04", count: 62 },
    { date: "2025-01-05", count: 71 },
    { date: "2025-01-06", count: 48 },
    { date: "2025-01-07", count: 80 },
  ],
  top_questions: [
    { question: "How do I reset my password?", count: 12 },
    { question: "What are your pricing plans?", count: 8 },
    { question: "How do I contact support?", count: 5 },
    { question: "Where is my invoice?", count: 4 },
    { question: "How do I cancel?", count: 3 },
  ],
  total_queries: 394,
  avg_response_time_ms: 820,
};

export default function Analytics() {
  const [range, setRange] = useState<DateRange>("30");
  const [data, setData] = useState<AnalyticsData | null>(null);
  const [live, setLive] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    const end = new Date();
    const start = new Date();
    const days = parseInt(range, 10);
    start.setDate(start.getDate() - days);
    const startStr = formatDate(start);
    const endStr = formatDate(end);

    setLoading(true);
    setError(null);
    fetch(
      `/api/analytics/queries?start=${startStr}&end=${endStr}&project_id=${DEFAULT_PROJECT_ID}`
    )
      .then((r) => {
        if (!r.ok) throw new Error(r.statusText);
        return r.json();
      })
      .then((raw: AnalyticsData) => {
        if (cancelled) return;
        setData(raw);
        setLive(true);
      })
      .catch((e) => {
        if (cancelled) return;
        setData(SAMPLE_DATA);
        setLive(false);
        setError(e instanceof Error ? e.message : "Failed to load");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [range]);

  const display = data || SAMPLE_DATA;
  const chartData = display.queries_by_day.map((r) => ({
    name: formatDayLabel(r.date),
    queries: r.count,
  }));
  const total = display.total_queries;
  const avgMs = display.avg_response_time_ms;
  const avgSec = avgMs != null ? (avgMs / 1000).toFixed(1) : "—";

  return (
    <motion.div
      initial={{ opacity: 0, y: 10 }}
      animate={{ opacity: 1, y: 0 }}
      className="space-y-8 max-w-6xl"
    >
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-3xl font-semibold tracking-tight">Query Analytics</h1>
          <p className="text-muted-foreground mt-2">
            Number of queries by day, top questions, and average response time.
          </p>
        </div>
        <div className="flex items-center gap-3">
          {loading && <Loader2 className="w-4 h-4 animate-spin text-muted-foreground" />}
          {error && (
            <span className="text-xs text-amber-500 flex items-center gap-1">
              <AlertCircle className="w-3.5 h-3.5" />
              Using sample data
            </span>
          )}
          {live && !loading && (
            <span className="text-xs text-green-500/90 bg-green-500/10 px-2 py-1 rounded">
              Live Data
            </span>
          )}
          <select
            value={range}
            onChange={(e) => setRange(e.target.value as DateRange)}
            className="bg-black/40 border border-white/10 rounded-lg px-3 py-2 text-sm text-foreground focus:outline-none focus:ring-1 focus:ring-primary/50"
          >
            <option value="7">Last 7 days</option>
            <option value="30">Last 30 days</option>
            <option value="90">Last 90 days</option>
          </select>
        </div>
      </div>

      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="glass-card p-6 rounded-2xl border-white/5 relative overflow-hidden hover:border-white/10 transition-colors">
          <div className="w-10 h-10 rounded-xl bg-white/5 flex items-center justify-center mb-4">
            <MessageSquare className="w-5 h-5 text-muted-foreground" />
          </div>
          <h4 className="text-muted-foreground text-sm mb-1">Total Queries</h4>
          <div className="text-3xl font-semibold tracking-tight">
            {total.toLocaleString()}
          </div>
        </div>
        <div className="glass-card p-6 rounded-2xl border-white/5 relative overflow-hidden hover:border-white/10 transition-colors">
          <div className="w-10 h-10 rounded-xl bg-white/5 flex items-center justify-center mb-4">
            <Clock className="w-5 h-5 text-muted-foreground" />
          </div>
          <h4 className="text-muted-foreground text-sm mb-1">Avg. Response Time</h4>
          <div className="text-3xl font-semibold tracking-tight">{avgSec}s</div>
        </div>
      </div>

      <div className="grid lg:grid-cols-3 gap-6">
        <div className="lg:col-span-2 glass-card rounded-2xl border-white/5 p-6 h-[320px] flex flex-col">
          <h3 className="font-medium text-lg mb-6">Query Volume</h3>
          <div className="flex-1 w-full min-h-0">
            <ResponsiveContainer width="100%" height="100%">
              <AreaChart data={chartData}>
                <defs>
                  <linearGradient id="colorQueries" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="5%" stopColor="hsl(var(--primary))" stopOpacity={0.3} />
                    <stop offset="95%" stopColor="hsl(var(--primary))" stopOpacity={0} />
                  </linearGradient>
                </defs>
                <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.05)" vertical={false} />
                <XAxis
                  dataKey="name"
                  stroke="rgba(255,255,255,0.3)"
                  fontSize={12}
                  tickLine={false}
                  axisLine={false}
                />
                <YAxis stroke="rgba(255,255,255,0.3)" fontSize={12} tickLine={false} axisLine={false} />
                <Tooltip
                  contentStyle={{
                    backgroundColor: "rgba(0,0,0,0.8)",
                    borderColor: "rgba(255,255,255,0.1)",
                    borderRadius: "8px",
                  }}
                  itemStyle={{ color: "#fff" }}
                />
                <Area
                  type="monotone"
                  dataKey="queries"
                  stroke="hsl(var(--primary))"
                  strokeWidth={2}
                  fillOpacity={1}
                  fill="url(#colorQueries)"
                />
              </AreaChart>
            </ResponsiveContainer>
          </div>
        </div>
        <div className="glass-card rounded-2xl border-white/5 p-6 flex flex-col">
          <h3 className="font-medium text-lg mb-6">Top 5 Questions</h3>
          <div className="space-y-4 overflow-y-auto flex-1 min-h-0">
            {display.top_questions.length === 0 ? (
              <p className="text-sm text-muted-foreground">No queries in this period.</p>
            ) : (
              display.top_questions.map((q, i) => (
                <div key={i}>
                  <p className="text-sm text-foreground/90 line-clamp-2 mb-1">{q.question}</p>
                  <div className="flex justify-between text-xs text-muted-foreground">
                    <span>{q.count} time{q.count !== 1 ? "s" : ""}</span>
                  </div>
                </div>
              ))
            )}
          </div>
        </div>
      </div>
    </motion.div>
  );
}
