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
    pending: { label: "Pending", cls: "bg-yellow-100 text-yellow-800" },
    approved: { label: "Approved", cls: "bg-blue-100 text-blue-800" },
    rejected: { label: "Rejected", cls: "bg-red-100 text-red-800" },
    published: { label: "Published", cls: "bg-green-100 text-green-800" },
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
    <div className="bg-white border border-gray-200 rounded-lg p-5 space-y-3">
      <div className="flex items-start justify-between gap-3">
        <div className="flex-1 min-w-0">
          <div className="flex items-center gap-2 flex-wrap">
            <span className="text-xs font-mono text-gray-400 uppercase tracking-wide">{suggestion.topic}</span>
            <StatusBadge status={suggestion.status} />
            <span className="text-xs text-gray-400">{suggestion.question_count} questions</span>
          </div>
          {editing ? (
            <input
              className="mt-1 w-full text-sm font-semibold text-gray-900 border border-blue-300 rounded px-2 py-1 focus:outline-none focus:ring-1 focus:ring-blue-500"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
            />
          ) : (
            <h3 className="mt-1 text-sm font-semibold text-gray-900 truncate">{suggestion.suggested_title}</h3>
          )}
        </div>
        <button
          onClick={() => setExpanded((v) => !v)}
          className="text-gray-400 hover:text-gray-600 flex-shrink-0"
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
              <p className="text-xs font-medium text-gray-500 mb-1">Sample questions users asked:</p>
              <ul className="space-y-1">
                {suggestion.sample_questions.map((q, i) => (
                  <li key={i} className="text-xs text-gray-600 bg-gray-50 rounded px-2 py-1">
                    {q}
                  </li>
                ))}
              </ul>
            </div>
          )}

          {/* Suggested content */}
          <div>
            <p className="text-xs font-medium text-gray-500 mb-1">Suggested FAQ content:</p>
            {editing ? (
              <textarea
                className="w-full text-sm text-gray-700 border border-blue-300 rounded px-2 py-1.5 focus:outline-none focus:ring-1 focus:ring-blue-500 resize-y min-h-[120px]"
                value={content}
                onChange={(e) => setContent(e.target.value)}
              />
            ) : (
              <p className="text-sm text-gray-700 whitespace-pre-wrap leading-relaxed">{suggestion.suggested_content}</p>
            )}
          </div>

          {/* Actions */}
          <div className="flex flex-wrap gap-2 pt-1">
            {editing ? (
              <>
                <button
                  onClick={handleSave}
                  className="inline-flex items-center gap-1.5 text-xs font-medium bg-blue-600 text-white px-3 py-1.5 rounded hover:bg-blue-700"
                >
                  Save changes
                </button>
                <button
                  onClick={() => { setEditing(false); setTitle(suggestion.suggested_title); setContent(suggestion.suggested_content); }}
                  className="inline-flex items-center gap-1.5 text-xs font-medium border border-gray-300 text-gray-600 px-3 py-1.5 rounded hover:bg-gray-50"
                >
                  Cancel
                </button>
              </>
            ) : (
              <>
                {suggestion.status !== "published" && (
                  <button
                    onClick={() => setEditing(true)}
                    className="inline-flex items-center gap-1.5 text-xs font-medium border border-gray-300 text-gray-600 px-3 py-1.5 rounded hover:bg-gray-50"
                  >
                    <Edit2 size={12} /> Edit
                  </button>
                )}
                {(suggestion.status === "pending" || suggestion.status === "rejected") && (
                  <button
                    onClick={() => onUpdate(suggestion.id, { status: "approved" })}
                    className="inline-flex items-center gap-1.5 text-xs font-medium bg-blue-600 text-white px-3 py-1.5 rounded hover:bg-blue-700"
                  >
                    <CheckCircle size={12} /> Approve
                  </button>
                )}
                {(suggestion.status === "pending" || suggestion.status === "approved") && (
                  <button
                    onClick={() => onUpdate(suggestion.id, { status: "rejected" })}
                    className="inline-flex items-center gap-1.5 text-xs font-medium border border-red-300 text-red-600 px-3 py-1.5 rounded hover:bg-red-50"
                  >
                    <XCircle size={12} /> Reject
                  </button>
                )}
                {suggestion.status === "approved" && (
                  <button
                    onClick={() => onPublish(suggestion.id)}
                    className="inline-flex items-center gap-1.5 text-xs font-medium bg-green-600 text-white px-3 py-1.5 rounded hover:bg-green-700"
                  >
                    <Upload size={12} /> Publish to Knowledge Base
                  </button>
                )}
                {suggestion.status === "published" && suggestion.published_document_id && (
                  <span className="text-xs text-green-700 bg-green-50 border border-green-200 rounded px-2 py-1">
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
            className="inline-flex items-center gap-1.5 text-xs font-medium bg-green-600 text-white px-3 py-1.5 rounded hover:bg-green-700"
          >
            <Upload size={12} /> Publish
          </button>
          <button
            onClick={() => onUpdate(suggestion.id, { status: "rejected" })}
            className="inline-flex items-center gap-1.5 text-xs font-medium border border-gray-300 text-gray-500 px-3 py-1.5 rounded hover:bg-gray-50"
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
      {/* Header */}
      <div className="flex items-center justify-between">
        <div>
          <div className="flex items-center gap-2">
            <Lightbulb className="text-yellow-500" size={20} />
            <h1 className="text-xl font-semibold text-gray-900">Knowledge Gaps</h1>
          </div>
          <p className="mt-1 text-sm text-gray-500">
            AI-generated FAQ suggestions based on unanswered questions from your users.
          </p>
        </div>
        <button
          onClick={handleGenerate}
          disabled={generating}
          className="inline-flex items-center gap-2 bg-blue-600 text-white text-sm font-medium px-4 py-2 rounded-lg hover:bg-blue-700 disabled:opacity-50"
        >
          <RefreshCw size={14} className={generating ? "animate-spin" : ""} />
          {generating ? "Analysing…" : "Generate Suggestions"}
        </button>
      </div>

      {genResult && (
        <div className="bg-blue-50 border border-blue-200 rounded-lg px-4 py-3 text-sm text-blue-800">
          {genResult.created === 0
            ? "No new suggestions — not enough low-confidence queries yet, or all topics are already covered."
            : `Created ${genResult.created} new suggestion${genResult.created !== 1 ? "s" : ""}.`}
        </div>
      )}

      {/* Tabs */}
      <div className="border-b border-gray-200">
        <nav className="flex gap-6">
          {STATUS_TABS.map((tab) => (
            <button
              key={tab}
              onClick={() => setActiveTab(tab)}
              className={`pb-3 text-sm font-medium capitalize border-b-2 transition-colors ${
                activeTab === tab
                  ? "border-blue-600 text-blue-600"
                  : "border-transparent text-gray-500 hover:text-gray-700"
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
            <div key={i} className="h-24 bg-gray-100 rounded-lg animate-pulse" />
          ))}
        </div>
      ) : items.length === 0 ? (
        <div className="text-center py-16 text-gray-500">
          <Lightbulb className="mx-auto mb-3 text-gray-300" size={40} />
          <p className="text-sm">No {activeTab} suggestions.</p>
          {activeTab === "pending" && (
            <p className="text-xs mt-1 text-gray-400">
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
