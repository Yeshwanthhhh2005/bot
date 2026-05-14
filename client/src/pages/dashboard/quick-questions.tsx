import { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { motion, AnimatePresence } from "framer-motion";
import {
  Plus, Trash2, Save, Loader2, MessageCircleQuestion,
  GripVertical, Sparkles, Info,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { useToast } from "@/hooks/use-toast";
import { useAuth } from "@/hooks/useAuth";

const MAX_QUESTIONS = 10;
const MAX_LEN = 200;

function QuestionRow({
  value,
  index,
  onChange,
  onDelete,
  total,
}: {
  value: string;
  index: number;
  onChange: (v: string) => void;
  onDelete: () => void;
  total: number;
}) {
  const over = value.length > MAX_LEN;
  return (
    <motion.div
      layout
      initial={{ opacity: 0, y: 6 }}
      animate={{ opacity: 1, y: 0 }}
      exit={{ opacity: 0, y: -6, height: 0 }}
      transition={{ duration: 0.18 }}
      className="flex items-center gap-2 group"
    >
      <GripVertical className="w-4 h-4 text-muted-foreground/40 shrink-0 cursor-grab" />
      <div className="relative flex-1">
        <input
          type="text"
          value={value}
          onChange={(e) => onChange(e.target.value)}
          placeholder={`Question ${index + 1}…`}
          maxLength={MAX_LEN + 1}
          className={`w-full bg-background border rounded-xl px-4 py-2.5 text-sm focus:outline-none focus:ring-2 transition pr-16 ${
            over
              ? "border-destructive/60 focus:ring-destructive/40"
              : "border-input focus:ring-primary/40"
          }`}
        />
        <span
          className={`absolute right-3 top-1/2 -translate-y-1/2 text-[11px] tabular-nums ${
            over ? "text-destructive" : "text-muted-foreground/50"
          }`}
        >
          {value.length}/{MAX_LEN}
        </span>
      </div>
      <button
        onClick={onDelete}
        className="w-8 h-8 flex items-center justify-center rounded-lg text-muted-foreground hover:text-destructive hover:bg-destructive/10 transition opacity-0 group-hover:opacity-100"
        aria-label="Remove question"
      >
        <Trash2 className="w-4 h-4" />
      </button>
    </motion.div>
  );
}

export default function QuickQuestions() {
  const { projectId, token } = useAuth();
  const queryClient = useQueryClient();
  const { toast } = useToast();

  const qKey = [`/api/projects/${projectId}/quick-questions`];
  const authHeaders: HeadersInit = token ? { Authorization: `Bearer ${token}` } : {};

  const { data, isLoading } = useQuery<{ questions: string[] }>({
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

  const [questions, setQuestions] = useState<string[] | null>(null);

  // Once loaded, seed local state (only on first load)
  const serverQuestions = data?.questions ?? [];
  const localQuestions = questions ?? serverQuestions;

  const saveMutation = useMutation({
    mutationFn: async (qs: string[]) => {
      const res = await fetch(`/api/projects/${projectId}/quick-questions`, {
        method: "PUT",
        headers: { "Content-Type": "application/json", ...authHeaders },
        body: JSON.stringify({ questions: qs }),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error((err as { detail?: string }).detail || "Failed to save");
      }
      return res.json() as Promise<{ questions: string[] }>;
    },
    onSuccess: (saved) => {
      queryClient.setQueryData(qKey, saved);
      setQuestions(null); // reset to server state
      toast({ title: "Saved", description: "Quick questions updated." });
    },
    onError: (e: Error) => {
      toast({ title: "Error", description: e.message, variant: "destructive" });
    },
  });

  const handleAdd = () => {
    if (localQuestions.length >= MAX_QUESTIONS) return;
    setQuestions([...localQuestions, ""]);
  };

  const handleChange = (i: number, v: string) => {
    const next = [...localQuestions];
    next[i] = v;
    setQuestions(next);
  };

  const handleDelete = (i: number) => {
    setQuestions(localQuestions.filter((_, idx) => idx !== i));
  };

  const isDirty = JSON.stringify(localQuestions) !== JSON.stringify(serverQuestions);
  const hasOverLimit = localQuestions.some((q) => q.length > MAX_LEN);
  const hasEmpty = localQuestions.some((q) => q.trim() === "");

  const canSave = isDirty && !hasOverLimit && !hasEmpty && !saveMutation.isPending;

  return (
    <motion.div initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} className="space-y-8 max-w-2xl">

      {/* Header */}
      <div>
        <h1 className="text-3xl font-semibold tracking-tight">Quick Questions</h1>
        <p className="text-muted-foreground mt-2">
          Add the most common questions your visitors ask. They'll appear as clickable
          chips when someone opens your chatbot — one tap sends the question and the
          bot answers instantly.
        </p>
      </div>

      {/* How it looks hint */}
      <div className="flex items-start gap-3 px-4 py-3 rounded-xl border border-primary/15 bg-primary/[0.04]">
        <Sparkles className="w-4 h-4 text-primary shrink-0 mt-0.5" />
        <div className="text-sm text-muted-foreground leading-relaxed">
          <span className="font-medium text-foreground">How it works:</span>{" "}
          These questions pop up right below the welcome message. When a visitor
          clicks one, it's sent as their first message and your bot responds
          immediately — no typing needed.
        </div>
      </div>

      {/* Question list */}
      <div className="space-y-3">
        {isLoading ? (
          <div className="space-y-3">
            {[...Array(3)].map((_, i) => (
              <div key={i} className="h-11 rounded-xl bg-muted animate-pulse" />
            ))}
          </div>
        ) : (
          <AnimatePresence mode="popLayout">
            {localQuestions.map((q, i) => (
              <QuestionRow
                key={i}
                value={q}
                index={i}
                onChange={(v) => handleChange(i, v)}
                onDelete={() => handleDelete(i)}
                total={localQuestions.length}
              />
            ))}
          </AnimatePresence>
        )}

        {!isLoading && localQuestions.length === 0 && (
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            className="flex flex-col items-center gap-3 py-12 rounded-2xl border border-dashed border-border text-muted-foreground"
          >
            <MessageCircleQuestion className="w-8 h-8 opacity-30" />
            <p className="text-sm">No quick questions yet. Add your first one below.</p>
          </motion.div>
        )}
      </div>

      {/* Add + Save row */}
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

      {/* Validation hint */}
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

      {/* Examples */}
      <div className="glass-card rounded-2xl border-border p-5 space-y-3">
        <p className="text-sm font-medium">Example questions by industry</p>
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-x-6 gap-y-1.5 text-xs text-muted-foreground">
          {[
            ["E-commerce", "Track my order", "Return & refund policy", "What's in my wishlist?"],
            ["SaaS / Tech", "How do I reset my password?", "Where are my invoices?", "Can I invite team members?"],
            ["Healthcare", "How do I book an appointment?", "What are your clinic hours?", "Do you accept my insurance?"],
            ["Real estate", "What's the price range?", "How do I schedule a viewing?", "Are pets allowed?"],
          ].map(([industry, ...examples]) => (
            <div key={industry} className="space-y-0.5">
              <p className="font-medium text-foreground/70 text-[11px] uppercase tracking-wide mb-1">{industry}</p>
              {examples.map((ex) => (
                <button
                  key={ex}
                  onClick={() => {
                    if (localQuestions.length >= MAX_QUESTIONS) return;
                    if (localQuestions.includes(ex)) return;
                    setQuestions([...localQuestions, ex]);
                  }}
                  className="block w-full text-left px-2.5 py-1 rounded-lg hover:bg-muted hover:text-foreground transition-colors"
                >
                  + {ex}
                </button>
              ))}
            </div>
          ))}
        </div>
        <p className="text-[11px] text-muted-foreground/60">Click any example to add it.</p>
      </div>

    </motion.div>
  );
}
