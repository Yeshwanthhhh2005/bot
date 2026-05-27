import { useEffect, useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { motion, AnimatePresence } from "framer-motion";
import {
  Plus, Trash2, Save, Loader2, MessageCircleQuestion,
  GripVertical, Sparkles, Info, Pencil, X, ShieldCheck,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useToast } from "@/hooks/use-toast";
import { useAuth } from "@/hooks/useAuth";
import { apiRequest } from "@/lib/queryClient";

// ── Constants ────────────────────────────────────────────────────────────────

const MAX_QUESTIONS = 10;
const MAX_LEN = 200;
const MAX_ANSWER_LEN = 4000;
const MAX_VARIANTS = 20;

// ── Types ────────────────────────────────────────────────────────────────────

interface QuickQuestion {
  question: string;
  answer: string | null;
}

interface SpecificQuestion {
  id: string;
  question: string;
  answer: string;
  variants: string[];
  created_at: string;
  updated_at: string;
}

// ──────────────────────────────────────────────────────────────────────────────
// Quick Questions — with optional Answer field
// ──────────────────────────────────────────────────────────────────────────────

function QuestionRow({
  value,
  index,
  onChange,
  onDelete,
}: {
  value: QuickQuestion;
  index: number;
  onChange: (next: QuickQuestion) => void;
  onDelete: () => void;
}) {
  const overQ = value.question.length > MAX_LEN;
  return (
    <motion.div
      layout
      initial={{ opacity: 0, y: 6 }}
      animate={{ opacity: 1, y: 0 }}
      exit={{ opacity: 0, y: -6, height: 0 }}
      transition={{ duration: 0.18 }}
      className="rounded-2xl border border-border bg-card p-4 space-y-2.5"
    >
      <div className="flex items-center gap-2">
        <GripVertical className="w-4 h-4 text-muted-foreground/40 shrink-0 cursor-grab" />
        <span className="text-[10px] uppercase tracking-wide text-muted-foreground/70 w-16 shrink-0">
          Question
        </span>
        <div className="relative flex-1">
          <input
            type="text"
            value={value.question}
            onChange={(e) => onChange({ ...value, question: e.target.value })}
            placeholder={`Question ${index + 1}…`}
            maxLength={MAX_LEN + 1}
            className={`w-full bg-background border rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 transition pr-12 ${
              overQ
                ? "border-destructive/60 focus:ring-destructive/40"
                : "border-input focus:ring-primary/40"
            }`}
          />
          <span
            className={`absolute right-3 top-1/2 -translate-y-1/2 text-[10px] tabular-nums ${
              overQ ? "text-destructive" : "text-muted-foreground/50"
            }`}
          >
            {value.question.length}/{MAX_LEN}
          </span>
        </div>
        <button
          onClick={onDelete}
          className="w-8 h-8 flex items-center justify-center rounded-lg text-muted-foreground hover:text-destructive hover:bg-destructive/10 transition"
          aria-label="Remove question"
        >
          <Trash2 className="w-4 h-4" />
        </button>
      </div>
      <div className="flex items-start gap-2 ml-6">
        <span className="text-[10px] uppercase tracking-wide text-muted-foreground/70 w-16 shrink-0 mt-2">
          Answer
        </span>
        <textarea
          value={value.answer ?? ""}
          onChange={(e) =>
            onChange({ ...value, answer: e.target.value.length ? e.target.value : null })
          }
          placeholder="Optional — if left empty, the bot will answer using AI"
          maxLength={MAX_ANSWER_LEN}
          rows={2}
          className="flex-1 bg-background border border-input rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-primary/40 resize-y"
        />
        <span className="w-8 shrink-0" />
      </div>
    </motion.div>
  );
}

function QuickQuestionsSection() {
  const { projectId, token } = useAuth();
  const queryClient = useQueryClient();
  const { toast } = useToast();

  const qKey = [`/api/projects/${projectId}/quick-questions`];
  const authHeaders: HeadersInit = token ? { Authorization: `Bearer ${token}` } : {};

  const { data, isLoading } = useQuery<{ questions: QuickQuestion[] }>({
    queryKey: qKey,
    queryFn: async () => {
      const res = await fetch(`/api/projects/${projectId}/quick-questions`, {
        headers: authHeaders,
      });
      if (!res.ok) throw new Error("Failed to load questions");
      return res.json();
    },
    enabled: !!projectId,
    staleTime: 30_000,
  });

  const [questions, setQuestions] = useState<QuickQuestion[] | null>(null);
  const serverQuestions = data?.questions ?? [];
  const localQuestions = questions ?? serverQuestions;

  const saveMutation = useMutation({
    mutationFn: async (qs: QuickQuestion[]) => {
      const res = await fetch(`/api/projects/${projectId}/quick-questions`, {
        method: "PUT",
        headers: { "Content-Type": "application/json", ...authHeaders },
        body: JSON.stringify({ questions: qs }),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error((err as { detail?: string }).detail || "Failed to save");
      }
      return res.json() as Promise<{ questions: QuickQuestion[] }>;
    },
    onSuccess: (saved) => {
      queryClient.setQueryData(qKey, saved);
      setQuestions(null);
      toast({ title: "Saved", description: "Quick questions updated." });
    },
    onError: (e: Error) => {
      toast({ title: "Error", description: e.message, variant: "destructive" });
    },
  });

  const handleAdd = () => {
    if (localQuestions.length >= MAX_QUESTIONS) return;
    setQuestions([...localQuestions, { question: "", answer: null }]);
  };

  const handleChange = (i: number, next: QuickQuestion) => {
    const arr = [...localQuestions];
    arr[i] = next;
    setQuestions(arr);
  };

  const handleDelete = (i: number) => {
    setQuestions(localQuestions.filter((_, idx) => idx !== i));
  };

  const isDirty = JSON.stringify(localQuestions) !== JSON.stringify(serverQuestions);
  const hasOverLimit = localQuestions.some((q) => q.question.length > MAX_LEN);
  const hasEmpty = localQuestions.some((q) => q.question.trim() === "");
  const canSave = isDirty && !hasOverLimit && !hasEmpty && !saveMutation.isPending;

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-xl font-semibold tracking-tight">Quick Questions</h2>
        <p className="text-muted-foreground text-sm mt-1.5">
          Add the most common questions your visitors ask. They'll appear as
          clickable chips when someone opens your chatbot. Provide an optional
          predefined answer to skip the AI entirely on that question.
        </p>
      </div>

      <div className="flex items-start gap-3 px-4 py-3 rounded-xl border border-primary/15 bg-primary/[0.04]">
        <Sparkles className="w-4 h-4 text-primary shrink-0 mt-0.5" />
        <div className="text-sm text-muted-foreground leading-relaxed">
          <span className="font-medium text-foreground">How it works:</span>{" "}
          A user taps a chip → the bot uses your hardcoded Answer if one is
          set, otherwise the AI answers it dynamically.
        </div>
      </div>

      <div className="space-y-3">
        {isLoading ? (
          <div className="space-y-3">
            {[...Array(3)].map((_, i) => (
              <div key={i} className="h-28 rounded-2xl bg-muted animate-pulse" />
            ))}
          </div>
        ) : (
          <AnimatePresence mode="popLayout">
            {localQuestions.map((q, i) => (
              <QuestionRow
                key={i}
                value={q}
                index={i}
                onChange={(next) => handleChange(i, next)}
                onDelete={() => handleDelete(i)}
              />
            ))}
          </AnimatePresence>
        )}

        {!isLoading && localQuestions.length === 0 && (
          <div className="flex flex-col items-center gap-3 py-12 rounded-2xl border border-dashed border-border text-muted-foreground">
            <MessageCircleQuestion className="w-8 h-8 opacity-30" />
            <p className="text-sm">No quick questions yet. Add your first one below.</p>
          </div>
        )}
      </div>

      <div className="flex items-center justify-between gap-3">
        <Button
          variant="outline"
          size="sm"
          onClick={handleAdd}
          disabled={localQuestions.length >= MAX_QUESTIONS || isLoading}
          className="gap-1.5 rounded-xl"
        >
          <Plus className="w-4 h-4" />
          Add question
          {localQuestions.length > 0 && (
            <span className="text-xs text-muted-foreground">
              ({localQuestions.length}/{MAX_QUESTIONS})
            </span>
          )}
        </Button>

        <Button
          onClick={() => saveMutation.mutate(localQuestions)}
          disabled={!canSave}
          className="gap-1.5 rounded-xl"
          size="sm"
        >
          {saveMutation.isPending ? (
            <><Loader2 className="w-4 h-4 animate-spin" />Saving…</>
          ) : (
            <><Save className="w-4 h-4" />Save</>
          )}
        </Button>
      </div>

      <AnimatePresence>
        {hasEmpty && (
          <motion.p
            initial={{ opacity: 0, y: -4 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0 }}
            className="flex items-center gap-1.5 text-xs text-amber-500"
          >
            <Info className="w-3.5 h-3.5" />
            Fill in all questions before saving, or delete the empty ones.
          </motion.p>
        )}
      </AnimatePresence>
    </div>
  );
}

// ──────────────────────────────────────────────────────────────────────────────
// Specific Questions — exact Q&A pairs that bypass the LLM
// ──────────────────────────────────────────────────────────────────────────────

interface SpecificQuestionDraft {
  question: string;
  answer: string;
  variants: string[];
}

function emptyDraft(): SpecificQuestionDraft {
  return { question: "", answer: "", variants: [] };
}

function VariantEditor({
  variants,
  onChange,
}: {
  variants: string[];
  onChange: (next: string[]) => void;
}) {
  const [draft, setDraft] = useState("");
  const addVariant = () => {
    const v = draft.trim();
    if (!v || variants.length >= MAX_VARIANTS) return;
    onChange([...variants, v]);
    setDraft("");
  };
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-1.5">
        {variants.map((v, i) => (
          <span
            key={i}
            className="inline-flex items-center gap-1 bg-muted text-xs rounded-full pl-2.5 pr-1 py-0.5"
          >
            {v}
            <button
              onClick={() => onChange(variants.filter((_, idx) => idx !== i))}
              className="w-4 h-4 inline-flex items-center justify-center rounded-full text-muted-foreground hover:text-destructive"
              aria-label="Remove variant"
            >
              <X className="w-3 h-3" />
            </button>
          </span>
        ))}
        {variants.length === 0 && (
          <span className="text-[11px] text-muted-foreground">
            No variants yet. Add a few phrasings users might try.
          </span>
        )}
      </div>
      <div className="flex items-center gap-2">
        <Input
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter") {
              e.preventDefault();
              addVariant();
            }
          }}
          placeholder="Alternative phrasing (press Enter to add)"
          maxLength={MAX_LEN}
          className="flex-1 text-sm"
          disabled={variants.length >= MAX_VARIANTS}
        />
        <Button
          variant="outline"
          size="sm"
          onClick={addVariant}
          disabled={!draft.trim() || variants.length >= MAX_VARIANTS}
        >
          Add
        </Button>
      </div>
      {variants.length >= MAX_VARIANTS && (
        <p className="text-[11px] text-muted-foreground">
          Variant limit reached ({MAX_VARIANTS}).
        </p>
      )}
    </div>
  );
}

