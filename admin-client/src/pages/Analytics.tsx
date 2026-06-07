import { useQuery } from "@tanstack/react-query";
import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { AdminLayout } from "@/components/layout/AdminLayout";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { MetricCard } from "@/components/MetricCard";
import { PieDonut, TrendArea, TrendLine } from "@/components/charts";
import { getAnalytics } from "@/lib/api";
import { formatNumber } from "@/lib/utils";
import { Badge } from "@/components/ui/badge";

export default function Analytics() {
  const { data } = useQuery({ queryKey: ["analytics"], queryFn: getAnalytics });

  return (
    <AdminLayout title="Platform Analytics" subtitle="Usage, performance, retention, and feature adoption">
      {/* Usage row */}
      <section className="grid grid-cols-2 lg:grid-cols-4 gap-4 mb-4">
        <MetricCard
          label="Avg queries / user / day"
          value={data ? formatNumber(data.avg_queries_per_user_day) : "—"}
        />
        <MetricCard
          label="Avg queries / user / mo"
          value={data ? formatNumber(data.avg_queries_per_user_month) : "—"}
        />
        <MetricCard
          label="Bot satisfaction"
          value={data && data.bot_satisfaction_pct != null ? `${data.bot_satisfaction_pct}%` : "—"}
        />
        <MetricCard
          label="Handoff rate"
          value={data ? `${data.handoff_rate_pct}%` : "—"}
        />
      </section>

      <section className="grid grid-cols-1 lg:grid-cols-2 gap-4 mb-4">
        <Card>
          <CardHeader>
            <CardTitle>Query volume</CardTitle>
            <CardDescription>Daily queries processed (last 30 days)</CardDescription>
          </CardHeader>
          <CardContent>{data && <TrendLine data={data.query_volume} color="#0ea5e9" />}</CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Peak usage hours</CardTitle>
            <CardDescription>Queries by hour of day (UTC)</CardDescription>
          </CardHeader>
          <CardContent>
            {data && (
              <ResponsiveContainer width="100%" height={220}>
                <BarChart data={data.peak_hours}>
                  <CartesianGrid stroke="hsl(var(--border))" vertical={false} />
                  <XAxis dataKey="hour" tick={{ fontSize: 10, fill: "hsl(var(--muted-foreground))" }} tickLine={false} axisLine={false} />
                  <YAxis tick={{ fontSize: 10, fill: "hsl(var(--muted-foreground))" }} tickLine={false} axisLine={false} width={40} />
                  <Tooltip contentStyle={{ background: "hsl(var(--popover))", border: "1px solid hsl(var(--border))", borderRadius: 6, fontSize: 12 }} />
                  <Bar dataKey="queries" fill="#f59e0b" radius={[4, 4, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            )}
          </CardContent>
        </Card>
      </section>

      <section className="grid grid-cols-1 lg:grid-cols-2 gap-4 mb-4">
        <Card>
          <CardHeader>
            <CardTitle>Most active businesses</CardTitle>
            <CardDescription>Top 8 by query usage</CardDescription>
          </CardHeader>
          <CardContent>
            <ul className="space-y-2">
              {data?.top_users.map((u, i) => (
                <li key={u.user_id} className="flex items-center justify-between border-b border-border last:border-0 pb-2 last:pb-0">
                  <div className="flex items-center gap-3 min-w-0">
                    <span className="text-xs font-mono w-5 text-muted-foreground">{i + 1}</span>
                    <span className="text-sm font-medium truncate">{u.business_name}</span>
                  </div>
                  <span className="tabular-nums text-sm">{formatNumber(u.queries)}</span>
                </li>
              ))}
            </ul>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Top conversation topics</CardTitle>
            <CardDescription>Most common questions across all bots</CardDescription>
          </CardHeader>
          <CardContent>
            <ul className="space-y-3">
              {data?.top_topics.map((t) => {
                const max = data.top_topics[0]?.count ?? 1;
                return (
                  <li key={t.topic}>
                    <div className="flex items-center justify-between text-xs mb-1">
                      <span className="font-medium">{t.topic}</span>
                      <span className="tabular-nums text-muted-foreground">{formatNumber(t.count)}</span>
                    </div>
                    <div className="h-1.5 rounded-full bg-muted overflow-hidden">
                      <div className="h-full bg-primary" style={{ width: `${(t.count / max) * 100}%` }} />
                    </div>
                  </li>
                );
              })}
            </ul>
          </CardContent>
        </Card>
      </section>

      {/* Chatbot performance */}
      <section className="grid grid-cols-1 lg:grid-cols-3 gap-4 mb-4">
        <Card>
          <CardHeader>
            <CardTitle>Bot response time</CardTitle>
          </CardHeader>
          <CardContent>
            <p className="text-3xl font-bold tabular-nums">{data ? `${(data.bot_avg_response_ms / 1000).toFixed(2)}s` : "—"}</p>
            <p className="text-xs text-muted-foreground mt-1">Average across all projects (last 7 days)</p>
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>Bot satisfaction</CardTitle>
          </CardHeader>
          <CardContent>
            <p className="text-3xl font-bold tabular-nums">{data && data.bot_satisfaction_pct != null ? `${data.bot_satisfaction_pct}%` : "—"}</p>
            <p className="text-xs text-muted-foreground mt-1">{data && data.bot_satisfaction_pct != null ? "From post-chat 👍/👎 ratings" : "Not tracked yet"}</p>
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>Handoff trigger rate</CardTitle>
          </CardHeader>
          <CardContent>
            <p className="text-3xl font-bold tabular-nums">{data ? `${data.handoff_rate_pct}%` : "—"}</p>
            <p className="text-xs text-muted-foreground mt-1">Bot → human handoff frequency</p>
          </CardContent>
        </Card>
      </section>

      {/* Feature usage */}
      <section className="mb-4">
        <Card>
          <CardHeader>
            <CardTitle>Feature usage</CardTitle>
            <CardDescription>Adoption % across active customers</CardDescription>
          </CardHeader>
          <CardContent>
            <ul className="space-y-3">
              {data?.feature_usage.map((f) => (
                <li key={f.feature}>
                  <div className="flex items-center justify-between text-sm mb-1">
                    <span className="font-medium">{f.feature}</span>
                    <span className="tabular-nums flex items-center gap-2">
                      <span>{f.usage_pct}%</span>
                      <Badge variant={f.trend_pct >= 0 ? "success" : "destructive"}>
                        {f.trend_pct >= 0 ? "+" : ""}{f.trend_pct}%
                      </Badge>
                    </span>
                  </div>
                  <div className="h-2 rounded-full bg-muted overflow-hidden">
                    <div className="h-full bg-primary" style={{ width: `${f.usage_pct}%` }} />
                  </div>
                </li>
              ))}
            </ul>
          </CardContent>
        </Card>
      </section>

      {/* Geo + device */}
      <section className="grid grid-cols-1 lg:grid-cols-2 gap-4 mb-4">
        <Card>
          <CardHeader>
            <CardTitle>Geographic distribution</CardTitle>
            <CardDescription>Users by country</CardDescription>
          </CardHeader>
          <CardContent>
            {data && data.geo_breakdown.length > 0 ? (
              <ul className="space-y-2 max-h-[260px] overflow-y-auto pr-2">
                {data.geo_breakdown.map((g) => {
                  const max = data.geo_breakdown[0]?.users ?? 1;
                  return (
                    <li key={g.country} className="grid grid-cols-[1fr_auto_120px] items-center gap-3 text-sm">
                      <span className="truncate">{g.country}</span>
                      <span className="tabular-nums text-muted-foreground">{g.users}</span>
                      <div className="h-1.5 rounded-full bg-muted overflow-hidden">
                        <div className="h-full bg-primary" style={{ width: `${(g.users / max) * 100}%` }} />
                      </div>
                    </li>
                  );
                })}
              </ul>
            ) : (
              <p className="text-sm text-muted-foreground py-8">Not tracked yet.</p>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Device breakdown</CardTitle>
          </CardHeader>
          <CardContent className="flex items-center gap-4">
            {data && data.device_breakdown.length > 0 ? (
              <>
                <div className="flex-1">
                  <PieDonut data={data.device_breakdown.map((d) => ({ name: d.device, value: d.pct }))} height={200} />
                </div>
                <ul className="text-sm space-y-1">
                  {data.device_breakdown.map((d, i) => (
                    <li key={d.device} className="flex items-center gap-2">
                      <span className="inline-block h-2.5 w-2.5 rounded-sm" style={{ background: ["#0ea5e9", "#22c55e", "#f59e0b"][i] }} />
                      <span className="text-muted-foreground w-20">{d.device}</span>
                      <span className="font-medium tabular-nums">{d.pct}%</span>
                    </li>
                  ))}
                </ul>
              </>
            ) : (
              <p className="text-sm text-muted-foreground py-8">Not tracked yet.</p>
            )}
          </CardContent>
        </Card>
      </section>

      {/* Retention */}
      <section className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <Card>
          <CardHeader>
            <CardTitle>Retention (Day 7)</CardTitle>
            <CardDescription>% returning within 7 days</CardDescription>
          </CardHeader>
          <CardContent>
            <p className="text-4xl font-bold">{data ? `${data.retention_day7}%` : "—"}</p>
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>Retention (Day 30)</CardTitle>
            <CardDescription>% returning within 30 days</CardDescription>
          </CardHeader>
          <CardContent>
            <p className="text-4xl font-bold">{data ? `${data.retention_day30}%` : "—"}</p>
          </CardContent>
        </Card>
        <Card className="lg:col-span-1">
          <CardHeader>
            <CardTitle>Top churn reasons</CardTitle>
            <CardDescription>From exit survey</CardDescription>
          </CardHeader>
          <CardContent>
            <ul className="space-y-2 text-sm">
              {data?.churn_reasons.map((c) => (
                <li key={c.reason} className="flex items-center justify-between">
                  <span className="truncate">{c.reason}</span>
                  <span className="tabular-nums text-muted-foreground">{c.pct}%</span>
                </li>
              ))}
            </ul>
          </CardContent>
        </Card>
      </section>

      {/* Bottom line trend */}
      <section className="mt-4">
        <Card>
          <CardHeader>
            <CardTitle>User growth</CardTitle>
            <CardDescription>Cumulative active users (last 60 days)</CardDescription>
          </CardHeader>
          <CardContent>{data && <TrendArea data={data.user_growth} color="#0ea5e9" height={260} />}</CardContent>
        </Card>
      </section>
    </AdminLayout>
  );
}
