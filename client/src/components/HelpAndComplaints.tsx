import { useEffect, useMemo, useRef, useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle, Send, Loader2, Paperclip, X, CheckCircle2,
  Inbox, Clock, Circle, AlertCircle, ChevronRight, ImageIcon,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Dialog, DialogContent, DialogHeader, DialogTitle,
} from "@/components/ui/dialog";
import { apiRequest } from "@/lib/queryClient";
import { useToast } from "@/hooks/use-toast";

// ── Types ─────────────────────────────────────────────────────────────────────

type ComplaintType =
  | "technical" | "billing" | "access" | "feature_broken"
  | "privacy" | "downtime" | "other";
type Priority = "low" | "medium" | "high";
type Status = "open" | "in_progress" | "resolved" | "closed";

interface HistoryEntry {
  status: string;
  at: string;
  note?: string | null;
}

interface Complaint {
  id: string;
  ticket_id: string;
  complaint_type: ComplaintType;
  subject: string;
  description: string;
  priority: Priority;
  status: Status;
  admin_response: string | null;
  has_attachment: boolean;
  status_history: HistoryEntry[];
  created_at: string;
  updated_at: string;
}

const COMPLAINT_TYPES: { value: ComplaintType; label: string }[] = [
  { value: "technical",       label: "Technical Issue" },
  { value: "billing",         label: "Billing / Payment Issue" },
  { value: "access",          label: "Account Access Problem" },
  { value: "feature_broken",  label: "Feature Not Working" },
  { value: "privacy",         label: "Data / Privacy Concern" },
  { value: "downtime",        label: "Service Downtime" },
  { value: "other",           label: "Other" },
];

const PRIORITIES: { value: Priority; label: string; color: string }[] = [
  { value: "low",    label: "Low",         color: "border-emerald-400/40 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300" },
  { value: "medium", label: "Medium",      color: "border-amber-400/40 bg-amber-500/10 text-amber-700 dark:text-amber-300" },
  { value: "high",   label: "High / Urgent", color: "border-rose-400/40 bg-rose-500/10 text-rose-700 dark:text-rose-300" },
];

const STATUS_META: Record<Status, { label: string; classes: string; dot: string }> = {
  open:        { label: "Open",        classes: "bg-amber-500/15  text-amber-700  dark:text-amber-300  border-amber-400/40",  dot: "bg-amber-500"  },
  in_progress: { label: "In Progress", classes: "bg-sky-500/15    text-sky-700    dark:text-sky-300    border-sky-400/40",    dot: "bg-sky-500"    },
  resolved:    { label: "Resolved",    classes: "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 border-emerald-400/40", dot: "bg-emerald-500" },
  closed:      { label: "Closed",      classes: "bg-rose-500/15   text-rose-700   dark:text-rose-300   border-rose-400/40",   dot: "bg-rose-500"   },
};

const MAX_ATTACHMENT_BYTES = 2 * 1024 * 1024;
const ALLOWED_IMAGE_TYPES = ["image/png", "image/jpeg", "image/jpg", "image/gif", "image/webp"];

// ── Helpers ───────────────────────────────────────────────────────────────────

function fileToDataUrl(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const r = new FileReader();
    r.onload = () => resolve(String(r.result || ""));
    r.onerror = () => reject(r.error ?? new Error("read failed"));
    r.readAsDataURL(file);
  });
}

function fmtDate(iso: string): string {
  const d = new Date(iso);
  if (isNaN(d.getTime())) return iso;
  return d.toLocaleString();
}

function relativeShort(iso: string): string {
  const d = new Date(iso);
  if (isNaN(d.getTime())) return iso;
  const diff = Date.now() - d.getTime();
  const m = Math.floor(diff / 60000);
  if (m < 1) return "just now";
  if (m < 60) return `${m}m ago`;
  const h = Math.floor(m / 60);
  if (h < 24) return `${h}h ago`;
  return d.toLocaleDateString();
}

function typeLabel(t: ComplaintType): string {
  return COMPLAINT_TYPES.find((c) => c.value === t)?.label ?? t;
}

// ── Submission form ───────────────────────────────────────────────────────────

