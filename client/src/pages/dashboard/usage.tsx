import { useEffect, useState } from "react";
import { motion } from "framer-motion";
import { Link } from "wouter";
import {
  BarChart2, Zap, FileText, FolderOpen, Key,
  CheckCircle2, XCircle, ArrowUpRight, Loader2,
  CreditCard, Clock, AlertTriangle,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { useAuth } from "@/hooks/useAuth";
import { useToast } from "@/hooks/use-toast";
import { formatQueryLimit, formatDocLimit, formatProjectLimit, supportLabel } from "@/lib/plans";

interface UsageMetric {
  used: number;
  limit: number;
  percent: number;
}

interface UsageData {
  plan: string;
  plan_name: string;
  status: string;
  current_period_end: string | null;
  region: string;
  currency: string;
  usage: {
    queries: UsageMetric;
    documents: UsageMetric;
    projects: UsageMetric;
    api_keys: UsageMetric;
  };
  features: {
    streaming: boolean;
    handoff: boolean;
    export: boolean;
    remove_branding: boolean;
    url_scraping: boolean;
    max_file_size_mb: number;
    max_scrape_pages: number;
    rate_limit_per_min: number;
    themes: string;
    support: string;
  };
}

function ProgressBar({ percent, label }: { percent: number; label: string }) {
  const color =
    percent >= 90
      ? "bg-red-500"
      : percent >= 70
      ? "bg-amber-500"
      : "bg-emerald-500";
  return (
    <div className="w-full bg-muted rounded-full h-1.5 overflow-hidden" aria-label={label}>
      <div
        className={`h-full rounded-full transition-all duration-500 ${color}`}
        style={{ width: `${Math.min(percent, 100)}%` }}
      />
    </div>
  );
}

function StatusBadge({ status }: { status: string }) {
  const map: Record<string, { label: string; cls: string }> = {
    active:    { label: "Active",     cls: "bg-emerald-500/10 text-emerald-600 border-emerald-500/20" },
    past_due:  { label: "Past Due",   cls: "bg-amber-500/10  text-amber-600  border-amber-500/20"  },
    canceling: { label: "Canceling",  cls: "bg-orange-500/10 text-orange-600 border-orange-500/20" },
    canceled:  { label: "Canceled",   cls: "bg-red-500/10    text-red-600    border-red-500/20"    },
    unpaid:    { label: "Unpaid",     cls: "bg-red-500/10    text-red-600    border-red-500/20"    },
  };
  const { label, cls } = map[status] ?? { label: status, cls: "bg-muted text-muted-foreground border-border" };
  return (
    <span className={`inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-medium border ${cls}`}>
      {label}
    </span>
  );
}

function UsageCard({
  icon: Icon,
  label,
  used,
  limit,
  percent,
  formatLimit,
}: {
  icon: React.ElementType;
  label: string;
  used: number;
  limit: number;
  percent: number;
  formatLimit: (n: number) => string;
}) {
  const isUnlimited = limit >= 999999;
  const textColor =
    percent >= 90
      ? "text-red-600"
      : percent >= 70
      ? "text-amber-600"
      : "text-foreground";

  return (
    <div className="rounded-2xl border border-border bg-card p-5 space-y-3">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2 text-sm font-medium text-muted-foreground">
          <Icon className="w-4 h-4" />
          {label}
        </div>
        {!isUnlimited && percent >= 80 && (
          <AlertTriangle className="w-4 h-4 text-amber-500" />
        )}
      </div>
      <div className="flex items-end justify-between">
        <span className={`text-2xl font-semibold tabular-nums ${textColor}`}>
          {used.toLocaleString()}
        </span>
        <span className="text-xs text-muted-foreground">
          / {isUnlimited ? "Unlimited" : formatLimit(limit)}
        </span>
      </div>
      {!isUnlimited ? (
        <ProgressBar percent={percent} label={label} />
      ) : (
        <div className="w-full bg-muted rounded-full h-1.5">
          <div className="h-full w-full rounded-full bg-emerald-500/30" />
        </div>
      )}
      {!isUnlimited && (
        <p className="text-xs text-muted-foreground">
          {isUnlimited ? "Unlimited" : `${percent.toFixed(0)}% used`}
        </p>
      )}
    </div>
  );
}

function FeatureRow({ label, value }: { label: string; value: React.ReactNode }) {
  return (
    <div className="flex items-center justify-between py-2.5 border-b border-border last:border-0">
      <span className="text-sm text-muted-foreground">{label}</span>
      <span className="text-sm font-medium text-right">{value}</span>
    </div>
  );
}

function BoolFeature({ enabled }: { enabled: boolean }) {
  return enabled ? (
    <span className="flex items-center gap-1 text-emerald-600">
      <CheckCircle2 className="w-4 h-4" /> Included
    </span>
  ) : (
    <span className="flex items-center gap-1 text-muted-foreground">
      <XCircle className="w-4 h-4" /> Not included
    </span>
  );
}

export default function Usage() {
  const { token } = useAuth();
  const { toast } = useToast();
  const [data, setData] = useState<UsageData | null>(null);
  const [loading, setLoading] = useState(true);
  const [portalLoading, setPortalLoading] = useState(false);

  useEffect(() => {
    if (!token) return;
    fetch("/api/billing/usage", {
      headers: { Authorization: `Bearer ${token}` },
    })
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => { if (d) setData(d); })
      .catch(() => {})
      .finally(() => setLoading(false));
  }, [token]);

  async function handlePortal() {
    if (!token) return;
    setPortalLoading(true);
    try {
      const res = await fetch(
        `/api/billing/portal?return_url=${encodeURIComponent(window.location.href)}`,
        { method: "POST", headers: { Authorization: `Bearer ${token}` } }
      );
      const d = await res.json();
      if (res.ok && d.url) {
        window.location.href = d.url;
      } else {
        toast({ title: "Error", description: d.detail || "Failed to open portal", variant: "destructive" });
      }
    } catch {
      toast({ title: "Error", description: "Something went wrong", variant: "destructive" });
    } finally {
      setPortalLoading(false);
    }
  }

  const isPaid = data && data.plan !== "free";
  const billingDate = data?.current_period_end
    ? new Date(data.current_period_end).toLocaleDateString(undefined, {
        year: "numeric", month: "long", day: "numeric",
      })
    : null;

  return (
    <motion.div
      initial={{ opacity: 0, y: 10 }}
      animate={{ opacity: 1, y: 0 }}
      className="space-y-8 max-w-4xl"
    >
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div className="flex items-center gap-3">
          <div className="w-10 h-10 rounded-xl bg-muted border border-border flex items-center justify-center">
            <BarChart2 className="w-5 h-5 text-muted-foreground" />
          </div>
          <div>
            <h1 className="text-3xl font-semibold tracking-tight">Usage</h1>
            <p className="text-muted-foreground mt-1 text-sm">
              Your current plan consumption and feature limits.
            </p>
          </div>
        </div>
        <div className="flex items-center gap-2 self-start sm:self-auto">
          {isPaid && (
            <Button
              variant="outline"
              size="sm"
              className="rounded-full border-border"
              disabled={portalLoading}
              onClick={handlePortal}
            >
              {portalLoading ? (
                <Loader2 className="w-4 h-4 animate-spin mr-1.5" />
              ) : (
                <CreditCard className="w-4 h-4 mr-1.5" />
              )}
              Manage Billing
            </Button>
          )}
          <Link href="/app/pricing">
            <Button size="sm" className="rounded-full gap-1.5">
              {isPaid ? "Change Plan" : "Upgrade Plan"}
              <ArrowUpRight className="w-4 h-4" />
            </Button>
          </Link>
        </div>
      </div>

      {loading ? (
        <div className="flex justify-center py-20">
          <Loader2 className="w-8 h-8 animate-spin text-muted-foreground" />
        </div>
      ) : !data ? (
        <p className="text-muted-foreground text-sm">Failed to load usage data.</p>
      ) : (
        <>
          {/* Plan info bar */}
          <div className="rounded-2xl border border-border bg-card px-5 py-4 flex flex-wrap items-center gap-4">
            <div className="flex items-center gap-3 flex-1 min-w-0">
              <div className="w-9 h-9 rounded-xl bg-primary/10 border border-primary/20 flex items-center justify-center shrink-0">
                <Zap className="w-4 h-4 text-primary" />
              </div>
              <div className="min-w-0">
                <p className="text-sm font-semibold truncate">{data.plan_name} Plan</p>
                <p className="text-xs text-muted-foreground truncate">
                  {data.region === "in" ? "INR billing" : "USD billing"}
                </p>
              </div>
            </div>
            <StatusBadge status={data.status} />
            {billingDate && (
              <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
                <Clock className="w-3.5 h-3.5 shrink-0" />
                {data.status === "canceling"
                  ? `Access until ${billingDate}`
                  : `Renews ${billingDate}`}
              </div>
            )}
          </div>

          {/* Past due warning */}
          {data.status === "past_due" && (
            <div className="rounded-xl border border-amber-500/30 bg-amber-500/5 px-4 py-3 flex items-start gap-3">
              <AlertTriangle className="w-4 h-4 text-amber-600 shrink-0 mt-0.5" />
              <p className="text-sm text-amber-700">
                Your payment is past due. Please update your payment method to avoid service interruption.
              </p>
            </div>
          )}

          {/* Usage cards */}
          <div>
            <h2 className="text-sm font-semibold text-muted-foreground uppercase tracking-wider mb-4">
              This Month's Usage
            </h2>
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
              <UsageCard
                icon={BarChart2}
                label="Queries"
                used={data.usage.queries.used}
                limit={data.usage.queries.limit}
                percent={data.usage.queries.percent}
                formatLimit={formatQueryLimit}
              />
              <UsageCard
                icon={FileText}
                label="Documents"
                used={data.usage.documents.used}
                limit={data.usage.documents.limit}
                percent={data.usage.documents.percent}
                formatLimit={formatDocLimit}
              />
              <UsageCard
                icon={FolderOpen}
                label="Projects"
                used={data.usage.projects.used}
                limit={data.usage.projects.limit}
                percent={data.usage.projects.percent}
                formatLimit={formatProjectLimit}
              />
              <UsageCard
                icon={Key}
                label="API Keys"
                used={data.usage.api_keys.used}
                limit={data.usage.api_keys.limit}
                percent={data.usage.api_keys.percent}
                formatLimit={(n) => (n >= 9999 ? "Unlimited" : String(n))}
              />
            </div>
          </div>

          {/* Plan features */}
          <div>
            <h2 className="text-sm font-semibold text-muted-foreground uppercase tracking-wider mb-4">
              Plan Features & Limits
            </h2>
            <div className="rounded-2xl border border-border bg-card px-5 divide-y divide-border">
              <FeatureRow label="Max file size" value={`${data.features.max_file_size_mb} MB`} />
              <FeatureRow label="Rate limit" value={`${data.features.rate_limit_per_min} requests/min`} />
              <FeatureRow label="Streaming responses" value={<BoolFeature enabled={data.features.streaming} />} />
              <FeatureRow label="Human handoff" value={<BoolFeature enabled={data.features.handoff} />} />
              <FeatureRow label="Analytics export" value={<BoolFeature enabled={data.features.export} />} />
              <FeatureRow label="Remove branding" value={<BoolFeature enabled={data.features.remove_branding} />} />
              <FeatureRow
                label="URL scraping"
                value={
                  data.features.url_scraping ? (
                    <span className="flex items-center gap-1 text-emerald-600">
                      <CheckCircle2 className="w-4 h-4" />
                      {data.features.max_scrape_pages >= 99999
                        ? "Unlimited pages"
                        : `${data.features.max_scrape_pages} pages`}
                    </span>
                  ) : (
                    <BoolFeature enabled={false} />
                  )
                }
              />
              <FeatureRow
                label="Themes"
                value={
                  data.features.themes === "all_custom"
                    ? "All + Custom"
                    : data.features.themes === "all"
                    ? "All themes"
                    : "Limited themes"
                }
              />
              <FeatureRow
                label="Support"
                value={supportLabel(data.features.support) || "Community"}
              />
            </div>
          </div>

          {/* Upgrade CTA for free users */}
          {!isPaid && (
            <div className="rounded-2xl border border-primary/20 bg-primary/5 p-6 flex flex-col sm:flex-row sm:items-center gap-4">
              <div className="flex-1">
                <p className="font-semibold text-sm">Unlock more with a paid plan</p>
                <p className="text-xs text-muted-foreground mt-1">
                  Get more queries, documents, projects, and advanced features like streaming, handoff, and analytics export.
                </p>
              </div>
              <Link href="/app/pricing">
                <Button size="sm" className="rounded-full shrink-0 gap-1.5 w-full sm:w-auto">
                  See Plans <ArrowUpRight className="w-4 h-4" />
                </Button>
              </Link>
            </div>
          )}
        </>
      )}
    </motion.div>
  );
}
