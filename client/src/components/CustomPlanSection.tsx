/**
 * "Need Something Different?" — custom-plan negotiation portal + pay-as-you-go
 * wallet, shown on the Plans & Billing page below the fixed tiers.
 *
 * - Shows the user's current custom / unlimited / pay-as-you-go status.
 * - If PAYG is enabled, shows the prepaid wallet (balance, consumed, charged)
 *   and lets the user load funds via Razorpay (real money).
 * - Lets the user raise a request (more queries / cost concern / PAYG / other),
 *   track its status, read the admin's response, and accept an offer.
 */
import { useState, useEffect, useCallback } from "react";
import { Sparkles, Loader2, Wallet, Send, Plus, CheckCircle2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { useAuth } from "@/hooks/useAuth";
import { useToast } from "@/hooks/use-toast";
import { useQueryBalance } from "@/hooks/usePlan";
import { type CustomPlanRequest, type CustomPlanStatus } from "@/lib/plans";
import { openRazorpayCheckout } from "@/lib/razorpay";

const rupees = (paise?: number) => `₹${Math.round((paise ?? 0) / 100).toLocaleString("en-IN")}`;

const REQUEST_TYPES: { id: CustomPlanRequest["request_type"]; label: string }[] = [
  { id: "more_queries", label: "I need more queries than the top plan" },
  { id: "cost_concern", label: "The pricing doesn't fit my usage" },
  { id: "pay_as_you_go", label: "I want pay-as-you-go (no monthly cap)" },
  { id: "other", label: "Something else" },
];

const STATUS_STYLE: Record<CustomPlanStatus, string> = {
  pending: "bg-amber-500/10 text-amber-600",
  under_review: "bg-blue-500/10 text-blue-600",
  offer_made: "bg-violet-500/10 text-violet-600",
  accepted: "bg-emerald-500/10 text-emerald-600",
  rejected: "bg-rose-500/10 text-rose-600",
  closed: "bg-muted text-muted-foreground",
};

const STATUS_LABEL: Record<CustomPlanStatus, string> = {
  pending: "Pending", under_review: "Under review", offer_made: "Offer made",
  accepted: "Accepted", rejected: "Rejected", closed: "Closed",
};

export function CustomPlanSection() {
  const { token } = useAuth();
  const { toast } = useToast();
  const { balance, refresh } = useQueryBalance();

  const [requests, setRequests] = useState<CustomPlanRequest[]>([]);
  const [reqType, setReqType] = useState<CustomPlanRequest["request_type"]>("more_queries");
  const [message, setMessage] = useState("");
  const [qty, setQty] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [topupAmt, setTopupAmt] = useState("500");

  const headers = useCallback(
    () => ({ "Content-Type": "application/json", Authorization: `Bearer ${token}` }),
    [token],
  );

  const loadRequests = useCallback(async () => {
    if (!token) return;
    const d = await fetch("/api/custom-plans", { headers: { Authorization: `Bearer ${token}` } })
      .then((r) => (r.ok ? r.json() : null))
      .catch(() => null);
    if (d?.requests) setRequests(d.requests);
  }, [token]);

  useEffect(() => { loadRequests(); }, [loadRequests]);

  async function submitRequest() {
    if (message.trim().length < 10) {
      toast({ title: "Add a little detail", description: "Tell us what you need (at least 10 characters).", variant: "destructive" });
      return;
    }
    setSubmitting(true);
    try {
      const body: Record<string, unknown> = { request_type: reqType, message: message.trim() };
      if (reqType === "more_queries" && qty) body.requested_queries = parseInt(qty, 10);
      const res = await fetch("/api/custom-plans", { method: "POST", headers: headers(), body: JSON.stringify(body) });
      const data = await res.json();
      if (!res.ok) throw new Error(data?.detail?.detail || data?.detail || "Could not submit");
      toast({ title: "Request sent", description: "Our team will review it and get back to you." });
      setMessage(""); setQty("");
      await loadRequests();
    } catch (e) {
      toast({ title: "Error", description: (e as Error).message, variant: "destructive" });
    } finally {
      setSubmitting(false);
    }
  }

  async function acceptOffer(id: string) {
    setBusy(id);
    try {
      const res = await fetch(`/api/custom-plans/${id}/accept`, { method: "POST", headers: headers() });
      if (!res.ok) throw new Error("Could not accept");
      toast({ title: "Offer accepted" });
      await loadRequests();
    } catch (e) {
      toast({ title: "Error", description: (e as Error).message, variant: "destructive" });
    } finally {
      setBusy(null);
    }
  }

  async function addFunds() {
    const rupeeAmt = parseInt(topupAmt, 10);
    if (!rupeeAmt || rupeeAmt < 100) {
      toast({ title: "Minimum ₹100", description: "Enter ₹100 or more.", variant: "destructive" });
      return;
    }
    setBusy("payg");
    try {
      const res = await fetch("/api/billing/payg/topup", {
        method: "POST", headers: headers(), body: JSON.stringify({ amount_paise: rupeeAmt * 100 }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data?.detail?.detail || data?.detail || "Top-up unavailable");
      const result = await openRazorpayCheckout({
        key: data.key_id, name: "BotPlexus", description: `Pay-as-you-go wallet top-up (₹${rupeeAmt})`,
        order_id: data.order_id, amount: data.amount, currency: "INR", prefill: data.prefill, theme: { color: "#7c3aed" },
      });
      if (!result) return;
      const verify = await fetch("/api/billing/razorpay/verify", {
        method: "POST", headers: headers(),
        body: JSON.stringify({
          kind: "payg", razorpay_payment_id: result.razorpay_payment_id,
          razorpay_order_id: result.razorpay_order_id, razorpay_signature: result.razorpay_signature,
        }),
      });
      if (!verify.ok) throw new Error("Payment verification failed — if charged, your balance will update shortly.");
      toast({ title: "Wallet topped up", description: `₹${rupeeAmt} added to your pay-as-you-go balance.` });
      refresh();
    } catch (e) {
      toast({ title: "Top-up error", description: (e as Error).message, variant: "destructive" });
    } finally {
      setBusy(null);
    }
  }

  const isUnlimited = balance?.is_unlimited;
  const isPayg = balance?.payg_enabled;
  const rate = balance?.payg_rate_paise_per_query ?? 83;

  return (
    <div className="space-y-6">
      {/* Current custom status */}
      {(isUnlimited || isPayg || balance?.custom_plan) && (
        <div className="rounded-2xl border border-primary/30 bg-primary/5 p-5">
          <div className="flex items-center gap-2 text-sm font-semibold">
            <Sparkles className="w-4 h-4 text-primary" />
            {isUnlimited ? "Unlimited plan (custom)" : isPayg ? "Pay-as-you-go" : "Custom plan"}
          </div>
          {balance?.custom_note && <p className="text-xs text-muted-foreground mt-1">{balance.custom_note}</p>}
        </div>
      )}

      {/* PAYG wallet */}
      {isPayg && (
        <div className="rounded-2xl border border-border bg-card p-5">
          <div className="flex items-center gap-2 mb-4">
            <Wallet className="w-5 h-5 text-primary" />
            <h3 className="font-semibold">Pay-as-you-go wallet</h3>
          </div>
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-4 mb-4">
            <Stat label="Balance" value={rupees(balance?.payg_balance_paise)} />
            <Stat label="Rate" value={`₹${(rate / 100).toFixed(2)}/query`} />
            <Stat label="Queries used" value={(balance?.payg_queries_used ?? 0).toLocaleString("en-IN")} />
            <Stat label="Total charged" value={rupees(balance?.payg_charged_paise)} />
          </div>
          <div className="flex flex-wrap items-end gap-3">
            <div>
              <label className="text-xs text-muted-foreground">Add funds (₹)</label>
              <input
                type="number" min={100} step={100} value={topupAmt}
                onChange={(e) => setTopupAmt(e.target.value)}
                className="mt-1 w-32 bg-background border border-input rounded-lg px-3 h-9 text-sm"
              />
            </div>
            <Button className="rounded-xl h-9" disabled={busy === "payg"} onClick={addFunds}>
              {busy === "payg" ? <Loader2 className="w-4 h-4 animate-spin" /> : <><Plus className="w-4 h-4 mr-1" />Add funds</>}
            </Button>
            <p className="text-[11px] text-muted-foreground">~{Math.floor((parseInt(topupAmt, 10) || 0) * 100 / Math.max(1, rate)).toLocaleString("en-IN")} queries</p>
          </div>
        </div>
      )}

      {/* Need something different */}
      <div className="rounded-2xl border border-border bg-card p-6">
        <h3 className="text-lg font-semibold tracking-tight">Need something different?</h3>
        <p className="text-sm text-muted-foreground mt-1 mb-4">
          Need more queries than our top plan, a price that fits your usage, or pay-as-you-go with no cap? Tell us and our team will set up a custom plan for you.
        </p>
        <div className="space-y-3">
          <div className="grid sm:grid-cols-2 gap-3">
            <select
              value={reqType} onChange={(e) => setReqType(e.target.value as CustomPlanRequest["request_type"])}
              className="bg-background border border-input rounded-lg px-3 h-10 text-sm"
            >
              {REQUEST_TYPES.map((t) => <option key={t.id} value={t.id}>{t.label}</option>)}
            </select>
            {reqType === "more_queries" && (
              <input
                type="number" min={0} placeholder="Queries needed per month (e.g. 100000)"
                value={qty} onChange={(e) => setQty(e.target.value)}
                className="bg-background border border-input rounded-lg px-3 h-10 text-sm"
              />
            )}
          </div>
          <textarea
            value={message} onChange={(e) => setMessage(e.target.value.slice(0, 4000))}
            rows={3} placeholder="Tell us about your use case and what you need…"
            className="w-full bg-background border border-input rounded-lg px-3 py-2 text-sm resize-none"
          />
          <Button className="rounded-xl" disabled={submitting} onClick={submitRequest}>
            {submitting ? <Loader2 className="w-4 h-4 animate-spin" /> : <><Send className="w-4 h-4 mr-1.5" />Submit request</>}
          </Button>
        </div>

        {/* Ticket tracking */}
        {requests.length > 0 && (
          <div className="mt-6 space-y-3">
            <h4 className="text-sm font-semibold text-muted-foreground">Your requests</h4>
            {requests.map((r) => (
              <div key={r.id} className="rounded-xl border border-border/70 p-4">
                <div className="flex items-center justify-between gap-2 mb-1">
                  <span className="text-sm font-medium">
                    {REQUEST_TYPES.find((t) => t.id === r.request_type)?.label ?? r.request_type}
                  </span>
                  <span className={`text-xs font-medium px-2 py-0.5 rounded-full ${STATUS_STYLE[r.status]}`}>
                    {STATUS_LABEL[r.status]}
                  </span>
                </div>
                <p className="text-xs text-muted-foreground">{r.message}</p>
                {r.requested_queries != null && (
                  <p className="text-[11px] text-muted-foreground mt-1">Requested: {r.requested_queries.toLocaleString("en-IN")} queries</p>
                )}
                {r.admin_response && (
                  <div className="mt-2 rounded-lg bg-muted/50 p-3 text-xs">
                    <span className="font-semibold text-foreground">Our response: </span>
                    {r.admin_response}
                  </div>
                )}
                {r.status === "offer_made" && (
                  <Button size="sm" className="rounded-lg mt-3 h-8" disabled={busy === r.id} onClick={() => acceptOffer(r.id)}>
                    {busy === r.id ? <Loader2 className="w-4 h-4 animate-spin" /> : <><CheckCircle2 className="w-3.5 h-3.5 mr-1.5" />Accept offer</>}
                  </Button>
                )}
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <p className="text-[11px] text-muted-foreground">{label}</p>
      <p className="text-sm font-semibold tabular-nums">{value}</p>
    </div>
  );
}
