import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { motion, AnimatePresence } from "framer-motion";
import {
  UploadCloud, FileText, CheckCircle2, Trash2, AlertCircle,
  Loader2, RefreshCcw, Database, Sparkles, FileCheck, Globe, Link2,
  RefreshCw, Clock, Eye, Pencil, Save, X,
} from "lucide-react";
import { useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Textarea } from "@/components/ui/textarea";
import { useAuth } from "@/hooks/useAuth";
import { usePlan } from "@/hooks/usePlan";
import { useToast } from "@/hooks/use-toast";
import { parseApiError } from "@/lib/api-error";

const API = "/api/documents";
const UPLOAD_URL = "/api/documents/upload";
const SCRAPE_URL = "/api/documents/scrape";
// Vercel rejects request bodies over 4.5 MB before they reach the server, so
// files are capped at 4 MB (leaving room for multipart overhead) and sent one
// per request. Override at build time with VITE_UPLOAD_MAX_MB on hosts without
// that limit. The server enforces its own cap via UPLOAD_MAX_SIZE_MB.
const MAX_FILE_SIZE_MB = Number(import.meta.env.VITE_UPLOAD_MAX_MB) || 4;
const MAX_FILE_SIZE_BYTES = MAX_FILE_SIZE_MB * 1024 * 1024;
const ALLOWED_EXTENSIONS = [".pdf", ".docx", ".xlsx", ".csv", ".tsv", ".txt", ".log", ".md", ".markdown", ".html", ".htm", ".xml", ".json", ".yaml", ".yml"];

function isAllowedFile(file: File): boolean {
  const name = file.name.toLowerCase();
  return ALLOWED_EXTENSIONS.some((ext) => name.endsWith(ext));
}

function validateFiles(files: File[]): string | null {
  for (const f of files) {
    if (!isAllowedFile(f)) return `"${f.name}" has an unsupported format. Use PDF, DOCX, XLSX, CSV/TSV, TXT, MD, HTML, XML, JSON, or YAML.`;
    if (f.size > MAX_FILE_SIZE_BYTES) return `"${f.name}" is too large. Maximum size is ${MAX_FILE_SIZE_MB}MB.`;
  }
  return null;
}

type DocStatus = "uploaded" | "processing" | "embedding" | "done" | "error";
type SyncStatus = "none" | "scheduled" | "syncing" | "synced" | "failed";

interface DocumentRow {
  id: string;
  name: string;
  status: DocStatus;
  created_at: string;
  size_bytes?: number | null;
  chunks_total?: number;
  chunks_embedded?: number;
  error_message?: string | null;
  source_url?: string | null;
  sync_interval_hours?: number | null;
  last_synced_at?: string | null;
  next_sync_at?: string | null;
  sync_status?: SyncStatus;
}

const SYNC_INTERVAL_OPTIONS: { label: string; value: number | null }[] = [
  { label: "No auto-sync", value: null },
  { label: "Every 6 hours",  value: 6   },
  { label: "Every 12 hours", value: 12  },
  { label: "Every 24 hours", value: 24  },
  { label: "Every 2 days",   value: 48  },
  { label: "Every 3 days",   value: 72  },
  { label: "Weekly",         value: 168 },
];

function formatNextSync(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso);
  const diff = d.getTime() - Date.now();
  if (diff < 0) return "Due now";
  const h = Math.floor(diff / 3600000);
  const m = Math.floor((diff % 3600000) / 60000);
  if (h > 0) return `in ${h}h ${m}m`;
  return `in ${m}m`;
}

