import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Plus, Mail, Send, Pause, Upload, FlaskConical, Trash2, ArrowLeft,
  AlertTriangle, Loader2, ShieldX,
} from "lucide-react";
import { toast } from "sonner";
import { AdminLayout } from "@/components/layout/AdminLayout";
import { RequireRole } from "@/components/RequireRole";
import { Card, CardContent } from "@/components/ui/card";
import { Label } from "@/components/ui/label";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { ConfirmDialog } from "@/components/ConfirmDialog";
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import {
  type BatchResult, type Campaign, type CampaignInput,
  listCampaigns, createCampaign, getCampaign, updateCampaign, deleteCampaign,
  importRecipients, startCampaign, pauseCampaign, sendBatch, testCampaign,
  listSuppression, addSuppression, removeSuppression,
} from "@/lib/api";

const STATUS_COLOR: Record<string, string> = {
  draft: "bg-muted text-muted-foreground",
  sending: "bg-blue-500/10 text-blue-500",
  paused: "bg-amber-500/10 text-amber-500",
  done: "bg-emerald-500/10 text-emerald-500",
};

export default function Marketing() {
  return (
    <RequireRole roles={["super_admin"]}>
      <MarketingImpl />
    </RequireRole>
  );
}

function EmailDisabledBanner() {
  return (
    <Card className="mb-4 border-amber-500/40">
      <CardContent className="p-4 flex items-start gap-3 text-sm">
        <AlertTriangle className="h-4 w-4 text-amber-500 mt-0.5 shrink-0" />
        <p className="text-muted-foreground">
          <b className="text-foreground">Email delivery is not configured.</b> Campaigns can be built, imported and
          previewed, but nothing will actually send until <code>BREVO_API_KEY</code> (or <code>RESEND_API_KEY</code>)
          is set on the server and a sending domain/sender is verified. Until then, sends are recorded as <i>skipped</i>.
        </p>
      </CardContent>
    </Card>
  );
}