function SpecificQuestionCard({
  item,
  onSave,
  onDelete,
}: {
  item: SpecificQuestion;
  onSave: (draft: SpecificQuestionDraft) => Promise<void>;
  onDelete: () => Promise<void>;
}) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState<SpecificQuestionDraft>({
    question: item.question,
    answer: item.answer,
    variants: item.variants ?? [],
  });
  const [saving, setSaving] = useState(false);
  // True after the user has attempted to save with empty fields; gates the
  // visibility of the inline "required" error so we don't shout red on first
  // open. Reset whenever the user exits the edit mode.
  const [showErrors, setShowErrors] = useState(false);
  const questionMissing = !draft.question.trim();
  const answerMissing = !draft.answer.trim();

  // Re-sync if the server returns an updated object after save.
  useEffect(() => {
    if (!editing) {
      setDraft({
        question: item.question,
        answer: item.answer,
        variants: item.variants ?? [],
      });
      setShowErrors(false);
    }
  }, [item, editing]);

  if (!editing) {
    return (
      <div className="rounded-2xl border border-border bg-card p-4 space-y-2.5">
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0 flex-1">
            <p className="text-sm font-semibold leading-snug">{item.question}</p>
            <p className="text-sm text-muted-foreground mt-1 whitespace-pre-wrap">
              {item.answer}
            </p>
            {item.variants?.length > 0 && (
              <div className="flex flex-wrap items-center gap-1.5 mt-2">
                <span className="text-[10px] uppercase tracking-wide text-muted-foreground">
                  Variants:
                </span>
                {item.variants.map((v, i) => (
                  <span key={i} className="text-[11px] bg-muted rounded-full px-2 py-0.5">
                    {v}
                  </span>
                ))}
              </div>
            )}
          </div>
          <div className="flex items-center gap-1 shrink-0">
            <button
              onClick={() => setEditing(true)}
              className="w-8 h-8 flex items-center justify-center rounded-lg text-muted-foreground hover:text-foreground hover:bg-muted"
              aria-label="Edit"
              title="Edit"
            >
              <Pencil className="w-3.5 h-3.5" />
            </button>
            <button
              onClick={() => {
                if (window.confirm("Delete this specific question?")) onDelete();
              }}
              className="w-8 h-8 flex items-center justify-center rounded-lg text-muted-foreground hover:text-destructive hover:bg-destructive/10"
              aria-label="Delete"
              title="Delete"
            >
              <Trash2 className="w-3.5 h-3.5" />
            </button>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="rounded-2xl border border-primary/30 bg-primary/[0.03] p-4 space-y-3">
      <div className="space-y-1.5">
        <Label className="text-xs">
          Question <span className="text-destructive">*</span>
        </Label>
        <Input
          value={draft.question}
          onChange={(e) => setDraft({ ...draft, question: e.target.value })}
          maxLength={300}
          placeholder="e.g., What is your refund policy?"
          aria-invalid={showErrors && questionMissing}
          className={
            showErrors && questionMissing
              ? "border-destructive focus-visible:ring-destructive/40"
              : undefined
          }
        />
        {showErrors && questionMissing && (
          <p className="text-xs text-destructive">Question is required.</p>
        )}
      </div>
      <div className="space-y-1.5">
        <Label className="text-xs">
          Answer <span className="text-destructive">*</span>
        </Label>
        <textarea
          value={draft.answer}
          onChange={(e) => setDraft({ ...draft, answer: e.target.value })}
          maxLength={MAX_ANSWER_LEN}
          rows={3}
          placeholder="e.g., We offer a full refund within 30 days of purchase, no questions asked."
          aria-invalid={showErrors && answerMissing}
          className={
            `w-full bg-background border rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 resize-y ` +
            (showErrors && answerMissing
              ? "border-destructive focus:ring-destructive/40"
              : "border-input focus:ring-primary/40")
          }
        />
        {showErrors && answerMissing && (
          <p className="text-xs text-destructive">Answer is required.</p>
        )}
      </div>
      <div className="space-y-1.5">
        <Label className="text-xs">Question variants (optional)</Label>
        <VariantEditor
          variants={draft.variants}
          onChange={(v) => setDraft({ ...draft, variants: v })}
        />
      </div>
      <div className="flex items-center gap-2 pt-1">
        <Button
          size="sm"
          onClick={async () => {
            if (questionMissing || answerMissing) {
              setShowErrors(true);
              return;
            }
            setSaving(true);
            try {
              await onSave(draft);
              setEditing(false);
            } finally {
              setSaving(false);
            }
          }}
          disabled={saving}
          className="gap-1.5"
        >
          {saving ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Save className="w-3.5 h-3.5" />}
          Save
        </Button>
        <Button
          variant="ghost"
          size="sm"
          onClick={() => {
            setEditing(false);
            setDraft({
              question: item.question,
              answer: item.answer,
              variants: item.variants ?? [],
            });
            setShowErrors(false);
          }}
          disabled={saving}
        >
          Cancel
        </Button>
      </div>
    </div>
  );
}

