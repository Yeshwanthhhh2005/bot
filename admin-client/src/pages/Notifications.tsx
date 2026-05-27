import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bell, Eye, Send, X } from "lucide-react";
import { toast } from "sonner";
import { AdminLayout } from "@/components/layout/AdminLayout";
import { RequireRole } from "@/components/RequireRole";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { useAuth } from "@/hooks/useAuth";
import { cancelScheduledNotification, listNotifications, listUsers, sendNotification } from "@/lib/api";
import type {
  AccountStatus,
  NotifAudience,
  NotifType,
  PlanTier,
} from "@/lib/types";
import { fmtDate, formatNumber } from "@/lib/utils";

type AudienceKind = "all" | "users" | "plan" | "activity" | "signup_range";

export default function NotificationsPage() {
  return (
    <RequireRole roles={["super_admin", "support_admin"]}>
      <Impl />
    </RequireRole>
  );
}

function Impl() {
  const qc = useQueryClient();
  const { user } = useAuth();
  const { data: history = [] } = useQuery({
    queryKey: ["notifications"],
    queryFn: listNotifications,
    refetchInterval: 20_000,
  });
  const { data: users = [] } = useQuery({ queryKey: ["users"], queryFn: listUsers });

  const [title, setTitle] = useState("");
  const [message, setMessage] = useState("");
  const [type, setType] = useState<NotifType>("info");
  const [audKind, setAudKind] = useState<AudienceKind>("all");
  const [plans, setPlans] = useState<PlanTier[]>(["free"]);
  const [activity, setActivity] = useState<AccountStatus>("active");
  const [selectedUserIds, setSelectedUserIds] = useState<string[]>([]);
  const [userQuery, setUserQuery] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [scheduled, setScheduled] = useState(false);
  const [scheduledFor, setScheduledFor] = useState("");
  const [previewing, setPreviewing] = useState(false);

  const audience: NotifAudience = useMemo(() => {
    if (audKind === "all") return { kind: "all" };
    if (audKind === "users") return { kind: "users", user_ids: selectedUserIds };
    if (audKind === "plan") return { kind: "plan", plans };
    if (audKind === "activity") return { kind: "activity", status: activity };
    return { kind: "signup_range", from: from || new Date(0).toISOString(), to: to || new Date().toISOString() };
  }, [audKind, selectedUserIds, plans, activity, from, to]);

  const audienceCount = useMemo(() => {
    switch (audience.kind) {
      case "all":
        return users.length;
      case "users":
        return audience.user_ids.length;
      case "plan":
        return users.filter((u) => audience.plans.includes(u.plan)).length;
      case "activity":
        return users.filter((u) => u.status === audience.status).length;
      case "signup_range": {
        const f = new Date(audience.from).getTime();
        const t = new Date(audience.to).getTime();
        return users.filter((u) => {
          const ts = new Date(u.registered_at).getTime();
          return ts >= f && ts <= t;
        }).length;
      }
    }
  }, [audience, users]);

  const filteredUsers = useMemo(() => {
    if (!userQuery) return users.slice(0, 50);
    const q = userQuery.toLowerCase();
    return users
      .filter((u) => u.business_name.toLowerCase().includes(q) || u.email.toLowerCase().includes(q))
      .slice(0, 50);
  }, [users, userQuery]);

  const sendMut = useMutation({
    mutationFn: () =>
      sendNotification({
        title,
        message,
        type,
        audience,
        created_by: `${user?.name} (${user?.role.replace("_", " ")})`,
        scheduled_for: scheduled ? new Date(scheduledFor).toISOString() : undefined,
      }),
    onSuccess: () => {
      toast.success(scheduled ? "Broadcast scheduled" : "Broadcast sent");
      setTitle("");
      setMessage("");
      setPreviewing(false);
      qc.invalidateQueries({ queryKey: ["notifications"] });
    },
  });

  const cancelMut = useMutation({
    mutationFn: (id: string) => cancelScheduledNotification(id),
    onSuccess: () => {
      toast.success("Cancelled");
      qc.invalidateQueries({ queryKey: ["notifications"] });
    },
  });

  const canSend = title.trim() && message.trim() && audienceCount > 0 && (!scheduled || scheduledFor);

  return (
    <AdminLayout title="Notification Management" subtitle="Compose and broadcast announcements to users">
      <Tabs defaultValue="compose">
        <TabsList>
          <TabsTrigger value="compose">Compose</TabsTrigger>
          <TabsTrigger value="history">History ({history.length})</TabsTrigger>
        </TabsList>

        <TabsContent value="compose">
          <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
            <Card className="lg:col-span-2">
              <CardHeader>
                <CardTitle>Compose</CardTitle>
                <CardDescription>Will be delivered to {formatNumber(audienceCount)} recipients</CardDescription>
              </CardHeader>
              <CardContent className="space-y-4">
                <div className="space-y-1">
                  <Label>Title</Label>
                  <Input value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Short, clear title…" maxLength={120} />
                </div>
                <div className="space-y-1">
                  <Label>Message</Label>
                  <Textarea value={message} onChange={(e) => setMessage(e.target.value)} rows={6} placeholder="Markdown is supported in delivery." />
                </div>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  <div className="space-y-1">
                    <Label>Type / priority</Label>
                    <Select value={type} onValueChange={(v) => setType(v as NotifType)}>
                      <SelectTrigger><SelectValue /></SelectTrigger>
                      <SelectContent>
                        <SelectItem value="info">Informational</SelectItem>
                        <SelectItem value="warning">Warning</SelectItem>
                        <SelectItem value="critical">Critical / Urgent</SelectItem>
                      </SelectContent>
                    </Select>
                  </div>
                  <div className="space-y-1">
                    <Label>Schedule</Label>
                    <Select value={scheduled ? "scheduled" : "now"} onValueChange={(v) => setScheduled(v === "scheduled")}>
                      <SelectTrigger><SelectValue /></SelectTrigger>
                      <SelectContent>
                        <SelectItem value="now">Send immediately</SelectItem>
                        <SelectItem value="scheduled">Schedule for later</SelectItem>
                      </SelectContent>
                    </Select>
                  </div>
                </div>

                {scheduled && (
                  <div className="space-y-1">
                    <Label>Deliver at</Label>
                    <Input type="datetime-local" value={scheduledFor} onChange={(e) => setScheduledFor(e.target.value)} />
                  </div>
                )}
              </CardContent>
            </Card>

            <Card>
              <CardHeader>
                <CardTitle>Target audience</CardTitle>
                <CardDescription>{formatNumber(audienceCount)} recipients</CardDescription>
              </CardHeader>
              <CardContent className="space-y-3">
                <Select value={audKind} onValueChange={(v) => setAudKind(v as AudienceKind)}>
                  <SelectTrigger><SelectValue /></SelectTrigger>
                  <SelectContent>
                    <SelectItem value="all">All users</SelectItem>
                    <SelectItem value="users">Selected users</SelectItem>
                    <SelectItem value="plan">By plan tier</SelectItem>
                    <SelectItem value="activity">By activity status</SelectItem>
                    <SelectItem value="signup_range">By signup date range</SelectItem>
                  </SelectContent>
                </Select>

                {audKind === "users" && (
                  <div className="space-y-2">
                    <Input
                      placeholder="Search business / email…"
                      value={userQuery}
                      onChange={(e) => setUserQuery(e.target.value)}
                    />
                    <div className="max-h-64 overflow-y-auto border border-border rounded-md divide-y divide-border">
                      {filteredUsers.map((u) => {
                        const checked = selectedUserIds.includes(u.id);
                        return (
                          <label key={u.id} className="flex items-center gap-2 p-2 text-xs cursor-pointer hover:bg-muted/40">
                            <input
                              type="checkbox"
                              checked={checked}
                              onChange={(e) =>
                                setSelectedUserIds((prev) =>
                                  e.target.checked ? [...prev, u.id] : prev.filter((x) => x !== u.id)
                                )
                              }
                            />
                            <span className="font-medium flex-1 truncate">{u.business_name}</span>
                            <span className="text-muted-foreground truncate">{u.email}</span>
                          </label>
                        );
                      })}
                    </div>
                    <p className="text-xs text-muted-foreground">{selectedUserIds.length} selected</p>
                  </div>
                )}

                {audKind === "plan" && (
                  <div className="space-y-1">
                    <Label className="text-xs">Plans</Label>
                    <div className="flex flex-wrap gap-1">
                      {(["free", "starter", "basic", "standard", "pro", "business"] as PlanTier[]).map((p) => {
                        const on = plans.includes(p);
                        return (
                          <Button
                            key={p}
                            type="button"
                            size="sm"
                            variant={on ? "default" : "outline"}
                            onClick={() =>
                              setPlans((prev) => (on ? prev.filter((x) => x !== p) : [...prev, p]))
                            }
                          >
                            {p}
                          </Button>
                        );
                      })}
                    </div>
                  </div>
                )}

                {audKind === "activity" && (
                  <Select value={activity} onValueChange={(v) => setActivity(v as AccountStatus)}>
                    <SelectTrigger><SelectValue /></SelectTrigger>
                    <SelectContent>
                      <SelectItem value="active">Active</SelectItem>
                      <SelectItem value="suspended">Suspended</SelectItem>
                      <SelectItem value="churned">Churned / inactive</SelectItem>
                    </SelectContent>
                  </Select>
                )}

                {audKind === "signup_range" && (
                  <div className="grid grid-cols-2 gap-2">
                    <div className="space-y-1">
                      <Label className="text-xs">From</Label>
                      <Input type="date" value={from} onChange={(e) => setFrom(e.target.value)} />
                    </div>
                    <div className="space-y-1">
                      <Label className="text-xs">To</Label>
                      <Input type="date" value={to} onChange={(e) => setTo(e.target.value)} />
                    </div>
                  </div>
                )}

                <div className="border-t border-border pt-3 flex gap-2">
                  <Button variant="outline" className="flex-1" onClick={() => setPreviewing(true)} disabled={!canSend}>
                    <Eye className="h-4 w-4" /> Preview
                  </Button>
                  <Button className="flex-1" onClick={() => sendMut.mutate()} disabled={!canSend || sendMut.isPending}>
                    <Send className="h-4 w-4" />
                    {scheduled ? "Schedule" : "Send"}
                  </Button>
                </div>
              </CardContent>
            </Card>
          </div>

          <Dialog open={previewing} onOpenChange={setPreviewing}>
            <DialogContent>
              <DialogHeader>
                <DialogTitle>Preview</DialogTitle>
              </DialogHeader>
              <div className="rounded-md border border-border p-4">
                <div className="flex items-start gap-3">
                  <div
                    className={`h-9 w-9 rounded-full flex items-center justify-center text-white ${
                      type === "critical" ? "bg-destructive" : type === "warning" ? "bg-[hsl(var(--warning))]" : "bg-primary"
                    }`}
                  >
                    <Bell className="h-4 w-4" />
                  </div>
                  <div className="flex-1">
                    <p className="font-semibold text-sm">{title || "(no title)"}</p>
                    <p className="text-sm whitespace-pre-wrap mt-1">{message || "(no message)"}</p>
                    <p className="text-xs text-muted-foreground mt-2">
                      Delivering to {formatNumber(audienceCount)} recipients · {type}
                      {scheduled && scheduledFor && <> · scheduled for {fmtDate(new Date(scheduledFor).toISOString(), true)}</>}
                    </p>
                  </div>
                </div>
              </div>
              <DialogFooter>
                <Button variant="outline" onClick={() => setPreviewing(false)}>Close</Button>
                <Button onClick={() => sendMut.mutate()} disabled={!canSend || sendMut.isPending}>
                  <Send className="h-4 w-4" />
                  Confirm & {scheduled ? "schedule" : "send"}
                </Button>
              </DialogFooter>
            </DialogContent>
          </Dialog>
        </TabsContent>

        <TabsContent value="history">
          <Card>
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Title</TableHead>
                  <TableHead>Audience</TableHead>
                  <TableHead>Type</TableHead>
                  <TableHead>Recipients</TableHead>
                  <TableHead>Sent / scheduled</TableHead>
                  <TableHead>Status</TableHead>
                  <TableHead className="text-right">Actions</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {history.map((n) => (
                  <TableRow key={n.id}>
                    <TableCell>
                      <p className="font-medium">{n.title}</p>
                      <p className="text-xs text-muted-foreground line-clamp-1">{n.message}</p>
                    </TableCell>
                    <TableCell className="text-xs">{describeAudience(n.audience)}</TableCell>
                    <TableCell>
                      <Badge
                        variant={n.type === "critical" ? "destructive" : n.type === "warning" ? "warning" : "secondary"}
                      >
                        {n.type}
                      </Badge>
                    </TableCell>
                    <TableCell className="tabular-nums">{formatNumber(n.recipient_count)}</TableCell>
                    <TableCell className="text-sm text-muted-foreground">
                      {n.sent_at ? fmtDate(n.sent_at, true) : n.scheduled_for ? fmtDate(n.scheduled_for, true) : "—"}
                    </TableCell>
                    <TableCell>
                      <Badge
                        variant={
                          n.delivery_status === "sent"
                            ? "success"
                            : n.delivery_status === "cancelled" || n.delivery_status === "failed"
                            ? "destructive"
                            : "secondary"
                        }
                      >
                        {n.delivery_status}
                      </Badge>
                    </TableCell>
                    <TableCell className="text-right">
                      {n.delivery_status === "scheduled" && (
                        <Button variant="ghost" size="icon" title="Cancel" onClick={() => cancelMut.mutate(n.id)}>
                          <X className="h-4 w-4" />
                        </Button>
                      )}
                    </TableCell>
                  </TableRow>
                ))}
                {history.length === 0 && (
                  <TableRow>
                    <TableCell colSpan={7} className="text-center text-sm text-muted-foreground py-8">
                      No broadcasts yet.
                    </TableCell>
                  </TableRow>
                )}
              </TableBody>
            </Table>
          </Card>
        </TabsContent>
      </Tabs>
    </AdminLayout>
  );
}

function describeAudience(a: NotifAudience): string {
  switch (a.kind) {
    case "all":
      return "All users";
    case "users":
      return `${a.user_ids.length} selected users`;
    case "plan":
      return `Plans: ${a.plans.join(", ")}`;
    case "activity":
      return `Activity: ${a.status}`;
    case "signup_range":
      return `Signed up ${a.from.slice(0, 10)} → ${a.to.slice(0, 10)}`;
  }
}
