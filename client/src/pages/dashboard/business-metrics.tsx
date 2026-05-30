import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useAuth } from "@/hooks/useAuth";
import {
  TrendingUp,
  TrendingDown,
  Minus,
  DollarSign,
  ThumbsUp,
  Zap,
  MessageSquare,
  BarChart2,
  Clock,
} from "lucide-react";

// ── Types ────────────────────────────────────────────────────────────────────

interface PeakHour {
  hour: number;
  queries: number;
}

interface ChannelBreakdown {
  source: string;
  count: number;
}

interface TopAction {
  name: string;
  executions: number;
}

interface BusinessMetrics {
  period_days: number;
  total_conversations: number;
  deflection_rate: number;
  deflection_rate_trend: number;
  estimated_cost_savings: number;
  avg_response_time_ms: number;
  avg_response_time_trend: number;
  customer_satisfaction: number | null;
  satisfaction_trend: number | null;
  resolution_rate: number;
  resolution_rate_trend: number;
  peak_hours: PeakHour[];
  channel_breakdown: ChannelBreakdown[];
  top_actions_triggered: TopAction[];
}

// ── Helpers ───────────────────────────────────────────────────────────────────

const PERIODS = [
  { label: "7 days", value: 7 },
  { label: "30 days", value: 30 },
  { label: "90 days", value: 90 },
];

function fmt(n: number, decimals = 1): string {
  return n.toFixed(decimals);
}

function Trend({ value, inverse = false }: { value: number | null; inverse?: boolean }) {
  if (value === null || value === 0) return <Minus size={14} className="text-muted-foreground" />;
  const positive = inverse ? value < 0 : value > 0;
  return (
    <span className={`inline-flex items-center gap-0.5 text-xs font-medium ${positive ? "text-green-600 dark:text-green-400" : "text-red-600 dark:text-red-400"}`}>
      {positive ? <TrendingUp size={12} /> : <TrendingDown size={12} />}
      {Math.abs(value).toFixed(1)}%
    </span>
  );
}

function KpiCard({
  icon: Icon,
  label,
  value,
  unit = "",
  trend,
  inverseTrend = false,
  subtitle,
}: {
  icon: React.ElementType;
  label: string;
  value: string | number;
  unit?: string;
  trend?: number | null;
  inverseTrend?: boolean;
  subtitle?: string;
}) {
  return (
    <div className="bg-card border border-border rounded-xl p-5 flex flex-col gap-3">
      <div className="flex items-center justify-between">
        <div className="p-2 bg-blue-50 dark:bg-blue-950/40 rounded-lg">
          <Icon size={18} className="text-blue-600 dark:text-blue-400" />
        </div>
        {trend !== undefined && <Trend value={trend ?? null} inverse={inverseTrend} />}
      </div>
      <div>
        <p className="text-2xl font-bold text-foreground">
          {value}
          {unit && <span className="text-base font-normal text-muted-foreground ml-1">{unit}</span>}
        </p>
        <p className="text-xs text-muted-foreground mt-0.5">{label}</p>
        {subtitle && <p className="text-xs text-muted-foreground/70 mt-0.5">{subtitle}</p>}
      </div>
    </div>
  );
}

// ── Bar chart (horizontal) ────────────────────────────────────────────────────

function HorizontalBar({ label, value, max, color = "bg-blue-500" }: { label: string; value: number; max: number; color?: string }) {
  const pct = max > 0 ? (value / max) * 100 : 0;
  return (
    <div className="flex items-center gap-3">
      <span className="text-xs text-muted-foreground w-20 flex-shrink-0 text-right">{label}</span>
      <div className="flex-1 bg-muted rounded-full h-2">
        <div className={`${color} h-2 rounded-full`} style={{ width: `${pct}%` }} />
      </div>
      <span className="text-xs text-foreground/80 w-8 text-right">{value}</span>
    </div>
  );
}

// ── Peak hours mini-chart ─────────────────────────────────────────────────────

