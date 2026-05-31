import { useQuery } from "@tanstack/react-query";
import { Loader2, ExternalLink, DollarSign, Cpu, MessageSquare, Info } from "lucide-react";
import { AdminLayout } from "@/components/layout/AdminLayout";
import { Card, CardContent } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { RequireRole } from "@/components/RequireRole";
import { getLlmUsage } from "@/lib/api";
import { formatNumber } from "@/lib/utils";

const OPENAI_DASHBOARD = "https://platform.openai.com/usage";

// Real OpenAI spend is in USD; show more precision for tiny per-query figures.
const usd = (n: number) => (n >= 1 ? `$${n.toFixed(2)}` : `$${n.toFixed(4)}`);

export default function LlmUsage() {
  return (
    <RequireRole roles={["super_admin", "finance_admin", "analytics_admin"]}>
      <LlmUsageImpl />
    </RequireRole>
  );
}

function LlmUsageImpl() {
  const { data, isLoading } = useQuery({ queryKey: ["llm-usage"], queryFn: getLlmUsage });

  const openaiBtn = (
    <a href={OPENAI_DASHBOARD} target="_blank" rel="noopener noreferrer">
      <Button variant="outline" size="sm" className="gap-2">
        <ExternalLink className="h-4 w-4" /> Open OpenAI Dashboard
      </Button>
    </a>
  );

  if (isLoading || !data) {
    return (
      <AdminLayout title="LLM Cost & Usage" subtitle="Token spend across all bots" actions={openaiBtn}>
        <div className="flex justify-center py-16"><Loader2 className="h-6 w-6 animate-spin text-muted-foreground" /></div>
      </AdminLayout>
    );
  }

  const maxDaily = Math.max(1, ...data.daily.map((d) => d.cost_usd));

  return (
    <AdminLayout title="LLM Cost & Usage" subtitle="Real token spend from your own telemetry (USD)" actions={openaiBtn}>
      {/* Totals */}
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-4 mb-6">
        {([["Today", data.totals.today], ["This month", data.totals.month], ["All time", data.totals.all_time]] as const).map(
          ([label, w]) => (
            <Card key={label}>
              <CardContent className="p-5">
                <p className="text-xs text-muted-foreground">{label}</p>
                <p className="text-2xl font-bold tracking-tight mt-1">{usd(w.cost_usd)}</p>
                <div className="flex items-center gap-4 mt-2 text-xs text-muted-foreground">
                  <span className="flex items-center gap-1"><Cpu className="h-3.5 w-3.5" />{formatNumber(w.tokens)} tokens</span>
                  <span className="flex items-center gap-1"><MessageSquare className="h-3.5 w-3.5" />{formatNumber(w.queries)} queries</span>
                </div>
              </CardContent>
            </Card>
          ),
        )}
      </div>

      {/* Balance note */}
      <Card className="mb-6">
        <CardContent className="p-4 flex items-start gap-3 text-sm">
          <Info className="h-4 w-4 text-muted-foreground mt-0.5 shrink-0" />
          <p className="text-muted-foreground">
            OpenAI has no API for account balance / remaining credits, so that lives only on their dashboard.
            Click <b className="text-foreground">Open OpenAI Dashboard</b> (top-right) for your live balance and the
            org-wide bill. The figures here are computed from every bot turn we log, so they break down by customer,
            project, and tier — which the OpenAI dashboard can't do.
          </p>
        </CardContent>
      </Card>

      {/* Daily trend */}
      <Card className="mb-6">
        <CardContent className="p-5">
          <h3 className="font-semibold text-sm mb-4 flex items-center gap-2"><DollarSign className="h-4 w-4" />Daily spend (last 30 days)</h3>
          {data.daily.length === 0 ? (
            <p className="text-sm text-muted-foreground">No usage recorded yet.</p>
          ) : (
            <div className="space-y-1.5">
              {data.daily.slice().reverse().map((d) => (
                <div key={d.day} className="flex items-center gap-3 text-xs">
                  <span className="w-20 text-muted-foreground shrink-0">{d.day}</span>
                  <div className="flex-1 bg-muted/40 rounded h-4 overflow-hidden">
                    <div className="h-full bg-primary/70" style={{ width: `${(d.cost_usd / maxDaily) * 100}%` }} />
                  </div>
                  <span className="w-16 text-right tabular-nums">{usd(d.cost_usd)}</span>
                  <span className="w-24 text-right text-muted-foreground tabular-nums">{formatNumber(d.queries)} q</span>
                </div>
              ))}
            </div>
          )}
        </CardContent>
      </Card>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        {/* By customer */}
        <Card>
          <CardContent className="p-0">
            <h3 className="font-semibold text-sm p-4 pb-2">Top customers by spend</h3>
            <Table>
              <TableHeader><TableRow><TableHead>Customer</TableHead><TableHead className="text-right">Cost</TableHead><TableHead className="text-right">Tokens</TableHead><TableHead className="text-right">Queries</TableHead></TableRow></TableHeader>
              <TableBody>
                {data.by_customer.map((c) => (
                  <TableRow key={c.email}>
                    <TableCell className="truncate max-w-[180px]">{c.email}</TableCell>
                    <TableCell className="text-right tabular-nums">{usd(c.cost_usd)}</TableCell>
                    <TableCell className="text-right tabular-nums text-muted-foreground">{formatNumber(c.tokens)}</TableCell>
                    <TableCell className="text-right tabular-nums text-muted-foreground">{formatNumber(c.queries)}</TableCell>
                  </TableRow>
                ))}
                {data.by_customer.length === 0 && <TableRow><TableCell colSpan={4} className="text-center text-muted-foreground py-6 text-sm">No data yet</TableCell></TableRow>}
              </TableBody>
            </Table>
          </CardContent>
        </Card>

        {/* By tier */}
        <Card>
          <CardContent className="p-0">
            <h3 className="font-semibold text-sm p-4 pb-2">Cost by tier</h3>
            <Table>
              <TableHeader><TableRow><TableHead>Tier</TableHead><TableHead className="text-right">Queries</TableHead><TableHead className="text-right">Avg / query</TableHead><TableHead className="text-right">Total</TableHead></TableRow></TableHeader>
              <TableBody>
                {data.by_tier.map((t) => (
                  <TableRow key={t.tier}>
                    <TableCell className="capitalize">{t.tier}</TableCell>
                    <TableCell className="text-right tabular-nums text-muted-foreground">{formatNumber(t.queries)}</TableCell>
                    <TableCell className="text-right tabular-nums">{usd(t.avg_cost_usd)}</TableCell>
                    <TableCell className="text-right tabular-nums">{usd(t.total_cost_usd)}</TableCell>
                  </TableRow>
                ))}
                {data.by_tier.length === 0 && <TableRow><TableCell colSpan={4} className="text-center text-muted-foreground py-6 text-sm">No data yet</TableCell></TableRow>}
              </TableBody>
            </Table>
          </CardContent>
        </Card>
      </div>

      {/* By project */}
      <Card className="mt-6">
        <CardContent className="p-0">
          <h3 className="font-semibold text-sm p-4 pb-2">Top projects by spend</h3>
          <Table>
            <TableHeader><TableRow><TableHead>Project</TableHead><TableHead>Owner</TableHead><TableHead className="text-right">Cost</TableHead><TableHead className="text-right">Tokens</TableHead><TableHead className="text-right">Queries</TableHead></TableRow></TableHeader>
            <TableBody>
              {data.by_project.map((p, i) => (
                <TableRow key={i}>
                  <TableCell className="truncate max-w-[200px]">{p.project}</TableCell>
                  <TableCell className="truncate max-w-[180px] text-muted-foreground">{p.email}</TableCell>
                  <TableCell className="text-right tabular-nums">{usd(p.cost_usd)}</TableCell>
                  <TableCell className="text-right tabular-nums text-muted-foreground">{formatNumber(p.tokens)}</TableCell>
                  <TableCell className="text-right tabular-nums text-muted-foreground">{formatNumber(p.queries)}</TableCell>
                </TableRow>
              ))}
              {data.by_project.length === 0 && <TableRow><TableCell colSpan={5} className="text-center text-muted-foreground py-6 text-sm">No data yet</TableCell></TableRow>}
            </TableBody>
          </Table>
        </CardContent>
      </Card>
    </AdminLayout>
  );
}
