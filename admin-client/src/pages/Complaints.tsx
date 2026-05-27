import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "wouter";
import { ExternalLink, Search, Clock4 } from "lucide-react";
import { AdminLayout } from "@/components/layout/AdminLayout";
import { RequireRole } from "@/components/RequireRole";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Button } from "@/components/ui/button";
import { PriorityPill, TicketStatusPill } from "@/components/StatusPill";
import { MetricCard } from "@/components/MetricCard";
import { ExportButton } from "@/components/ExportButton";
import { EmptyState } from "@/components/EmptyState";
import { listTickets } from "@/lib/api";
import type { TicketStatus, TicketPriority } from "@/lib/types";
import { fmtDate, formatNumber, timeAgo } from "@/lib/utils";

const STATUS_OPTS: ("all" | TicketStatus)[] = ["all", "open", "in_progress", "resolved", "closed"];
const PRI_OPTS: ("all" | TicketPriority)[] = ["all", "low", "medium", "high", "urgent"];
const TYPE_OPTS = ["all", "billing", "technical", "feature", "abuse", "other"] as const;

export default function Complaints() {
  return (
    <RequireRole roles={["super_admin", "support_admin"]}>
      <ComplaintsImpl />
    </RequireRole>
  );
}

function ComplaintsImpl() {
  const { data: tickets = [] } = useQuery({ queryKey: ["tickets"], queryFn: listTickets, refetchInterval: 30_000 });
  const [status, setStatus] = useState<(typeof STATUS_OPTS)[number]>("all");
  const [pri, setPri] = useState<(typeof PRI_OPTS)[number]>("all");
  const [type, setType] = useState<(typeof TYPE_OPTS)[number]>("all");
  const [q, setQ] = useState("");

  const filtered = useMemo(() => {
    return tickets.filter((t) => {
      if (status !== "all" && t.status !== status) return false;
      if (pri !== "all" && t.priority !== pri) return false;
      if (type !== "all" && t.complaint_type !== type) return false;
      if (q && !t.subject.toLowerCase().includes(q.toLowerCase()) && !t.business_name.toLowerCase().includes(q.toLowerCase())) return false;
      return true;
    });
  }, [tickets, status, pri, type, q]);

  const open = tickets.filter((t) => t.status === "open").length;
  const inProgress = tickets.filter((t) => t.status === "in_progress").length;
  const week = Date.now() - 7 * 86_400_000;
  const resolvedWeek = tickets.filter((t) => t.resolved_at && new Date(t.resolved_at).getTime() >= week).length;
  const resolved = tickets.filter((t) => t.resolved_at);
  const avgResolutionHours =
    resolved.length === 0
      ? 0
      : resolved.reduce((s, t) => {
          const dt = (new Date(t.resolved_at!).getTime() - new Date(t.created_at).getTime()) / 3_600_000;
          return s + dt;
        }, 0) / resolved.length;

  return (
    <AdminLayout
      title="Complaints & Tickets"
      subtitle={`${formatNumber(filtered.length)} of ${formatNumber(tickets.length)} tickets`}
      actions={
        <ExportButton
          filename={`botgpt-tickets-${new Date().toISOString().slice(0, 10)}`}
          rows={filtered.map((t) => ({
            id: t.id,
            business_name: t.business_name,
            subject: t.subject,
            complaint_type: t.complaint_type,
            priority: t.priority,
            status: t.status,
            created_at: t.created_at,
            resolved_at: t.resolved_at ?? "",
          }))}
        />
      }
    >
      <section className="grid grid-cols-2 lg:grid-cols-4 gap-4 mb-4">
        <MetricCard label="Total tickets" value={formatNumber(tickets.length)} />
        <MetricCard label="Open" value={formatNumber(open)} />
        <MetricCard label="In progress" value={formatNumber(inProgress)} />
        <MetricCard
          label="Resolved this week"
          value={formatNumber(resolvedWeek)}
          hint={`avg ${avgResolutionHours.toFixed(1)}h`}
          icon={<Clock4 className="h-4 w-4" />}
        />
      </section>

      <Card className="mb-4">
        <CardContent className="p-4 flex flex-wrap items-center gap-3">
          <div className="relative flex-1 min-w-[220px]">
            <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-muted-foreground" />
            <Input
              placeholder="Search by subject or business…"
              value={q}
              onChange={(e) => setQ(e.target.value)}
              className="pl-9"
            />
          </div>
          <Select value={status} onValueChange={(v) => setStatus(v as typeof status)}>
            <SelectTrigger className="w-[140px]"><SelectValue /></SelectTrigger>
            <SelectContent>
              {STATUS_OPTS.map((o) => (
                <SelectItem key={o} value={o}>{o === "all" ? "Any status" : o.replace("_", " ")}</SelectItem>
              ))}
            </SelectContent>
          </Select>
          <Select value={pri} onValueChange={(v) => setPri(v as typeof pri)}>
            <SelectTrigger className="w-[120px]"><SelectValue /></SelectTrigger>
            <SelectContent>
              {PRI_OPTS.map((o) => (
                <SelectItem key={o} value={o}>{o === "all" ? "Any priority" : o}</SelectItem>
              ))}
            </SelectContent>
          </Select>
          <Select value={type} onValueChange={(v) => setType(v as typeof type)}>
            <SelectTrigger className="w-[140px]"><SelectValue /></SelectTrigger>
            <SelectContent>
              {TYPE_OPTS.map((o) => (
                <SelectItem key={o} value={o}>{o === "all" ? "All types" : o}</SelectItem>
              ))}
            </SelectContent>
          </Select>
        </CardContent>
      </Card>

      <Card>
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Ticket</TableHead>
              <TableHead>Business</TableHead>
              <TableHead>Subject</TableHead>
              <TableHead>Type</TableHead>
              <TableHead>Priority</TableHead>
              <TableHead>Status</TableHead>
              <TableHead>Opened</TableHead>
              <TableHead className="text-right">Open</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {filtered.length === 0 && (
              <TableRow>
                <TableCell colSpan={8}><EmptyState title="No tickets match those filters" /></TableCell>
              </TableRow>
            )}
            {filtered.map((t) => (
              <TableRow key={t.id}>
                <TableCell className="font-mono text-xs">{t.id}</TableCell>
                <TableCell>{t.business_name}</TableCell>
                <TableCell className="font-medium max-w-md truncate">{t.subject}</TableCell>
                <TableCell><span className="text-sm capitalize">{t.complaint_type}</span></TableCell>
                <TableCell><PriorityPill priority={t.priority} /></TableCell>
                <TableCell><TicketStatusPill status={t.status} /></TableCell>
                <TableCell className="text-sm text-muted-foreground" title={fmtDate(t.created_at, true)}>{timeAgo(t.created_at)}</TableCell>
                <TableCell className="text-right">
                  <Button asChild variant="ghost" size="icon">
                    <Link href={`/complaints/${t.id}`}>
                      <ExternalLink className="h-4 w-4" />
                    </Link>
                  </Button>
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </Card>
    </AdminLayout>
  );
}
