import { useState } from "react";
import { Link, useParams } from "wouter";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, AlertOctagon, Flag, Send, Building2 } from "lucide-react";
import { toast } from "sonner";
import { AdminLayout } from "@/components/layout/AdminLayout";
import { RequireRole } from "@/components/RequireRole";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import { Label } from "@/components/ui/label";
import { PriorityPill, TicketStatusPill } from "@/components/StatusPill";
import { Badge } from "@/components/ui/badge";
import { useAuth } from "@/hooks/useAuth";
import { getTicket, postTicketReply, setTicketStatus, updateTicket } from "@/lib/api";
import type { TicketPriority, TicketStatus } from "@/lib/types";
import { fmtDate, timeAgo } from "@/lib/utils";

export default function ComplaintDetail() {
  return (
    <RequireRole roles={["super_admin", "support_admin"]}>
      <Impl />
    </RequireRole>
  );
}

function Impl() {
  const params = useParams<{ id: string }>();
  const qc = useQueryClient();
  const { user } = useAuth();
  const { data: ticket, isLoading } = useQuery({ queryKey: ["ticket", params.id], queryFn: () => getTicket(params.id) });

  const [reply, setReply] = useState("");
  const [internal, setInternal] = useState(false);

  const statusMut = useMutation({
    mutationFn: (s: TicketStatus) => setTicketStatus(params.id, s),
    onSuccess: () => {
      toast.success("Status updated");
      qc.invalidateQueries({ queryKey: ["ticket", params.id] });
      qc.invalidateQueries({ queryKey: ["tickets"] });
    },
  });
  const priorityMut = useMutation({
    mutationFn: (p: TicketPriority) => updateTicket(params.id, { priority: p }),
    onSuccess: () => {
      toast.success("Priority updated");
      qc.invalidateQueries({ queryKey: ["ticket", params.id] });
      qc.invalidateQueries({ queryKey: ["tickets"] });
    },
  });
  const escalateMut = useMutation({
    mutationFn: () => updateTicket(params.id, { priority: "urgent" }),
    onSuccess: () => {
      toast.success("Escalated to Super Admin");
      qc.invalidateQueries({ queryKey: ["ticket", params.id] });
    },
  });
  const replyMut = useMutation({
    mutationFn: () => postTicketReply(params.id, reply, internal, user?.name ?? "Admin"),
    onSuccess: () => {
      toast.success(internal ? "Internal note added" : "Reply sent to user");
      setReply("");
      qc.invalidateQueries({ queryKey: ["ticket", params.id] });
    },
  });

  if (isLoading) {
    return (
      <AdminLayout title="Ticket">
        <Card className="p-12 text-center text-muted-foreground text-sm">Loading…</Card>
      </AdminLayout>
    );
  }
  if (!ticket) {
    return (
      <AdminLayout title="Ticket">
        <Card className="p-12 flex flex-col items-center text-center">
          <p className="text-sm">Ticket not found.</p>
          <Button asChild variant="link"><Link href="/complaints">← Back to tickets</Link></Button>
        </Card>
      </AdminLayout>
    );
  }

  return (
    <AdminLayout
      title={ticket.subject}
      subtitle={`Ticket ${ticket.id} · opened ${timeAgo(ticket.created_at)}`}
      actions={
        <Button asChild variant="outline" size="sm">
          <Link href="/complaints"><ArrowLeft className="h-4 w-4" /> Back</Link>
        </Button>
      }
    >
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <div className="lg:col-span-2 space-y-4">
          {/* Description */}
          <Card>
            <CardHeader>
              <CardTitle className="text-base flex items-center justify-between">
                Description
                <div className="flex items-center gap-2">
                  <PriorityPill priority={ticket.priority} />
                  <TicketStatusPill status={ticket.status} />
                </div>
              </CardTitle>
              <CardDescription>
                <span className="inline-flex items-center gap-1">
                  <Building2 className="h-3.5 w-3.5" />
                  {ticket.business_name}
                </span>
                {" · "}
                <Link href={`/users/${ticket.user_id}`} className="underline">view account</Link>
              </CardDescription>
            </CardHeader>
            <CardContent>
              <p className="text-sm whitespace-pre-wrap leading-relaxed">{ticket.description}</p>
              {ticket.attachment_url && (
                <a
                  href={ticket.attachment_url}
                  className="mt-3 inline-flex items-center gap-2 text-xs text-primary underline"
                  target="_blank"
                  rel="noreferrer"
                >
                  View attachment
                </a>
              )}
            </CardContent>
          </Card>

          {/* Thread */}
          <Card>
            <CardHeader>
              <CardTitle className="text-base">Conversation</CardTitle>
            </CardHeader>
            <CardContent className="space-y-3">
              {ticket.thread.map((m) => (
                <div
                  key={m.id}
                  className={`rounded-md border p-3 ${
                    m.internal
                      ? "border-dashed border-[hsl(var(--warning))] bg-[hsl(var(--warning))]/10"
                      : m.author === "admin"
                      ? "border-border bg-secondary/40"
                      : "border-border"
                  }`}
                >
                  <div className="flex items-center justify-between text-xs mb-1">
                    <div className="flex items-center gap-2">
                      <span className="font-medium">{m.author_name}</span>
                      <Badge variant={m.author === "admin" ? "secondary" : "outline"}>{m.author}</Badge>
                      {m.internal && <Badge variant="warning">internal</Badge>}
                    </div>
                    <span className="text-muted-foreground">{fmtDate(m.created_at, true)}</span>
                  </div>
                  <p className="text-sm whitespace-pre-wrap">{m.body}</p>
                </div>
              ))}

              {/* Reply box */}
              <div className="border-t border-border pt-3">
                <div className="flex items-center justify-between mb-2">
                  <Label className="text-xs">New {internal ? "internal note" : "reply to user"}</Label>
                  <div className="flex items-center gap-2 text-xs">
                    <span className="text-muted-foreground">Internal only</span>
                    <Switch checked={internal} onCheckedChange={setInternal} />
                  </div>
                </div>
                <Textarea
                  value={reply}
                  onChange={(e) => setReply(e.target.value)}
                  rows={4}
                  placeholder={internal ? "Visible to admins only…" : "Visible to the user…"}
                />
                <div className="flex justify-end mt-2">
                  <Button
                    onClick={() => reply.trim() && replyMut.mutate()}
                    disabled={!reply.trim() || replyMut.isPending}
                  >
                    <Send className="h-4 w-4" />
                    {internal ? "Add note" : "Send reply"}
                  </Button>
                </div>
              </div>
            </CardContent>
          </Card>
        </div>

        {/* Side panel */}
        <div className="space-y-4">
          <Card>
            <CardHeader>
              <CardTitle className="text-base">Actions</CardTitle>
            </CardHeader>
            <CardContent className="space-y-3">
              <div className="space-y-1">
                <Label className="text-xs">Status</Label>
                <Select value={ticket.status} onValueChange={(v) => statusMut.mutate(v as TicketStatus)}>
                  <SelectTrigger><SelectValue /></SelectTrigger>
                  <SelectContent>
                    <SelectItem value="open">Open</SelectItem>
                    <SelectItem value="in_progress">In progress</SelectItem>
                    <SelectItem value="resolved">Resolved</SelectItem>
                    <SelectItem value="closed">Closed</SelectItem>
                  </SelectContent>
                </Select>
              </div>

              <div className="space-y-1">
                <Label className="text-xs">Priority</Label>
                <Select value={ticket.priority} onValueChange={(v) => priorityMut.mutate(v as TicketPriority)}>
                  <SelectTrigger><SelectValue /></SelectTrigger>
                  <SelectContent>
                    <SelectItem value="low">Low</SelectItem>
                    <SelectItem value="medium">Medium</SelectItem>
                    <SelectItem value="high">High</SelectItem>
                    <SelectItem value="urgent">Urgent</SelectItem>
                  </SelectContent>
                </Select>
              </div>

              <Button variant="outline" className="w-full" onClick={() => priorityMut.mutate("high")}>
                <Flag className="h-4 w-4" />
                Flag as high priority
              </Button>
              <Button variant="destructive" className="w-full" onClick={() => escalateMut.mutate()}>
                <AlertOctagon className="h-4 w-4" />
                Escalate to Super Admin
              </Button>
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle className="text-base">Timeline</CardTitle>
            </CardHeader>
            <CardContent className="text-xs space-y-2">
              <div className="flex justify-between">
                <span className="text-muted-foreground">Opened</span>
                <span>{fmtDate(ticket.created_at, true)}</span>
              </div>
              <div className="flex justify-between">
                <span className="text-muted-foreground">Last update</span>
                <span>{fmtDate(ticket.updated_at, true)}</span>
              </div>
              {ticket.resolved_at && (
                <div className="flex justify-between">
                  <span className="text-muted-foreground">Resolved</span>
                  <span>{fmtDate(ticket.resolved_at, true)}</span>
                </div>
              )}
              <div className="flex justify-between">
                <span className="text-muted-foreground">Type</span>
                <span className="capitalize">{ticket.complaint_type}</span>
              </div>
            </CardContent>
          </Card>
        </div>
      </div>
    </AdminLayout>
  );
}