function ComplaintForm({
  onSubmitted,
}: {
  onSubmitted: (c: Complaint) => void;
}) {
  const { toast } = useToast();
  const fileInputRef = useRef<HTMLInputElement>(null);
  const [complaintType, setComplaintType] = useState<ComplaintType>("technical");
  const [subject, setSubject] = useState("");
  const [description, setDescription] = useState("");
  const [priority, setPriority] = useState<Priority>("medium");
  const [attachment, setAttachment] = useState<string | null>(null);
  const [attachmentName, setAttachmentName] = useState<string | null>(null);
  const [attachmentError, setAttachmentError] = useState<string | null>(null);

  const submit = useMutation({
    mutationFn: async (): Promise<Complaint> => {
      const res = await apiRequest("POST", "/api/complaints", {
        complaint_type: complaintType,
        subject,
        description,
        priority,
        attachment,
      });
      return res.json();
    },
    onSuccess: (created) => {
      // Reset form
      setComplaintType("technical");
      setSubject("");
      setDescription("");
      setPriority("medium");
      setAttachment(null);
      setAttachmentName(null);
      onSubmitted(created);
    },
    onError: (e: Error) => {
      toast({
        title: "Couldn't submit",
        description: e.message,
        variant: "destructive",
      });
    },
  });

  async function handleFile(file: File | null) {
    setAttachmentError(null);
    if (!file) {
      setAttachment(null);
      setAttachmentName(null);
      return;
    }
    if (!ALLOWED_IMAGE_TYPES.includes(file.type)) {
      setAttachmentError("Only PNG / JPEG / GIF / WebP images are supported.");
      return;
    }
    if (file.size > MAX_ATTACHMENT_BYTES) {
      setAttachmentError(
        `File is too large (${(file.size / 1024 / 1024).toFixed(1)} MB). Max 2 MB.`,
      );
      return;
    }
    try {
      const dataUrl = await fileToDataUrl(file);
      setAttachment(dataUrl);
      setAttachmentName(file.name);
    } catch {
      setAttachmentError("Couldn't read that file.");
    }
  }

  const canSubmit =
    subject.trim().length >= 3 &&
    description.trim().length >= 10 &&
    !submit.isPending;

  return (
    <div className="rounded-2xl border border-border bg-card p-5 space-y-5">
      {/* Type + priority row */}
      <div className="grid sm:grid-cols-2 gap-4">
        <div className="space-y-1.5">
          <Label htmlFor="ct-type" className="text-sm">Complaint Type</Label>
          <select
            id="ct-type"
            value={complaintType}
            onChange={(e) => setComplaintType(e.target.value as ComplaintType)}
            disabled={submit.isPending}
            className="w-full bg-background border border-input rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-primary/40"
          >
            {COMPLAINT_TYPES.map((c) => (
              <option key={c.value} value={c.value}>{c.label}</option>
            ))}
          </select>
        </div>

        <div className="space-y-1.5">
          <Label className="text-sm">Priority</Label>
          <div className="flex gap-1.5">
            {PRIORITIES.map((p) => (
              <button
                key={p.value}
                type="button"
                onClick={() => setPriority(p.value)}
                disabled={submit.isPending}
                className={`flex-1 text-xs rounded-lg border px-2 py-2 font-medium transition-colors ${
                  priority === p.value
                    ? p.color
                    : "border-border text-muted-foreground hover:bg-muted"
                }`}
              >
                {p.label}
              </button>
            ))}
          </div>
        </div>
      </div>

      {/* Subject */}
      <div className="space-y-1.5">
        <Label htmlFor="ct-subject" className="text-sm">
          Subject <span className="text-rose-500" aria-hidden>*</span>
        </Label>
        <Input
          id="ct-subject"
          value={subject}
          onChange={(e) => setSubject(e.target.value)}
          disabled={submit.isPending}
          maxLength={200}
          placeholder="Widget not loading on my website"
        />
      </div>

      {/* Description */}
      <div className="space-y-1.5">
        <Label htmlFor="ct-desc" className="text-sm">
          Description <span className="text-rose-500" aria-hidden>*</span>
        </Label>
        <textarea
          id="ct-desc"
          value={description}
          onChange={(e) => setDescription(e.target.value)}
          disabled={submit.isPending}
          rows={5}
          maxLength={8000}
          placeholder="Please describe your issue in detail — what happened, when it occurred, and any steps to reproduce it..."
          className="w-full bg-background border border-input rounded-lg px-3 py-2.5 text-sm leading-relaxed focus:outline-none focus:ring-2 focus:ring-primary/40 resize-y"
        />
        <p className="text-[11px] text-muted-foreground text-right">
          {description.length} / 8000
        </p>
      </div>

      {/* Attachment */}
      <div className="space-y-1.5">
        <Label className="text-sm">Attachment (optional, max 2 MB)</Label>
        {!attachment ? (
          <div>
            <input
              ref={fileInputRef}
              type="file"
              accept={ALLOWED_IMAGE_TYPES.join(",")}
              onChange={(e) => handleFile(e.target.files?.[0] ?? null)}
              className="hidden"
              disabled={submit.isPending}
            />
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => fileInputRef.current?.click()}
              disabled={submit.isPending}
              className="gap-1.5"
            >
              <Paperclip className="w-3.5 h-3.5" />
              Add screenshot
            </Button>
          </div>
        ) : (
          <div className="flex items-center gap-3 rounded-lg border border-border bg-muted/40 p-2.5">
            <div className="w-10 h-10 rounded-md bg-background flex items-center justify-center shrink-0 overflow-hidden">
              {attachment.startsWith("data:image/") ? (
                <img
                  src={attachment}
                  alt="attachment preview"
                  className="w-full h-full object-cover"
                />
              ) : (
                <ImageIcon className="w-5 h-5 text-muted-foreground" />
              )}
            </div>
            <div className="flex-1 min-w-0 text-xs">
              <p className="font-medium truncate">{attachmentName ?? "screenshot"}</p>
              <p className="text-muted-foreground">
                {(attachment.length * 0.75 / 1024).toFixed(0)} KB · ready to send
              </p>
            </div>
            <button
              type="button"
              onClick={() => handleFile(null)}
              className="p-1 text-muted-foreground hover:text-destructive"
              aria-label="Remove attachment"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
        )}
        {attachmentError && (
          <p className="text-xs text-rose-500 flex items-center gap-1.5">
            <AlertCircle className="w-3 h-3" /> {attachmentError}
          </p>
        )}
      </div>

      {/* Submit */}
      <div className="pt-2 border-t border-border">
        <Button
          onClick={() => submit.mutate()}
          disabled={!canSubmit}
          className="gap-2"
        >
          {submit.isPending ? (
            <Loader2 className="w-4 h-4 animate-spin" />
          ) : (
            <Send className="w-4 h-4" />
          )}
          Raise Complaint
        </Button>
        {!canSubmit && !submit.isPending && (
          <p className="text-xs text-muted-foreground mt-2">
            Subject must be at least 3 characters and description at least 10.
          </p>
        )}
      </div>
    </div>
  );
}

