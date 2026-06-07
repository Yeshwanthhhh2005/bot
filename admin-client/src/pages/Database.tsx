import type { ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  Loader2, ExternalLink, Database as DatabaseIcon, Server, Activity,
  HardDrive, Users as UsersIcon, Info, CheckCircle2, XCircle,
} from "lucide-react";
import { AdminLayout } from "@/components/layout/AdminLayout";
import { Card, CardContent } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { RequireRole } from "@/components/RequireRole";
import { getDatabaseHealth } from "@/lib/api";
import { formatNumber } from "@/lib/utils";

export default function Database() {
  return (
    <RequireRole roles={["super_admin", "finance_admin", "analytics_admin"]}>
      <DatabaseImpl />
    </RequireRole>
  );
}

function StatusBadge({ status }: { status: "online" | "offline" }) {
  const ok = status === "online";
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-medium ${
        ok ? "bg-emerald-500/10 text-emerald-500" : "bg-red-500/10 text-red-500"
      }`}
    >
      {ok ? <CheckCircle2 className="h-3.5 w-3.5" /> : <XCircle className="h-3.5 w-3.5" />}
      {ok ? "Online" : "Offline"}
    </span>
  );
}

function Stat({ icon, label, value, sub }: { icon: ReactNode; label: string; value: string; sub?: string }) {
  return (
    <div className="min-w-0">
      <p className="text-xs text-muted-foreground flex items-center gap-1.5">{icon}{label}</p>
      <p className="text-lg font-semibold mt-0.5 truncate">{value}</p>
      {sub && <p className="text-[11px] text-muted-foreground">{sub}</p>}
    </div>
  );
}

function DatabaseImpl() {
  const { data, isLoading } = useQuery({
    queryKey: ["database-health"],
    queryFn: getDatabaseHealth,
    refetchInterval: 20_000,
  });

  const actions = data ? (
    <div className="flex gap-2">
      <a href={data.neon.console_url} target="_blank" rel="noopener noreferrer">
        <Button variant="outline" size="sm" className="gap-2"><ExternalLink className="h-4 w-4" /> Neon Console</Button>
      </a>
      <a href={data.supabase.dashboard_url} target="_blank" rel="noopener noreferrer">
        <Button variant="outline" size="sm" className="gap-2"><ExternalLink className="h-4 w-4" /> Supabase Dashboard</Button>
      </a>
    </div>
  ) : null;

  if (isLoading || !data) {
    return (
      <AdminLayout title="Database Health & Storage" subtitle="Live status of Neon & Supabase">
        <div className="flex justify-center py-16"><Loader2 className="h-6 w-6 animate-spin text-muted-foreground" /></div>
      </AdminLayout>
    );
  }

  const { neon, supabase } = data;
  const connPct =
    neon.active_connections != null && neon.max_connections
      ? Math.round((neon.active_connections / neon.max_connections) * 100)
      : null;

  return (
    <AdminLayout
      title="Database Health & Storage"
      subtitle={`Live probe of Neon & Supabase · checked ${new Date(data.checked_at).toLocaleTimeString()}`}
      actions={actions}
    >
      {/* Provider status cards */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 mb-6">
        {/* Neon */}
        <Card>
          <CardContent className="p-5">
            <div className="flex items-center justify-between mb-4">
              <div className="flex items-center gap-2 min-w-0">
                <Server className="h-5 w-5 text-primary shrink-0" />
                <div className="min-w-0">
                  <p className="font-semibold truncate">{neon.label}</p>
                  <p className="text-xs text-muted-foreground truncate">{neon.version ?? "Postgres"}</p>
                </div>
              </div>
              <StatusBadge status={neon.status} />
            </div>
            <div className="grid grid-cols-2 gap-4">
              <Stat icon={<HardDrive className="h-4 w-4" />} label="Storage used" value={neon.db_size_pretty ?? "—"} />
              <Stat
                icon={<Activity className="h-4 w-4" />}
                label="Connections"
                value={neon.active_connections != null ? `${neon.active_connections} / ${neon.max_connections ?? "?"}` : "—"}
                sub={connPct != null ? `${connPct}% of pool` : undefined}
              />
              <Stat icon={<DatabaseIcon className="h-4 w-4" />} label="Region" value={neon.region ?? "—"} />
              <Stat icon={<Activity className="h-4 w-4" />} label="Probe latency" value={neon.latency_ms != null ? `${neon.latency_ms} ms` : "—"} />
            </div>
            {neon.error && <p className="text-xs text-red-500 mt-3">Probe error: {neon.error}</p>}
          </CardContent>
        </Card>

        {/* Supabase */}
        <Card>
          <CardContent className="p-5">
            <div className="flex items-center justify-between mb-4">
              <div className="flex items-center gap-2 min-w-0">
                <DatabaseIcon className="h-5 w-5 text-primary shrink-0" />
                <div className="min-w-0">
                  <p className="font-semibold truncate">{supabase.label}</p>
                  <p className="text-xs text-muted-foreground truncate">
                    {supabase.gotrue_version ? `GoTrue ${supabase.gotrue_version}` : "Identity / auth"}
                  </p>
                </div>
              </div>
              <StatusBadge status={supabase.status} />
            </div>
            <div className="grid grid-cols-2 gap-4">
              <Stat icon={<DatabaseIcon className="h-4 w-4" />} label="Project" value={supabase.project_ref ?? "—"} />
              <Stat icon={<UsersIcon className="h-4 w-4" />} label="Auth users" value={supabase.auth_users != null ? formatNumber(supabase.auth_users) : "—"} />
              <Stat icon={<Activity className="h-4 w-4" />} label="Probe latency" value={supabase.latency_ms != null ? `${supabase.latency_ms} ms` : "—"} />
              <Stat icon={<Server className="h-4 w-4" />} label="Endpoint" value={supabase.url ? supabase.url.replace("https://", "") : "—"} />
            </div>
            {supabase.error && <p className="text-xs text-red-500 mt-3">Probe error: {supabase.error}</p>}
          </CardContent>
        </Card>
      </div>

      {/* Quota note */}
      <Card className="mb-6">
        <CardContent className="p-4 flex items-start gap-3 text-sm">
          <Info className="h-4 w-4 text-muted-foreground mt-0.5 shrink-0" />
          <p className="text-muted-foreground">
            These figures are probed <b className="text-foreground">live</b> from the databases on every load. Plan-level
            {" "}<b className="text-foreground">storage quotas, compute hours and billing</b> live only on the provider
            consoles — use <b className="text-foreground">Neon Console</b> / <b className="text-foreground">Supabase Dashboard</b>
            {" "}(top-right) for remaining quota and upgrades.
          </p>
        </CardContent>
      </Card>

      {/* Largest tables */}
      <Card>
        <CardContent className="p-0">
          <h3 className="font-semibold text-sm p-4 pb-2 flex items-center gap-2"><HardDrive className="h-4 w-4" />Largest tables (Neon)</h3>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Table</TableHead>
                <TableHead className="text-right">Size</TableHead>
                <TableHead className="text-right">Rows (est.)</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {neon.tables.map((t) => (
                <TableRow key={t.name}>
                  <TableCell className="font-mono text-xs">{t.name}</TableCell>
                  <TableCell className="text-right tabular-nums">{t.size_pretty}</TableCell>
                  <TableCell className="text-right tabular-nums text-muted-foreground">{formatNumber(t.rows)}</TableCell>
                </TableRow>
              ))}
              {neon.tables.length === 0 && (
                <TableRow>
                  <TableCell colSpan={3} className="text-center text-muted-foreground py-6 text-sm">
                    {neon.status === "offline" ? "Database unreachable" : "No tables"}
                  </TableCell>
                </TableRow>
              )}
            </TableBody>
          </Table>
        </CardContent>
      </Card>
    </AdminLayout>
  );
}
