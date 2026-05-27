import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ScrollText } from "lucide-react";
import { AdminLayout } from "@/components/layout/AdminLayout";
import { RequireRole } from "@/components/RequireRole";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Badge } from "@/components/ui/badge";
import { ExportButton } from "@/components/ExportButton";
import { EmptyState } from "@/components/EmptyState";
import { listAudit, listAdmins } from "@/lib/api";
import { fmtDate, formatNumber } from "@/lib/utils";

export default function AuditLogs() {
  return (
    <RequireRole roles={["super_admin"]}>
      <Impl />
    </RequireRole>
  );
}

function Impl() {
  const { data: entries = [] } = useQuery({ queryKey: ["audit"], queryFn: listAudit, refetchInterval: 10_000 });
  const { data: admins = [] } = useQuery({ queryKey: ["admins"], queryFn: listAdmins });

  const [adminId, setAdminId] = useState<"all" | string>("all");
  const [type, setType] = useState<"all" | string>("all");
  const [q, setQ] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");

  const filtered = useMemo(() => {
    return entries.filter((e) => {
      if (adminId !== "all" && e.admin_id !== adminId) return false;
      if (type !== "all" && e.target_type !== type) return false;
      if (from && e.created_at < from) return false;
      if (to && e.created_at > new Date(new Date(to).getTime() + 86_400_000).toISOString()) return false;
      if (q) {
        const n = q.toLowerCase();
        if (!e.action.toLowerCase().includes(n) && !(e.target_label ?? "").toLowerCase().includes(n) && !(e.detail ?? "").toLowerCase().includes(n)) {
          return false;
        }
      }
      return true;
    });
  }, [entries, adminId, type, from, to, q]);

  const exportRows = filtered.map((e) => ({
    id: e.id,
    timestamp: e.created_at,
    admin_id: e.admin_id,
    admin_name: e.admin_name,
    admin_role: e.admin_role,
    action: e.action,
    target_type: e.target_type,
    target_id: e.target_id ?? "",
    target_label: e.target_label ?? "",
    detail: e.detail ?? "",
  }));

  return (
    <AdminLayout
      title="Audit Logs"
      subtitle={`${formatNumber(filtered.length)} of ${formatNumber(entries.length)} entries`}
      actions={<ExportButton filename={`botgpt-audit-${new Date().toISOString().slice(0, 10)}`} rows={exportRows} />}
    >
      <Card className="mb-4">
        <CardContent className="p-4 flex flex-wrap items-center gap-3">
          <Input
            placeholder="Search action, target, detail…"
            value={q}
            onChange={(e) => setQ(e.target.value)}
            className="flex-1 min-w-[220px]"
          />
          <Select value={adminId} onValueChange={(v) => setAdminId(v)}>
            <SelectTrigger className="w-[180px]"><SelectValue /></SelectTrigger>
            <SelectContent>
              <SelectItem value="all">All admins</SelectItem>
              {admins.map((a) => (
                <SelectItem key={a.id} value={a.id}>{a.name}</SelectItem>
              ))}
            </SelectContent>
          </Select>
          <Select value={type} onValueChange={(v) => setType(v)}>
            <SelectTrigger className="w-[150px]"><SelectValue /></SelectTrigger>
            <SelectContent>
              <SelectItem value="all">Any target type</SelectItem>
              <SelectItem value="user">user</SelectItem>
              <SelectItem value="ticket">ticket</SelectItem>
              <SelectItem value="review">review</SelectItem>
              <SelectItem value="plan">plan</SelectItem>
              <SelectItem value="notification">notification</SelectItem>
              <SelectItem value="settings">settings</SelectItem>
              <SelectItem value="admin">admin</SelectItem>
              <SelectItem value="system">system</SelectItem>
            </SelectContent>
          </Select>
          <Input type="date" value={from} onChange={(e) => setFrom(e.target.value)} className="w-[150px]" />
          <Input type="date" value={to} onChange={(e) => setTo(e.target.value)} className="w-[150px]" />
        </CardContent>
      </Card>

      <Card>
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>When</TableHead>
              <TableHead>Admin</TableHead>
              <TableHead>Action</TableHead>
              <TableHead>Target</TableHead>
              <TableHead>Detail</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {filtered.length === 0 && (
              <TableRow>
                <TableCell colSpan={5}>
                  <EmptyState
                    title="No matching audit entries"
                    description="Try a wider date range or clear the search."
                    icon={<ScrollText className="h-5 w-5" />}
                  />
                </TableCell>
              </TableRow>
            )}
            {filtered.slice(0, 500).map((e) => (
              <TableRow key={e.id}>
                <TableCell className="text-xs text-muted-foreground whitespace-nowrap">{fmtDate(e.created_at, true)}</TableCell>
                <TableCell>
                  <div className="font-medium text-sm">{e.admin_name}</div>
                  <Badge variant="outline" className="mt-0.5">{e.admin_role.replace("_", " ")}</Badge>
                </TableCell>
                <TableCell className="text-sm font-medium">{e.action}</TableCell>
                <TableCell>
                  <Badge variant="secondary">{e.target_type}</Badge>
                  {e.target_label && <span className="ml-2 text-xs">{e.target_label}</span>}
                  {e.target_id && <span className="ml-2 text-xs text-muted-foreground font-mono">{e.target_id}</span>}
                </TableCell>
                <TableCell className="text-xs text-muted-foreground max-w-sm truncate">{e.detail}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
        {filtered.length > 500 && (
          <div className="p-3 border-t border-border text-xs text-muted-foreground text-center">
            Showing first 500. Use filters or export CSV for the full set.
          </div>
        )}
      </Card>
    </AdminLayout>
  );
}
