import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "wouter";
import { Search, ExternalLink, Pause, Play, Trash2 } from "lucide-react";
import { toast } from "sonner";
import { AdminLayout } from "@/components/layout/AdminLayout";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Button } from "@/components/ui/button";
import { AccountStatusPill, PlanPill } from "@/components/StatusPill";
import { ExportButton } from "@/components/ExportButton";
import { ConfirmDialog } from "@/components/ConfirmDialog";
import { RequireRole } from "@/components/RequireRole";
import { EmptyState } from "@/components/EmptyState";
import { deleteUser, listUsers, reactivateUser, suspendUser } from "@/lib/api";
import type { PlatformUser, PlanTier, AccountStatus } from "@/lib/types";
import { fmtDate, formatNumber, timeAgo } from "@/lib/utils";

const PLAN_OPTS: ("all" | PlanTier)[] = ["all", "free", "starter", "basic", "standard", "pro", "business"];
const STATUS_OPTS: ("all" | AccountStatus)[] = ["all", "active", "suspended", "churned"];

export default function Users() {
  return (
    <RequireRole roles={["super_admin", "support_admin"]}>
      <UsersImpl />
    </RequireRole>
  );
}

function UsersImpl() {
  const qc = useQueryClient();
  const { data: users = [], isLoading } = useQuery({ queryKey: ["users"], queryFn: listUsers });

  const [q, setQ] = useState("");
  const [plan, setPlan] = useState<(typeof PLAN_OPTS)[number]>("all");
  const [status, setStatus] = useState<(typeof STATUS_OPTS)[number]>("all");
  const [sort, setSort] = useState<"recent" | "spend" | "usage">("recent");

  const filtered = useMemo(() => {
    let rows = users.filter((u) => {
      if (plan !== "all" && u.plan !== plan) return false;
      if (status !== "all" && u.status !== status) return false;
      if (q) {
        const needle = q.toLowerCase();
        return (
          u.business_name.toLowerCase().includes(needle) ||
          u.email.toLowerCase().includes(needle) ||
          u.contact_name.toLowerCase().includes(needle) ||
          u.country.toLowerCase().includes(needle)
        );
      }
      return true;
    });
    rows = [...rows].sort((a, b) => {
      if (sort === "spend") return b.total_spent_usd - a.total_spent_usd;
      if (sort === "usage") return b.queries_used - a.queries_used;
      return b.registered_at.localeCompare(a.registered_at);
    });
    return rows;
  }, [users, q, plan, status, sort]);

  const suspendMut = useMutation({
    mutationFn: (id: string) => suspendUser(id),
    onSuccess: () => {
      toast.success("User suspended");
      qc.invalidateQueries({ queryKey: ["users"] });
    },
  });
  const reactivateMut = useMutation({
    mutationFn: (id: string) => reactivateUser(id),
    onSuccess: () => {
      toast.success("User reactivated");
      qc.invalidateQueries({ queryKey: ["users"] });
    },
  });
  const deleteMut = useMutation({
    mutationFn: (id: string) => deleteUser(id),
    onSuccess: () => {
      toast.success("Account deleted");
      qc.invalidateQueries({ queryKey: ["users"] });
    },
  });

  const exportRows = filtered.map((u) => ({
    id: u.id,
    business_name: u.business_name,
    email: u.email,
    country: u.country,
    plan: u.plan,
    status: u.status,
    queries_used: u.queries_used,
    queries_remaining: u.queries_remaining,
    total_spent_usd: u.total_spent_usd,
    registered_at: u.registered_at,
    last_active_at: u.last_active_at,
  }));

  return (
    <AdminLayout
      title="User Management"
      subtitle={`${formatNumber(filtered.length)} of ${formatNumber(users.length)} accounts`}
      actions={<ExportButton filename={`botgpt-users-${new Date().toISOString().slice(0, 10)}`} rows={exportRows} />}
    >
      <Card className="mb-4">
        <CardContent className="p-4 flex flex-wrap items-center gap-3">
          <div className="relative flex-1 min-w-[220px]">
            <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-muted-foreground" />
            <Input
              placeholder="Search by email, project, or country…"
              value={q}
              onChange={(e) => setQ(e.target.value)}
              className="pl-9"
            />
          </div>

          <Select value={plan} onValueChange={(v) => setPlan(v as typeof plan)}>
            <SelectTrigger className="w-[140px]">
              <SelectValue placeholder="Plan" />
            </SelectTrigger>
            <SelectContent>
              {PLAN_OPTS.map((o) => (
                <SelectItem key={o} value={o}>
                  {o === "all" ? "All plans" : o.charAt(0).toUpperCase() + o.slice(1)}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>

          <Select value={status} onValueChange={(v) => setStatus(v as typeof status)}>
            <SelectTrigger className="w-[140px]">
              <SelectValue placeholder="Status" />
            </SelectTrigger>
            <SelectContent>
              {STATUS_OPTS.map((o) => (
                <SelectItem key={o} value={o}>
                  {o === "all" ? "All statuses" : o}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>

          <Select value={sort} onValueChange={(v) => setSort(v as typeof sort)}>
            <SelectTrigger className="w-[160px]">
              <SelectValue placeholder="Sort" />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="recent">Newest first</SelectItem>
              <SelectItem value="spend">Top spenders</SelectItem>
              <SelectItem value="usage">Most usage</SelectItem>
            </SelectContent>
          </Select>
        </CardContent>
      </Card>

      <Card>
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>User</TableHead>
              <TableHead>Plan</TableHead>
              <TableHead>Queries (used/total)</TableHead>
              <TableHead>Status</TableHead>
              <TableHead>Last active</TableHead>
              <TableHead>Registered</TableHead>
              <TableHead className="text-right">Actions</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {isLoading && (
              <TableRow>
                <TableCell colSpan={7} className="py-8 text-center text-muted-foreground text-sm">Loading users…</TableCell>
              </TableRow>
            )}
            {!isLoading && filtered.length === 0 && (
              <TableRow>
                <TableCell colSpan={7}>
                  <EmptyState title="No users match those filters" />
                </TableCell>
              </TableRow>
            )}
            {filtered.slice(0, 250).map((u) => (
              <UserRow
                key={u.id}
                user={u}
                onSuspend={() => suspendMut.mutate(u.id)}
                onReactivate={() => reactivateMut.mutate(u.id)}
                onDelete={() => deleteMut.mutate(u.id)}
              />
            ))}
          </TableBody>
        </Table>
        {filtered.length > 250 && (
          <div className="p-3 border-t border-border text-xs text-muted-foreground text-center">
            Showing first 250 of {formatNumber(filtered.length)}. Refine filters to narrow down.
          </div>
        )}
      </Card>
    </AdminLayout>
  );
}

function UserRow({
  user,
  onSuspend,
  onReactivate,
  onDelete,
}: {
  user: PlatformUser;
  onSuspend: () => void;
  onReactivate: () => void;
  onDelete: () => void;
}) {
  return (
    <TableRow>
      <TableCell>
        <div className="font-medium">{user.email}</div>
        <div className="text-xs text-muted-foreground">
          Project: {user.business_name}
          {user.country && user.country !== "—" ? ` · ${user.country}` : ""}
        </div>
      </TableCell>
      <TableCell>
        <PlanPill plan={user.plan} />
      </TableCell>
      <TableCell>
        <span className="tabular-nums text-sm">
          {formatNumber(user.queries_used)} / {formatNumber(user.queries_used + user.queries_remaining)}
        </span>
        <div className="text-xs text-muted-foreground">{formatNumber(user.queries_remaining)} remaining</div>
      </TableCell>
      <TableCell>
        <AccountStatusPill status={user.status} />
      </TableCell>
      <TableCell className="text-sm">{timeAgo(user.last_active_at)}</TableCell>
      <TableCell className="text-sm text-muted-foreground">{fmtDate(user.registered_at)}</TableCell>
      <TableCell className="text-right">
        <div className="flex items-center justify-end gap-1">
          <Button asChild variant="ghost" size="icon" title="View detail">
            <Link href={`/users/${user.id}`}>
              <ExternalLink className="h-4 w-4" />
            </Link>
          </Button>
          {user.status === "active" ? (
            <ConfirmDialog
              trigger={
                <Button variant="ghost" size="icon" title="Suspend">
                  <Pause className="h-4 w-4" />
                </Button>
              }
              title={`Suspend ${user.email}?`}
              description="They'll be blocked from signing in and their widget will stop responding."
              confirmLabel="Suspend"
              destructive
              onConfirm={onSuspend}
            />
          ) : (
            <Button variant="ghost" size="icon" title="Reactivate" onClick={onReactivate}>
              <Play className="h-4 w-4" />
            </Button>
          )}
          <ConfirmDialog
            trigger={
              <Button variant="ghost" size="icon" title="Delete">
                <Trash2 className="h-4 w-4 text-destructive" />
              </Button>
            }
            title={`Delete ${user.email}?`}
            description="This permanently removes the account and all associated data. This cannot be undone."
            confirmLabel="Delete account"
            destructive
            onConfirm={onDelete}
          />
        </div>
      </TableCell>
    </TableRow>
  );
}
