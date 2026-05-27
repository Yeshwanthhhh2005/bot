import type { ElementType } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { motion, AnimatePresence } from "framer-motion";
import { ComingSoonGate } from "@/components/ComingSoonGate";
import {
  Headphones, TrendingUp, Map, Users, BookOpen,
  ShoppingCart, Target, Code2, CheckCircle2, Loader2, Sparkles, X,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { useAuth } from "@/hooks/useAuth";

const TEMPLATES_API = "/api/templates";

interface Template {
  id: string;
  name: string;
  description: string;
  icon: string;
  category: string;
}

interface AppliedTemplate {
  template_id: string | null;
  template_name: string | null;
}

const ICON_MAP: Record<string, ElementType> = {
  "headphones":    Headphones,
  "trending-up":   TrendingUp,
  "map":           Map,
  "users":         Users,
  "book-open":     BookOpen,
  "shopping-cart": ShoppingCart,
  "target":        Target,
  "code":          Code2,
};

const CATEGORY_COLORS: Record<string, string> = {
  Support:       "bg-blue-500/10 text-blue-400",
  Sales:         "bg-emerald-500/10 text-emerald-400",
  Onboarding:    "bg-violet-500/10 text-violet-400",
  Internal:      "bg-amber-500/10 text-amber-400",
  Documentation: "bg-cyan-500/10 text-cyan-400",
  "E-Commerce":  "bg-orange-500/10 text-orange-400",
  Marketing:     "bg-pink-500/10 text-pink-400",
};

function TemplateCard({
  template,
  onApply,
  isApplying,
  isApplied,
}: {
  template: Template;
  onApply: () => void;
  isApplying: boolean;
  isApplied: boolean;
}) {
  const Icon = ICON_MAP[template.icon] ?? Sparkles;
  const categoryColor = CATEGORY_COLORS[template.category] ?? "bg-muted text-muted-foreground";

  return (
    <motion.div
      initial={{ opacity: 0, y: 8 }}
      animate={{ opacity: 1, y: 0 }}
      className={`glass-card rounded-2xl border-border p-5 flex flex-col gap-3 transition-colors
        ${isApplied ? "border-emerald-500/40 bg-emerald-500/[0.04] ring-1 ring-emerald-500/20" : "hover:border-primary/20"}`}
    >
      <div className="flex items-start justify-between gap-2">
        <div className="w-10 h-10 rounded-xl bg-primary/10 flex items-center justify-center shrink-0">
          <Icon className="w-5 h-5 text-primary" />
        </div>
        <span className={`text-[10px] font-semibold px-2 py-0.5 rounded-full ${categoryColor}`}>
          {template.category}
        </span>
      </div>

      <div>
        <div className="flex items-center gap-2 mb-1">
          <h3 className="font-semibold text-sm">{template.name}</h3>
          {isApplied && (
            <span className="inline-flex items-center gap-0.5 text-[10px] font-semibold px-1.5 py-0.5 rounded-full bg-emerald-500/15 text-emerald-400">
              <CheckCircle2 className="w-2.5 h-2.5" />
              Applied
            </span>
          )}
        </div>
        <p className="text-xs text-muted-foreground leading-relaxed">{template.description}</p>
      </div>

      <Button
        size="sm"
        variant={isApplied ? "outline" : "default"}
        className={`mt-auto w-full h-8 text-xs rounded-xl ${isApplied ? "border-emerald-500/30 text-emerald-400 hover:bg-emerald-500/10" : ""}`}
        onClick={onApply}
        disabled={isApplying || isApplied}
      >
        {isApplying ? (
          <><Loader2 className="w-3 h-3 animate-spin mr-1.5" />Applying…</>
        ) : isApplied ? (
          <><CheckCircle2 className="w-3 h-3 mr-1.5" />Applied</>
        ) : (
          "Use this template"
        )}
      </Button>
    </motion.div>
  );
}

function TemplatesInner() {
  const { projectId, token } = useAuth();
  const queryClient = useQueryClient();

  const authHeaders: HeadersInit = token ? { Authorization: `Bearer ${token}` } : {};

  const { data: templates = [], isLoading, isError } = useQuery<Template[]>({
    queryKey: [TEMPLATES_API],
    queryFn: async () => {
      const res = await fetch(TEMPLATES_API, { headers: authHeaders });
      if (!res.ok) throw new Error("Failed to load templates");
      return res.json();
    },
  });

  const appliedKey = [`/api/projects/${projectId}/applied-template`];
  const { data: appliedData } = useQuery<AppliedTemplate>({
    queryKey: appliedKey,
    queryFn: async () => {
      const res = await fetch(`/api/projects/${projectId}/applied-template`, { headers: authHeaders });
      if (!res.ok) return { template_id: null, template_name: null };
      return res.json();
    },
    enabled: !!projectId,
  });

  const appliedId = appliedData?.template_id ?? null;
  const appliedName = appliedData?.template_name ?? null;

  const applyMutation = useMutation({
    mutationFn: async (templateId: string) => {
      const res = await fetch(`/api/projects/${projectId}/apply-template?template_id=${encodeURIComponent(templateId)}`, {
        method: "POST",
        headers: authHeaders,
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error((err as { detail?: string }).detail || "Failed to apply template");
      }
      return res.json();
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: appliedKey });
      queryClient.invalidateQueries({ queryKey: ["/api/projects"] });
    },
  });

  const removeMutation = useMutation({
    mutationFn: async () => {
      const res = await fetch(`/api/projects/${projectId}/applied-template`, {
        method: "DELETE",
        headers: authHeaders,
      });
      if (!res.ok) throw new Error("Failed to remove template");
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: appliedKey });
    },
  });

  return (
    <motion.div initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} className="space-y-8 max-w-5xl">

      <div>
        <h1 className="text-3xl font-semibold tracking-tight">Templates</h1>
        <p className="text-muted-foreground mt-2">
          Start with a pre-built configuration. Templates set your greeting, fallback message, tone, response length, and AI Actions — your role (set on the Embedded Widget page) and visual customization are never touched.
        </p>
      </div>

      {/* Applied template banner */}
      <AnimatePresence>
        {appliedId && appliedName && (
          <motion.div
            key="applied-banner"
            initial={{ opacity: 0, y: -8 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -8 }}
            className="flex items-center justify-between gap-3 px-4 py-3 rounded-xl border border-emerald-500/25 bg-emerald-500/[0.06]"
          >
            <div className="flex items-center gap-2 text-sm">
              <CheckCircle2 className="w-4 h-4 text-emerald-400 shrink-0" />
              <span className="text-muted-foreground">Applied template:</span>
              <span className="font-semibold text-emerald-400">{appliedName}</span>
            </div>
            <Button
              variant="ghost"
              size="sm"
              className="h-7 px-2.5 text-xs text-muted-foreground hover:text-destructive hover:bg-destructive/10 rounded-lg"
              onClick={() => removeMutation.mutate()}
              disabled={removeMutation.isPending}
            >
              {removeMutation.isPending
                ? <Loader2 className="w-3 h-3 animate-spin" />
                : <><X className="w-3 h-3 mr-1" />Remove</>
              }
            </Button>
          </motion.div>
        )}
      </AnimatePresence>

      {(applyMutation.isError || removeMutation.isError) && (
        <motion.div
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          className="px-4 py-3 rounded-xl border border-destructive/20 bg-destructive/5 text-destructive text-sm"
        >
          {(applyMutation.error as Error)?.message || (removeMutation.error as Error)?.message || "An error occurred"}
        </motion.div>
      )}

      {isLoading && (
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-4">
          {[...Array(8)].map((_, i) => (
            <div key={i} className="glass-card rounded-2xl border-border p-5 h-48 animate-pulse">
              <div className="w-10 h-10 rounded-xl bg-muted mb-3" />
              <div className="h-3 bg-muted rounded w-2/3 mb-2" />
              <div className="h-2 bg-muted rounded w-full mb-1" />
              <div className="h-2 bg-muted rounded w-4/5" />
            </div>
          ))}
        </div>
      )}

      {isError && (
        <div className="text-sm text-destructive/80 py-6 text-center">
          Failed to load templates. Check your connection and refresh.
        </div>
      )}

      {!isLoading && !isError && (
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-4">
          {templates.map((t, i) => (
            <motion.div
              key={t.id}
              initial={{ opacity: 0, y: 12 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ delay: i * 0.05 }}
            >
              <TemplateCard
                template={t}
                onApply={() => applyMutation.mutate(t.id)}
                isApplying={applyMutation.isPending && applyMutation.variables === t.id}
                isApplied={appliedId === t.id}
              />
            </motion.div>
          ))}
        </div>
      )}

      <div className="glass-card rounded-2xl border-border p-5 flex items-start gap-4">
        <div className="w-9 h-9 rounded-xl bg-amber-500/10 flex items-center justify-center shrink-0">
          <Sparkles className="w-4 h-4 text-amber-400" />
        </div>
        <div>
          <p className="text-sm font-medium mb-0.5">Fine-tune after applying</p>
          <p className="text-xs text-muted-foreground">
            Templates set the conversation style. To set the bot's identity and system prompt, pick a <strong>Role</strong> on the Embedded Widget page. Use <strong>Behavior</strong> to fine-tune anything further.
          </p>
        </div>
      </div>

    </motion.div>
  );
}

export default function Templates() {
  return (
    <ComingSoonGate flag="templates">
      <TemplatesInner />
    </ComingSoonGate>
  );
}