function NewSpecificQuestionForm({ onCreate }: { onCreate: (d: SpecificQuestionDraft) => Promise<void> }) {
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState<SpecificQuestionDraft>(emptyDraft);
  const [saving, setSaving] = useState(false);
  // showErrors only flips true after the first Save attempt with empties —
  // prevents the form from screaming "required!" on initial open.
  const [showErrors, setShowErrors] = useState(false);
  const questionMissing = !draft.question.trim();
  const answerMissing = !draft.answer.trim();

  if (!open) {
    return (
      <Button
        variant="outline"
        size="sm"
        onClick={() => setOpen(true)}
        className="gap-1.5 rounded-xl"
      >
        <Plus className="w-4 h-4" />
        Add Specific Question
      </Button>
    );
  }

  return (
    <div className="rounded-2xl border border-dashed border-primary/40 bg-primary/[0.03] p-4 space-y-3">
      <div className="space-y-1.5">
        <Label className="text-xs">
          Question <span className="text-destructive">*</span>
        </Label>
        <Input
          value={draft.question}
          onChange={(e) => setDraft({ ...draft, question: e.target.value })}
          maxLength={300}
          placeholder="e.g., What is your refund policy?"
          aria-invalid={showErrors && questionMissing}
          className={
            showErrors && questionMissing
              ? "border-destructive focus-visible:ring-destructive/40"
              : undefined
          }
        />
        {showErrors && questionMissing && (
          <p className="text-xs text-destructive">Question is required.</p>
        )}
      </div>
      <div className="space-y-1.5">
        <Label className="text-xs">
          Answer <span className="text-destructive">*</span>
        </Label>
        <textarea
          value={draft.answer}
          onChange={(e) => setDraft({ ...draft, answer: e.target.value })}
          maxLength={MAX_ANSWER_LEN}
          rows={3}
          placeholder="e.g., We offer a full refund within 30 days of purchase, no questions asked."
          aria-invalid={showErrors && answerMissing}
          className={
            `w-full bg-background border rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 resize-y ` +
            (showErrors && answerMissing
              ? "border-destructive focus:ring-destructive/40"
              : "border-input focus:ring-primary/40")
          }
        />
        {showErrors && answerMissing && (
          <p className="text-xs text-destructive">Answer is required.</p>
        )}
      </div>
      <div className="space-y-1.5">
        <Label className="text-xs">Question variants (optional)</Label>
        <VariantEditor
          variants={draft.variants}
          onChange={(v) => setDraft({ ...draft, variants: v })}
        />
      </div>
      <div className="flex items-center gap-2 pt-1">
        <Button
          size="sm"
          onClick={async () => {
            if (questionMissing || answerMissing) {
              setShowErrors(true);
              return;
            }
            setSaving(true);
            try {
              await onCreate(draft);
              setDraft(emptyDraft());
              setShowErrors(false);
              setOpen(false);
            } finally {
              setSaving(false);
            }
          }}
          disabled={saving}
          className="gap-1.5"
        >
          {saving ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Save className="w-3.5 h-3.5" />}
          Save Q&A
        </Button>
        <Button
          variant="ghost"
          size="sm"
          onClick={() => {
            setOpen(false);
            setDraft(emptyDraft());
            setShowErrors(false);
          }}
          disabled={saving}
        >
          Cancel
        </Button>
      </div>
    </div>
  );
}

