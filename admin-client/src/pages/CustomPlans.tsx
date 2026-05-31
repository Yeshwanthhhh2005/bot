import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { Sparkles, Loader2 } from "lucide-react";
import { AdminLayout } from "@/components/layout/AdminLayout";
import { Card, CardContent } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { RequireRole } from "@/components/RequireRole";
import { EmptyState } from "@/components/EmptyState";
import {
  listCustomPlans,
  respondCustomPlan,
  applyCustomPlan,
  type AdminCustomPlanRequest,
  type ApplyOverrideBody,
} from "@/lib/api";
import { formatNumber } from "@/lib/utils";

const STATUS_STYLE: Record<string, string> = {
  pending: "bg-amber-500/10 text-amber-600",
  under_review: "bg-blue-500/10 text-blue-600",
  offer_made: "bg-violet-500/10 text-violet-600",
  accepted: "bg-emerald-500/10 text-emerald-600",
  rejected: "bg-rose-500/10 text-rose-600",
  closed: "bg-muted text-muted-foreground",
};
const TYPE_LABEL: Record<string, string> = {
  more_queries: "Needs more queries",
  cost_concern: "Cost concern",
  pay_as_you_go: "Wants pay-as-you-go",
  other: "Other",
};
const rupees = (paise?: number | null) => `₹${Math.round((paise ?? 0) / 100).toLocaleString("en-IN")}`;

export default function CustomPlans() {
  return (
    <RequireRole roles={["super_admin", "finance_admin", "support_admin"]}>
      <CustomPlansImpl />
    </RequireRole>
  );
}

function CustomPlansImpl() {
  const qc = useQueryClient();
  const { data: requests = [], isLoading } = useQuery({
    queryKey: ["custom-plans"],
    queryFn: () => listCustomPlans(),
  });
  const [openId, setOpenId] = useState<string | null>(null);

  const sorted = useMemo(
    () => [...requests].sort((a, b) => (b.created_at || "").localeCompare(a.created_at || "")),
    [requests],
  );

  return (
    <AdminLayout title="Custom Plans" subtitle={`${formatNumber(requests.length)} request(s)`}>
      {isLoading ? (
        <div className="flex justify-center py-16"><Loader2 className="h-6 w-6 animate-spin text-muted-foreground" /></div>
      ) : sorted.length === 0 ? (
        <Card><CardContent className="p-6"><EmptyState title="No custom-plan requests yet" /></CardContent></Card>
      ) : (
        <div className="space-y-4">
          {sorted.map((r) => (
            <TicketCard
              key={r.id}
              r={r}
              open={openId === r.id}
              onToggle={() => setOpenId(openId === r.id ? null : r.id)}
              onDone={() => qc.invalidateQueries({ queryKey: ["custom-plans"] })}
            />
          ))}
        </div>
      )}
    </AdminLayout>
  );
}

function TicketCard({ r, open, onToggle, onDone }: {
  r: AdminCustomPlanRequest; open: boolean; onToggle: () => void; onDone: () => void;
}) {
  const c = r.customer;
  return (
    <Card>
      <CardContent className="p-5">
        <div className="flex items-start justify-between gap-3">
          <div>
            <div className="flex items-center gap-2">
              <span className="font-medium">{r.email}</span>
              <span className={`text-xs px-2 py-0.5 rounded-full ${STATUS_STYLE[r.status] ?? ""}`}>{r.status}</span>
            </div>
            <p className="text-xs text-muted-foreground mt-0.5">{TYPE_LABEL[r.request_type] ?? r.request_type}</p>
          </div>
          <Button variant="outline" size="sm" onClick={onToggle}>{open ? "Close" : "Manage"}</Button>
        </div>

        <p className="text-sm mt-3">{r.message}</p>
        {r.requested_queries != null && (
          <p className="text-xs text-muted-foreground mt-1">Requested: <b>{formatNumber(r.requested_queries)}</b> queries/mo</p>
        )}

        {/* Live customer context */}
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 mt-4 text-xs">
          <Ctx label="Current plan" value={c.is_unlimited ? "Unlimited" : c.payg_enabled ? "Pay-as-you-go" : c.plan_id} />
          <Ctx label="Remaining" value={formatNumber(c.remaining_queries)} />
          <Ctx label="Used (total)" value={formatNumber(c.total_queries_used)} />
          {c.payg_enabled
            ? <Ctx label="PAYG wallet" value={`${rupees(c.payg_balance_paise)} · ${formatNumber(c.payg_queries_used)} used`} />
            : <Ctx label="Custom" value={c.custom_plan ? (c.custom_note || "yes") : "—"} />}
        </div>

        {r.admin_response && (
          <div className="mt-3 rounded-lg bg-muted/40 p-3 text-xs">
            <b>Last response:</b> {r.admin_response}
          </div>
        )}

        {open && <ManagePanel r={r} onDone={onDone} />}
      </CardContent>
    </Card>
  );
}