function MarketingImpl() {
  const [selected, setSelected] = useState<string | null>(null);
  const { data, isLoading } = useQuery({ queryKey: ["campaigns"], queryFn: listCampaigns });

  if (selected) {
    return <CampaignDetail id={selected} onBack={() => setSelected(null)} />;
  }

  return (
    <AdminLayout title="Email Marketing" subtitle="Import a list and send an outreach campaign" actions={<NewCampaignButton onCreated={setSelected} />}>
      {data && !data.email_enabled && <EmailDisabledBanner />}
      {isLoading || !data ? (
        <div className="flex justify-center py-16"><Loader2 className="h-6 w-6 animate-spin text-muted-foreground" /></div>
      ) : data.campaigns.length === 0 ? (
        <Card><CardContent className="p-10 text-center text-sm text-muted-foreground">
          No campaigns yet. Click <b>New campaign</b> to create one.
        </CardContent></Card>
      ) : (
        <Card>
          <CardContent className="p-0">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Campaign</TableHead>
                  <TableHead>Status</TableHead>
                  <TableHead className="text-right">Progress</TableHead>
                  <TableHead className="text-right">Recipients</TableHead>
                  <TableHead></TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {data.campaigns.map((c) => (
                  <TableRow key={c.id} className="cursor-pointer" onClick={() => setSelected(c.id)}>
                    <TableCell>
                      <div className="font-medium">{c.name}</div>
                      <div className="text-xs text-muted-foreground truncate max-w-[280px]">{c.subject}</div>
                    </TableCell>
                    <TableCell><Badge className={STATUS_COLOR[c.status]} variant="secondary">{c.status}</Badge></TableCell>
                    <TableCell className="text-right tabular-nums text-sm">{c.sent} / {c.total}</TableCell>
                    <TableCell className="text-right tabular-nums text-sm text-muted-foreground">{c.total}</TableCell>
                    <TableCell className="text-right"><Button variant="ghost" size="sm" onClick={(e) => { e.stopPropagation(); setSelected(c.id); }}>Open</Button></TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </CardContent>
        </Card>
      )}

      <SuppressionPanel />
    </AdminLayout>
  );
}

// Suppression list: addresses here are SKIPPED by every campaign (they
// unsubscribed, bounced, or were blocked manually). Removing an address lets
// it receive campaigns again — handy when a test inbox got auto-suppressed.
function SuppressionPanel() {
  const qc = useQueryClient();
  const { data, isLoading } = useQuery({ queryKey: ["suppression"], queryFn: listSuppression });
  const [email, setEmail] = useState("");

  const add = useMutation({
    mutationFn: () => addSuppression(email.trim()),
    onSuccess: () => { setEmail(""); qc.invalidateQueries({ queryKey: ["suppression"] }); toast.success("Added to suppression list"); },
    onError: (e) => toast.error((e as Error).message || "Could not add"),
  });
  const remove = useMutation({
    mutationFn: (addr: string) => removeSuppression(addr),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["suppression"] }); toast.success("Removed — this address can receive campaigns again"); },
    onError: (e) => toast.error((e as Error).message || "Could not remove"),
  });

  const rows = data?.suppression ?? [];

  return (
    <Card className="mt-4">
      <CardContent className="p-5 space-y-3">
        <div className="flex items-center gap-2">
          <ShieldX className="h-4 w-4 text-amber-500" />
          <h3 className="font-semibold text-sm">Suppression list</h3>
          {data && <Badge variant="secondary" className="text-[10px]">{data.total} blocked</Badge>}
        </div>
        <p className="text-[11px] text-muted-foreground">
          Addresses here are <b>skipped by every campaign</b> (unsubscribed, bounced, or blocked manually).
          Remove one to let it receive emails again — useful if a test inbox got auto-suppressed.
        </p>

        <div className="flex gap-2">
          <Input
            className="h-9 max-w-xs" placeholder="block an email…" value={email}
            onChange={(e) => setEmail(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter" && email.trim()) add.mutate(); }}
          />
          <Button size="sm" variant="outline" onClick={() => add.mutate()} disabled={!email.trim() || add.isPending}>Block</Button>
        </div>

        <div className="max-h-[260px] overflow-y-auto">
          <Table>
            <TableHeader><TableRow><TableHead>Email</TableHead><TableHead>Reason</TableHead><TableHead className="text-right">Action</TableHead></TableRow></TableHeader>
            <TableBody>
              {isLoading ? (
                <TableRow><TableCell colSpan={3} className="text-center py-6"><Loader2 className="h-4 w-4 animate-spin inline" /></TableCell></TableRow>
              ) : rows.length === 0 ? (
                <TableRow><TableCell colSpan={3} className="text-center text-muted-foreground py-6 text-sm">No suppressed addresses</TableCell></TableRow>
              ) : rows.map((r) => (
                <TableRow key={r.email}>
                  <TableCell className="text-xs truncate max-w-[220px]">{r.email}</TableCell>
                  <TableCell><Badge variant="secondary" className="text-[10px]">{r.reason}</Badge></TableCell>
                  <TableCell className="text-right">
                    <Button
                      variant="ghost" size="sm" className="gap-1 text-red-500 h-7"
                      onClick={() => remove.mutate(r.email)}
                      disabled={remove.isPending}
                    >
                      <Trash2 className="h-3.5 w-3.5" /> Remove
                    </Button>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      </CardContent>
    </Card>
  );
}

function NewCampaignButton({ onCreated }: { onCreated: (id: string) => void }) {
  const [open, setOpen] = useState(false);
  const [form, setForm] = useState<CampaignInput>({ name: "", subject: "", body_html: "", from_name: "BotPlexus", daily_cap: 200 });
  const qc = useQueryClient();
  const mut = useMutation({
    mutationFn: () => createCampaign(form),
    onSuccess: (r) => { setOpen(false); qc.invalidateQueries({ queryKey: ["campaigns"] }); onCreated(r.id); },
    onError: () => toast.error("Could not create campaign"),
  });
  return (
    <>
      <Button size="sm" className="gap-2" onClick={() => setOpen(true)}><Plus className="h-4 w-4" /> New campaign</Button>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent>
          <DialogHeader><DialogTitle>New campaign</DialogTitle></DialogHeader>
          <div className="space-y-3">
            <div className="space-y-1"><Label>Internal name</Label><Input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} placeholder="June outreach" /></div>
            <div className="space-y-1"><Label>From name</Label><Input value={form.from_name} onChange={(e) => setForm({ ...form, from_name: e.target.value })} /></div>
            <div className="space-y-1"><Label>Subject</Label><Input value={form.subject} onChange={(e) => setForm({ ...form, subject: e.target.value })} placeholder="Meet BotPlexus, {{first_name}}" /></div>
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setOpen(false)}>Cancel</Button>
            <Button onClick={() => mut.mutate()} disabled={!form.name || !form.subject}>Create</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}

function CampaignDetail({ id, onBack }: { id: string; onBack: () => void }) {
  const qc = useQueryClient();
  const { data, isLoading, refetch } = useQuery({ queryKey: ["campaign", id], queryFn: () => getCampaign(id) });
  const [form, setForm] = useState<CampaignInput | null>(null);
  const [raw, setRaw] = useState("");
  const [testEmail, setTestEmail] = useState("");
  const [progress, setProgress] = useState<BatchResult | null>(null);
  const [sending, setSending] = useState(false);
  const runningRef = useRef(false);

  useEffect(() => {
    if (data) {
      setForm({
        name: data.campaign.name, subject: data.campaign.subject, body_html: data.campaign.body_html,
        from_name: data.campaign.from_name, daily_cap: data.campaign.daily_cap,
      });
    }
  }, [data?.campaign.id]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => () => { runningRef.current = false; }, []);

  const save = useMutation({
    mutationFn: () => updateCampaign(id, form!),
    onSuccess: () => { toast.success("Saved"); refetch(); },
    onError: () => toast.error("Save failed (pause the campaign first if it is sending)"),
  });
  const del = useMutation({
    mutationFn: () => deleteCampaign(id),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["campaigns"] }); onBack(); },
  });
  const imp = useMutation({
    mutationFn: () => importRecipients(id, raw),
    onSuccess: (r) => { setRaw(""); refetch(); toast.success(`Added ${r.added} · ${r.duplicates} dup · ${r.invalid} invalid · ${r.suppressed} suppressed`); },
    onError: () => toast.error("Import failed"),
  });
  const test = useMutation({
    mutationFn: () => testCampaign(id, testEmail),
    onSuccess: () => toast.success("Test sent"),
    onError: (e) => toast.error((e as Error).message || "Test failed"),
  });

  async function runLoop() {
    if (runningRef.current) return;
    runningRef.current = true;
    setSending(true);
    try {
      await startCampaign(id);
      while (runningRef.current) {
        const r = await sendBatch(id);
        setProgress(r);
        if (r.status !== "sending" || r.remaining === 0 || r.capped) {
          if (r.capped) toast.message("Daily cap reached — resume tomorrow.");
          if (r.remaining === 0) toast.success("Campaign complete.");
          break;
        }
      }
    } catch (e) {
      toast.error("Sending stopped: " + ((e as Error).message || "error"));
    } finally {
      runningRef.current = false;
      setSending(false);
      refetch();
      qc.invalidateQueries({ queryKey: ["campaigns"] });
    }
  }
  async function pause() {
    runningRef.current = false;
    setSending(false);
    try { await pauseCampaign(id); } catch { /* ignore */ }
    toast.message("Paused");
    refetch();
  }

  if (isLoading || !data || !form) {
    return <AdminLayout title="Campaign"><div className="flex justify-center py-16"><Loader2 className="h-6 w-6 animate-spin text-muted-foreground" /></div></AdminLayout>;
  }

  const c = data.counts;
  const status = progress?.status ?? data.campaign.status;
  const pct = c.total > 0 ? Math.round((c.sent / c.total) * 100) : 0;
  const back = <Button variant="ghost" size="sm" className="gap-2" onClick={onBack}><ArrowLeft className="h-4 w-4" /> All campaigns</Button>;

  return (
    <AdminLayout title={data.campaign.name} subtitle={`Campaign · ${status}`} actions={back}>
      {!data.email_enabled && <EmailDisabledBanner />}

      {/* Stats + send controls */}
      <Card className="mb-4">
        <CardContent className="p-5">
          <div className="grid grid-cols-2 sm:grid-cols-5 gap-4 mb-4">
            <Metric label="Recipients" value={c.total} />
            <Metric label="Sent" value={c.sent} className="text-emerald-500" />
            <Metric label="Pending" value={c.pending} />
            <Metric label="Failed" value={c.failed} className={c.failed ? "text-red-500" : ""} />
            <Metric label="Unsub/Skip" value={c.unsubscribed + c.skipped} />
          </div>
          <div className="h-2 rounded-full bg-muted overflow-hidden mb-3">
            <div className="h-full bg-primary transition-all" style={{ width: `${pct}%` }} />
          </div>
          <div className="flex items-center gap-3 flex-wrap">
            {sending || status === "sending" ? (
              <Button variant="outline" className="gap-2" onClick={pause}><Pause className="h-4 w-4" /> Pause</Button>
            ) : (
              <Button className="gap-2" onClick={runLoop} disabled={c.pending === 0 || status === "done"}>
                <Send className="h-4 w-4" /> {c.sent > 0 ? "Resume sending" : "Start sending"}
              </Button>
            )}
            <span className="text-xs text-muted-foreground">
              Daily cap {data.campaign.daily_cap} · sent today {progress?.sent_today ?? data.campaign.sent_today}
              {sending && <span className="ml-2 inline-flex items-center gap-1"><Loader2 className="h-3 w-3 animate-spin" /> sending…</span>}
            </span>
            <div className="ml-auto"><ConfirmDialog
              trigger={<Button variant="ghost" size="sm" className="gap-2 text-red-500"><Trash2 className="h-4 w-4" /> Delete</Button>}
              title="Delete campaign?" description="This removes the campaign and all its recipients. This cannot be undone."
              confirmLabel="Delete" onConfirm={() => del.mutate()} /></div>
          </div>
        </CardContent>
      </Card>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        {/* Compose */}
        <Card>
          <CardContent className="p-5 space-y-3">
            <h3 className="font-semibold text-sm flex items-center gap-2"><Mail className="h-4 w-4" /> Email content</h3>
            <div className="space-y-1"><Label>From name</Label><Input value={form.from_name} onChange={(e) => setForm({ ...form, from_name: e.target.value })} /></div>
            <div className="space-y-1"><Label>Subject</Label><Input value={form.subject} onChange={(e) => setForm({ ...form, subject: e.target.value })} /></div>
            <div className="space-y-1">
              <Label>Body (HTML allowed)</Label>
              <Textarea rows={9} value={form.body_html} onChange={(e) => setForm({ ...form, body_html: e.target.value })}
                placeholder={"<p>Hi {{first_name}},</p>\n<p>We built BotPlexus to…</p>"} className="font-mono text-xs" />
            </div>
            <div className="space-y-1"><Label>Daily cap</Label><Input type="number" value={form.daily_cap} onChange={(e) => setForm({ ...form, daily_cap: Math.max(1, Number(e.target.value) || 1) })} /></div>
            <p className="text-[11px] text-muted-foreground">
              Merge fields: <code>{"{{first_name}}"}</code> <code>{"{{name}}"}</code> <code>{"{{email}}"}</code>. An unsubscribe
              link is added to every email automatically.
            </p>
            <div className="flex gap-2">
              <Button size="sm" onClick={() => save.mutate()} disabled={status === "sending"}>Save</Button>
              <div className="flex gap-2 ml-auto">
                <Input className="h-9 w-44" placeholder="you@example.com" value={testEmail} onChange={(e) => setTestEmail(e.target.value)} />
                <Button size="sm" variant="outline" className="gap-2" onClick={() => test.mutate()} disabled={!testEmail}><FlaskConical className="h-4 w-4" /> Test</Button>
              </div>
            </div>
          </CardContent>
        </Card>

        {/* Import + recipients */}
        <Card>
          <CardContent className="p-5 space-y-3">
            <h3 className="font-semibold text-sm flex items-center gap-2"><Upload className="h-4 w-4" /> Import recipients</h3>
            <p className="text-[11px] text-muted-foreground">Paste one per line: <code>email,name</code> (name optional). Duplicates, invalid addresses and unsubscribed contacts are skipped automatically.</p>
            <Textarea rows={6} value={raw} onChange={(e) => setRaw(e.target.value)} placeholder={"jane@acme.com,Jane Doe\nsam@store.in,Sam"} className="font-mono text-xs" />
            <Button size="sm" className="gap-2" onClick={() => imp.mutate()} disabled={!raw.trim() || imp.isPending}>
              {imp.isPending ? <Loader2 className="h-4 w-4 animate-spin" /> : <Upload className="h-4 w-4" />} Import
            </Button>

            <h3 className="font-semibold text-sm pt-2">Recent recipients</h3>
            <div className="max-h-[220px] overflow-y-auto">
              <Table>
                <TableHeader><TableRow><TableHead>Email</TableHead><TableHead>Status</TableHead></TableRow></TableHeader>
                <TableBody>
                  {data.recipients_sample.map((r) => (
                    <TableRow key={r.email}>
                      <TableCell className="text-xs truncate max-w-[200px]">{r.email}</TableCell>
                      <TableCell><Badge variant="secondary" className="text-[10px]">{r.status}</Badge></TableCell>
                    </TableRow>
                  ))}
                  {data.recipients_sample.length === 0 && <TableRow><TableCell colSpan={2} className="text-center text-muted-foreground py-6 text-sm">No recipients imported yet</TableCell></TableRow>}
                </TableBody>
              </Table>
            </div>
          </CardContent>
        </Card>
      </div>
    </AdminLayout>
  );
}

function Metric({ label, value, className = "" }: { label: string; value: number; className?: string }) {
  return (
    <div>
      <p className="text-xs text-muted-foreground">{label}</p>
      <p className={`text-2xl font-bold tabular-nums ${className}`}>{value}</p>
    </div>
  );
}