function SpecificQuestionsSection() {
  const { projectId, token } = useAuth();
  const queryClient = useQueryClient();
  const { toast } = useToast();

  const qKey = [`/api/projects/${projectId}/specific-questions`];
  const authHeaders: HeadersInit = token ? { Authorization: `Bearer ${token}` } : {};

  const { data, isLoading } = useQuery<{ questions: SpecificQuestion[] }>({
    queryKey: qKey,
    queryFn: async () => {
      const res = await fetch(`/api/projects/${projectId}/specific-questions`, {
        headers: authHeaders,
      });
      if (!res.ok) throw new Error("Failed to load specific questions");
      return res.json();
    },
    enabled: !!projectId,
    staleTime: 30_000,
  });

  const invalidate = () => queryClient.invalidateQueries({ queryKey: qKey });

  const createOne = useMutation({
    mutationFn: async (d: SpecificQuestionDraft) => {
      const res = await apiRequest("POST", `/api/projects/${projectId}/specific-questions`, d);
      return res.json() as Promise<SpecificQuestion>;
    },
    onSuccess: () => {
      invalidate();
      toast({ title: "Saved", description: "Specific question added." });
    },
    onError: (e: Error) => {
      toast({ title: "Couldn't save", description: e.message, variant: "destructive" });
    },
  });

  const updateOne = useMutation({
    mutationFn: async (args: { id: string; draft: SpecificQuestionDraft }) => {
      const res = await apiRequest(
        "PATCH",
        `/api/projects/${projectId}/specific-questions/${args.id}`,
        args.draft,
      );
      return res.json() as Promise<SpecificQuestion>;
    },
    onSuccess: () => {
      invalidate();
      toast({ title: "Updated" });
    },
    onError: (e: Error) => {
      toast({ title: "Couldn't update", description: e.message, variant: "destructive" });
    },
  });

  const deleteOne = useMutation({
    mutationFn: async (id: string) => {
      const res = await apiRequest(
        "DELETE",
        `/api/projects/${projectId}/specific-questions/${id}`,
      );
      return res.json();
    },
    onSuccess: () => {
      invalidate();
      toast({ title: "Deleted" });
    },
    onError: (e: Error) => {
      toast({ title: "Couldn't delete", description: e.message, variant: "destructive" });
    },
  });

  const items = data?.questions ?? [];

  return (
    <div className="space-y-6">
      <div>
        <div className="flex items-center gap-2">
          <ShieldCheck className="w-5 h-5 text-primary" />
          <h2 className="text-xl font-semibold tracking-tight">Specific Questions</h2>
        </div>
        <p className="text-muted-foreground text-sm mt-1.5 leading-relaxed">
          Define exact questions and their precise answers. When an end user
          asks anything matching these questions, the bot will respond with
          exactly the answer you've written here — without using AI. Use this
          for critical, sensitive, or brand-specific responses where exact
          wording matters.
        </p>
      </div>

      {isLoading ? (
        <div className="space-y-3">
          {[...Array(2)].map((_, i) => (
            <div key={i} className="h-24 rounded-2xl bg-muted animate-pulse" />
          ))}
        </div>
      ) : (
        <div className="space-y-3">
          {items.length === 0 && (
            <div className="flex flex-col items-center gap-2 py-10 rounded-2xl border border-dashed border-border text-muted-foreground">
              <ShieldCheck className="w-7 h-7 opacity-30" />
              <p className="text-sm">
                No specific questions yet. Add one to lock down exact answers.
              </p>
            </div>
          )}
          {items.map((item) => (
            <SpecificQuestionCard
              key={item.id}
              item={item}
              onSave={async (draft) => {
                await updateOne.mutateAsync({ id: item.id, draft });
              }}
              onDelete={async () => {
                await deleteOne.mutateAsync(item.id);
              }}
            />
          ))}
        </div>
      )}

      <NewSpecificQuestionForm
        onCreate={async (d) => {
          await createOne.mutateAsync(d);
        }}
      />
    </div>
  );
}

// ──────────────────────────────────────────────────────────────────────────────
// Page
// ──────────────────────────────────────────────────────────────────────────────

export default function QuickQuestions() {
  return (
    <motion.div
      initial={{ opacity: 0, y: 10 }}
      animate={{ opacity: 1, y: 0 }}
      className="space-y-12 max-w-2xl"
    >
      <QuickQuestionsSection />

      {/* Section divider — visually separates the two distinct features. */}
      <div className="relative">
        <div className="absolute inset-0 flex items-center" aria-hidden>
          <div className="w-full border-t border-border" />
        </div>
        <div className="relative flex justify-center">
          <span className="px-3 bg-background text-[10px] uppercase tracking-widest text-muted-foreground/70">
            ↓ exact answers ↓
          </span>
        </div>
      </div>

      <SpecificQuestionsSection />
    </motion.div>
  );
}
