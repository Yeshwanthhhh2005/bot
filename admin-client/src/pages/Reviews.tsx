import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Star, Flag, Check, MessageSquare } from "lucide-react";
import { toast } from "sonner";
import { AdminLayout } from "@/components/layout/AdminLayout";
import { RequireRole } from "@/components/RequireRole";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Textarea } from "@/components/ui/textarea";
import { Label } from "@/components/ui/label";
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { MetricCard } from "@/components/MetricCard";
import { EmptyState } from "@/components/EmptyState";
import { listReviews, updateReview } from "@/lib/api";
import type { Review } from "@/lib/types";
import { fmtDate, formatNumber, timeAgo } from "@/lib/utils";

const STATUS_OPTS = ["all", "new", "reviewed", "resolved", "flagged"] as const;
const CAT_OPTS = ["all", "general", "bug", "feature_request", "ux", "performance"] as const;

export default function Reviews() {
  return (
    <RequireRole roles={["super_admin", "support_admin"]}>
      <ReviewsImpl />
    </RequireRole>
  );
}

function ReviewsImpl() {
  const qc = useQueryClient();
  const { data: reviews = [] } = useQuery({ queryKey: ["reviews"], queryFn: listReviews });
  const [rating, setRating] = useState<"all" | "1" | "2" | "3" | "4" | "5">("all");
  const [cat, setCat] = useState<(typeof CAT_OPTS)[number]>("all");
  const [status, setStatus] = useState<(typeof STATUS_OPTS)[number]>("all");
  const [q, setQ] = useState("");

  const filtered = useMemo(() => {
    return reviews.filter((r) => {
      if (rating !== "all" && r.rating !== parseInt(rating)) return false;
      if (cat !== "all" && r.category !== cat) return false;
      if (status !== "all" && r.status !== status) return false;
      if (q && !r.business_name.toLowerCase().includes(q.toLowerCase()) && !r.text.toLowerCase().includes(q.toLowerCase())) return false;
      return true;
    });
  }, [reviews, rating, cat, status, q]);

  const avg = reviews.length ? reviews.reduce((s, r) => s + r.rating, 0) / reviews.length : 0;
  const counts = { 1: 0, 2: 0, 3: 0, 4: 0, 5: 0 };
  reviews.forEach((r) => (counts[r.rating] += 1));
  const byCategory = reviews.reduce<Record<string, number>>((acc, r) => {
    acc[r.category] = (acc[r.category] ?? 0) + 1;
    return acc;
  }, {});

  const mut = useMutation({
    mutationFn: (input: { id: string; patch: Partial<Review> }) => updateReview(input.id, input.patch),
    onSuccess: () => {
      toast.success("Review updated");
      qc.invalidateQueries({ queryKey: ["reviews"] });
    },
  });

  return (
    <AdminLayout title="Reviews & Feedback" subtitle="User-submitted reviews and feedback across the platform">
      <section className="grid grid-cols-2 lg:grid-cols-4 gap-4 mb-4">
        <MetricCard label="Average rating" value={`${avg.toFixed(2)} / 5`} icon={<Star className="h-4 w-4" />} />
        <MetricCard label="Total reviews" value={formatNumber(reviews.length)} />
        <MetricCard label="5-star count" value={formatNumber(counts[5])} hint={`${reviews.length ? ((counts[5] / reviews.length) * 100).toFixed(0) : 0}% of total`} />
        <MetricCard label="Flagged" value={formatNumber(reviews.filter((r) => r.status === "flagged").length)} icon={<Flag className="h-4 w-4" />} />
      </section>

      <section className="grid grid-cols-1 lg:grid-cols-3 gap-4 mb-4">
        <Card className="lg:col-span-1">
          <CardHeader>
            <CardTitle>Rating distribution</CardTitle>
          </CardHeader>
          <CardContent className="space-y-2">
            {[5, 4, 3, 2, 1].map((n) => {
              const c = counts[n as 1 | 2 | 3 | 4 | 5];
              const max = Math.max(...Object.values(counts), 1);
              return (
                <div key={n} className="grid grid-cols-[40px_1fr_40px] items-center gap-2 text-xs">
                  <span className="font-medium">{n} ★</span>
                  <div className="h-2 rounded-full bg-muted overflow-hidden">
                    <div className="h-full bg-[hsl(var(--warning))]" style={{ width: `${(c / max) * 100}%` }} />
                  </div>
                  <span className="tabular-nums text-muted-foreground text-right">{c}</span>
                </div>
              );
            })}
          </CardContent>
        </Card>

        <Card className="lg:col-span-2">
          <CardHeader>
            <CardTitle>By category</CardTitle>
            <CardDescription>Breakdown across feedback types</CardDescription>
          </CardHeader>
          <CardContent>
            <div className="grid grid-cols-2 sm:grid-cols-3 gap-3 text-sm">
              {Object.entries(byCategory).map(([k, v]) => (
                <div key={k} className="rounded-md border border-border p-3">
                  <p className="text-xs uppercase tracking-wide text-muted-foreground">{k.replace("_", " ")}</p>
                  <p className="text-xl font-bold mt-0.5">{v}</p>
                </div>
              ))}
            </div>
          </CardContent>
        </Card>
      </section>

      <Card className="mb-4">
        <CardContent className="p-4 flex flex-wrap items-center gap-3">
          <Input
            placeholder="Search business or review text…"
            value={q}
            onChange={(e) => setQ(e.target.value)}
            className="flex-1 min-w-[220px]"
          />
          <Select value={rating} onValueChange={(v) => setRating(v as typeof rating)}>
            <SelectTrigger className="w-[120px]"><SelectValue /></SelectTrigger>
            <SelectContent>
              <SelectItem value="all">Any rating</SelectItem>
              {[5, 4, 3, 2, 1].map((n) => (
                <SelectItem key={n} value={String(n)}>{n} stars</SelectItem>
              ))}
            </SelectContent>
          </Select>
          <Select value={cat} onValueChange={(v) => setCat(v as typeof cat)}>
            <SelectTrigger className="w-[160px]"><SelectValue /></SelectTrigger>
            <SelectContent>
              {CAT_OPTS.map((o) => (
                <SelectItem key={o} value={o}>{o === "all" ? "All categories" : o.replace("_", " ")}</SelectItem>
              ))}
            </SelectContent>
          </Select>
          <Select value={status} onValueChange={(v) => setStatus(v as typeof status)}>
            <SelectTrigger className="w-[140px]"><SelectValue /></SelectTrigger>
            <SelectContent>
              {STATUS_OPTS.map((o) => (
                <SelectItem key={o} value={o}>{o === "all" ? "Any status" : o}</SelectItem>
              ))}
            </SelectContent>
          </Select>
        </CardContent>
      </Card>

      <div className="space-y-3">
        {filtered.length === 0 && <Card><CardContent><EmptyState title="No reviews match those filters" /></CardContent></Card>}
        {filtered.map((r) => (
          <ReviewCard key={r.id} review={r} onUpdate={(patch) => mut.mutate({ id: r.id, patch })} />
        ))}
      </div>
    </AdminLayout>
  );
}