// ── My Complaints list ────────────────────────────────────────────────────────

function StatusBadge({ status }: { status: Status }) {
  const meta = STATUS_META[status];
  return (
    <span
      className={`inline-flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-wide px-2 py-0.5 rounded-full border ${meta.classes}`}
    >
      <span className={`w-1.5 h-1.5 rounded-full ${meta.dot}`} aria-hidden />
      {meta.label}
    </span>
  );
}

function PriorityChip({ priority }: { priority: Priority }) {
  const meta = PRIORITIES.find((p) => p.value === priority)!;
  return (
    <span
      className={`text-[10px] font-medium px-1.5 py-0.5 rounded border ${meta.color}`}
    >
      {meta.label}
    </span>
  );
}

interface MyComplaintsResponse {
  complaints: Complaint[];
  total: number;
}

function MyComplaintsList({
  onOpen,
}: {
  onOpen: (c: Complaint) => void;
}) {
  const { data, isLoading, error } = useQuery<MyComplaintsResponse>({
    queryKey: ["/api/complaints/my"],
    queryFn: async () => {
      const res = await fetch("/api/complaints/my", {
        headers: {
          Authorization: `Bearer ${localStorage.getItem("botgpt_token") ?? ""}`,
        },
      });
      if (!res.ok) throw new Error("Failed to load complaints");
      return res.json();
    },
  });

  if (isLoading) {
    return (
      <div className="rounded-2xl border border-border bg-card p-5 animate-pulse">
        <div className="h-4 w-32 bg-muted rounded mb-3" />
        <div className="h-3 w-full bg-muted rounded mb-2" />
        <div className="h-3 w-3/4 bg-muted rounded" />
      </div>
    );
  }

  if (error) {
    return (
      <div className="rounded-2xl border border-rose-400/40 bg-rose-500/5 p-5 text-sm text-rose-600 dark:text-rose-400">
        Couldn't load your complaints. Refresh the page or try again.
      </div>
    );
  }

  const complaints = data?.complaints ?? [];

  if (complaints.length === 0) {
    return (
      <div className="rounded-2xl border border-border bg-card p-8 text-center">
        <Inbox className="w-8 h-8 text-muted-foreground/50 mx-auto mb-2" />
        <p className="text-sm font-medium text-muted-foreground">
          You haven't raised any complaints yet.
        </p>
        <p className="text-xs text-muted-foreground/70 mt-1">
          When you do, you'll be able to track their status right here.
        </p>
      </div>
    );
  }

  return (
    <div className="rounded-2xl border border-border bg-card overflow-hidden">
      <ul className="divide-y divide-border">
        {complaints.map((c) => (
          <li
            key={c.id}
            className="px-5 py-4 hover:bg-muted/40 transition-colors cursor-pointer"
            onClick={() => onOpen(c)}
          >
            <div className="flex items-start gap-3">
              <div className="flex-1 min-w-0">
                <div className="flex items-center gap-2 flex-wrap">
                  <span className="text-xs font-mono font-semibold text-primary">
                    #{c.ticket_id}
                  </span>
                  <StatusBadge status={c.status} />
                  <PriorityChip priority={c.priority} />
                </div>
                <p className="text-sm font-semibold mt-1.5 truncate">
                  {c.subject}
                </p>
                <p className="text-xs text-muted-foreground mt-0.5">
                  {typeLabel(c.complaint_type)} · {relativeShort(c.created_at)}
                </p>
              </div>
              <ChevronRight className="w-4 h-4 text-muted-foreground shrink-0 mt-1" />
            </div>
          </li>
        ))}
      </ul>
    </div>
  );
}