function Ctx({ label, value }: { label: string; value: string }) {
  return <div><p className="text-muted-foreground">{label}</p><p className="font-medium tabular-nums">{value}</p></div>;
}

function ManagePanel({ r, onDone }: { r: AdminCustomPlanRequest; onDone: () => void }) {
  const [response, setResponse] = useState("");
  // override fields
  const [unlimited, setUnlimited] = useState(false);
  const [setQ, setSetQ] = useState("");
  const [priceRs, setPriceRs] = useState("");
  const [note, setNote] = useState("");
  const [paygOn, setPaygOn] = useState(r.customer.payg_enabled);
  const [paygRate, setPaygRate] = useState(String(Math.round((r.customer.payg_rate_paise_per_query || 83))));

  const respondMut = useMutation({
    mutationFn: (status: string) => respondCustomPlan(r.id, { status, admin_response: response || "(no message)" }),
    onSuccess: () => { toast.success("Response sent"); onDone(); },
    onError: (e) => toast.error(String((e as Error).message)),
  });

  const applyMut = useMutation({
    mutationFn: () => {
      const body: ApplyOverrideBody = { admin_response: response || "Your plan has been updated.", status: "offer_made" };
      if (unlimited) body.is_unlimited = true;
      if (setQ) body.set_queries = parseInt(setQ, 10);
      if (priceRs) body.custom_monthly_inr_paise = Math.round(parseFloat(priceRs) * 100);
      if (note) body.custom_note = note;
      if (paygOn !== r.customer.payg_enabled) body.payg_enabled = paygOn;
      if (paygOn) body.payg_rate_paise_per_query = parseInt(paygRate, 10) || 83;
      return applyCustomPlan(r.id, body);
    },
    onSuccess: () => { toast.success("Applied to customer's account"); onDone(); },
    onError: (e) => toast.error(String((e as Error).message)),
  });

  const input = "w-full bg-background border border-border rounded-lg px-3 h-9 text-sm";
  return (
    <div className="mt-4 border-t border-border pt-4 space-y-4">
      <div>
        <label className="text-xs font-medium text-muted-foreground">Response to customer</label>
        <textarea value={response} onChange={(e) => setResponse(e.target.value)} rows={2}
          placeholder="Explain what you've done or offer a custom plan…"
          className="w-full bg-background border border-border rounded-lg px-3 py-2 text-sm mt-1 resize-none" />
        <div className="flex flex-wrap gap-2 mt-2">
          <Button size="sm" variant="outline" disabled={respondMut.isPending} onClick={() => respondMut.mutate("under_review")}>Mark under review</Button>
          <Button size="sm" variant="outline" disabled={respondMut.isPending} onClick={() => respondMut.mutate("rejected")}>Reject</Button>
          <Button size="sm" variant="outline" disabled={respondMut.isPending} onClick={() => respondMut.mutate("closed")}>Close</Button>
        </div>
      </div>

      <div className="rounded-xl border border-primary/30 bg-primary/5 p-4 space-y-3">
        <div className="flex items-center gap-2 text-sm font-semibold"><Sparkles className="w-4 h-4 text-primary" />Modify this customer's plan (applies immediately)</div>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={unlimited} onChange={(e) => setUnlimited(e.target.checked)} /> Grant unlimited queries
        </label>
        <div className="grid sm:grid-cols-2 gap-3">
          <div>
            <label className="text-xs text-muted-foreground">Set query count</label>
            <input className={input} type="number" min={0} placeholder="e.g. 100000" value={setQ} onChange={(e) => setSetQ(e.target.value)} disabled={unlimited} />
          </div>
          <div>
            <label className="text-xs text-muted-foreground">Custom monthly price (₹)</label>
            <input className={input} type="number" min={0} placeholder="e.g. 4999" value={priceRs} onChange={(e) => setPriceRs(e.target.value)} />
          </div>
        </div>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={paygOn} onChange={(e) => setPaygOn(e.target.checked)} /> Enable pay-as-you-go
        </label>
        {paygOn && (
          <div>
            <label className="text-xs text-muted-foreground">PAYG rate (paise per query · 83 = ₹83/100)</label>
            <input className={input} type="number" min={1} value={paygRate} onChange={(e) => setPaygRate(e.target.value)} />
          </div>
        )}
        <div>
          <label className="text-xs text-muted-foreground">Plan label shown to customer</label>
          <input className={input} placeholder="e.g. Custom: 100k queries/mo" value={note} onChange={(e) => setNote(e.target.value)} />
        </div>
        <Button size="sm" disabled={applyMut.isPending} onClick={() => applyMut.mutate()}>
          {applyMut.isPending ? <Loader2 className="w-4 h-4 animate-spin" /> : "Apply to account + notify"}
        </Button>
      </div>
    </div>
  );
}
