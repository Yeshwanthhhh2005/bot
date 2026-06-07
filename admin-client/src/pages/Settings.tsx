import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, Trash2, ShieldCheck, AlertOctagon } from "lucide-react";
import { toast } from "sonner";
import { AdminLayout } from "@/components/layout/AdminLayout";
import { RequireRole } from "@/components/RequireRole";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Switch } from "@/components/ui/switch";
import { Label } from "@/components/ui/label";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { ConfirmDialog } from "@/components/ConfirmDialog";
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import {
  createAdmin,
  deleteAdmin,
  listAdmins,
  listPlans,
  setFeatureFlag,
  getSettings,
  updateAdmin,
  updatePlan,
  updateSettings,
} from "@/lib/api";
import type { AdminRole, PlanTier } from "@/lib/types";
import { fmtDate } from "@/lib/utils";

export default function Settings() {
  return (
    <RequireRole roles={["super_admin"]}>
      <Impl />
    </RequireRole>
  );
}

function Impl() {
  return (
    <AdminLayout title="Platform Settings" subtitle="Feature flags, plan config, maintenance, banners, admin accounts">
      <Tabs defaultValue="flags">
        <TabsList>
          <TabsTrigger value="flags">Feature flags</TabsTrigger>
          <TabsTrigger value="plans">Plan config</TabsTrigger>
          <TabsTrigger value="maintenance">Maintenance & banner</TabsTrigger>
          <TabsTrigger value="admins">Admin accounts</TabsTrigger>
        </TabsList>

        <TabsContent value="flags"><FlagsTab /></TabsContent>
        <TabsContent value="plans"><PlansTab /></TabsContent>
        <TabsContent value="maintenance"><MaintenanceTab /></TabsContent>
        <TabsContent value="admins"><AdminsTab /></TabsContent>
      </Tabs>
    </AdminLayout>
  );
}

function FlagsTab() {
  const qc = useQueryClient();
  const { data: settings } = useQuery({ queryKey: ["settings"], queryFn: getSettings });
  const mut = useMutation({
    mutationFn: ({ key, enabled }: { key: string; enabled: boolean }) => setFeatureFlag(key, enabled),
    onSuccess: () => {
      toast.success("Flag updated");
      qc.invalidateQueries({ queryKey: ["settings"] });
    },
  });

  return (
    <Card>
      <CardHeader>
        <CardTitle>Feature flags</CardTitle>
        <CardDescription>Toggle features platform-wide. Coming Soon flags are visible but disabled on the user side.</CardDescription>
      </CardHeader>
      <CardContent className="space-y-2">
        {settings?.feature_flags.map((f) => (
          <div key={f.key} className="flex items-center justify-between rounded-md border border-border p-3">
            <div className="min-w-0">
              <div className="flex items-center gap-2">
                <p className="font-medium text-sm">{f.label}</p>
                {f.coming_soon && <Badge variant="warning">Coming soon</Badge>}
              </div>
              <p className="text-xs text-muted-foreground">{f.description}</p>
            </div>
            <Switch checked={f.enabled} onCheckedChange={(v) => mut.mutate({ key: f.key, enabled: v })} />
          </div>
        ))}
      </CardContent>
    </Card>
  );
}

