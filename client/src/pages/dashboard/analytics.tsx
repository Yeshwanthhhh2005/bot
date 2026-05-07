import { useState, useEffect, useCallback } from "react";
import { motion } from "framer-motion";
import {
  AreaChart, Area, BarChart, Bar,
  XAxis, YAxis, CartesianGrid, Tooltip,
  ResponsiveContainer, Legend,
} from "recharts";
import {
  MessageSquare, Clock, Loader2, AlertCircle, ThumbsUp,
  BookOpen, TrendingUp, TrendingDown, Download, ChevronDown,
  FileText, Minus,
} from "lucide-react";
import { useAuth } from "@/hooks/useAuth";
import { usePlan } from "@/hooks/usePlan";
import { parseApiError } from "@/lib/api-error";
import { useToast } from "@/hooks/use-toast";

type DateRange = "7" | "30" | "90";

function formatDate(d: Date): string {
  return d.toISOString().slice(0, 10);
}
function formatDayLabel(dateStr: string): string {
  const d = new Date(dateStr + "T00:00:00");
  return d.toLocaleDateString("en-US", { month: "short", day: "numeric" });
}

// ── API types ──────────────────────────────────────────────────────────────────
interface AnalyticsData {
  queries_by_day: { date: string; count: number }[];
  top_questions: { question: string; count: number }[];
  total_queries: number;
  avg_response_time_ms: number | null;
}
interface SummaryData {
  total_queries: number;
  queries_this_month: number;
  queries_prev_month: number;
  queries_30_days: number;
  queries_today: number;
  avg_response_time_ms: number | null;
  avg_similarity: number | null;
  satisfaction_score: number | null;
  total_documents: number;
  total_chunks: number;
  unanswered_count: number;
  top_3_questions: string[];
  busiest_hour: number | null;
}
interface UnansweredItem {
  question: string;
  answer: string;
  max_similarity: number | null;
  avg_similarity?: number | null;
  times_asked?: number;
  fallback_used?: boolean;
  last_asked?: string;
  created_at: string;
}
interface UnansweredData {
  items: UnansweredItem[];
  total: number;
}
interface TopicItem {
  topic: string;
  count: number;
  avg_similarity: number | null;
}
interface TopicsData {
  topics: TopicItem[];
}
interface SatisfactionByDay {
  date: string;
  positive: number;
  negative: number;
  score: number;
}
interface SatisfactionData {
  by_day: SatisfactionByDay[];
  overall_score: number;
  positive: number;
  negative: number;
  total_rated: number;
}

// ── Helpers ────────────────────────────────────────────────────────────────────
function similarityColor(sim: number | null): string {
  if (sim === null) return "bg-muted";
  if (sim < 0.2) return "bg-red-500";
  if (sim < 0.3) return "bg-orange-400";
  return "bg-yellow-400";
}
function satisfactionColor(score: number | null): string {
  if (score === null) return "text-muted-foreground";
  if (score >= 80) return "text-green-500";
  if (score >= 60) return "text-yellow-500";
  return "text-red-500";
}

// ── Summary card component ─────────────────────────────────────────────────────
function SummaryCard({
  icon: Icon,
  label,
  value,
  sub,
  loading,
  colorClass = "",
}: {
  icon: React.ElementType;
  label: string;
  value: string;
  sub?: React.ReactNode;
  loading: boolean;
  colorClass?: string;
}) {
  return (
    <div className="glass-card p-5 rounded-2xl border-border relative overflow-hidden hover:border-primary/30 transition-colors">
      <div className="w-9 h-9 rounded-xl bg-muted flex items-center justify-center mb-3">
        <Icon className="w-4 h-4 text-muted-foreground" />
      </div>
      <p className="text-muted-foreground text-xs mb-1">{label}</p>
      <div className={`text-2xl font-semibold tracking-tight ${colorClass}`}>
        {loading ? "—" : value}
      </div>
      {sub && <div className="mt-1 text-xs text-muted-foreground">{sub}</div>}
    </div>
  );
}

