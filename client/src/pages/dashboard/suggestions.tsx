import { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { useAuth } from "@/hooks/useAuth";
import { Lightbulb, RefreshCw, CheckCircle, XCircle, Upload, Edit2, ChevronDown, ChevronUp } from "lucide-react";

interface Suggestion {
  id: string;
  project_id: string;
  topic: string;
  sample_questions: string[];
  question_count: number;
  suggested_title: string;
  suggested_content: string;
  status: "pending" | "approved" | "rejected" | "published";
  published_document_id: string | null;
  created_at: string | null;
  reviewed_at: string | null;
}

const STATUS_TABS = ["pending", "approved", "rejected", "published"] as const;
type StatusTab = (typeof STATUS_TABS)[number];

function StatusBadge({ status }: { status: Suggestion["status"] }) {
  const map: Record<Suggestion["status"], { label: string; cls: string }> = {
    pending:   { label: "Pending",   cls: "bg-amber-500/15 text-amber-500" },
    approved:  { label: "Approved",  cls: "bg-primary/15 text-primary" },
    rejected:  { label: "Rejected",  cls: "bg-destructive/15 text-destructive" },
    published: { label: "Published", cls: "bg-emerald-500/15 text-emerald-500" },
  };
  const { label, cls } = map[status];
  return <span className={`inline-flex items-center px-2 py-0.5 rounded text-xs font-medium ${cls}`}>{label}</span>;
}

function SuggestionCard({
  suggestion,
  onUpdate,
  onPublish,
}: {
  suggestion: Suggestion;
  onUpdate: (id: string, patch: { status?: string; suggested_title?: string; suggested_content?: string }) => void;
  onPublish: (id: string) => void;
}) {
  const [expanded, setExpanded] = useState(false);
  const [editing, setEditing] = useState(false);
  const [title, setTitle] = useState(suggestion.suggested_title);
  const [content, setContent] = useState(suggestion.suggested_content);

  const handleSave = () => {
    onUpdate(suggestion.id, { suggested_title: title, suggested_content: content });
    setEditing(false);
  };

  return (
    <div className="bg-card border border-border rounded-lg p-5 space-y-3">
      <div className="flex items-start justify-between gap-3">
        <div className="flex-1 min-w-0">
          <div className="flex items-center gap-2 flex-wrap">
            <span className="text-xs font-mono text-muted-foreground/60 uppercase tracking-wide">{suggestion.topic}</span>
            <StatusBadge status={suggestion.status} />
            <span className="text-xs text-muted-foreground/60">{suggestion.question_count} questions</span>
          </div>
          {editing ? (
            <input
              className="mt-1 w-full text-sm font-semibold text-foreground border border-primary/30 rounded px-2 py-1 bg-background focus:outline-none focus:ring-1 focus:ring-primary/50"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
            />
          ) : (
            <h3 className="mt-1 text-sm font-semibold text-foreground truncate">{suggestion.suggested_title}</h3>
          )}
        </div>
        <button
          onClick={() => setExpanded((v) => !v)}
          className="text-muted-foreground/60 hover:text-muted-foreground flex-shrink-0"
          aria-label={expanded ? "Collapse" : "Expand"}
        >
          {expanded ? <ChevronUp size={16} /> : <ChevronDown size={16} />}
        </button>
      </div>

      {expanded && (
        <div className="space-y-3">
          {/* Sample questions */}
          {suggestion.sample_questions.length > 0 && (
            <div>
              <p className="text-xs font-medium text-muted-foreground mb-1">Sample questions users asked:</p>
              <ul className="space-y-1">
                {suggestion.sample_questions.map((q, i) => (
                  <li key={i} className="text-xs text-muted-foreground bg-muted/50 rounded px-2 py-1">
                    {q}
                  </li>
                ))}
              </ul>
            </div>
          )}

          {/* Suggested content */}
          <div>
            <p className="text-xs font-medium text-muted-foreground mb-1">Suggested FAQ content:</p>
            {editing ? (
              <textarea
                className="w-full text-sm text-foreground/80 border border-primary/30 rounded px-2 py-1.5 bg-background focus:outline-none focus:ring-1 focus:ring-primary/50 resize-y min-h-[120px]"
                value={content}
                onChange={(e) => setContent(e.target.value)}
              />
            ) : (
              <p className="text-sm text-foreground/80 whitespace-pre-wrap leading-relaxed">{suggestion.suggested_content}</p>
            )}
          </div>

          {/* Actions */}
          <div className="flex flex-wrap gap-2 pt-1">
            {editing ? (
              <>
                <button
                  onClick={handleSave}
                  className="inline-flex items-center gap-1.5 text-xs font-medium bg-primary text-primary-foreground px-3 py-1.5 rounded hover:bg-primary/90"
                >
                  Save changes
                </button>
                <button
                  onClick={() => { setEditing(false); setTitle(suggestion.suggested_title); setContent(suggestion.suggested_content); }}
                  className="inline-flex items-center gap-1.5 text-xs font-medium border border-border text-muted-foreground px-3 py-1.5 rounded hover:bg-muted/50"
                >
                  Cancel
                </button>
              </>
            ) : (
              <>
                {suggestion.status !== "published" && (
                  <button
                    onClick={() => setEditing(true)}
                    className="inline-flex items-center gap-1.5 text-xs font-medium border border-border text-muted-foreground px-3 py-1.5 rounded hover:bg-muted/50"
                  >
                    <Edit2 size={12} /> Edit
                  </button>
                )}
                {(suggestion.status === "pending" || suggestion.status === "rejected") && (
                  <button
                    onClick={() => onUpdate(suggestion.id, { status: "approved" })}
                    className="inline-flex items-center gap-1.5 text-xs font-medium bg-primary text-primary-foreground px-3 py-1.5 rounded hover:bg-primary/90"
                  >
                    <CheckCircle size={12} /> Approve
                  </button>
                )}
                {(suggestion.status === "pending" || suggestion.status === "approved") && (
                  <button
                    onClick={() => onUpdate(suggestion.id, { status: "rejected" })}
                    className="inline-flex items-center gap-1.5 text-xs font-medium border border-destructive/30 text-destructive px-3 py-1.5 rounded hover:bg-destructive/10"
                  >
                    <XCircle size={12} /> Reject
                  </button>
                )}
                {suggestion.status === "approved" && (
                  <button
                    onClick={() => onPublish(suggestion.id)}
                    className="inline-flex items-center gap-1.5 text-xs font-medium bg-emerald-600 text-white px-3 py-1.5 rounded hover:bg-emerald-700"
                  >
                    <Upload size={12} /> Publish to Knowledge Base
                  </button>
                )}
                {suggestion.status === "published" && suggestion.published_document_id && (
                  <span className="text-xs text-emerald-400 bg-emerald-500/10 border border-emerald-500/20 rounded px-2 py-1">
                    Published as document
                  </span>
                )}
              </>
            )}
          </div>
        </div>
      )}

      {!expanded && suggestion.status === "approved" && (
        <div className="flex gap-2">
          <button
            onClick={() => onPublish(suggestion.id)}
            className="inline-flex items-center gap-1.5 text-xs font-medium bg-emerald-600 text-white px-3 py-1.5 rounded hover:bg-emerald-700"
          >
            <Upload size={12} /> Publish
          </button>
          <button
            onClick={() => onUpdate(suggestion.id, { status: "rejected" })}
            className="inline-flex items-center gap-1.5 text-xs font-medium border border-border text-muted-foreground px-3 py-1.5 rounded hover:bg-muted/50"
          >
            Reject
          </button>
        </div>
      )}
    </div>
  );
}

export default function SuggestionsPage() {
  const { projectId, token } = useAuth();
  const qc = useQueryClient();
  const [activeTab, setActiveTab] = useState<StatusTab>("pending");
  const [generating, setGenerating] = useState(false);
  const [genResult, setGenResult] = useState<{ created: number } | null>(null);

  const authHeaders = { Authorization: `Bearer ${token}` };

  const { data, isLoading } = useQuery({
    queryKey: ["suggestions", projectId, activeTab],
    enabled: !!projectId && !!token,
    queryFn: async () => {
      const res = await fetch(`/api/projects/${projectId}/suggestions?status=${activeTab}`, {
        headers: authHeaders,
      });
      if (!res.ok) throw new Error(await res.text());
      return res.json() as Promise<{ items: Suggestion[] }>;
    },
  });

  const updateMutation = useMutation({
    mutationFn: async ({ id, patch }: { id: string; patch: object }) => {
      const res = await fetch(`/api/projects/${projectId}/suggestions/${id}`, {
        method: "PUT",
        headers: { ...authHeaders, "Content-Type": "application/json" },
        body: JSON.stringify(patch),
      });
      if (!res.ok) throw new Error(await res.text());
      return res.json();
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["suggestions", projectId] });
    },
  });

  const publishMutation = useMutation({
    mutationFn: async (id: string) => {
      const res = await fetch(`/api/projects/${projectId}/suggestions/${id}/publish`, {
        method: "POST",
        headers: authHeaders,
      });
      if (!res.ok) throw new Error(await res.text());
      return res.json();
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["suggestions", projectId] });
    },
  });

  const handleGenerate = async () => {
    setGenerating(true);
    setGenResult(null);
    try {
      const res = await fetch(`/api/projects/${projectId}/suggestions/generate`, {
        method: "POST",
        headers: authHeaders,
      });
      if (!res.ok) throw new Error(await res.text());
      const json = await res.json();
      setGenResult({ created: json.created });
      qc.invalidateQueries({ queryKey: ["suggestions", projectId] });
    } catch (e) {
      console.error(e);
    } finally {
      setGenerating(false);
    }
  };

  const items = data?.items ?? [];

  return (
    <div className="p-6 max-w-4xl mx-auto space-y-6">
      {/* Header — matches the dashboard standard (customization / behavior /
          team): title text-2xl→3xl, description text-sm→base mt-1.5, primary
          action as a rounded-full pill that goes full-width on mobile. */}
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-2xl sm:text-3xl font-semibold tracking-tight">Knowledge Gaps</h1>
          <p className="text-sm sm:text-base text-muted-foreground mt-1.5">
            AI-generated FAQ suggestions based on unanswered questions from your users.
          </p>
        </div>
        <button
          onClick={handleGenerate}
          disabled={generating}
          className="inline-flex items-center justify-center gap-2 bg-primary text-primary-foreground text-sm font-medium rounded-full px-5 py-2 h-10 hover:bg-primary/90 disabled:opacity-50 w-full sm:w-auto"
        >
          <RefreshCw size={14} className={generating ? "animate-spin" : ""} />
          {generating ? "Analysing…" : "Generate Suggestions"}
        </button>
      </div>

      {genResult && (
        <div className="bg-primary/10 border border-primary/20 rounded-lg px-4 py-3 text-sm text-primary">
          {genResult.created === 0
            ? "No new suggestions — not enough low-confidence queries yet, or all topics are already covered."
            : `Created ${genResult.created} new suggestion${genResult.created !== 1 ? "s" : ""}.`}
        </div>
      )}

      {/* Tabs */}
      <div className="border-b border-border">
        <nav className="flex gap-6">
          {STATUS_TABS.map((tab) => (
            <button
              key={tab}
              onClick={() => setActiveTab(tab)}
              className={`pb-3 text-sm font-medium capitalize border-b-2 transition-colors ${
                activeTab === tab
                  ? "border-primary text-primary"
                  : "border-transparent text-muted-foreground hover:text-foreground"
              }`}
            >
              {tab}
            </button>
          ))}
        </nav>
      </div>

      {/* List */}
      {isLoading ? (
        <div className="space-y-3">
          {[1, 2, 3].map((i) => (
            <div key={i} className="h-24 bg-muted rounded-lg animate-pulse" />
          ))}
        </div>
      ) : items.length === 0 ? (
        <div className="text-center py-16 text-muted-foreground">
          <Lightbulb className="mx-auto mb-3 text-muted-foreground/40" size={40} />
          <p className="text-sm">No {activeTab} suggestions.</p>
          {activeTab === "pending" && (
            <p className="text-xs mt-1 text-muted-foreground/60">
              Click "Generate Suggestions" to analyse recent unanswered queries.
            </p>
          )}
        </div>
      ) : (
        <div className="space-y-3">
          {items.map((s) => (
            <SuggestionCard
              key={s.id}
              suggestion={s}
              onUpdate={(id, patch) => updateMutation.mutate({ id, patch })}
              onPublish={(id) => publishMutation.mutate(id)}
            />
          ))}
        </div>
      )}
    </div>
  );
}