function PlansTab() {
  const qc = useQueryClient();
  const { data: plans = [] } = useQuery({ queryKey: ["plans"], queryFn: listPlans });
  const [edited, setEdited] = useState<Record<string, { price: string; queries: string }>>({});

  const mut = useMutation({
    mutationFn: ({ id, price, queries }: { id: PlanTier; price: number; queries: number }) =>
      updatePlan(id, { price_inr: price, queries_included: queries }),
    onSuccess: () => {
      toast.success("Plan saved");
      qc.invalidateQueries({ queryKey: ["plans"] });
    },
  });

  return (
    <Card>
      <CardHeader>
        <CardTitle>Plan configuration</CardTitle>
        <CardDescription>Edit query limits, pricing, and active status.</CardDescription>
      </CardHeader>
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>Plan</TableHead>
            <TableHead>Price (INR)</TableHead>
            <TableHead>Queries</TableHead>
            <TableHead>Features</TableHead>
            <TableHead>Active</TableHead>
            <TableHead className="text-right">Save</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {plans.map((p) => {
            const e = edited[p.id];
            return (
              <TableRow key={p.id}>
                <TableCell className="font-medium">{p.name}</TableCell>
                <TableCell>
                  <Input
                    type="number"
                    step="0.01"
                    className="w-24"
                    value={e?.price ?? String(p.price_inr)}
                    onChange={(ev) => setEdited({ ...edited, [p.id]: { price: ev.target.value, queries: e?.queries ?? String(p.queries_included) } })}
                  />
                </TableCell>
                <TableCell>
                  <Input
                    type="number"
                    className="w-28"
                    value={e?.queries ?? String(p.queries_included)}
                    onChange={(ev) => setEdited({ ...edited, [p.id]: { price: e?.price ?? String(p.price_inr), queries: ev.target.value } })}
                  />
                </TableCell>
                <TableCell className="text-xs text-muted-foreground">{(p.features ?? []).join(", ") || "—"}</TableCell>
                <TableCell>
                  <Switch
                    checked={p.is_active}
                    onCheckedChange={(v) => updatePlan(p.id, { is_active: v }).then(() => qc.invalidateQueries({ queryKey: ["plans"] }))}
                  />
                </TableCell>
                <TableCell className="text-right">
                  <Button
                    size="sm"
                    onClick={() =>
                      mut.mutate({
                        id: p.id,
                        price: parseFloat(e?.price ?? String(p.price_inr)),
                        queries: parseInt(e?.queries ?? String(p.queries_included)),
                      })
                    }
                    disabled={!e}
                  >
                    Save
                  </Button>
                </TableCell>
              </TableRow>
            );
          })}
        </TableBody>
      </Table>
    </Card>
  );
}

function MaintenanceTab() {
  const qc = useQueryClient();
  const { data: settings } = useQuery({ queryKey: ["settings"], queryFn: getSettings });
  const [mMessage, setMMessage] = useState("");
  const [mEnabled, setMEnabled] = useState(false);
  const [bEnabled, setBEnabled] = useState(false);
  const [bMessage, setBMessage] = useState("");
  const [bSeverity, setBSeverity] = useState<"info" | "warning" | "critical">("info");
  const [loaded, setLoaded] = useState(false);

  if (settings && !loaded) {
    setMEnabled(settings.maintenance_mode.enabled);
    setMMessage(settings.maintenance_mode.message);
    setBEnabled(settings.announcement_banner.enabled);
    setBMessage(settings.announcement_banner.message);
    setBSeverity(settings.announcement_banner.severity);
    setLoaded(true);
  }

  const save = useMutation({
    mutationFn: () =>
      updateSettings({
        maintenance_mode: { enabled: mEnabled, message: mMessage },
        announcement_banner: { enabled: bEnabled, message: bMessage, severity: bSeverity },
      }),
    onSuccess: () => {
      toast.success("Settings saved");
      qc.invalidateQueries({ queryKey: ["settings"] });
    },
  });

  return (
    <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2"><AlertOctagon className="h-4 w-4" /> Maintenance mode</CardTitle>
          <CardDescription>Replace the user dashboard with a maintenance screen platform-wide.</CardDescription>
        </CardHeader>
        <CardContent className="space-y-3">
          <div className="flex items-center justify-between rounded-md border border-border p-3">
            <p className="font-medium text-sm">Maintenance enabled</p>
            <Switch checked={mEnabled} onCheckedChange={setMEnabled} />
          </div>
          <div className="space-y-1">
            <Label>Message shown to users</Label>
            <Textarea value={mMessage} onChange={(e) => setMMessage(e.target.value)} rows={3} />
          </div>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Global announcement banner</CardTitle>
          <CardDescription>Shown across user dashboards.</CardDescription>
        </CardHeader>
        <CardContent className="space-y-3">
          <div className="flex items-center justify-between rounded-md border border-border p-3">
            <p className="font-medium text-sm">Banner enabled</p>
            <Switch checked={bEnabled} onCheckedChange={setBEnabled} />
          </div>
          <div className="space-y-1">
            <Label>Banner message</Label>
            <Input value={bMessage} onChange={(e) => setBMessage(e.target.value)} />
          </div>
          <div className="space-y-1">
            <Label>Severity</Label>
            <Select value={bSeverity} onValueChange={(v) => setBSeverity(v as typeof bSeverity)}>
              <SelectTrigger><SelectValue /></SelectTrigger>
              <SelectContent>
                <SelectItem value="info">Informational</SelectItem>
                <SelectItem value="warning">Warning (amber)</SelectItem>
                <SelectItem value="critical">Critical (red)</SelectItem>
              </SelectContent>
            </Select>
          </div>
        </CardContent>
      </Card>

      <div className="lg:col-span-2 flex justify-end">
        <Button onClick={() => save.mutate()} disabled={save.isPending}>Save settings</Button>
      </div>
    </div>
  );
}