function formatSize(bytes: number | null | undefined): string {
  if (bytes == null) return "—";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function fileTypeStyle(name: string) {
  const ext = name.split(".").pop()?.toLowerCase();
  switch (ext) {
    case "pdf":  return { color: "text-red-400",    bg: "bg-red-500/10",    label: "PDF"  };
    case "docx": return { color: "text-blue-400",   bg: "bg-blue-500/10",   label: "DOCX" };
    case "csv":  return { color: "text-emerald-400",bg: "bg-emerald-500/10",label: "CSV"  };
    case "txt":  return { color: "text-amber-400",  bg: "bg-amber-500/10",  label: "TXT"  };
    default:     return { color: "text-muted-foreground", bg: "bg-muted", label: (ext?.toUpperCase() ?? "FILE") };
  }
}

// ── Preview types ────────────────────────────────────────────────────────────
interface ChunkPreview {
  chunk_index: number;
  text: string;
  has_embedding: boolean;
}

interface ParsingInfo {
  format: string;
  word_count: number;
  pages: number | null;
  rows: number | null;
}

interface PreviewData {
  parsed_text: string;
  chunks: ChunkPreview[];
  total_chunks: number;
  page: number;
  parsing_info: ParsingInfo;
}

// ── Document preview dialog ───────────────────────────────────────────────────
function DocumentPreviewDialog({
  docId,
  docName,
  token,
  onClose,
}: {
  docId: string;
  docName: string;
  token: string | null;
  onClose: () => void;
}) {
  const [activeTab, setActiveTab] = useState<"text" | "chunks">("text");
  const [chunksPage, setChunksPage] = useState(0);
  const [editing, setEditing] = useState(false);
  const [editText, setEditText] = useState("");
  const [saving, setSaving] = useState(false);
  const { toast } = useToast();
  const qc = useQueryClient();

  const { data, isLoading, isError } = useQuery<PreviewData>({
    queryKey: ["/api/documents", docId, "preview", chunksPage],
    queryFn: async () => {
      const res = await fetch(`/api/documents/${docId}/preview?page=${chunksPage}`, {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
      });
      if (!res.ok) throw new Error("Failed to load preview");
      return res.json();
    },
  });

  const totalChunksPages = data ? Math.ceil(data.total_chunks / 50) : 1;
  // The preview text is capped at 50,000 chars server-side; editing a truncated
  // doc would silently drop the tail, so we only allow editing the full text.
  const truncated = (data?.parsed_text?.length ?? 0) >= 50_000;

  function startEdit() { setEditText(data?.parsed_text ?? ""); setEditing(true); }
  function cancelEdit() { setEditing(false); setEditText(data?.parsed_text ?? ""); }
  async function saveEdit() {
    setSaving(true);
    try {
      const res = await fetch(`/api/documents/${docId}/reembed`, {
        method: "POST",
        headers: { "Content-Type": "application/json", ...(token ? { Authorization: `Bearer ${token}` } : {}) },
        body: JSON.stringify({ text: editText }),
      });
      if (!res.ok) throw new Error(await parseApiError(res));
      await res.json();
      // Refetch the preview (chunks rebuilt) and the document list (chunk counts).
      await qc.invalidateQueries({ queryKey: ["/api/documents", docId, "preview"] });
      qc.invalidateQueries({ queryKey: ["/api/documents"] });
      setEditing(false);
      toast({ title: "Training data updated", description: "Your chatbot now answers from the edited content." });
    } catch (e) {
      toast({ title: "Update failed", description: e instanceof Error ? e.message : "Could not update the training data.", variant: "destructive" });
    } finally {
      setSaving(false);
    }
  }

  return (
    <Dialog open onOpenChange={(open) => { if (!open) onClose(); }}>
      <DialogContent className="max-w-3xl flex flex-col gap-0 p-0 overflow-hidden" style={{ height: "82vh" }}>
        <DialogHeader className="px-6 pt-5 pb-3 border-b border-border shrink-0">
          <DialogTitle className="flex items-center gap-2 text-base">
            <FileText className="w-4 h-4 text-muted-foreground" />
            <span className="truncate max-w-[32rem]">{docName}</span>
          </DialogTitle>
          {data && (
            <div className="flex items-center gap-2 text-xs text-muted-foreground mt-1 flex-wrap">
              <span className="font-semibold text-foreground uppercase text-[10px] tracking-wide bg-muted px-1.5 py-0.5 rounded">
                {data.parsing_info.format}
              </span>
              <span>{data.parsing_info.word_count.toLocaleString()} words</span>
              <span>·</span>
              <span>{data.total_chunks} chunk{data.total_chunks !== 1 ? "s" : ""}</span>
              {data.parsing_info.pages != null && (
                <><span>·</span><span>{data.parsing_info.pages} pages</span></>
              )}
              {data.parsing_info.rows != null && (
                <><span>·</span><span>{data.parsing_info.rows.toLocaleString()} rows</span></>
              )}
            </div>
          )}
        </DialogHeader>

        <div className="flex-1 min-h-0 flex flex-col px-6 pb-6 pt-4">
          {isLoading && (
            <div className="flex-1 flex items-center justify-center">
              <Loader2 className="w-6 h-6 animate-spin text-muted-foreground" />
            </div>
          )}
          {isError && (
            <div className="flex-1 flex items-center justify-center gap-2 text-sm text-destructive">
              <AlertCircle className="w-4 h-4" /> Failed to load preview
            </div>
          )}
          {data && !isLoading && (
            <Tabs
              value={activeTab}
              onValueChange={(v) => setActiveTab(v as "text" | "chunks")}
              className="flex-1 min-h-0 flex flex-col"
            >
              <TabsList className="w-fit shrink-0 mb-3">
                <TabsTrigger value="text">Parsed Text</TabsTrigger>
                <TabsTrigger value="chunks" className="gap-1.5">
                  Chunks
                  <span className="text-[10px] bg-muted text-muted-foreground px-1.5 py-0.5 rounded-full font-mono">
                    {data.total_chunks}
                  </span>
                </TabsTrigger>
              </TabsList>

              {/* ── Text tab ───────────────────────────────────────────── */}
              <TabsContent value="text" className="flex-1 min-h-0 mt-0 data-[state=active]:flex data-[state=active]:flex-col gap-2">
                {!editing ? (
                  <>
                    <ScrollArea className="flex-1 rounded-lg border border-border bg-muted/20">
                      <pre className="p-4 text-xs font-mono whitespace-pre-wrap break-words leading-relaxed text-foreground/80">
                        {data.parsed_text || "(No text was extracted from this document)"}
                        {truncated
                          ? "\n\n[ Showing first 50,000 characters. Document may contain more content. ]"
                          : ""}
                      </pre>
                    </ScrollArea>
                    <div className="flex items-center justify-between shrink-0">
                      <p className="text-[11px] text-muted-foreground">
                        Edit this text to correct or add content. Your chatbot re-learns instantly.
                      </p>
                      <Button
                        variant="outline" size="sm" className="gap-1.5"
                        onClick={startEdit}
                        disabled={truncated || !data.parsed_text}
                        title={truncated ? "Editing is available for documents under 50,000 characters." : "Edit the parsed text"}
                      >
                        <Pencil className="w-3.5 h-3.5" /> Edit
                      </Button>
                    </div>
                  </>
                ) : (
                  <>
                    <div className="relative flex-1 min-h-0">
                      <Textarea
                        value={editText}
                        onChange={(e) => setEditText(e.target.value)}
                        disabled={saving}
                        spellCheck
                        className="h-full w-full resize-none rounded-lg border-border bg-background p-4 text-sm leading-relaxed font-sans"
                        placeholder="Edit your training content…"
                      />
                      {saving && (
                        <div className="absolute inset-0 flex flex-col items-center justify-center gap-2 rounded-lg bg-background/80 backdrop-blur-sm">
                          <Loader2 className="w-6 h-6 animate-spin text-primary" />
                          <p className="text-sm font-medium">Updating your training data…</p>
                          <p className="text-xs text-muted-foreground">Re-chunking and re-embedding your edits.</p>
                        </div>
                      )}
                    </div>
                    <div className="flex items-center justify-end gap-2 shrink-0">
                      <Button variant="ghost" size="sm" onClick={cancelEdit} disabled={saving}>
                        <X className="w-3.5 h-3.5 mr-1" /> Cancel
                      </Button>
                      <Button
                        size="sm" className="gap-1.5"
                        onClick={saveEdit}
                        disabled={saving || editText.trim().length === 0}
                      >
                        {saving ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Save className="w-3.5 h-3.5" />}
                        Save Changes
                      </Button>
                    </div>
                  </>
                )}
              </TabsContent>

              {/* ── Chunks tab ─────────────────────────────────────────── */}
              <TabsContent value="chunks" className="flex-1 min-h-0 mt-0 data-[state=active]:flex data-[state=active]:flex-col gap-3">
                <ScrollArea className="flex-1 rounded-lg">
                  <div className="space-y-2 pr-1">
                    {data.chunks.map((chunk) => (
                      <div
                        key={chunk.chunk_index}
                        className={`rounded-lg border p-3 transition-colors ${
                          chunk.has_embedding
                            ? "border-emerald-500/20 bg-emerald-500/[0.04] hover:border-emerald-500/30"
                            : "border-amber-500/20 bg-amber-500/[0.04] hover:border-amber-500/30"
                        }`}
                      >
                        <div className="flex items-center gap-2 mb-1.5">
                          <span className="text-[10px] font-mono text-muted-foreground bg-muted px-1.5 py-0.5 rounded">
                            #{chunk.chunk_index}
                          </span>
                          {chunk.has_embedding ? (
                            <span className="flex items-center gap-1 text-[10px] text-emerald-400 font-medium">
                              <Sparkles className="w-2.5 h-2.5" /> Embedded
                            </span>
                          ) : (
                            <span className="flex items-center gap-1 text-[10px] text-amber-500 font-medium">
                              <AlertCircle className="w-2.5 h-2.5" /> No embedding
                            </span>
                          )}
                          <span className="ml-auto text-[10px] text-muted-foreground font-mono">
                            {chunk.text.length} chars
                          </span>
                        </div>
                        <p className="text-xs text-muted-foreground leading-relaxed line-clamp-4 whitespace-pre-wrap">
                          {chunk.text}
                        </p>
                      </div>
                    ))}
                  </div>
                </ScrollArea>

                {totalChunksPages > 1 && (
                  <div className="flex items-center justify-between shrink-0 pt-1 border-t border-border">
                    <span className="text-xs text-muted-foreground">
                      Page {chunksPage + 1} of {totalChunksPages}
                    </span>
                    <div className="flex gap-2">
                      <Button
                        variant="outline" size="sm"
                        onClick={() => setChunksPage((p) => Math.max(0, p - 1))}
                        disabled={chunksPage === 0 || isLoading}
                      >
                        Previous
                      </Button>
                      <Button
                        variant="outline" size="sm"
                        onClick={() => setChunksPage((p) => Math.min(totalChunksPages - 1, p + 1))}
                        disabled={chunksPage >= totalChunksPages - 1 || isLoading}
                      >
                        Next
                      </Button>
                    </div>
                  </div>
                )}
              </TabsContent>
            </Tabs>
          )}
        </div>
      </DialogContent>
    </Dialog>
  );
}

// ── Embedding progress bar ──────────────────────────────────────────────────
function EmbedProgress({ embedded, total }: { embedded: number; total: number }) {
  const pct = total > 0 ? Math.round((embedded / total) * 100) : 0;
  return (
    <div className="w-full space-y-1 mt-1.5">
      <div className="flex justify-between text-[10px] text-muted-foreground">
        <span className="flex items-center gap-1">
          <Sparkles className="w-2.5 h-2.5 text-primary animate-pulse" />
          Embedding chunks…
        </span>
        <span className="font-mono">{embedded}/{total} · {pct}%</span>
      </div>
      <div className="h-1 bg-muted rounded-full overflow-hidden">
        <motion.div
          className="h-full bg-gradient-to-r from-primary to-violet-400 rounded-full"
          initial={{ width: "0%" }}
          animate={{ width: `${pct}%` }}
          transition={{ duration: 0.5, ease: "easeOut" }}
        />
      </div>
    </div>
  );
}

// ── Stat card ───────────────────────────────────────────────────────────────
function StatCard({
  icon: Icon, label, value, color,
}: {
  icon: React.ElementType; label: string; value: number; color: string;
}) {
  return (
    <div className="glass-card rounded-xl border-border px-4 py-3 flex items-center gap-3">
      <div className={`w-8 h-8 rounded-lg flex items-center justify-center ${color}`}>
        <Icon className="w-4 h-4" />
      </div>
      <div>
        <p className="text-xs text-muted-foreground leading-none">{label}</p>
        <p className="text-lg font-semibold leading-tight mt-0.5">{value}</p>
      </div>
    </div>
  );
}

// ── Format badge ────────────────────────────────────────────────────────────
function FormatBadge({ label, color }: { label: string; color: string }) {
  return (
    <span className={`px-2 py-0.5 rounded-md text-[10px] font-semibold uppercase tracking-wide border border-border bg-muted/20 ${color}`}>
      {label}
    </span>
  );
}

// ── Main component ──────────────────────────────────────────────────────────
export default function FileUpload() {
  const queryClient = useQueryClient();
  const { projectId, token } = useAuth();
  const { canUse } = usePlan();
  const pid = projectId ?? "";
  const fileInputRef = useRef<HTMLInputElement>(null);
  const [isDragging, setIsDragging] = useState(false);
  const [validationError, setValidationError] = useState<string | null>(null);
  const [page, setPage] = useState(0);
  const limit = 50;
  const [activeTab, setActiveTab] = useState<"files" | "url">("files");
  const [scrapeUrl, setScrapeUrl] = useState("");
  const [scrapeMode, setScrapeMode] = useState<"single" | "sitemap">("single");
  const [scrapeError, setScrapeError] = useState<string | null>(null);
  const [syncInterval, setSyncInterval] = useState<number | null>(null);
  const [previewDocId, setPreviewDocId] = useState<string | null>(null);
  const [confirmDelete, setConfirmDelete] = useState<{ id: string; name: string } | null>(null);
  const { toast } = useToast();

  const { data, isLoading, isError } = useQuery<{
    items: DocumentRow[];
    total: number;
    limit: number;
    offset: number;
  }>({
    queryKey: [API, page, limit, pid],
    enabled: !!pid,
    queryFn: async () => {
      const params = new URLSearchParams({ limit: String(limit), offset: String(page * limit), project_id: pid });
      const res = await fetch(`${API}?${params}`, {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({ detail: res.statusText }));
        throw new Error(typeof err.detail === "string" ? err.detail : JSON.stringify(err.detail));
      }
      return res.json();
    },
    refetchInterval: (query) => {
      const list = (query.state.data as { items?: DocumentRow[] } | undefined)?.items;
      const hasProcessing = list?.some(
        (d) =>
          d.status === "uploaded" || d.status === "processing" || d.status === "embedding" ||
          (typeof d.chunks_total === "number" && typeof d.chunks_embedded === "number" &&
           d.chunks_total > 0 && d.chunks_embedded < d.chunks_total)
      );
      return hasProcessing ? 2000 : false;
    },
  });

  const documents = data?.items ?? [];
  const total = data?.total ?? 0;
  const totalPages = Math.ceil(total / limit) || 1;

  const uploadMutation = useMutation({
    mutationFn: async (files: File[]) => {
      if (!pid) throw new Error("No project selected. Please refresh the page.");
      const url = `${UPLOAD_URL}?project_id=${encodeURIComponent(pid)}`;
      // One request per file keeps each request body under the host's limit.
      const uploaded: DocumentRow[] = [];
      for (const file of files) {
        const form = new FormData();
        form.append("files", file);
        const res = await fetch(url, { method: "POST", body: form, headers: token ? { Authorization: `Bearer ${token}` } : {} });
        if (!res.ok) {
          const reason = res.status === 413
            ? `"${file.name}" is too large. Maximum size is ${MAX_FILE_SIZE_MB}MB.`
            : await parseApiError(res);
          // Files sent before this one are already saved; refresh so they show up.
          if (uploaded.length) queryClient.invalidateQueries({ queryKey: [API] });
          throw new Error(reason);
        }
        uploaded.push(...((await res.json()) as DocumentRow[]));
      }
      return uploaded;
    },
    onSuccess: () => { setValidationError(null); queryClient.invalidateQueries({ queryKey: [API] }); },
  });

  const deleteMutation = useMutation({
    mutationFn: async (id: string) => {
      const res = await fetch(`${API}/${id}`, { method: "DELETE", headers: token ? { Authorization: `Bearer ${token}` } : {} });
      if (!res.ok) throw new Error(await parseApiError(res));
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: [API] });
      toast({ title: "File deleted", description: "The file and its trained data have been permanently removed." });
    },
    onError: (e) => {
      toast({ title: "Delete failed", description: e instanceof Error ? e.message : "Could not delete the file.", variant: "destructive" });
    },
  });

  const reprocessMutation = useMutation({
    mutationFn: async (id: string) => {
      const res = await fetch(`${API}/${id}/reprocess`, { method: "POST", headers: token ? { Authorization: `Bearer ${token}` } : {} });
      if (!res.ok) throw new Error(await parseApiError(res));
      return res.json() as Promise<DocumentRow>;
    },
    onSuccess: () => { queryClient.invalidateQueries({ queryKey: [API] }); },
  });

  const scrapeMutation = useMutation({
    mutationFn: async ({ url, mode, sync_interval_hours }: { url: string; mode: "single" | "sitemap"; sync_interval_hours: number | null }) => {
      if (!pid) throw new Error("No project selected.");
      const res = await fetch(SCRAPE_URL, {
        method: "POST",
        headers: { "Content-Type": "application/json", ...(token ? { Authorization: `Bearer ${token}` } : {}) },
        body: JSON.stringify({ project_id: pid, url, mode, sync_interval_hours }),
      });
      if (!res.ok) throw new Error(await parseApiError(res));
      return res.json();
    },
    onSuccess: () => {
      setScrapeError(null);
      setScrapeUrl("");
      queryClient.invalidateQueries({ queryKey: [API] });
    },
    onError: (e: Error) => setScrapeError(e.message),
  });

  const syncNowMutation = useMutation({
    mutationFn: async (id: string) => {
      const res = await fetch(`${API}/${id}/sync-now`, {
        method: "POST",
        headers: token ? { Authorization: `Bearer ${token}` } : {},
      });
      if (!res.ok) throw new Error(await parseApiError(res));
      return res.json();
    },
    onSuccess: () => queryClient.invalidateQueries({ queryKey: [API] }),
  });

  const handleDragOver = (e: React.DragEvent) => { e.preventDefault(); setIsDragging(true); };
  const handleDragLeave = () => setIsDragging(false);
  const handleDrop = (e: React.DragEvent) => {
    e.preventDefault(); setIsDragging(false); setValidationError(null);
    const all = Array.from(e.dataTransfer.files);
    const dropped = all.filter(isAllowedFile);
    if (dropped.length === 0) { if (all.length > 0) setValidationError("Only document and text files are supported (PDF, DOCX, XLSX, CSV/TSV, TXT, MD, HTML, XML, JSON, YAML)."); return; }
    const err = validateFiles(dropped);
    if (err) { setValidationError(err); return; }
    uploadMutation.mutate(dropped);
  };
  const handleSelectFiles = (e: React.ChangeEvent<HTMLInputElement>) => {
    const selected = e.target.files ? Array.from(e.target.files) : [];
    e.target.value = ""; setValidationError(null);
    if (selected.length === 0) return;
    const err = validateFiles(selected);
    if (err) { setValidationError(err); return; }
    uploadMutation.mutate(selected);
  };

  const doneCount       = documents.filter((d) => d.status === "done").length;
  const processingCount = documents.filter((d) => d.status !== "done" && d.status !== "error" && d.status !== "failed").length;

  return (
    <motion.div initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} className="space-y-8 max-w-4xl">

      {/* Header */}
      <div>
        <h1 className="text-3xl font-semibold tracking-tight">Knowledge Base</h1>
        <p className="text-muted-foreground mt-2">
          Upload documents to train your AI. Processed in seconds and live immediately.
        </p>
      </div>

      {/* ── Tab toggle ──────────────────────────────────────────────────────── */}
      <div className="flex gap-1 p-1 bg-muted/50 rounded-xl w-fit border border-border">
        <button
          onClick={() => setActiveTab("files")}
          className={`px-4 py-1.5 rounded-lg text-sm font-medium transition-all ${activeTab === "files" ? "bg-background shadow-sm text-foreground" : "text-muted-foreground hover:text-foreground"}`}
        >
          <span className="flex items-center gap-1.5"><UploadCloud className="w-3.5 h-3.5" /> Upload Files</span>
        </button>
        <button
          onClick={() => setActiveTab("url")}
          className={`px-4 py-1.5 rounded-lg text-sm font-medium transition-all ${activeTab === "url" ? "bg-background shadow-sm text-foreground" : "text-muted-foreground hover:text-foreground"}`}
        >
          <span className="flex items-center gap-1.5"><Globe className="w-3.5 h-3.5" /> Import from URL</span>
        </button>
      </div>

      {/* ── URL import panel ─────────────────────────────────────────────────── */}
      {activeTab === "url" && !canUse("url_scraping") && (
        <motion.div
          initial={{ opacity: 0, y: 8 }}
          animate={{ opacity: 1, y: 0 }}
          className="glass-card rounded-2xl border-border p-8 flex flex-col items-center justify-center text-center gap-4"
        >
          <div className="w-12 h-12 rounded-2xl bg-primary/10 flex items-center justify-center">
            <Globe className="w-6 h-6 text-primary" />
          </div>
          <div className="space-y-1">
            <p className="font-medium text-foreground">URL scraping requires a Basic plan or higher</p>
            <p className="text-sm text-muted-foreground">Upgrade to import content directly from URLs and sitemaps.</p>
          </div>
          <a
            href="/app/pricing"
            className="inline-flex items-center gap-1.5 px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm font-medium hover:bg-primary/90 transition-colors"
          >
            View Plans
          </a>
        </motion.div>
      )}

      {activeTab === "url" && canUse("url_scraping") && (
        <motion.div
          initial={{ opacity: 0, y: 8 }}
          animate={{ opacity: 1, y: 0 }}
          className="glass-card rounded-2xl border-border p-6 space-y-5"
        >
          <div className="flex items-center gap-2 mb-1">
            <Link2 className="w-4 h-4 text-primary" />
            <span className="font-semibold text-sm">Import from URL</span>
          </div>
          <p className="text-xs text-muted-foreground">Scrape a webpage or an entire sitemap and add it to your knowledge base.</p>

          <div>
            <label className="text-xs font-medium text-muted-foreground uppercase tracking-wider block mb-2">URL</label>
            <input
              type="url"
              value={scrapeUrl}
              onChange={(e) => setScrapeUrl(e.target.value)}
              placeholder="https://example.com/docs"
              className="w-full bg-background border border-input rounded-xl px-3 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-primary/40 transition placeholder:text-muted-foreground/50"
            />
          </div>

          <div>
            <label className="text-xs font-medium text-muted-foreground uppercase tracking-wider block mb-2">Mode</label>
            <div className="flex gap-4">
              {(["single", "sitemap"] as const).map((m) => (
                <label key={m} className="flex items-center gap-2 cursor-pointer">
                  <input
                    type="radio"
                    name="scrape-mode"
                    value={m}
                    checked={scrapeMode === m}
                    onChange={() => setScrapeMode(m)}
                    className="accent-primary"
                  />
                  <span className="text-sm">{m === "single" ? "Single Page" : "Crawl Sitemap"}</span>
                </label>
              ))}
            </div>
            {scrapeMode === "sitemap" && (
              <p className="text-xs text-muted-foreground/70 mt-2">Will fetch the sitemap XML and import up to 50 pages.</p>
            )}
          </div>

          <div>
            <label className="text-xs font-medium text-muted-foreground uppercase tracking-wider block mb-2">Auto-Sync</label>
            <select
              value={syncInterval ?? ""}
              onChange={(e) => setSyncInterval(e.target.value ? Number(e.target.value) : null)}
              className="w-full bg-background border border-input rounded-xl px-3 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-primary/40 transition"
            >
              {SYNC_INTERVAL_OPTIONS.map((o) => (
                <option key={o.value ?? "none"} value={o.value ?? ""}>{o.label}</option>
              ))}
            </select>
            {syncInterval && (
              <p className="text-xs text-muted-foreground/70 mt-1.5">
                The page will be re-scraped automatically. Content updates only if the page changes.
              </p>
            )}
          </div>

          {scrapeError && (
            <motion.p initial={{ opacity: 0 }} animate={{ opacity: 1 }} className="text-sm text-destructive flex items-center gap-1.5">
              <AlertCircle className="w-4 h-4 shrink-0" />{scrapeError}
            </motion.p>
          )}

          {scrapeMutation.isSuccess && (
            <motion.p initial={{ opacity: 0 }} animate={{ opacity: 1 }} className="text-sm text-emerald-400 flex items-center gap-1.5">
              <CheckCircle2 className="w-4 h-4 shrink-0" />Import queued, document will appear below shortly.
            </motion.p>
          )}

          <Button
            onClick={() => { setScrapeError(null); scrapeMutation.mutate({ url: scrapeUrl.trim(), mode: scrapeMode, sync_interval_hours: syncInterval }); }}
            disabled={!scrapeUrl.trim() || scrapeMutation.isPending}
            className="w-full h-10 rounded-xl"
          >
            {scrapeMutation.isPending ? <><Loader2 className="w-4 h-4 animate-spin mr-2" />Importing…</> : <><Globe className="w-4 h-4 mr-2" />Scrape & Import</>}
          </Button>
        </motion.div>
      )}

      {/* ── Drop zone ───────────────────────────────────────────────────────── */}
      {activeTab === "files" && <div
        onDragOver={handleDragOver}
        onDragLeave={handleDragLeave}
        onDrop={handleDrop}
        onClick={uploadMutation.isPending ? undefined : () => fileInputRef.current?.click()}
        className={`relative overflow-hidden rounded-2xl border-2 border-dashed transition-all duration-300 cursor-pointer
          flex flex-col items-center justify-center py-14 px-8 text-center select-none
          ${isDragging
            ? "border-primary bg-primary/8 scale-[1.01]"
            : "border-border bg-background hover:border-primary/40 hover:bg-primary/[0.03]"
          }`}
      >
        {/* Subtle grid pattern */}
        <div
          className="absolute inset-0 opacity-[0.03] pointer-events-none"
          style={{
            backgroundImage: "radial-gradient(circle, white 1px, transparent 1px)",
            backgroundSize: "28px 28px",
          }}
        />

        {/* Drag overlay glow */}
        <AnimatePresence>
          {isDragging && (
            <motion.div
              key="glow"
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              className="absolute inset-0 pointer-events-none rounded-2xl"
              style={{ background: "radial-gradient(ellipse at center, rgba(99,102,241,0.12) 0%, transparent 70%)" }}
            />
          )}
        </AnimatePresence>

        {/* Icon */}
        <motion.div
          animate={isDragging ? { scale: 1.15, y: -4 } : { scale: 1, y: 0 }}
          transition={{ type: "spring", stiffness: 300, damping: 20 }}
          className={`relative w-20 h-20 rounded-2xl flex items-center justify-center mb-5 transition-colors duration-300 ${
            isDragging ? "bg-primary/20" : "bg-muted"
          }`}
        >
          {uploadMutation.isPending ? (
            <Loader2 className="w-9 h-9 text-primary animate-spin" />
          ) : (
            <UploadCloud className={`w-9 h-9 transition-colors ${isDragging ? "text-primary" : "text-muted-foreground"}`} />
          )}
          {isDragging && (
            <motion.div
              initial={{ scale: 0.8, opacity: 0 }}
              animate={{ scale: 1.6, opacity: 0 }}
              transition={{ duration: 0.8, repeat: Infinity }}
              className="absolute inset-0 rounded-2xl border-2 border-primary"
            />
          )}
        </motion.div>

        <h3 className={`text-lg font-semibold mb-1.5 transition-colors ${isDragging ? "text-primary" : "text-foreground"}`}>
          {uploadMutation.isPending ? "Uploading files…" : isDragging ? "Drop to upload" : "Drop files here or click to browse"}
        </h3>
        <p className="text-sm text-muted-foreground mb-6 max-w-xs">
          {uploadMutation.isPending
            ? "Your files are being sent to the server…"
            : "Supports single and bulk upload. Your data is private and secure."}
        </p>

        {/* Format badges */}
        <div className="flex items-center gap-2 flex-wrap justify-center mb-6">
          <FormatBadge label="PDF" color="text-red-400" />
          <FormatBadge label="DOCX" color="text-blue-400" />
          <FormatBadge label="CSV" color="text-emerald-400" />
          <FormatBadge label="TXT" color="text-amber-400" />
          <FormatBadge label="XLSX" color="text-green-400" />
          <FormatBadge label="MD" color="text-purple-400" />
          <FormatBadge label="HTML" color="text-orange-400" />
          <FormatBadge label="XML" color="text-orange-300" />
          <FormatBadge label="JSON" color="text-cyan-400" />
          <FormatBadge label="YAML" color="text-pink-400" />
          <span className="text-xs text-muted-foreground ml-1">· TSV, LOG too · Max {MAX_FILE_SIZE_MB} MB</span>
        </div>

        <input ref={fileInputRef} type="file" accept=".pdf,.docx,.xlsx,.csv,.tsv,.txt,.log,.md,.markdown,.html,.htm,.xml,.json,.yaml,.yml" multiple className="hidden" onChange={handleSelectFiles} />

        <Button
          variant="secondary"
          className="rounded-full px-7 gap-2 relative z-10"
          onClick={(e) => { e.stopPropagation(); fileInputRef.current?.click(); }}
          disabled={uploadMutation.isPending}
        >
          {uploadMutation.isPending ? (
            <><Loader2 className="w-4 h-4 animate-spin" /> Uploading…</>
          ) : (
            <><UploadCloud className="w-4 h-4" /> Select Files</>
          )}
        </Button>

        {(validationError || uploadMutation.isError) && (
          <motion.p
            initial={{ opacity: 0, y: 4 }}
            animate={{ opacity: 1, y: 0 }}
            className="mt-4 text-sm text-destructive flex items-center gap-1.5"
          >
            <AlertCircle className="w-4 h-4 shrink-0" />
            {validationError ?? String(uploadMutation.error?.message)}
          </motion.p>
        )}
      </div>}

      {/* ── Stats row ───────────────────────────────────────────────────────── */}
      {documents.length > 0 && (
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
          <StatCard icon={Database}   label="Total Documents" value={documents.length} color="bg-primary/10 text-primary" />
          <StatCard icon={FileCheck}  label="Trained & Ready"  value={doneCount}        color="bg-emerald-500/10 text-emerald-400" />
          <StatCard icon={Loader2}    label="Processing"        value={processingCount}  color="bg-amber-500/10 text-amber-400" />
        </div>
      )}

      {/* ── Document list ────────────────────────────────────────────────────── */}
      <div className="space-y-3">
        <div className="flex items-center justify-between border-b border-border pb-4">
          <h3 className="font-medium text-base">
            Trained Documents
            {total > 0 && <span className="ml-2 text-xs text-muted-foreground font-normal">({total})</span>}
          </h3>
        </div>

        {isLoading && (
          <div className="space-y-3">
            {[1, 2, 3].map((i) => (
              <div key={i} className="glass-card rounded-xl border-border p-4 flex items-center gap-4 animate-pulse">
                <div className="w-10 h-10 rounded-lg bg-muted" />
                <div className="flex-1 space-y-2">
                  <div className="h-3 bg-muted rounded w-1/3" />
                  <div className="h-2 bg-muted rounded w-1/5" />
                </div>
              </div>
            ))}
          </div>
        )}

        {isError && (
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            className="flex items-center gap-3 py-6 px-5 rounded-xl border border-destructive/20 bg-destructive/5 text-destructive"
          >
            <AlertCircle className="w-5 h-5 shrink-0" />
            <div>
              <p className="text-sm font-medium">Failed to load documents</p>
              <p className="text-xs opacity-70 mt-0.5">Check the backend connection and try again.</p>
            </div>
          </motion.div>
        )}

        <AnimatePresence>
          {!isLoading && !isError && documents.map((doc, i) => {
            const ft = fileTypeStyle(doc.name);
            const isProcessing = doc.status === "uploaded" || doc.status === "processing";
            const isEmbedding  = doc.status === "embedding" ||
              (typeof doc.chunks_total === "number" && doc.chunks_total > 0 &&
               typeof doc.chunks_embedded === "number" && doc.chunks_embedded < doc.chunks_total);
            const isDone  = doc.status === "done";
            const isError = doc.status === "error";

            return (
              <motion.div
                key={doc.id}
                initial={{ opacity: 0, y: 8 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, x: -16, height: 0, marginBottom: 0 }}
                transition={{ delay: i * 0.04, duration: 0.25 }}
                className={`glass-card rounded-xl border-border p-4 flex items-start gap-4 transition-colors
                  ${(isProcessing || isEmbedding) ? "border-amber-500/10 bg-amber-500/[0.02]" : ""}
                  ${isDone ? "hover:border-emerald-500/15" : ""}
                  ${isError ? "border-destructive/10 bg-destructive/[0.02]" : ""}
                `}
              >
                {/* File type icon */}
                <div className={`w-10 h-10 rounded-lg flex flex-col items-center justify-center shrink-0 gap-0.5 ${ft.bg}`}>
                  <FileText className={`w-4 h-4 ${ft.color}`} />
                  <span className={`text-[8px] font-bold leading-none ${ft.color}`}>{ft.label}</span>
                </div>

                {/* Content */}
                <div className="flex-1 min-w-0">
                  <div className="flex items-center gap-2 mb-0.5">
                    <span className="font-medium text-sm truncate">{doc.name}</span>
                    <span className="text-[10px] text-muted-foreground shrink-0">{formatSize(doc.size_bytes)}</span>
                  </div>

                  {/* Status row */}
                  {isProcessing && (
                    <div className="flex items-center gap-1.5 text-xs text-amber-400 mt-1">
                      <Loader2 className="w-3 h-3 animate-spin" />
                      <span>Processing document…</span>
                    </div>
                  )}
                  {isEmbedding && (
                    <EmbedProgress
                      embedded={doc.chunks_embedded ?? 0}
                      total={doc.chunks_total ?? 1}
                    />
                  )}
                  {isDone && (
                    <div className="flex items-center gap-1.5 text-xs text-emerald-400 mt-1">
                      <CheckCircle2 className="w-3 h-3" />
                      <span>Trained & ready</span>
                      {doc.chunks_total != null && (
                        <span className="text-muted-foreground ml-1">· {doc.chunks_total} chunks</span>
                      )}
                    </div>
                  )}
                  {isError && (
                    <div className="flex items-center gap-1.5 text-xs text-destructive mt-1">
                      <AlertCircle className="w-3 h-3" />
                      <span className="truncate">{doc.error_message?.trim() || "Processing failed"}</span>
                    </div>
                  )}
                  {/* Auto-sync status */}
                  {doc.sync_interval_hours && doc.sync_status && doc.sync_status !== "none" && (
                    <div className="flex items-center gap-2 mt-1.5 flex-wrap">
                      <span className={`flex items-center gap-1 text-[10px] px-1.5 py-0.5 rounded-md font-medium
                        ${doc.sync_status === "synced"    ? "bg-emerald-500/10 text-emerald-400" :
                          doc.sync_status === "syncing"   ? "bg-amber-500/10 text-amber-400" :
                          doc.sync_status === "failed"    ? "bg-destructive/10 text-destructive" :
                          "bg-primary/10 text-primary"}`}
                      >
                        {doc.sync_status === "syncing" ? <Loader2 className="w-2.5 h-2.5 animate-spin" /> : <RefreshCw className="w-2.5 h-2.5" />}
                        {doc.sync_status === "synced" ? "Synced" : doc.sync_status === "syncing" ? "Syncing…" : doc.sync_status === "failed" ? "Sync failed" : "Auto-sync on"}
                      </span>
                      {doc.next_sync_at && doc.sync_status !== "syncing" && (
                        <span className="flex items-center gap-1 text-[10px] text-muted-foreground">
                          <Clock className="w-2.5 h-2.5" />Next: {formatNextSync(doc.next_sync_at)}
                        </span>
                      )}
                    </div>
                  )}
                </div>

                {/* Actions */}
                <div className="flex items-center gap-1 shrink-0 mt-0.5">
                  {doc.sync_interval_hours && doc.sync_status !== "syncing" && isDone && (
                    <Button
                      variant="ghost" size="sm"
                      className="h-8 text-xs gap-1.5 text-muted-foreground hover:text-foreground"
                      onClick={() => syncNowMutation.mutate(doc.id)}
                      disabled={syncNowMutation.isPending}
                    >
                      <RefreshCw className="w-3 h-3" /> Sync Now
                    </Button>
                  )}
                  {isError && (
                    <Button
                      variant="ghost" size="sm"
                      className="h-8 text-xs gap-1.5 text-muted-foreground hover:text-foreground"
                      onClick={() => reprocessMutation.mutate(doc.id)}
                      disabled={reprocessMutation.isPending}
                    >
                      <RefreshCcw className="w-3 h-3" /> Retry
                    </Button>
                  )}
                  {(doc.chunks_total ?? 0) > 0 && (
                    <Button
                      variant="ghost" size="sm"
                      className="h-8 text-xs gap-1.5 text-muted-foreground hover:text-foreground"
                      onClick={() => setPreviewDocId(doc.id)}
                    >
                      <Eye className="w-3 h-3" /> Preview
                    </Button>
                  )}
                  <Button
                    variant="ghost" size="icon"
                    className="w-8 h-8 text-muted-foreground hover:text-destructive hover:bg-destructive/10"
                    onClick={() => setConfirmDelete({ id: doc.id, name: doc.name })}
                    disabled={deleteMutation.isPending}
                  >
                    <Trash2 className="w-3.5 h-3.5" />
                  </Button>
                </div>
              </motion.div>
            );
          })}
        </AnimatePresence>

        {/* Empty state */}
        {!isLoading && !isError && documents.length === 0 && (
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            className="flex flex-col items-center justify-center py-16 text-center"
          >
            <div className="w-16 h-16 rounded-2xl bg-muted/20 border border-border flex items-center justify-center mb-4">
              <Database className="w-7 h-7 text-muted-foreground opacity-40" />
            </div>
            <p className="text-muted-foreground text-sm font-medium">No documents yet</p>
            <p className="text-xs text-muted-foreground/60 mt-1">Upload your first file above to start training your AI.</p>
          </motion.div>
        )}

        {/* Pagination */}
        {totalPages > 1 && (
          <div className="flex items-center justify-between pt-4 border-t border-border">
            <p className="text-sm text-muted-foreground">
              {page * limit + 1}–{Math.min((page + 1) * limit, total)} of {total}
            </p>
            <div className="flex gap-2">
              <Button variant="outline" size="sm" onClick={() => setPage((p) => Math.max(0, p - 1))} disabled={page === 0 || isLoading}>
                Previous
              </Button>
              <Button variant="outline" size="sm" onClick={() => setPage((p) => Math.min(totalPages - 1, p + 1))} disabled={page >= totalPages - 1 || isLoading}>
                Next
              </Button>
            </div>
          </div>
        )}
      </div>

      {/* Document preview dialog */}
      {previewDocId && (
        <DocumentPreviewDialog
          docId={previewDocId}
          docName={documents.find((d) => d.id === previewDocId)?.name ?? "Document"}
          token={token}
          onClose={() => setPreviewDocId(null)}
        />
      )}

      {/* Delete confirmation — destructive, requires explicit confirm */}
      {confirmDelete && (
        <Dialog open onOpenChange={(open) => { if (!open && !deleteMutation.isPending) setConfirmDelete(null); }}>
          <DialogContent className="max-w-md">
            <DialogHeader>
              <DialogTitle className="flex items-center gap-2 text-base">
                <AlertCircle className="w-5 h-5 text-destructive shrink-0" /> Delete this file?
              </DialogTitle>
            </DialogHeader>
            <p className="text-sm text-muted-foreground leading-relaxed">
              Are you sure you want to delete{" "}
              <span className="font-medium text-foreground break-all">{confirmDelete.name}</span>? Your trained data will be{" "}
              <span className="font-medium text-foreground">permanently deleted</span>, and the chatbot will no longer be
              able to answer questions based on this content. This action cannot be undone.
            </p>
            <div className="flex justify-end gap-2 pt-2">
              <Button variant="ghost" onClick={() => setConfirmDelete(null)} disabled={deleteMutation.isPending}>
                Cancel
              </Button>
              <Button
                variant="destructive" className="gap-1.5"
                disabled={deleteMutation.isPending}
                onClick={() => deleteMutation.mutate(confirmDelete.id, { onSettled: () => setConfirmDelete(null) })}
              >
                {deleteMutation.isPending ? <Loader2 className="w-4 h-4 animate-spin" /> : <Trash2 className="w-4 h-4" />}
                Delete Permanently
              </Button>
            </div>
          </DialogContent>
        </Dialog>
      )}
    </motion.div>
  );
}
