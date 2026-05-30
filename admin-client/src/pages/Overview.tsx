import { useQuery } from "@tanstack/react-query";
import {
  Activity,
  CreditCard,
  DollarSign,
  LifeBuoy,
  MessageSquare,
  Star,
  UserPlus,
  Users as UsersIcon,
} from "lucide-react";
import { AdminLayout } from "@/components/layout/AdminLayout";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { MetricCard } from "@/components/MetricCard";
import { PieDonut, TrendArea, TrendBar, TrendLine } from "@/components/charts";
import { getOverviewMetrics, getAnalytics } from "@/lib/api";
import { delta, formatCompact, formatCurrency, formatNumber } from "@/lib/utils";

export default function Overview() {
  const metrics = useQuery({ queryKey: ["overview"], queryFn: getOverviewMetrics, refetchInterval: 15_000 });
  const analytics = useQuery({ queryKey: ["analytics"], queryFn: getAnalytics });

  const m = metrics.data;
  const revDelta = m ? delta(m.revenue_month, m.revenue_prev_month) : 0;

  const planDist = (analytics.data?.plan_distribution ?? []).map((p) => ({
    name: p.plan.charAt(0).toUpperCase() + p.plan.slice(1),
    value: p.users,
  }));

  return (
    <AdminLayout
      title="Overview"
      subtitle="Live command center — refreshes every 15 seconds"
    >
      {/* Top metric row */}
      <section className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4 mb-4">
        <MetricCard
          label="Total users"
          value={m ? formatNumber(m.total_users) : "—"}
          hint={m ? `${formatNumber(m.signups_month)} this month` : ""}
          icon={<UsersIcon className="h-4 w-4" />}
          loading={metrics.isLoading}
        />
        <MetricCard
          label="Active subs"
          value={m ? formatNumber(m.active_subscriptions) : "—"}
          hint="Paid, active"
          icon={<CreditCard className="h-4 w-4" />}
          loading={metrics.isLoading}
        />
        <MetricCard
          label="Revenue (mo)"
          value={m ? formatCurrency(m.revenue_month) : "—"}
          delta={revDelta}
          hint={m ? `vs ${formatCurrency(m.revenue_prev_month)} last mo` : ""}
          icon={<DollarSign className="h-4 w-4" />}
          loading={metrics.isLoading}
        />
        <MetricCard
          label="Revenue (all-time)"
          value={m ? formatCurrency(m.revenue_total) : "—"}
          icon={<DollarSign className="h-4 w-4" />}
          loading={metrics.isLoading}
        />
      </section>

      <section className="grid grid-cols-2 lg:grid-cols-4 gap-4 mb-4">
        <MetricCard label="DAU" value={m ? formatNumber(m.dau) : "—"} icon={<Activity className="h-4 w-4" />} loading={metrics.isLoading} />
        <MetricCard label="WAU" value={m ? formatNumber(m.wau) : "—"} icon={<Activity className="h-4 w-4" />} loading={metrics.isLoading} />
        <MetricCard label="MAU" value={m ? formatNumber(m.mau) : "—"} icon={<Activity className="h-4 w-4" />} loading={metrics.isLoading} />
        <MetricCard
          label="Signups today"
          value={m ? formatNumber(m.signups_today) : "—"}
          hint={m ? `${formatNumber(m.signups_week)} this week` : ""}
          icon={<UserPlus className="h-4 w-4" />}
          loading={metrics.isLoading}
        />
      </section>

      <section className="grid grid-cols-2 lg:grid-cols-4 gap-4 mb-6">
        <MetricCard label="Queries (all-time)" value={m ? formatCompact(m.queries_total) : "—"} icon={<MessageSquare className="h-4 w-4" />} loading={metrics.isLoading} />
        <MetricCard label="Queries (mo)" value={m ? formatCompact(m.queries_month) : "—"} icon={<MessageSquare className="h-4 w-4" />} loading={metrics.isLoading} />
        <MetricCard
          label="Open complaints"
          value={m ? formatNumber(m.open_complaints) : "—"}
          hint={m ? `${formatNumber(m.pending_complaints)} in progress` : ""}
          icon={<LifeBuoy className="h-4 w-4" />}
          loading={metrics.isLoading}
        />
        <MetricCard
          label="Avg rating"
          value={m ? `${m.avg_rating.toFixed(1)} / 5` : "—"}
          icon={<Star className="h-4 w-4" />}
          loading={metrics.isLoading}
        />
      </section>

      {/* Charts row */}
      <section className="grid grid-cols-1 lg:grid-cols-2 gap-4 mb-4">
        <Card>
          <CardHeader>
            <CardTitle>User growth</CardTitle>
            <CardDescription>Cumulative registered users (last 60 days)</CardDescription>
          </CardHeader>
          <CardContent>
            {analytics.data && <TrendArea data={analytics.data.user_growth} color="#0ea5e9" />}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Revenue trend</CardTitle>
            <CardDescription>Daily settled revenue (last 30 days)</CardDescription>
          </CardHeader>
          <CardContent>
            {analytics.data && <TrendBar data={analytics.data.revenue_trend} color="#22c55e" />}
          </CardContent>
        </Card>
      </section>

      <section className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <Card>
          <CardHeader>
            <CardTitle>Query volume</CardTitle>
            <CardDescription>Daily queries processed (last 30 days)</CardDescription>
          </CardHeader>
          <CardContent>
            {analytics.data && <TrendLine data={analytics.data.query_volume} color="#a855f7" />}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Plan distribution</CardTitle>
            <CardDescription>Users across all plan tiers</CardDescription>
          </CardHeader>
          {/* Pie + legend stack vertically on mobile (cramped side-by-side
              under 640 px), revert to row from sm+. */}
          <CardContent className="flex flex-col sm:flex-row sm:items-center gap-4">
            <div className="flex-1 min-w-0">
              <PieDonut data={planDist} height={200} />
            </div>
            <ul className="flex flex-row flex-wrap sm:flex-col gap-x-3 gap-y-1.5 text-xs sm:flex-nowrap">
              {planDist.map((p, i) => (
                <li key={p.name} className="flex items-center gap-2 whitespace-nowrap">
                  <span
                    className="inline-block h-2.5 w-2.5 rounded-sm"
                    style={{ background: ["#0ea5e9", "#22c55e", "#f59e0b", "#a855f7", "#ef4444", "#06b6d4", "#84cc16", "#ec4899"][i % 8] }}
                  />
                  <span className="text-muted-foreground sm:w-20">{p.name}</span>
                  <span className="font-medium tabular-nums">{p.value}</span>
                </li>
              ))}
            </ul>
          </CardContent>
        </Card>
      </section>

      <section className="mt-4">
        <Card>
          <CardHeader>
            <CardTitle>New signups</CardTitle>
            <CardDescription>Daily new business registrations (last 30 days)</CardDescription>
          </CardHeader>
          <CardContent>
            {analytics.data && <TrendBar data={analytics.data.signups_trend} color="#f59e0b" />}
          </CardContent>
        </Card>
      </section>
    </AdminLayout>
  );
}
