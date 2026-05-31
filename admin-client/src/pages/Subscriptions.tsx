import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CreditCard, DollarSign, Edit3, Repeat, TrendingUp } from "lucide-react";
import { toast } from "sonner";
import { AdminLayout } from "@/components/layout/AdminLayout";
import { RequireRole } from "@/components/RequireRole";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";
import { Label } from "@/components/ui/label";
import { Badge } from "@/components/ui/badge";
import { MetricCard } from "@/components/MetricCard";
import { PieDonut, TrendBar } from "@/components/charts";
import { ExportButton } from "@/components/ExportButton";
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { getAnalytics, getOverviewMetrics, listPlans, listTransactions, listUsers, updatePlan } from "@/lib/api";
import { delta, fmtDate, formatCurrency, formatNumber } from "@/lib/utils";
import type { Plan, PlanTier } from "@/lib/types";

export default function Subscriptions() {
  return (
    <RequireRole roles={["super_admin", "finance_admin"]}>
      <SubsImpl />
    </RequireRole>
  );
}

function SubsImpl() {
  const overview = useQuery({ queryKey: ["overview"], queryFn: getOverviewMetrics });
  const analytics = useQuery({ queryKey: ["analytics"], queryFn: getAnalytics });
  const { data: tx = [] } = useQuery({ queryKey: ["transactions"], queryFn: listTransactions });
  const { data: plans = [] } = useQuery({ queryKey: ["plans"], queryFn: listPlans });
  const { data: users = [] } = useQuery({ queryKey: ["users"], queryFn: listUsers });

  const m = overview.data;
  const revDelta = m ? delta(m.revenue_month, m.revenue_prev_month) : 0;

  // MRR is the average monthly settled revenue over the last 3 months (approximate)
  const mrr = useMemo(() => {
    const ninetyDaysAgo = Date.now() - 90 * 86_400_000;
    const recent = tx.filter((t) => t.status === "settled" && new Date(t.created_at).getTime() >= ninetyDaysAgo);
    const total = recent.reduce((s, t) => s + t.amount_usd, 0);
    return Math.round(total / 3);
  }, [tx]);
  const arr = mrr * 12;

  const planRows = useMemo(
    () =>
      plans.map((p) => {
        const planUsers = users.filter((u) => u.plan === p.id);
        const settled = tx.filter((t) => t.plan === p.id && t.status === "settled");
        const revenue = settled.reduce((s, t) => s + t.amount_usd, 0);
        const churned = planUsers.filter((u) => u.status === "churned").length;
        const churn = planUsers.length ? (churned / planUsers.length) * 100 : 0;
        return {
          plan: p,
          users: planUsers.length,
          revenue,
          churn_pct: Math.round(churn * 10) / 10,
        };
      }),
    [plans, users, tx]
  );

  // Transaction filters
  const [planFilter, setPlanFilter] = useState<"all" | PlanTier>("all");
  const [q, setQ] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");

  const filteredTx = useMemo(() => {
    return tx.filter((t) => {
      if (planFilter !== "all" && t.plan !== planFilter) return false;
      if (q && !t.business_name.toLowerCase().includes(q.toLowerCase()) && !t.id.includes(q)) return false;
      if (from && t.created_at < from) return false;
      if (to && t.created_at > new Date(new Date(to).getTime() + 86_400_000).toISOString()) return false;
      return true;
    });
  }, [tx, planFilter, q, from, to]);

  return (
    <AdminLayout title="Subscriptions & Revenue" subtitle="Financial overview, plans, and transactions">
      <section className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4 mb-4">
        <MetricCard
          label="MRR"
          value={formatCurrency(mrr)}
          icon={<Repeat className="h-4 w-4" />}
          hint="3-month average"
        />
        <MetricCard label="ARR" value={formatCurrency(arr)} icon={<TrendingUp className="h-4 w-4" />} hint="MRR × 12" />
        <MetricCard
          label="Revenue (mo)"
          value={m ? formatCurrency(m.revenue_month) : "—"}
          delta={revDelta}
          icon={<DollarSign className="h-4 w-4" />}
          hint={m ? `vs ${formatCurrency(m.revenue_prev_month)} last mo` : ""}
        />
        <MetricCard
          label="Active subscriptions"
          value={m ? formatNumber(m.active_subscriptions) : "—"}
          icon={<CreditCard className="h-4 w-4" />}
        />
      </section>

      <section className="grid grid-cols-1 lg:grid-cols-3 gap-4 mb-4">
        <Card className="lg:col-span-2">
          <CardHeader>
            <CardTitle>Revenue trend</CardTitle>
            <CardDescription>Daily settled revenue (last 30 days)</CardDescription>
          </CardHeader>
          <CardContent>{analytics.data && <TrendBar data={analytics.data.revenue_trend} color="#22c55e" />}</CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>Revenue by plan</CardTitle>
          </CardHeader>
          <CardContent>
            <PieDonut
              data={planRows.filter((p) => p.revenue > 0).map((p) => ({ name: p.plan.name, value: p.revenue }))}
              height={200}
            />
          </CardContent>
        </Card>
      </section>

      <Tabs defaultValue="plans">
        <TabsList>
          <TabsTrigger value="plans">Plan breakdown</TabsTrigger>
          <TabsTrigger value="transactions">Transactions</TabsTrigger>
        </TabsList>

        <TabsContent value="plans">
          <Card>
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Plan</TableHead>
                  <TableHead>Users</TableHead>
                  <TableHead>Price</TableHead>
                  <TableHead>Queries inc.</TableHead>
                  <TableHead>Revenue</TableHead>
                  <TableHead>Churn</TableHead>
                  <TableHead>Status</TableHead>
                  <TableHead className="text-right">Manage</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {planRows.map((row) => (
                  <PlanRow key={row.plan.id} planRow={row} />
                ))}
              </TableBody>
            </Table>
          </Card>
        </TabsContent>

        <TabsContent value="transactions">
          <Card className="mb-3">
            <CardContent className="p-4 flex flex-wrap items-center gap-3">
              <Input
                placeholder="Search by business or tx id…"
                value={q}
                onChange={(e) => setQ(e.target.value)}
                className="flex-1 min-w-[200px]"
              />
              <Select value={planFilter} onValueChange={(v) => setPlanFilter(v as typeof planFilter)}>
                <SelectTrigger className="w-[140px]">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="all">All plans</SelectItem>
                  {plans.map((p) => (
                    <SelectItem key={p.id} value={p.id}>{p.name}</SelectItem>
                  ))}
                </SelectContent>
              </Select>
              <Input type="date" value={from} onChange={(e) => setFrom(e.target.value)} className="w-[150px]" />
              <Input type="date" value={to} onChange={(e) => setTo(e.target.value)} className="w-[150px]" />
              <ExportButton
                filename={`botgpt-transactions-${new Date().toISOString().slice(0, 10)}`}
                rows={filteredTx.map((t) => ({
                  id: t.id,
                  user_id: t.user_id,
                  business_name: t.business_name,
                  plan: t.plan,
                  amount_usd: t.amount_usd,
                  gateway: t.gateway,
                  status: t.status,
                  created_at: t.created_at,
                }))}
              />
            </CardContent>
          </Card>

          <Card>
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Transaction</TableHead>
                  <TableHead>Business</TableHead>
                  <TableHead>Plan</TableHead>
                  <TableHead>Gateway</TableHead>
                  <TableHead>Amount</TableHead>
                  <TableHead>Status</TableHead>
                  <TableHead>Date</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {filteredTx.slice(0, 200).map((t) => (
                  <TableRow key={t.id}>
                    <TableCell className="font-mono text-xs">{t.id}</TableCell>
                    <TableCell className="font-medium">{t.business_name}</TableCell>
                    <TableCell><Badge variant="secondary">{t.plan}</Badge></TableCell>
                    <TableCell>{t.gateway}</TableCell>
                    <TableCell className="tabular-nums">{formatCurrency(t.amount_usd)}</TableCell>
                    <TableCell>
                      <Badge variant={t.status === "settled" ? "success" : t.status === "refunded" ? "destructive" : "secondary"}>{t.status}</Badge>
                    </TableCell>
                    <TableCell className="text-sm text-muted-foreground">{fmtDate(t.created_at, true)}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
            {filteredTx.length > 200 && (
              <div className="p-3 border-t border-border text-xs text-muted-foreground text-center">
                Showing first 200 of {formatNumber(filteredTx.length)}. Refine filters to narrow down.
              </div>
            )}
          </Card>
        </TabsContent>
      </Tabs>
    </AdminLayout>
  );
}

function PlanRow({ planRow }: { planRow: { plan: Plan; users: number; revenue: number; churn_pct: number } }) {
  const qc = useQueryClient();
  const [editing, setEditing] = useState(false);
  const [price, setPrice] = useState(String(planRow.plan.price_usd));
  const [queries, setQueries] = useState(String(planRow.plan.queries_included));
  const [active, setActive] = useState(planRow.plan.is_active);

  const mut = useMutation({
    mutationFn: () =>
      updatePlan(planRow.plan.id, {
        price_usd: parseFloat(price),
        queries_included: parseInt(queries),
        is_active: active,
      }),
    onSuccess: () => {
      toast.success("Plan saved");
      qc.invalidateQueries({ queryKey: ["plans"] });
      setEditing(false);
    },
  });

  return (
    <>
      <TableRow>
        <TableCell className="font-medium">{planRow.plan.name}</TableCell>
        <TableCell>{formatNumber(planRow.users)}</TableCell>
        <TableCell>{formatCurrency(planRow.plan.price_usd)}</TableCell>
        <TableCell>{formatNumber(planRow.plan.queries_included)}</TableCell>
        <TableCell className="tabular-nums">{formatCurrency(planRow.revenue)}</TableCell>
        <TableCell>{planRow.churn_pct}%</TableCell>
        <TableCell>
          <Badge variant={planRow.plan.is_active ? "success" : "outline"}>
            {planRow.plan.is_active ? "Active" : "Disabled"}
          </Badge>
        </TableCell>
        <TableCell className="text-right">
          <Button variant="ghost" size="sm" onClick={() => setEditing(true)}>
            <Edit3 className="h-4 w-4" />
            Edit
          </Button>
        </TableCell>
      </TableRow>
      <Dialog open={editing} onOpenChange={setEditing}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Edit {planRow.plan.name} plan</DialogTitle>
          </DialogHeader>
          <div className="space-y-3">
            <div className="space-y-1">
              <Label>Price (INR)</Label>
              <Input type="number" step="0.01" value={price} onChange={(e) => setPrice(e.target.value)} />
            </div>
            <div className="space-y-1">
              <Label>Queries included</Label>
              <Input type="number" value={queries} onChange={(e) => setQueries(e.target.value)} />
            </div>
            <div className="flex items-center justify-between rounded-md border border-border p-3">
              <div>
                <p className="text-sm font-medium">Plan enabled</p>
                <p className="text-xs text-muted-foreground">If disabled, new purchases of this plan are blocked.</p>
              </div>
              <Switch checked={active} onCheckedChange={setActive} />
            </div>
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setEditing(false)}>Cancel</Button>
            <Button onClick={() => mut.mutate()} disabled={mut.isPending}>
              {mut.isPending ? "Saving…" : "Save changes"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}