function PeakHoursChart({ hours }: { hours: PeakHour[] }) {
  if (!hours.length) return <p className="text-sm text-muted-foreground text-center py-4">No data</p>;
  const max = Math.max(...hours.map((h) => h.queries), 1);
  const all24 = Array.from({ length: 24 }, (_, i) => {
    const found = hours.find((h) => h.hour === i);
    return { hour: i, queries: found?.queries ?? 0 };
  });

  return (
    <div className="flex items-end gap-0.5 h-16 w-full">
      {all24.map(({ hour, queries }) => {
        const pct = (queries / max) * 100;
        const label = hour === 0 ? "12a" : hour === 12 ? "12p" : hour < 12 ? `${hour}a` : `${hour - 12}p`;
        return (
          <div key={hour} className="flex-1 flex flex-col items-center gap-0.5 group relative">
            <div
              className="w-full bg-blue-200 dark:bg-blue-900/60 hover:bg-blue-400 dark:hover:bg-blue-500 rounded-sm transition-colors"
              style={{ height: `${Math.max(pct, 2)}%` }}
            />
            {hour % 6 === 0 && (
              <span className="absolute -bottom-4 text-[9px] text-muted-foreground">{label}</span>
            )}
            {queries > 0 && (
              <span className="absolute -top-5 hidden group-hover:block text-[10px] bg-popover text-popover-foreground border border-border rounded px-1 whitespace-nowrap">
                {label}: {queries}
              </span>
            )}
          </div>
        );
      })}
    </div>
  );
}

// ── Channel colours ───────────────────────────────────────────────────────────

const CHANNEL_COLORS: Record<string, string> = {
  widget: "bg-blue-500",
  slack: "bg-purple-500",
  whatsapp: "bg-green-500",
  api: "bg-orange-500",
};

function channelColor(source: string): string {
  return CHANNEL_COLORS[source] ?? "bg-gray-400";
}

// ── Main page ─────────────────────────────────────────────────────────────────