// ── Main component ─────────────────────────────────────────────────────────────
export default function Analytics() {
  const [range, setRange] = useState<DateRange>("30");
  const [queries, setQueries] = useState<AnalyticsData | null>(null);
  const [summary, setSummary] = useState<SummaryData | null>(null);
  const [unanswered, setUnanswered] = useState<UnansweredData | null>(null);
  const [topics, setTopics] = useState<TopicsData | null>(null);
  const [satisfaction, setSatisfaction] = useState<SatisfactionData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [exportOpen, setExportOpen] = useState(false);
  const { projectId, token } = useAuth();
  const { canUse } = usePlan();
  const pid = projectId ?? "";
  const { toast } = useToast();

  const headers: Record<string, string> = token ? { Authorization: `Bearer ${token}` } : {};

  const dateRange = useCallback(() => {
    const end = new Date();
    const start = new Date();
    start.setDate(start.getDate() - parseInt(range, 10));
    return { startStr: formatDate(start), endStr: formatDate(end) };
  }, [range]);

  // Fetch main queries + summary together
  useEffect(() => {
    if (!pid) return;
    let cancelled = false;
    const hdrs: Record<string, string> = token ? { Authorization: `Bearer ${token}` } : {};
    const { startStr, endStr } = dateRange();

    setLoading(true);
    setError(null);

    Promise.all([
      fetch(`/api/analytics/queries?start=${startStr}&end=${endStr}&project_id=${pid}`, { headers: hdrs }).then(r => r.ok ? r.json() : Promise.reject(r.statusText)),
      fetch(`/api/analytics/summary?project_id=${pid}`, { headers: hdrs }).then(r => r.ok ? r.json() : null),
      fetch(`/api/analytics/unanswered?start=${startStr}&end=${endStr}&project_id=${pid}&limit=50`, { headers: hdrs }).then(r => r.ok ? r.json() : null),
      fetch(`/api/analytics/top-topics?project_id=${pid}&limit=12`, { headers: hdrs }).then(r => r.ok ? r.json() : null),
      fetch(`/api/analytics/satisfaction?start=${startStr}&end=${endStr}&project_id=${pid}`, { headers: hdrs }).then(r => r.ok ? r.json() : null),
    ])
      .then(([q, s, u, t, sat]) => {
        if (cancelled) return;
        setQueries(q);
        setSummary(s);
        setUnanswered(u);
        setTopics(t);
        setSatisfaction(sat);
      })
      .catch((e) => {
        if (cancelled) return;
        setError(e instanceof Error ? e.message : "Failed to load analytics");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });

    return () => { cancelled = true; };
  }, [range, pid, token, dateRange]);

  // ── Export handler ───────────────────────────────────────────────────────────
  const handleExport = (fmt: "csv" | "json") => {
    setExportOpen(false);
    const { startStr, endStr } = dateRange();
    const url = `/api/analytics/export?project_id=${pid}&format=${fmt}&start=${startStr}&end=${endStr}`;
    const a = document.createElement("a");
    a.href = url;
    a.setAttribute("download", `analytics-export.${fmt}`);
    // Add auth header by fetching and creating blob URL
    fetch(url, { headers })
      .then(async r => {
        if (!r.ok) throw new Error(await parseApiError(r));
        return r.blob();
      })
      .then(blob => {
        const blobUrl = URL.createObjectURL(blob);
        a.href = blobUrl;
        a.click();
        URL.revokeObjectURL(blobUrl);
      })
      .catch(err => {
        toast({ title: "Export failed", description: err.message || "Please try again.", variant: "destructive" });
      });
  };

  // ── Derived values ───────────────────────────────────────────────────────────
  const chartData = (queries?.queries_by_day ?? []).map((r) => ({
    name: formatDayLabel(r.date),
    queries: r.count,
  }));
  const topicsChartData = (topics?.topics ?? []).slice(0, 10).map(t => ({
    topic: t.topic,
    count: t.count,
  }));
  const satChartData = (satisfaction?.by_day ?? []).map(d => ({
    name: formatDayLabel(d.date),
    positive: d.positive,
    negative: d.negative,
  }));

  // MoM change for total queries card
  const momChange = summary
    ? summary.queries_prev_month > 0
      ? Math.round(((summary.queries_this_month - summary.queries_prev_month) / summary.queries_prev_month) * 100)
      : null
    : null;
  const momLabel = momChange !== null
    ? momChange > 0
      ? `+${momChange}% vs last month`
      : momChange < 0
        ? `${momChange}% vs last month`
        : "Same as last month"
    : undefined;
  const momIcon = momChange !== null && momChange > 0
    ? <TrendingUp className="w-3 h-3 text-green-500 inline" />
    : momChange !== null && momChange < 0
      ? <TrendingDown className="w-3 h-3 text-red-400 inline" />
      : <Minus className="w-3 h-3 text-muted-foreground inline" />;

  // Knowledge coverage
  const coverage = summary && summary.queries_30_days > 0
    ? Math.max(0, Math.round(100 - (summary.unanswered_count / summary.queries_30_days) * 100))
    : summary && summary.queries_30_days === 0
      ? 100
      : null;
  const coverageColor = coverage !== null
    ? coverage >= 80 ? "text-green-500" : coverage >= 60 ? "text-yellow-500" : "text-red-400"
    : "";

  const avgSec = summary?.avg_response_time_ms != null
    ? `${(summary.avg_response_time_ms / 1000).toFixed(1)}s`
    : queries?.avg_response_time_ms != null
      ? `${(queries.avg_response_time_ms / 1000).toFixed(1)}s`
      : "—";

  const satScore = summary?.satisfaction_score;

  return (
    <motion.div
      initial={{ opacity: 0, y: 10 }}
      animate={{ opacity: 1, y: 0 }}
      className="space-y-8 max-w-6xl"
    >
      {/* ── Header ── */}
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-3xl font-semibold tracking-tight">Query Analytics</h1>
          <p className="text-muted-foreground mt-2">
            Insights into queries, knowledge gaps, satisfaction, and popular topics.
          </p>
        </div>
        <div className="flex items-center gap-3">
          {loading && <Loader2 className="w-4 h-4 animate-spin text-muted-foreground" />}
          {error && (
            <span className="text-xs text-amber-500 flex items-center gap-1">
              <AlertCircle className="w-3.5 h-3.5" />
              {error}
            </span>
          )}
          {!loading && !error && queries && (
            <span className="text-xs text-green-500/90 bg-green-500/10 px-2 py-1 rounded">
              Live Data
            </span>
          )}
          <select
            value={range}
            onChange={(e) => setRange(e.target.value as DateRange)}
            className="bg-background border border-input rounded-lg px-3 py-2 text-sm text-foreground focus:outline-none focus:ring-1 focus:ring-primary/50"
          >
            <option value="7">Last 7 days</option>
            <option value="30">Last 30 days</option>
            <option value="90">Last 90 days</option>
          </select>

          {/* Export dropdown */}
          <div className="relative">
            <button
              onClick={() => canUse("export") && setExportOpen(v => !v)}
              disabled={!canUse("export")}
              title={!canUse("export") ? "Upgrade to export analytics data" : undefined}
              className="flex items-center gap-1.5 bg-background border border-input rounded-lg px-3 py-2 text-sm text-foreground hover:bg-muted transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
            >
              <Download className="w-3.5 h-3.5" />
              Export
              <ChevronDown className={`w-3 h-3 transition-transform ${exportOpen ? "rotate-180" : ""}`} />
            </button>
            {exportOpen && (
              <div className="absolute right-0 top-full mt-1 z-50 bg-popover border border-border rounded-lg shadow-xl overflow-hidden min-w-[140px]">
                <button
                  onClick={() => handleExport("csv")}
                  className="w-full flex items-center gap-2 px-3 py-2 text-sm hover:bg-muted transition-colors text-left"
                >
                  <FileText className="w-3.5 h-3.5 text-muted-foreground" />
                  Export as CSV
                </button>
                <button
                  onClick={() => handleExport("json")}
                  className="w-full flex items-center gap-2 px-3 py-2 text-sm hover:bg-muted transition-colors text-left"
                >
                  <FileText className="w-3.5 h-3.5 text-muted-foreground" />
                  Export as JSON
                </button>
              </div>
            )}
          </div>
        </div>
      </div>

      {error && (
        <div className="flex items-center gap-2 text-amber-500 bg-amber-500/10 rounded-lg px-4 py-3">
          <AlertCircle className="w-4 h-4 flex-shrink-0" />
          <span>Could not load analytics. Make sure the backend and database are running.</span>
        </div>
      )}

      {/* ── Summary cards ── */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        <SummaryCard
          icon={MessageSquare}
          label="Total Queries (this month)"
          value={loading ? "—" : (summary?.queries_this_month ?? 0).toLocaleString()}
          sub={momLabel ? <span className="flex items-center gap-1">{momIcon} {momLabel}</span> : undefined}
          loading={loading}
        />
        <SummaryCard
          icon={Clock}
          label="Avg Response Time"
          value={loading ? "—" : avgSec}
          loading={loading}
        />
        <SummaryCard
          icon={ThumbsUp}
          label="Satisfaction Score"
          value={loading ? "—" : satScore != null ? `${satScore}%` : "No ratings yet"}
          colorClass={loading ? "" : satisfactionColor(satScore ?? null)}
          loading={loading}
        />
        <SummaryCard
          icon={BookOpen}
          label="Knowledge Coverage"
          value={loading ? "—" : coverage != null ? `${coverage}%` : "—"}
          sub={summary ? `${summary.unanswered_count} gaps in last 30 days` : undefined}
          colorClass={loading ? "" : coverageColor}
          loading={loading}
        />
      </div>

      {/* ── Query volume + Top questions ── */}
      <div className="grid lg:grid-cols-3 gap-6">
        <div className="lg:col-span-2 glass-card rounded-2xl border-border p-6 h-[320px] flex flex-col">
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
                <CartesianGrid strokeDasharray="3 3" stroke="hsl(var(--border))" vertical={false} />
                <XAxis dataKey="name" stroke="hsl(var(--muted-foreground))" fontSize={12} tickLine={false} axisLine={false} />
                <YAxis stroke="hsl(var(--muted-foreground))" fontSize={12} tickLine={false} axisLine={false} />
                <Tooltip
                  contentStyle={{ backgroundColor: "hsl(var(--card))", borderColor: "hsl(var(--border))", borderRadius: "8px", color: "hsl(var(--card-foreground))" }}
                  itemStyle={{ color: "hsl(var(--foreground))" }}
                />
                <Area type="monotone" dataKey="queries" stroke="hsl(var(--primary))" strokeWidth={2} fillOpacity={1} fill="url(#colorQueries)" />
              </AreaChart>
            </ResponsiveContainer>
          </div>
        </div>
        <div className="glass-card rounded-2xl border-border p-6 flex flex-col">
          <h3 className="font-medium text-lg mb-6">Top 5 Questions</h3>
          <div className="space-y-4 overflow-y-auto flex-1 min-h-0">
            {(queries?.top_questions ?? []).length === 0 ? (
              <p className="text-sm text-muted-foreground">No queries in this period.</p>
            ) : (
              (queries?.top_questions ?? []).map((q, i) => (
                <div key={i}>
                  <p className="text-sm text-foreground/90 line-clamp-2 mb-1">{q.question}</p>
                  <div className="text-xs text-muted-foreground">{q.count} time{q.count !== 1 ? "s" : ""}</div>
                </div>
              ))
            )}
          </div>
        </div>
      </div>

      {/* ── Knowledge Gaps ── */}
      <div className="glass-card rounded-2xl border-border p-6">
        <div className="flex items-center justify-between mb-4">
          <div>
            <h3 className="font-medium text-lg">Knowledge Gaps</h3>
            <p className="text-sm text-muted-foreground mt-0.5">
              Questions your bot couldn't answer well — upload more documents covering these topics.
            </p>
          </div>
          {unanswered && unanswered.total > 0 && (
            <span className="text-xs bg-orange-500/10 text-orange-500 px-2 py-1 rounded font-medium">
              {unanswered.total} gap{unanswered.total !== 1 ? "s" : ""}
            </span>
          )}
        </div>

        {unanswered && unanswered.total > 3 && (
          <div className="mb-4 flex items-start gap-2 bg-amber-500/10 text-amber-600 dark:text-amber-400 rounded-lg px-3 py-2.5 text-sm">
            <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
            Upload more documents covering these topics to improve your bot's answers.
          </div>
        )}

        {loading ? (
          <div className="flex items-center gap-2 text-muted-foreground text-sm py-4">
            <Loader2 className="w-4 h-4 animate-spin" /> Loading…
          </div>
        ) : !unanswered || unanswered.items.length === 0 ? (
          <p className="text-sm text-muted-foreground py-4">
            No unanswered questions in this period.
          </p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-border text-muted-foreground text-xs">
                  <th className="text-left py-2 pr-4 font-medium w-[42%]">Question &amp; bot reply</th>
                  <th className="text-left py-2 pr-4 font-medium w-[12%]">Times asked</th>
                  <th className="text-left py-2 pr-4 font-medium w-[16%]">Signal</th>
                  <th className="text-left py-2 pr-4 font-medium w-[16%]">Best similarity</th>
                  <th className="text-left py-2 font-medium w-[14%]">Last asked</th>
                </tr>
              </thead>
              <tbody>
                {unanswered.items.map((item, i) => (
                  <tr key={i} className="border-b border-border/50 hover:bg-muted/30 transition-colors align-top">
                    <td className="py-3 pr-4">
                      <p className="line-clamp-2 text-foreground/90 font-medium">{item.question}</p>
                      {item.answer && (
                        <p className="text-xs text-muted-foreground mt-1 line-clamp-2 italic">
                          &ldquo;{item.answer}&rdquo;
                        </p>
                      )}
                    </td>
                    <td className="py-3 pr-4 text-foreground/80">
                      {item.times_asked ?? 1}
                      {(item.times_asked ?? 1) >= 3 && (
                        <span className="ml-1 text-xs text-amber-500">↑</span>
                      )}
                    </td>
                    <td className="py-3 pr-4">
                      {item.fallback_used ? (
                        <span className="inline-flex items-center text-xs bg-red-500/10 text-red-500 px-2 py-1 rounded font-medium">
                          Fallback used
                        </span>
                      ) : (
                        <span className="inline-flex items-center text-xs bg-orange-500/10 text-orange-500 px-2 py-1 rounded font-medium">
                          Weak match
                        </span>
                      )}
                    </td>
                    <td className="py-3 pr-4">
                      <div className="flex items-center gap-2">
                        <div className="w-20 h-1.5 bg-muted rounded-full overflow-hidden">
                          <div
                            className={`h-full rounded-full transition-all ${similarityColor(item.max_similarity)}`}
                            style={{ width: item.max_similarity != null ? `${Math.round(item.max_similarity * 100)}%` : "0%" }}
                          />
                        </div>
                        <span className="text-xs text-muted-foreground">
                          {item.max_similarity != null ? item.max_similarity.toFixed(2) : "—"}
                        </span>
                      </div>
                    </td>
                    <td className="py-3 text-xs text-muted-foreground">
                      {new Date(item.last_asked ?? item.created_at).toLocaleDateString("en-US", { month: "short", day: "numeric" })}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* ── Popular Topics ── */}
      <div className="glass-card rounded-2xl border-border p-6">
        <h3 className="font-medium text-lg mb-1">Popular Topics</h3>
        <p className="text-sm text-muted-foreground mb-6">Most frequently mentioned keywords in user questions (last 90 days).</p>
        {loading ? (
          <div className="flex items-center gap-2 text-muted-foreground text-sm py-4">
            <Loader2 className="w-4 h-4 animate-spin" /> Loading…
          </div>
        ) : !topics || topics.topics.length === 0 ? (
          <p className="text-sm text-muted-foreground py-4">No topic data available yet.</p>
        ) : (
          <div className="h-[260px]">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={topicsChartData} layout="vertical" margin={{ left: 8, right: 16 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="hsl(var(--border))" horizontal={false} />
                <XAxis type="number" stroke="hsl(var(--muted-foreground))" fontSize={12} tickLine={false} axisLine={false} />
                <YAxis
                  type="category"
                  dataKey="topic"
                  stroke="hsl(var(--muted-foreground))"
                  fontSize={12}
                  tickLine={false}
                  axisLine={false}
                  width={80}
                />
                <Tooltip
                  contentStyle={{ backgroundColor: "hsl(var(--card))", borderColor: "hsl(var(--border))", borderRadius: "8px" }}
                  itemStyle={{ color: "hsl(var(--foreground))" }}
                />
                <Bar dataKey="count" fill="hsl(var(--primary))" radius={[0, 4, 4, 0]} opacity={0.85} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        )}
      </div>

      {/* ── Satisfaction Trend ── */}
      <div className="glass-card rounded-2xl border-border p-6">
        <div className="flex items-center justify-between mb-1">
          <h3 className="font-medium text-lg">Satisfaction Trend</h3>
          {satisfaction && satisfaction.total_rated > 0 && (
            <span className={`text-sm font-semibold ${satisfactionColor(satisfaction.overall_score)}`}>
              {satisfaction.overall_score}% overall
            </span>
          )}
        </div>
        <p className="text-sm text-muted-foreground mb-6">
          Thumbs up vs. thumbs down ratings from users, grouped by day.
        </p>
        {loading ? (
          <div className="flex items-center gap-2 text-muted-foreground text-sm py-4">
            <Loader2 className="w-4 h-4 animate-spin" /> Loading…
          </div>
        ) : !satisfaction || satisfaction.by_day.length === 0 ? (
          <p className="text-sm text-muted-foreground py-4">
            No satisfaction ratings in this period. Ratings appear after users thumb-up or thumb-down a reply.
          </p>
        ) : (
          <div className="h-[260px]">
            <ResponsiveContainer width="100%" height="100%">
              <AreaChart data={satChartData}>
                <defs>
                  <linearGradient id="colorPos" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="5%" stopColor="#22c55e" stopOpacity={0.35} />
                    <stop offset="95%" stopColor="#22c55e" stopOpacity={0} />
                  </linearGradient>
                  <linearGradient id="colorNeg" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="5%" stopColor="#f87171" stopOpacity={0.35} />
                    <stop offset="95%" stopColor="#f87171" stopOpacity={0} />
                  </linearGradient>
                </defs>
                <CartesianGrid strokeDasharray="3 3" stroke="hsl(var(--border))" vertical={false} />
                <XAxis dataKey="name" stroke="hsl(var(--muted-foreground))" fontSize={12} tickLine={false} axisLine={false} />
                <YAxis stroke="hsl(var(--muted-foreground))" fontSize={12} tickLine={false} axisLine={false} />
                <Tooltip
                  contentStyle={{ backgroundColor: "hsl(var(--card))", borderColor: "hsl(var(--border))", borderRadius: "8px" }}
                  itemStyle={{ color: "hsl(var(--foreground))" }}
                />
                <Legend wrapperStyle={{ fontSize: "12px" }} />
                <Area type="monotone" dataKey="positive" name="Positive" stroke="#22c55e" strokeWidth={2} fill="url(#colorPos)" stackId="1" />
                <Area type="monotone" dataKey="negative" name="Negative" stroke="#f87171" strokeWidth={2} fill="url(#colorNeg)" stackId="1" />
              </AreaChart>
            </ResponsiveContainer>
          </div>
        )}
      </div>
    </motion.div>
  );
}
