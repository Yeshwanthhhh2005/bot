import { useMemo, useState } from "react";
import { Link, useParams } from "wouter";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, Bell, Mail, MapPin, RefreshCw, Trash2 } from "lucide-react";
import { toast } from "sonner";
import { AdminLayout } from "@/components/layout/AdminLayout";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { ConfirmDialog } from "@/components/ConfirmDialog";
import { AccountStatusPill, PlanPill } from "@/components/StatusPill";
import { Badge } from "@/components/ui/badge";
import {
  deleteUser,
  getUser,
  listNotifications,
  listReviews,
  listTickets,
  listTransactions,
  overrideUserPlan,
  reactivateUser,
  resetQueryLimit,
  sendNotification,
  suspendUser,
} from "@/lib/api";
import { fmtDate, formatCurrency, formatNumber, timeAgo } from "@/lib/utils";
import type { PlanTier } from "@/lib/types";

export default function UserDetail() {
  const params = useParams<{ id: string }>();
  const qc = useQueryClient();

  const { data: user, isLoading } = useQuery({ queryKey: ["user", params.id], queryFn: () => getUser(params.id) });
  const { data: tx = [] } = useQuery({ queryKey: ["transactions"], queryFn: listTransactions });
  const { data: reviews = [] } = useQuery({ queryKey: ["reviews"], queryFn: listReviews });
  const { data: tickets = [] } = useQuery({ queryKey: ["tickets"], queryFn: listTickets });
  const { data: notifs = [] } = useQuery({ queryKey: ["notifications"], queryFn: listNotifications });

  const userTx = useMemo(() => tx.filter((t) => t.user_id === params.id), [tx, params.id]);
  const userReviews = useMemo(() => reviews.filter((r) => r.user_id === params.id), [reviews, params.id]);
  const userTickets = useMemo(() => tickets.filter((t) => t.user_id === params.id), [tickets, params.id]);
  const userNotifs = useMemo(
    () =>
      notifs.filter((n) => {
        if (n.audience.kind === "all") return true;
        if (n.audience.kind === "users") return n.audience.user_ids.includes(params.id);
        if (n.audience.kind === "plan" && user) return n.audience.plans.includes(user.plan);
        if (n.audience.kind === "activity" && user) return n.audience.status === user.status;
        return false;
      }),
    [notifs, params.id, user]
  );

  const refetchAll = () => {
    qc.invalidateQueries({ queryKey: ["user", params.id] });
    qc.invalidateQueries({ queryKey: ["users"] });
  };

  const planMut = useMutation({
    mutationFn: (plan: PlanTier) => overrideUserPlan(params.id, plan),
    onSuccess: () => {
      toast.success("Plan updated");
      refetchAll();
    },
  });
  const resetMut = useMutation({
    mutationFn: (n: number) => resetQueryLimit(params.id, n),
    onSuccess: () => {
      toast.success("Query balance reset");
      refetchAll();
    },
  });
  const suspendMut = useMutation({
    mutationFn: () => suspendUser(params.id),
    onSuccess: () => {
      toast.success("User suspended");
      refetchAll();
    },
  });
  const reactivateMut = useMutation({
    mutationFn: () => reactivateUser(params.id),
    onSuccess: () => {
      toast.success("User reactivated");
      refetchAll();
    },
  });
  const deleteMut = useMutation({
    mutationFn: () => deleteUser(params.id),
    onSuccess: () => {
      toast.success("Account deleted");
      qc.invalidateQueries({ queryKey: ["users"] });
      history.back();
    },
  });

  const [resetAmount, setResetAmount] = useState("1000");
  const [notifTitle, setNotifTitle] = useState("");
  const [notifBody, setNotifBody] = useState("");

  if (isLoading) {
    return (
      <AdminLayout title="User detail">
        <Card className="p-12 flex items-center justify-center text-muted-foreground text-sm">Loading…</Card>
      </AdminLayout>
    );
  }
  if (!user) {
    return (
      <AdminLayout title="User detail">
        <Card className="p-12 flex flex-col items-center text-center">
          <p className="text-sm">No user with that ID.</p>
          <Button asChild variant="link">
            <Link href="/users">← Back to users</Link>
          </Button>
        </Card>
      </AdminLayout>
    );
  }

  return (
    <AdminLayout
      title={user.business_name}
      subtitle={`${user.email} · ${user.country}`}
      actions={
        <Button asChild variant="outline" size="sm">
          <Link href="/users">
            <ArrowLeft className="h-4 w-4" />
            Back
          </Link>
        </Button>
      }
    >
      {/* Top profile card */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4 mb-4">
        <Card className="lg:col-span-2">
          <CardHeader>
            <div className="flex items-start justify-between gap-4">
              <div>
                <CardTitle className="text-xl">{user.business_name}</CardTitle>
                <CardDescription className="mt-1 flex flex-wrap items-center gap-3">
                  <span className="inline-flex items-center gap-1">
                    <Mail className="h-3.5 w-3.5" />
                    {user.email}
                  </span>
                  <span className="inline-flex items-center gap-1">
                    <MapPin className="h-3.5 w-3.5" />
                    {user.country}
                  </span>
                </CardDescription>
              </div>
              <div className="flex items-center gap-2">
                <AccountStatusPill status={user.status} />
                <PlanPill plan={user.plan} />
              </div>
            </div>
          </CardHeader>
          <CardContent>
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-4 text-sm">
              <Stat label="Contact" value={user.contact_name} />
              <Stat label="Registered" value={fmtDate(user.registered_at)} />
              <Stat label="Last active" value={timeAgo(user.last_active_at)} />
              <Stat label="Bots configured" value={String(user.bots_configured)} />
              <Stat label="Queries used" value={formatNumber(user.queries_used)} />
              <Stat label="Queries remaining" value={formatNumber(user.queries_remaining)} />
              <Stat label="Total purchased" value={formatNumber(user.queries_purchased_total)} />
              <Stat label="Lifetime spend" value={formatCurrency(user.total_spent_usd)} />
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Admin actions</CardTitle>
            <CardDescription>Every action below is logged.</CardDescription>
          </CardHeader>
          <CardContent className="space-y-3">
            <div className="space-y-1">
              <Label className="text-xs">Override plan</Label>
              <Select value={user.plan} onValueChange={(v) => planMut.mutate(v as PlanTier)}>
                <SelectTrigger>
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {(["free", "starter", "basic", "standard", "pro", "business"] as PlanTier[]).map((p) => (
                    <SelectItem key={p} value={p}>{p.charAt(0).toUpperCase() + p.slice(1)}</SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>

            <div className="space-y-1">
              <Label className="text-xs">Reset query balance</Label>
              <div className="flex gap-2">
                <Input
                  type="number"
                  min={0}
                  value={resetAmount}
                  onChange={(e) => setResetAmount(e.target.value)}
                  className="flex-1"
                />
                <Button
                  variant="outline"
                  onClick={() => resetMut.mutate(parseInt(resetAmount) || 0)}
                  disabled={resetMut.isPending}
                >
                  <RefreshCw className="h-4 w-4" />
                  Apply
                </Button>
              </div>
            </div>

            {user.status === "active" ? (
              <ConfirmDialog
                trigger={<Button variant="destructive" className="w-full">Suspend account</Button>}
                title={`Suspend ${user.business_name}?`}
                description="They'll be blocked from signing in and their widget will stop responding."
                confirmLabel="Suspend"
                destructive
                onConfirm={() => suspendMut.mutate()}
              />
            ) : (
              <Button variant="default" className="w-full" onClick={() => reactivateMut.mutate()}>
                Reactivate account
              </Button>
            )}

            <ConfirmDialog
              trigger={
                <Button variant="outline" className="w-full">
                  <Trash2 className="h-4 w-4" />
                  Delete account
                </Button>
              }
              title={`Permanently delete ${user.business_name}?`}
              description="All bots, conversations, and billing history will be removed. This cannot be undone."
              confirmLabel="Delete permanently"
              destructive
              onConfirm={() => deleteMut.mutate()}
            />
          </CardContent>
        </Card>
      </div>

      {/* Tabs */}
      <Tabs defaultValue="billing">
        <TabsList>
          <TabsTrigger value="billing">Billing</TabsTrigger>
          <TabsTrigger value="reviews">Reviews ({userReviews.length})</TabsTrigger>
          <TabsTrigger value="tickets">Tickets ({userTickets.length})</TabsTrigger>
          <TabsTrigger value="notifications">Notifications ({userNotifs.length})</TabsTrigger>
          <TabsTrigger value="send">Send notification</TabsTrigger>
        </TabsList>

        <TabsContent value="billing">
          <Card>
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Transaction</TableHead>
                  <TableHead>Plan</TableHead>
                  <TableHead>Gateway</TableHead>
                  <TableHead>Amount</TableHead>
                  <TableHead>Status</TableHead>
                  <TableHead>Date</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {userTx.map((t) => (
                  <TableRow key={t.id}>
                    <TableCell className="font-mono text-xs">{t.id}</TableCell>
                    <TableCell>
                      <PlanPill plan={t.plan} />
                    </TableCell>
                    <TableCell className="text-sm">{t.gateway}</TableCell>
                    <TableCell className="tabular-nums">{formatCurrency(t.amount_usd)}</TableCell>
                    <TableCell>
                      <Badge variant={t.status === "settled" ? "success" : t.status === "refunded" ? "destructive" : "secondary"}>
                        {t.status}
                      </Badge>
                    </TableCell>
                    <TableCell className="text-sm text-muted-foreground">{fmtDate(t.created_at, true)}</TableCell>
                  </TableRow>
                ))}
                {userTx.length === 0 && (
                  <TableRow>
                    <TableCell colSpan={6} className="text-center text-sm text-muted-foreground py-8">
                      No transactions on file (free plan).
                    </TableCell>
                  </TableRow>
                )}
              </TableBody>
            </Table>
          </Card>
        </TabsContent>

        <TabsContent value="reviews">
          <Card>
            <CardContent className="p-4 space-y-3">
              {userReviews.length === 0 && <p className="text-sm text-muted-foreground py-4 text-center">No reviews submitted.</p>}
              {userReviews.map((r) => (
                <div key={r.id} className="border border-border rounded-md p-3">
                  <div className="flex items-center justify-between mb-1">
                    <div className="flex items-center gap-2">
                      <span className="font-semibold">{"★".repeat(r.rating)}<span className="text-muted-foreground">{"★".repeat(5 - r.rating)}</span></span>
                      <Badge variant="outline">{r.category.replace("_", " ")}</Badge>
                    </div>
                    <span className="text-xs text-muted-foreground">{fmtDate(r.created_at)}</span>
                  </div>
                  <p className="text-sm">{r.text}</p>
                </div>
              ))}
            </CardContent>
          </Card>
        </TabsContent>

        <TabsContent value="tickets">
          <Card>
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Subject</TableHead>
                  <TableHead>Type</TableHead>
                  <TableHead>Priority</TableHead>
                  <TableHead>Status</TableHead>
                  <TableHead>Opened</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {userTickets.map((t) => (
                  <TableRow key={t.id}>
                    <TableCell>
                      <Link href={`/complaints/${t.id}`} className="hover:underline font-medium">{t.subject}</Link>
                    </TableCell>
                    <TableCell className="text-sm">{t.complaint_type}</TableCell>
                    <TableCell><Badge variant="outline">{t.priority}</Badge></TableCell>
                    <TableCell><Badge variant="secondary">{t.status.replace("_", " ")}</Badge></TableCell>
                    <TableCell className="text-sm text-muted-foreground">{fmtDate(t.created_at)}</TableCell>
                  </TableRow>
                ))}
                {userTickets.length === 0 && (
                  <TableRow>
                    <TableCell colSpan={5} className="text-center text-sm text-muted-foreground py-8">No tickets opened.</TableCell>
                  </TableRow>
                )}
              </TableBody>
            </Table>
          </Card>
        </TabsContent>

        <TabsContent value="notifications">
          <Card>
            <CardContent className="p-4 space-y-2">
              {userNotifs.length === 0 && <p className="text-sm text-muted-foreground py-4 text-center">No notifications targeted to this user.</p>}
              {userNotifs.map((n) => (
                <div key={n.id} className="border border-border rounded-md p-3 flex items-start gap-3">
                  <Bell className="h-4 w-4 mt-0.5 text-muted-foreground" />
                  <div className="flex-1 min-w-0">
                    <div className="flex items-center justify-between gap-2">
                      <p className="font-medium text-sm">{n.title}</p>
                      <Badge variant={n.type === "critical" ? "destructive" : n.type === "warning" ? "warning" : "secondary"}>
                        {n.type}
                      </Badge>
                    </div>
                    <p className="text-xs text-muted-foreground mt-1">{n.message}</p>
                    <p className="text-[11px] text-muted-foreground mt-2">
                      {n.sent_at ? `Sent ${fmtDate(n.sent_at, true)}` : `Scheduled ${fmtDate(n.scheduled_for!, true)}`} ·
                      {" "}{n.recipient_count} recipients
                    </p>
                  </div>
                </div>
              ))}
            </CardContent>
          </Card>
        </TabsContent>

        <TabsContent value="send">
          <Card>
            <CardHeader>
              <CardTitle>Send direct notification</CardTitle>
              <CardDescription>Only this user will receive this.</CardDescription>
            </CardHeader>
            <CardContent className="space-y-3 max-w-2xl">
              <div className="space-y-1">
                <Label>Title</Label>
                <Input value={notifTitle} onChange={(e) => setNotifTitle(e.target.value)} placeholder="e.g. We've adjusted your query balance" />
              </div>
              <div className="space-y-1">
                <Label>Message</Label>
                <textarea
                  className="w-full min-h-[100px] rounded-md border border-input bg-background p-3 text-sm"
                  value={notifBody}
                  onChange={(e) => setNotifBody(e.target.value)}
                />
              </div>
              <Button
                onClick={async () => {
                  if (!notifTitle.trim() || !notifBody.trim()) {
                    toast.error("Title and message are required");
                    return;
                  }
                  await sendNotification({
                    title: notifTitle,
                    message: notifBody,
                    type: "info",
                    audience: { kind: "users", user_ids: [user.id] },
                    created_by: "admin",
                  });
                  toast.success("Notification sent");
                  setNotifTitle("");
                  setNotifBody("");
                  qc.invalidateQueries({ queryKey: ["notifications"] });
                }}
              >
                Send notification
              </Button>
            </CardContent>
          </Card>
        </TabsContent>
      </Tabs>
    </AdminLayout>
  );
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <p className="text-xs uppercase tracking-wide text-muted-foreground">{label}</p>
      <p className="font-medium mt-0.5 truncate">{value}</p>
    </div>
  );
}