function ReviewCard({ review, onUpdate }: { review: Review; onUpdate: (patch: Partial<Review>) => void }) {
  const [noteOpen, setNoteOpen] = useState(false);
  const [note, setNote] = useState(review.admin_note ?? "");

  return (
    <Card>
      <CardContent className="p-4">
        <div className="flex items-start justify-between gap-4">
          <div className="min-w-0">
            <div className="flex items-center gap-2 flex-wrap">
              <span className="font-medium">{review.business_name}</span>
              <span className="text-[hsl(var(--warning))]">{"★".repeat(review.rating)}<span className="text-muted-foreground/50">{"★".repeat(5 - review.rating)}</span></span>
              <Badge variant="outline">{review.category.replace("_", " ")}</Badge>
              <Badge
                variant={
                  review.status === "new"
                    ? "secondary"
                    : review.status === "flagged"
                    ? "destructive"
                    : review.status === "resolved"
                    ? "success"
                    : "outline"
                }
              >
                {review.status}
              </Badge>
            </div>
            <p className="mt-2 text-sm">{review.text}</p>
            {review.admin_note && (
              <div className="mt-3 rounded-md border border-dashed border-border bg-muted/40 p-2">
                <p className="text-[10px] uppercase tracking-wider text-muted-foreground font-semibold mb-1">Internal note</p>
                <p className="text-xs">{review.admin_note}</p>
              </div>
            )}
            <p className="mt-2 text-xs text-muted-foreground">
              {fmtDate(review.created_at, true)} · {timeAgo(review.created_at)}
            </p>
          </div>

          <div className="shrink-0 flex flex-col gap-1.5">
            {review.status !== "reviewed" && (
              <Button variant="outline" size="sm" onClick={() => onUpdate({ status: "reviewed" })}>
                <Check className="h-4 w-4" />
                Mark reviewed
              </Button>
            )}
            {review.status !== "resolved" && (
              <Button variant="outline" size="sm" onClick={() => onUpdate({ status: "resolved" })}>
                <Check className="h-4 w-4" />
                Resolve
              </Button>
            )}
            {review.status !== "flagged" && (
              <Button variant="outline" size="sm" onClick={() => onUpdate({ status: "flagged" })}>
                <Flag className="h-4 w-4" />
                Flag
              </Button>
            )}
            <Button variant="ghost" size="sm" onClick={() => setNoteOpen(true)}>
              <MessageSquare className="h-4 w-4" />
              Note
            </Button>
          </div>
        </div>
      </CardContent>

      <Dialog open={noteOpen} onOpenChange={setNoteOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Internal note</DialogTitle>
          </DialogHeader>
          <div className="space-y-2">
            <Label>Note (not visible to user)</Label>
            <Textarea value={note} onChange={(e) => setNote(e.target.value)} rows={4} />
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setNoteOpen(false)}>Cancel</Button>
            <Button
              onClick={() => {
                onUpdate({ admin_note: note });
                setNoteOpen(false);
              }}
            >
              Save note
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </Card>
  );
}
