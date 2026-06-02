import { useEffect, useMemo, useRef, useState } from "react";
import { motion } from "framer-motion";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import {
  MessageCircleHeart, Star, Send, Loader2, CheckCircle2,
  AlertCircle, Paperclip, X, ImageIcon, Pencil, Trash2,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { apiRequest } from "@/lib/queryClient";
import { useToast } from "@/hooks/use-toast";

// ── Types ─────────────────────────────────────────────────────────────────────

type ReviewCategory = "general" | "feature" | "bug" | "billing" | "other";

interface ReviewOut {
  id: string;
  rating: number;
  category: ReviewCategory;
  review_text: string;
  has_attachment: boolean;
  created_at: string;
  updated_at: string;
}

const CATEGORY_OPTIONS: { value: ReviewCategory; label: string }[] = [
  { value: "general", label: "General Experience" },
  { value: "feature", label: "Feature Request / Improvement" },
  { value: "bug",     label: "Bug Report" },
  { value: "billing", label: "Billing / Plan Related" },
  { value: "other",   label: "Other" },
];

// Cap matches the API layer (2 MB). Keep these two in sync.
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

function relativeTime(iso: string): string {
  const d = new Date(iso);
  if (isNaN(d.getTime())) return iso;
  const diff = Date.now() - d.getTime();
  const m = Math.floor(diff / 60000);
  if (m < 1) return "just now";
  if (m < 60) return `${m} min ago`;
  const h = Math.floor(m / 60);
  if (h < 24) return `${h}h ago`;
  return d.toLocaleString();
}

// ── Star rating control ───────────────────────────────────────────────────────

function StarRating({
  value,
  onChange,
  disabled,
}: {
  value: number;
  onChange: (v: number) => void;
  disabled?: boolean;
}) {
  const [hover, setHover] = useState(0);
  const shown = hover || value;
  return (
    <div
      className="flex items-center gap-1"
      onMouseLeave={() => setHover(0)}
      role="radiogroup"
      aria-label="Rating"
    >
      {[1, 2, 3, 4, 5].map((n) => {
        const active = n <= shown;
        return (
          <button
            key={n}
            type="button"
            disabled={disabled}
            onClick={() => onChange(n)}
            onMouseEnter={() => setHover(n)}
            aria-label={`${n} star${n === 1 ? "" : "s"}`}
            aria-checked={value === n}
            role="radio"
            className="p-1 rounded-md hover:bg-muted transition-colors disabled:opacity-50"
          >
            <Star
              className={`w-7 h-7 ${
                active
                  ? "fill-amber-400 text-amber-400"
                  : "text-muted-foreground/40"
              } transition-colors`}
            />
          </button>
        );
      })}
      {shown > 0 && (
        <span className="ml-2 text-sm font-medium text-muted-foreground">
          {shown} / 5
        </span>
      )}
    </div>
  );
}

// ── Page ──────────────────────────────────────────────────────────────────────

export default function FeedbackPage() {
  const queryClient = useQueryClient();
  const { toast } = useToast();
  const [rating, setRating] = useState(0);
  const [category, setCategory] = useState<ReviewCategory>("general");
  const [text, setText] = useState("");
  const [attachment, setAttachment] = useState<string | null>(null);
  const [attachmentName, setAttachmentName] = useState<string | null>(null);
  const [attachmentError, setAttachmentError] = useState<string | null>(null);
  const [editing, setEditing] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);

  // Fetch existing review (404 means "no review yet" → we show fresh form).
  const { data: existing, isLoading } = useQuery<ReviewOut | null>({
    queryKey: ["/api/reviews/me"],
    queryFn: async () => {
      const res = await fetch("/api/reviews/me", {
        headers: {
          Authorization: `Bearer ${localStorage.getItem("botgpt_token") ?? ""}`,
        },
      });
      if (res.status === 404) return null;
      if (!res.ok) throw new Error("Failed to load review");
      return res.json();
    },
  });

  // Prefill the form once when an existing review is loaded.
  useEffect(() => {
    if (existing && !editing) {
      setRating(existing.rating);
      setCategory(existing.category);
      setText(existing.review_text);
    }
  }, [existing, editing]);

  // Display mode: confirmation card when a review exists and user isn't editing.
  const showConfirmation = useMemo(
    () => Boolean(existing) && !editing,
    [existing, editing],
  );

  // ── Mutations ───────────────────────────────────────────────────────────────

  const submit = useMutation({
    mutationFn: async () => {
      const res = await apiRequest("POST", "/api/reviews", {
        rating,
        category,
        review_text: text,
        attachment,
      });
      return res.json();
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["/api/reviews/me"] });
      setEditing(false);
      setAttachment(null);
      setAttachmentName(null);
      toast({
        title: "Thanks for the feedback!",
        description: "We really appreciate it.",
      });
    },
    onError: (e: Error) => {
      toast({
        title: "Couldn't submit",
        description: e.message || "Please try again.",
        variant: "destructive",
      });
    },
  });

  const remove = useMutation({
    mutationFn: async () => {
      const res = await apiRequest("DELETE", "/api/reviews/me");
      return res.json();
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["/api/reviews/me"] });
      setRating(0);
      setCategory("general");
      setText("");
      setAttachment(null);
      setAttachmentName(null);
      setEditing(false);
      toast({ title: "Review removed" });
    },
  });

  // ── File handling ───────────────────────────────────────────────────────────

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

  // ── Render ──────────────────────────────────────────────────────────────────

  const canSubmit = rating > 0 && text.trim().length > 0 && !submit.isPending;

  return (
    <motion.div
      initial={{ opacity: 0, y: 8 }}
      animate={{ opacity: 1, y: 0 }}
      className="max-w-2xl space-y-6"
    >
      {/* Page header */}
      <div className="flex items-start gap-3">
        <div className="w-11 h-11 rounded-2xl bg-primary/10 flex items-center justify-center shrink-0">
          <MessageCircleHeart className="w-6 h-6 text-primary" />
        </div>
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">
            We'd Love Your Feedback! 💬
          </h1>
          <p className="text-sm text-muted-foreground mt-1 leading-relaxed">
            Please share your valuable experience with BotPlexus. Your feedback
            helps us grow — whether it's a compliment, a suggested improvement,
            or a bug you've encountered, we're all ears!
          </p>
        </div>
      </div>

      {isLoading ? (
        <div className="rounded-2xl border border-border bg-card p-6 animate-pulse">
          <div className="h-6 w-40 bg-muted rounded mb-4" />
          <div className="h-4 w-3/4 bg-muted rounded mb-2" />
          <div className="h-4 w-2/3 bg-muted rounded" />
        </div>
      ) : showConfirmation && existing ? (
        // ── Thank-you / submitted confirmation card ───────────────────────────
        <div className="rounded-2xl border border-emerald-500/30 bg-emerald-500/[0.06] p-6">
          <div className="flex items-start gap-3">
            <div className="w-9 h-9 rounded-xl bg-emerald-500/20 flex items-center justify-center shrink-0">
              <CheckCircle2 className="w-5 h-5 text-emerald-600 dark:text-emerald-400" />
            </div>
            <div className="flex-1 min-w-0">
              <p className="text-sm font-semibold text-emerald-700 dark:text-emerald-300">
                Thank you for your feedback!
              </p>
              <p className="text-xs text-emerald-700/80 dark:text-emerald-300/80 mt-0.5">
                We really appreciate it and will use it to make BotPlexus better
                for you.
              </p>
            </div>
          </div>

          <div className="mt-5 space-y-3 border-t border-emerald-500/20 pt-4">
            <div className="flex items-center gap-3">
              {[1, 2, 3, 4, 5].map((n) => (
                <Star
                  key={n}
                  className={`w-5 h-5 ${
                    n <= existing.rating
                      ? "fill-amber-400 text-amber-400"
                      : "text-muted-foreground/30"
                  }`}
                />
              ))}
              <span className="text-xs text-muted-foreground">
                · {CATEGORY_OPTIONS.find((c) => c.value === existing.category)?.label}
              </span>
            </div>
            <p className="text-sm leading-relaxed whitespace-pre-wrap">
              {existing.review_text}
            </p>
            {existing.has_attachment && (
              <p className="text-xs text-muted-foreground flex items-center gap-1.5">
                <Paperclip className="w-3 h-3" />
                Attachment included
              </p>
            )}
            <p className="text-[11px] text-muted-foreground">
              Submitted {relativeTime(existing.updated_at || existing.created_at)}
            </p>
          </div>

          <div className="mt-5 flex items-center gap-2">
            <Button
              variant="outline"
              size="sm"
              onClick={() => setEditing(true)}
              className="gap-1.5"
            >
              <Pencil className="w-3.5 h-3.5" /> Edit
            </Button>
            <Button
              variant="ghost"
              size="sm"
              onClick={() => {
                if (window.confirm("Remove your review?")) {
                  remove.mutate();
                }
              }}
              disabled={remove.isPending}
              className="gap-1.5 text-muted-foreground hover:text-destructive"
            >
              <Trash2 className="w-3.5 h-3.5" /> Delete
            </Button>
          </div>
        </div>
      ) : (
        // ── Edit / create form ────────────────────────────────────────────────
        <div className="rounded-2xl border border-border bg-card p-6 space-y-6">
          {/* Rating */}
          <div className="space-y-2">
            <label className="text-sm font-medium flex items-center gap-1">
              How was your experience?
              <span className="text-rose-500" aria-hidden>*</span>
            </label>
            <StarRating
              value={rating}
              onChange={setRating}
              disabled={submit.isPending}
            />
          </div>

          {/* Category */}
          <div className="space-y-2">
            <label htmlFor="fb-category" className="text-sm font-medium">
              Category
            </label>
            <select
              id="fb-category"
              value={category}
              onChange={(e) => setCategory(e.target.value as ReviewCategory)}
              disabled={submit.isPending}
              className="w-full bg-background border border-input rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-primary/40"
            >
              {CATEGORY_OPTIONS.map((opt) => (
                <option key={opt.value} value={opt.value}>{opt.label}</option>
              ))}
            </select>
          </div>

          {/* Text */}
          <div className="space-y-2">
            <label htmlFor="fb-text" className="text-sm font-medium flex items-center gap-1">
              Your feedback
              <span className="text-rose-500" aria-hidden>*</span>
            </label>
            <textarea
              id="fb-text"
              value={text}
              onChange={(e) => setText(e.target.value)}
              disabled={submit.isPending}
              rows={6}
              maxLength={4000}
              placeholder="Write your experience, suggestions, or report a bug here..."
              className="w-full bg-background border border-input rounded-lg px-3 py-2.5 text-sm leading-relaxed focus:outline-none focus:ring-2 focus:ring-primary/40 resize-y"
            />
            <p className="text-[11px] text-muted-foreground text-right">
              {text.length} / 4000
            </p>
          </div>

          {/* Attachment (esp. bug reports) */}
          <div className="space-y-2">
            <label className="text-sm font-medium">
              Screenshot (optional, max 2 MB)
            </label>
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
                    /* eslint-disable-next-line @next/next/no-img-element */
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
          <div className="flex items-center gap-3 pt-2 border-t border-border">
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
              Submit Feedback
            </Button>
            {existing && editing && (
              <Button
                variant="ghost"
                onClick={() => {
                  setEditing(false);
                  setRating(existing.rating);
                  setCategory(existing.category);
                  setText(existing.review_text);
                  setAttachment(null);
                  setAttachmentName(null);
                }}
                disabled={submit.isPending}
              >
                Cancel
              </Button>
            )}
          </div>
          {!canSubmit && !submit.isPending && (
            <p className="text-xs text-muted-foreground">
              Pick a star rating and write a few words to enable the Submit button.
            </p>
          )}
        </div>
      )}
    </motion.div>
  );
}
