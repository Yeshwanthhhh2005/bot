import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Loader2, Info } from "lucide-react";
import { toast } from "sonner";
import { AdminLayout } from "@/components/layout/AdminLayout";
import { RequireRole } from "@/components/RequireRole";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { listPlans, updatePlan } from "@/lib/api";
import type { Plan } from "@/lib/types";

export default function Pricing() {
  return (
    <RequireRole roles={["super_admin", "finance_admin"]}>
      <PricingImpl />
    </RequireRole>
  );
}

function PricingImpl() {
  const { data: plans, isLoading } = useQuery({ queryKey: ["plans"], queryFn: listPlans });
  return (
    <AdminLayout title="Pricing & Plans" subtitle="Manage plan prices & discounts — Razorpay charges these (INR)">
      <Card className="mb-4">
        <CardContent className="p-4 flex items-start gap-3 text-sm">
          <Info className="h-4 w-4 text-muted-foreground mt-0.5 shrink-0" />
          <p className="text-muted-foreground">
            Prices are in <b className="text-foreground">₹ INR</b> and are exactly what Razorpay charges. Edits are
            {" "}<b className="text-foreground">durable</b> (they survive redeploys) and apply to new checkouts immediately.
            A discount reduces the charged amount; changing a price or discount automatically regenerates the recurring
            Razorpay plan so new subscribers pay the new amount.
          </p>
        </CardContent>
      </Card>
      {isLoading || !plans ? (
        <div className="flex justify-center py-16"><Loader2 className="h-6 w-6 animate-spin text-muted-foreground" /></div>
      ) : (
        <Card>
          <CardContent className="p-0 overflow-x-auto">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Plan</TableHead>
                  <TableHead className="text-right">Queries</TableHead>
                  <TableHead className="text-right">Price (₹)</TableHead>
                  <TableHead className="text-right">Discount %</TableHead>
                  <TableHead>Label</TableHead>
                  <TableHead>Until</TableHead>
                  <TableHead className="text-right">Customer pays</TableHead>
                  <TableHead className="text-center">Active</TableHead>
                  <TableHead></TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {plans.map((p) => <PlanRow key={p.id} plan={p} />)}
              </TableBody>
            </Table>
          </CardContent>
        </Card>
      )}
    </AdminLayout>
  );
}

function PlanRow({ plan }: { plan: Plan }) {
  const qc = useQueryClient();
  const [priceInr, setPriceInr] = useState(String(plan.price_inr));
  const [disc, setDisc] = useState(String(plan.discount_percent));
  const [label, setLabel] = useState(plan.discount_label ?? "");
  const [until, setUntil] = useState(plan.discount_until ?? "");
  const [active, setActive] = useState(plan.is_active);

  useEffect(() => {
    setPriceInr(String(plan.price_inr));
    setDisc(String(plan.discount_percent));
    setLabel(plan.discount_label ?? "");
    setUntil(plan.discount_until ?? "");
    setActive(plan.is_active);
  }, [plan.price_inr, plan.discount_percent, plan.discount_label, plan.discount_until, plan.is_active]);

  const p = Math.max(0, parseFloat(priceInr) || 0);
  const d = Math.min(100, Math.max(0, parseInt(disc, 10) || 0));
  const expired = !!until && new Date(until + "T23:59:59") < new Date();
  const showDisc = d > 0 && !expired;
  const effective = Math.round(p * (100 - d)) / 100;
  const dirty =
    p !== plan.price_inr ||
    d !== plan.discount_percent ||
    (label || null) !== (plan.discount_label || null) ||
    (until || null) !== (plan.discount_until || null) ||
    active !== plan.is_active;

  const save = useMutation({
    mutationFn: () => updatePlan(plan.id, { price_inr: p, discount_percent: d, discount_label: label, discount_until: until, is_active: active }),
    onSuccess: () => { toast.success(`${plan.name} updated`); qc.invalidateQueries({ queryKey: ["plans"] }); },
    onError: () => toast.error("Update failed"),
  });

  const kind = plan.is_one_time ? "one-time" : plan.is_addon ? "add-on" : "monthly";

  return (
    <TableRow>
      <TableCell className="font-medium">
        {plan.name}
        <div className="text-[11px] text-muted-foreground">{plan.id} · {kind}</div>
      </TableCell>
      <TableCell className="text-right tabular-nums text-muted-foreground">{plan.queries_included.toLocaleString()}</TableCell>
      <TableCell className="text-right">
        <Input className="h-8 w-24 text-right tabular-nums ml-auto" value={priceInr} inputMode="decimal" onChange={(e) => setPriceInr(e.target.value)} />
      </TableCell>
      <TableCell className="text-right">
        <Input className="h-8 w-16 text-right tabular-nums ml-auto" value={disc} inputMode="numeric" onChange={(e) => setDisc(e.target.value)} />
      </TableCell>
      <TableCell>
        <Input className="h-8 w-36" value={label} placeholder="Launch offer" onChange={(e) => setLabel(e.target.value)} />
      </TableCell>
      <TableCell>
        <Input type="date" className="h-8 w-36" value={until} onChange={(e) => setUntil(e.target.value)} />
        {expired && <div className="text-[10px] text-amber-500 mt-0.5">expired — not applied</div>}
      </TableCell>
      <TableCell className="text-right tabular-nums">
        {showDisc ? (
          <span><span className="line-through text-muted-foreground mr-1">₹{p.toLocaleString()}</span><b className="text-emerald-500">₹{effective.toLocaleString()}</b></span>
        ) : (
          <b>₹{p.toLocaleString()}</b>
        )}
      </TableCell>
      <TableCell className="text-center"><Switch checked={active} onCheckedChange={setActive} /></TableCell>
      <TableCell className="text-right">
        <Button size="sm" disabled={!dirty || save.isPending} onClick={() => save.mutate()}>{save.isPending ? "…" : "Save"}</Button>
      </TableCell>
    </TableRow>
  );
}