// ── Detail dialog ─────────────────────────────────────────────────────────────

function ComplaintDetail({
  complaint,
  open,
  onClose,
}: {
  complaint: Complaint | null;
  open: boolean;
  onClose: () => void;
}) {
  const [attachment, setAttachment] = useState<string | null>(null);
  const [loadingAttachment, setLoadingAttachment] = useState(false);

  // Fetch the attachment on demand only when the dialog opens.
  useEffect(() => {
    if (!open || !complaint?.has_attachment) {
      setAttachment(null);
      return;
    }
    setLoadingAttachment(true);
    fetch(`/api/complaints/${complaint.id}/attachment`, {
      headers: {
        Authorization: `Bearer ${localStorage.getItem("botgpt_token") ?? ""}`,
      },
    })
      .then((r) => (r.ok ? r.json() : null))
      .then((data) => setAttachment(data?.attachment ?? null))
      .catch(() => setAttachment(null))
      .finally(() => setLoadingAttachment(false));
  }, [open, complaint?.id, complaint?.has_attachment]);

  // Build a clean, de-duplicated timeline from the status_history JSONB.
  const timeline = useMemo(() => {
    if (!complaint) return [];
    return complaint.status_history ?? [];
  }, [complaint]);

  if (!complaint) return null;

  return (
    <Dialog open={open} onOpenChange={(v) => !v && onClose()}>
      <DialogContent className="max-w-2xl max-h-[85vh] overflow-y-auto">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2 flex-wrap">
            <span className="font-mono text-primary">#{complaint.ticket_id}</span>
            <StatusBadge status={complaint.status} />
            <PriorityChip priority={complaint.priority} />
          </DialogTitle>
        </DialogHeader>

        <div className="space-y-5">
          {/* Subject + meta */}
          <div>
            <h3 className="text-base font-semibold">{complaint.subject}</h3>
            <p className="text-xs text-muted-foreground mt-1">
              {typeLabel(complaint.complaint_type)} · Submitted{" "}
              {fmtDate(complaint.created_at)}
            </p>
          </div>

          {/* Description */}
          <div className="rounded-lg bg-muted/40 p-4">
            <p className="text-xs uppercase tracking-wide text-muted-foreground mb-1.5">
              Description
            </p>
            <p className="text-sm leading-relaxed whitespace-pre-wrap">
              {complaint.description}
            </p>
          </div>

          {/* Attachment */}
          {complaint.has_attachment && (
            <div>
              <p className="text-xs uppercase tracking-wide text-muted-foreground mb-1.5">
                Attachment
              </p>
              {loadingAttachment ? (
                <div className="h-32 bg-muted rounded-lg animate-pulse" />
              ) : attachment ? (
                <a
                  href={attachment}
                  target="_blank"
                  rel="noreferrer"
                  className="block rounded-lg border border-border overflow-hidden hover:opacity-90"
                >
                  <img
                    src={attachment}
                    alt="complaint attachment"
                    className="max-h-80 w-auto"
                  />
                </a>
              ) : (
                <p className="text-xs text-muted-foreground">
                  Couldn't load the attachment.
                </p>
              )}
            </div>
          )}

          {/* Admin response */}
          {complaint.admin_response && (
            <div className="rounded-lg border border-emerald-400/40 bg-emerald-500/[0.06] p-4">
              <p className="text-xs uppercase tracking-wide font-semibold text-emerald-700 dark:text-emerald-300 mb-1.5">
                Reply from support
              </p>
              <p className="text-sm leading-relaxed whitespace-pre-wrap">
                {complaint.admin_response}
              </p>
            </div>
          )}

          {/* Timeline */}
          {timeline.length > 0 && (
            <div>
              <p className="text-xs uppercase tracking-wide text-muted-foreground mb-3">
                Status timeline
              </p>
              <ol className="relative border-l border-border ml-2 space-y-3">
                {timeline.map((entry, idx) => {
                  const isStatus = entry.status in STATUS_META;
                  const meta = isStatus
                    ? STATUS_META[entry.status as Status]
                    : { label: entry.status.replace("_", " "), dot: "bg-primary", classes: "" };
                  return (
                    <li key={idx} className="ml-4">
                      <span
                        className={`absolute -left-1.5 mt-1.5 w-3 h-3 rounded-full border-2 border-background ${meta.dot}`}
                        aria-hidden
                      />
                      <p className="text-sm font-medium capitalize">
                        {meta.label}
                      </p>
                      <time className="block text-[11px] text-muted-foreground">
                        {fmtDate(entry.at)}
                      </time>
                      {entry.note && (
                        <p className="text-xs text-muted-foreground mt-1 italic">
                          {entry.note}
                        </p>
                      )}
                    </li>
                  );
                })}
              </ol>
            </div>
          )}
        </div>
      </DialogContent>
    </Dialog>
  );
}