export default function BusinessMetricsPage() {
  const { projectId, token } = useAuth();
  const [period, setPeriod] = useState(30);

  const { data, isLoading, error } = useQuery<BusinessMetrics>({
    queryKey: ["business-metrics", projectId, period],
    enabled: !!projectId && !!token,
    queryFn: async () => {
      const res = await fetch(`/api/analytics/business-metrics?project_id=${projectId}&days=${period}`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!res.ok) throw new Error(await res.text());
      return res.json();
    },
  });

  return (
    <div className="p-6 max-w-5xl mx-auto space-y-6">
      {/* Header — matches the dashboard standard (title text-2xl→3xl,
          description text-sm→base mt-1.5). The segmented period selector
          stays segmented (it's the action control) but goes full-width on
          mobile so each option gets equal share via flex-1. */}
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-2xl sm:text-3xl font-semibold tracking-tight">Business Metrics</h1>
          <p className="text-sm sm:text-base text-muted-foreground mt-1.5">
            ROI, deflection, and performance insights for your AI agent.
          </p>
        </div>
        <div className="flex w-full sm:w-auto rounded-lg border border-border overflow-hidden">
          {PERIODS.map((p) => (
            <button
              key={p.value}
              onClick={() => setPeriod(p.value)}
              className={`flex-1 sm:flex-none px-3 py-1.5 text-xs font-medium transition-colors ${
                period === p.value ? "bg-blue-600 text-white" : "text-muted-foreground hover:bg-muted"
              }`}
            >
              {p.label}
            </button>
          ))}
        </div>
      </div>

      {error && (
        <div className="bg-red-50 dark:bg-red-950/30 border border-red-200 dark:border-red-900 rounded-lg px-4 py-3 text-sm text-red-700 dark:text-red-300">
          Failed to load metrics. Please try again.
        </div>
      )}

      {isLoading ? (
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
          {Array.from({ length: 8 }).map((_, i) => (
            <div key={i} className="h-28 bg-muted rounded-xl animate-pulse" />
          ))}
        </div>
      ) : data ? (
        <>
          {/* KPI cards */}
          <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
            <KpiCard
              icon={TrendingUp}
              label="Deflection Rate"
              value={fmt(data.deflection_rate)}
              unit="%"
              trend={data.deflection_rate_trend}
              subtitle={`${data.total_conversations} conversations`}
            />
            <KpiCard
              icon={DollarSign}
              label="Est. Cost Savings"
              value={`$${data.estimated_cost_savings.toLocaleString()}`}
              trend={data.deflection_rate_trend}
              subtitle={`@ $5 per deflected ticket`}
            />
            <KpiCard
              icon={Clock}
              label="Avg Response Time"
              value={data.avg_response_time_ms < 1000 ? `${data.avg_response_time_ms}ms` : `${(data.avg_response_time_ms / 1000).toFixed(1)}s`}
              trend={data.avg_response_time_trend}
              inverseTrend
            />
            <KpiCard
              icon={ThumbsUp}
              label="Customer Satisfaction"
              value={data.customer_satisfaction !== null ? fmt(data.customer_satisfaction) : "—"}
              unit={data.customer_satisfaction !== null ? "/ 5" : ""}
              trend={data.satisfaction_trend}
              subtitle="Based on ratings"
            />
          </div>

          <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
            <KpiCard
              icon={MessageSquare}
              label="Resolution Rate"
              value={fmt(data.resolution_rate)}
              unit="%"
              trend={data.resolution_rate_trend}
              subtitle="Resolved without escalation"
            />
            <KpiCard
              icon={Zap}
              label="Actions Triggered"
              value={data.top_actions_triggered.reduce((s, a) => s + a.executions, 0)}
              subtitle="Custom actions fired"
            />
            <KpiCard
              icon={BarChart2}
              label="Total Conversations"
              value={data.total_conversations.toLocaleString()}
              subtitle={`Last ${data.period_days} days`}
            />
            <KpiCard
              icon={TrendingUp}
              label="Tickets Deflected"
              value={Math.round(data.total_conversations * (data.deflection_rate / 100)).toLocaleString()}
              subtitle="Support tickets saved"
            />
          </div>

          {/* Charts row */}
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
            {/* Peak hours */}
            <div className="bg-card border border-border rounded-xl p-5">
              <h2 className="text-sm font-semibold text-foreground mb-4">Peak Hours</h2>
              <div className="pb-5">
                <PeakHoursChart hours={data.peak_hours} />
              </div>
              <p className="text-xs text-muted-foreground mt-2">Query volume by hour of day (all time zones combined)</p>
            </div>

            {/* Channel breakdown */}
            <div className="bg-card border border-border rounded-xl p-5">
              <h2 className="text-sm font-semibold text-foreground mb-4">Channel Breakdown</h2>
              {data.channel_breakdown.length === 0 ? (
                <p className="text-sm text-muted-foreground text-center py-4">No data</p>
              ) : (
                <div className="space-y-3">
                  {(() => {
                    const maxCount = Math.max(...data.channel_breakdown.map((c) => c.count), 1);
                    return data.channel_breakdown.map((c) => (
                      <HorizontalBar
                        key={c.source}
                        label={c.source}
                        value={c.count}
                        max={maxCount}
                        color={channelColor(c.source)}
                      />
                    ));
                  })()}
                </div>
              )}
            </div>
          </div>

          {/* Top actions */}
          {data.top_actions_triggered.length > 0 && (
            <div className="bg-card border border-border rounded-xl p-5">
              <h2 className="text-sm font-semibold text-foreground mb-4">Top Actions Triggered</h2>
              <div className="space-y-2">
                {(() => {
                  const maxEx = Math.max(...data.top_actions_triggered.map((a) => a.executions), 1);
                  return data.top_actions_triggered.map((action) => (
                    <HorizontalBar
                      key={action.name}
                      label={action.name}
                      value={action.executions}
                      max={maxEx}
                      color="bg-purple-400"
                    />
                  ));
                })()}
              </div>
            </div>
          )}
        </>
      ) : null}
    </div>
  );
}