function AdminsTab() {
  const qc = useQueryClient();
  const { data: admins = [] } = useQuery({ queryKey: ["admins"], queryFn: listAdmins });

  const [creating, setCreating] = useState(false);
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<AdminRole>("support_admin");
  const [twofa, setTwofa] = useState(true);
  // The generated temp password, surfaced once after creation so the super-admin
  // can hand it to the new admin (there is no outbound email for it yet).
  const [generatedPw, setGeneratedPw] = useState<string | null>(null);

  const createMut = useMutation({
    mutationFn: async () => {
      const bytes = new Uint32Array(14);
      crypto.getRandomValues(bytes);
      const cs = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnpqrstuvwxyz23456789";
      const pw = "Tmp-" + Array.from(bytes, (b) => cs[b % cs.length]).join("") + "!7";
      await createAdmin({ name, email, role, twofa_enabled: twofa, temporary_password: pw });
      return pw;
    },
    onSuccess: (pw) => {
      toast.success("Admin created");
      setGeneratedPw(pw);
      setName("");
      setEmail("");
      qc.invalidateQueries({ queryKey: ["admins"] });
    },
    onError: () => toast.error("Could not create admin (email may already be in use)"),
  });
  const roleMut = useMutation({
    mutationFn: ({ id, role }: { id: string; role: AdminRole }) => updateAdmin(id, { role }),
    onSuccess: () => {
      toast.success("Role updated");
      qc.invalidateQueries({ queryKey: ["admins"] });
    },
  });
  const twofaMut = useMutation({
    mutationFn: ({ id, twofa_enabled }: { id: string; twofa_enabled: boolean }) =>
      updateAdmin(id, { twofa_enabled }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["admins"] }),
  });
  const deleteMut = useMutation({
    mutationFn: (id: string) => deleteAdmin(id),
    onSuccess: () => {
      toast.success("Admin removed");
      qc.invalidateQueries({ queryKey: ["admins"] });
    },
  });

  return (
    <Card>
      <CardHeader className="flex flex-row items-center justify-between">
        <div>
          <CardTitle className="flex items-center gap-2"><ShieldCheck className="h-4 w-4" /> Admin accounts</CardTitle>
          <CardDescription>Add, edit, and remove admins. Role determines what they can access.</CardDescription>
        </div>
        <Button onClick={() => setCreating(true)}>
          <Plus className="h-4 w-4" /> Add admin
        </Button>
      </CardHeader>
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>Name</TableHead>
            <TableHead>Email</TableHead>
            <TableHead>Role</TableHead>
            <TableHead>2FA</TableHead>
            <TableHead>Last login</TableHead>
            <TableHead className="text-right">Actions</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {admins.map((a) => (
            <TableRow key={a.id}>
              <TableCell className="font-medium">{a.name}</TableCell>
              <TableCell className="text-sm">{a.email}</TableCell>
              <TableCell>
                <Select value={a.role} onValueChange={(v) => roleMut.mutate({ id: a.id, role: v as AdminRole })}>
                  <SelectTrigger className="w-[160px]"><SelectValue /></SelectTrigger>
                  <SelectContent>
                    <SelectItem value="super_admin">Super Admin</SelectItem>
                    <SelectItem value="support_admin">Support Admin</SelectItem>
                    <SelectItem value="finance_admin">Finance Admin</SelectItem>
                    <SelectItem value="analytics_admin">Analytics Admin</SelectItem>
                  </SelectContent>
                </Select>
              </TableCell>
              <TableCell>
                <Switch
                  checked={a.twofa_enabled}
                  onCheckedChange={(v) => twofaMut.mutate({ id: a.id, twofa_enabled: v })}
                />
              </TableCell>
              <TableCell className="text-sm text-muted-foreground">
                {a.last_login_at ? fmtDate(a.last_login_at, true) : "never"}
              </TableCell>
              <TableCell className="text-right">
                <ConfirmDialog
                  trigger={
                    <Button variant="ghost" size="icon">
                      <Trash2 className="h-4 w-4 text-destructive" />
                    </Button>
                  }
                  title={`Remove ${a.name}?`}
                  description="They will lose access to the admin console immediately."
                  destructive
                  confirmLabel="Remove"
                  onConfirm={() => deleteMut.mutate(a.id)}
                />
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>

      <Dialog open={creating} onOpenChange={(o) => { setCreating(o); if (!o) setGeneratedPw(null); }}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{generatedPw ? "Admin created" : "Add admin"}</DialogTitle>
          </DialogHeader>
          {generatedPw ? (
            <>
              <div className="space-y-3">
                <p className="text-sm text-muted-foreground">
                  Share this temporary password with the new admin securely. It is shown only once.
                </p>
                <div className="flex items-center gap-2">
                  <code className="flex-1 rounded-md border border-border bg-muted px-3 py-2 text-sm font-mono break-all">{generatedPw}</code>
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => { navigator.clipboard.writeText(generatedPw); toast.success("Copied"); }}
                  >
                    Copy
                  </Button>
                </div>
              </div>
              <DialogFooter>
                <Button onClick={() => { setCreating(false); setGeneratedPw(null); }}>Done</Button>
              </DialogFooter>
            </>
          ) : (
            <>
              <div className="space-y-3">
                <div className="space-y-1">
                  <Label>Full name</Label>
                  <Input value={name} onChange={(e) => setName(e.target.value)} />
                </div>
                <div className="space-y-1">
                  <Label>Work email</Label>
                  <Input type="email" value={email} onChange={(e) => setEmail(e.target.value)} placeholder="name@botgpt.com" />
                </div>
                <div className="space-y-1">
                  <Label>Role</Label>
                  <Select value={role} onValueChange={(v) => setRole(v as AdminRole)}>
                    <SelectTrigger><SelectValue /></SelectTrigger>
                    <SelectContent>
                      <SelectItem value="super_admin">Super Admin (full access)</SelectItem>
                      <SelectItem value="support_admin">Support Admin (users + complaints)</SelectItem>
                      <SelectItem value="finance_admin">Finance Admin (revenue + billing)</SelectItem>
                      <SelectItem value="analytics_admin">Analytics Admin (read-only)</SelectItem>
                    </SelectContent>
                  </Select>
                </div>
                <div className="flex items-center justify-between rounded-md border border-border p-3">
                  <p className="font-medium text-sm">Require 2FA on first sign-in</p>
                  <Switch checked={twofa} onCheckedChange={setTwofa} />
                </div>
                <p className="text-xs text-muted-foreground">A temporary password will be generated for you to share with the new admin.</p>
              </div>
              <DialogFooter>
                <Button variant="outline" onClick={() => setCreating(false)}>Cancel</Button>
                <Button onClick={() => createMut.mutate()} disabled={!name || !email}>
                  Add admin
                </Button>
              </DialogFooter>
            </>
          )}
        </DialogContent>
      </Dialog>
    </Card>
  );
}