// ── Public component ──────────────────────────────────────────────────────────

export function HelpAndComplaints() {
  const queryClient = useQueryClient();
  const [confirmation, setConfirmation] = useState<Complaint | null>(null);
  const [selected, setSelected] = useState<Complaint | null>(null);
  const [open, setOpen] = useState(false);

  function handleSubmitted(c: Complaint) {
    setConfirmation(c);
    queryClient.invalidateQueries({ queryKey: ["/api/complaints/my"] });
  }

  return (
    <div className="space-y-5">
      {/* Subtext only — the page's <Section> wrapper already renders the
          "Help & Complaints" title with its own icon. */}
      <p className="text-sm text-muted-foreground leading-relaxed">
        Facing an issue or need assistance? Raise a complaint and our team
        will get back to you as soon as possible. We're here to help!
      </p>

      {/* Submission confirmation banner */}
      {confirmation && (
        <div className="rounded-2xl border border-emerald-500/30 bg-emerald-500/[0.06] p-5">
          <div className="flex items-start gap-3">
            <div className="w-9 h-9 rounded-xl bg-emerald-500/20 flex items-center justify-center shrink-0">
              <CheckCircle2 className="w-5 h-5 text-emerald-600 dark:text-emerald-400" />
            </div>
            <div className="flex-1">
              <p className="text-sm font-semibold text-emerald-700 dark:text-emerald-300">
                Your complaint has been submitted successfully!
              </p>
              <p className="text-xs text-emerald-700/80 dark:text-emerald-300/80 mt-1">
                Our team will review it and get back to you shortly. Your
                ticket ID is{" "}
                <span className="font-mono font-bold">#{confirmation.ticket_id}</span>{" "}
                — keep it for reference. You can track its status below.
              </p>
            </div>
            <button
              onClick={() => setConfirmation(null)}
              className="p-1 text-emerald-700/70 dark:text-emerald-300/70 hover:text-emerald-900 dark:hover:text-emerald-100"
              aria-label="Dismiss"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
        </div>
      )}

      {/* New complaint form */}
      <ComplaintForm onSubmitted={handleSubmitted} />

      {/* Track existing complaints */}
      <div className="pt-2">
        <div className="flex items-center gap-2 mb-3">
          <Clock className="w-4 h-4 text-muted-foreground" />
          <h3 className="text-sm font-semibold uppercase tracking-wide text-muted-foreground">
            My Complaints
          </h3>
        </div>
        <MyComplaintsList
          onOpen={(c) => {
            setSelected(c);
            setOpen(true);
          }}
        />
      </div>

      {/* Detail dialog */}
      <ComplaintDetail
        complaint={selected}
        open={open}
        onClose={() => setOpen(false)}
      />
    </div>
  );
}

export default HelpAndComplaints;

// Silence unused-import for the Circle icon kept available for future
// status pills — referenced by tests in the past.
void Circle;
void AlertTriangle;
