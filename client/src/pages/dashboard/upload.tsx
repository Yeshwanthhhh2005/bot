import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { motion, AnimatePresence } from "framer-motion";
import { UploadCloud, FileText, CheckCircle2, Trash2, AlertCircle, Loader2 } from "lucide-react";
import { useRef, useState } from "react";
import { Button } from "@/components/ui/button";

const API = "/api/documents";
const UPLOAD_URL = "/api/documents/upload";

const MAX_FILE_SIZE_BYTES = 50 * 1024 * 1024; // 50MB
const ALLOWED_EXTENSIONS = [".pdf", ".docx", ".csv", ".txt"];

function isAllowedFile(file: File): boolean {
  const name = file.name.toLowerCase();
  return ALLOWED_EXTENSIONS.some((ext) => name.endsWith(ext));
}

function validateFiles(files: File[]): string | null {
  for (const f of files) {
    if (!isAllowedFile(f)) return `"${f.name}" has an unsupported format. Use PDF, DOCX, CSV, or TXT.`;
    if (f.size > MAX_FILE_SIZE_BYTES) return `"${f.name}" is too large. Maximum size is 50MB.`;
  }
  return null;
}

type DocStatus = "uploaded" | "processing" | "embedding" | "done" | "error";

interface DocumentRow {
  id: string;
  name: string;
  status: DocStatus;
  created_at: string;
  size_bytes?: number | null;
  chunks_total?: number;
  chunks_embedded?: number;
  error_message?: string | null;
}

function formatSize(bytes: number | null | undefined): string {
  if (bytes == null) return "—";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function statusLabel(
  status: DocStatus,
  chunksEmbedded?: number,
  chunksTotal?: number,
  errorMessage?: string | null
): string {
  if (status === "embedding" && chunksTotal != null && chunksTotal > 0) {
    const n = chunksEmbedded ?? 0;
    return `Embedding: ${n}/${chunksTotal}`;
  }
  switch (status) {
    case "uploaded":
    case "processing":
      return "Processing…";
    case "embedding":
      return "Embedding…";
    case "done":
      return "Trained & Ready";
    case "error":
      return errorMessage && errorMessage.trim() ? errorMessage.trim() : "Processing Failed";
    default:
      return status;
  }
}

export default function FileUpload() {
  const queryClient = useQueryClient();
  const fileInputRef = useRef<HTMLInputElement>(null);
  const [isDragging, setIsDragging] = useState(false);
  const [validationError, setValidationError] = useState<string | null>(null);

  const [page, setPage] = useState(0);
  const limit = 50;
  const { data, isLoading, isError } = useQuery<{
    items: DocumentRow[];
    total: number;
    limit: number;
    offset: number;
  }>({
    queryKey: [API, page, limit],
    queryFn: async () => {
      const res = await fetch(`${API}?limit=${limit}&offset=${page * limit}`, { credentials: "include" });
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
          d.status === "uploaded" ||
          d.status === "processing" ||
          d.status === "embedding" ||
          (typeof d.chunks_total === "number" &&
            typeof d.chunks_embedded === "number" &&
            d.chunks_total > 0 &&
            d.chunks_embedded < d.chunks_total)
      );
      return hasProcessing ? 2000 : false;
    },
  });
  const documents = data?.items ?? [];
  const total = data?.total ?? 0;
  const totalPages = Math.ceil(total / limit) || 1;

  const uploadMutation = useMutation({
    mutationFn: async (files: File[]) => {
      const form = new FormData();
      files.forEach((file) => form.append("files", file));
      const res = await fetch(UPLOAD_URL, {
        method: "POST",
        body: form,
        credentials: "include",
      });
      if (!res.ok) {
        const message = await parseApiError(res);
        throw new Error(message);
      }
      return res.json() as Promise<DocumentRow[]>;
    },
    onSuccess: () => {
      setValidationError(null);
      queryClient.invalidateQueries({ queryKey: [API] });
    },
  });
  const parseApiError = async (res: Response): Promise<string> => {
    if (res.status === 429) {
      const retryAfter = res.headers.get("Retry-After");
      return retryAfter
        ? `Too many requests. Please try again in ${retryAfter} seconds.`
        : "Too many requests. Please try again in a minute.";
    }
    try {
      const err = await res.json();
      const detail = err?.detail;
      if (typeof detail === "string") return detail;
      if (Array.isArray(detail)) return detail.map((e: { msg?: string }) => e?.msg ?? "").filter(Boolean).join(". ") || res.statusText;
      return err?.message || res.statusText || "Request failed";
    } catch {
      return res.statusText || "Request failed";
    }
  };

  const deleteMutation = useMutation({
    mutationFn: async (id: string) => {
      const res = await fetch(`${API}/${id}`, {
        method: "DELETE",
        credentials: "include",
      });
      if (!res.ok) {
        const message = await parseApiError(res);
        throw new Error(message);
      }
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: [API] });
    },
  });

  const reprocessMutation = useMutation({
    mutationFn: async (id: string) => {
      const res = await fetch(`${API}/${id}/reprocess`, {
        method: "POST",
        credentials: "include",
      });
      if (!res.ok) {
        const message = await parseApiError(res);
        throw new Error(message);
      }
      return res.json() as Promise<DocumentRow>;
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: [API] });
    },
  });

  const handleDragOver = (e: React.DragEvent) => {
    e.preventDefault();
    setIsDragging(true);
  };

  const handleDragLeave = () => {
    setIsDragging(false);
  };

  const handleDrop = (e: React.DragEvent) => {
    e.preventDefault();
    setIsDragging(false);
    setValidationError(null);
    const all = Array.from(e.dataTransfer.files);
    const dropped = all.filter(isAllowedFile);
    if (dropped.length === 0) {
      if (all.length > 0) setValidationError("Only PDF, DOCX, CSV, and TXT files are supported.");
      return;
    }
    const err = validateFiles(dropped);
    if (err) {
      setValidationError(err);
      return;
    }
    uploadMutation.mutate(dropped);
  };

  const handleSelectFiles = (e: React.ChangeEvent<HTMLInputElement>) => {
    const selected = e.target.files ? Array.from(e.target.files) : [];
    e.target.value = "";
    setValidationError(null);
    if (selected.length === 0) return;
    const err = validateFiles(selected);
    if (err) {
      setValidationError(err);
      return;
    }
    uploadMutation.mutate(selected);
  };

  const openFileDialog = () => fileInputRef.current?.click();

  return (
    <motion.div
      initial={{ opacity: 0, y: 10 }}
      animate={{ opacity: 1, y: 0 }}
      className="space-y-8 max-w-4xl"
    >
      <div>
        <h1 className="text-3xl font-semibold tracking-tight">Knowledge Base</h1>
        <p className="text-muted-foreground mt-2">
          Upload documents to train your AI. It takes seconds to process and update the live widget.
        </p>
      </div>

      <div
        onDragOver={handleDragOver}
        onDragLeave={handleDragLeave}
        onDrop={handleDrop}
        className={`relative overflow-hidden rounded-2xl border-2 border-dashed transition-all duration-300 flex flex-col items-center justify-center p-12 text-center
          ${isDragging
            ? "border-primary bg-primary/5"
            : "border-white/10 bg-white/[0.02] hover:bg-white/[0.04] hover:border-white/20"
          }`}
      >
        <div className="w-16 h-16 rounded-full bg-primary/10 flex items-center justify-center mb-4">
          <UploadCloud className={`w-8 h-8 ${isDragging ? "text-primary" : "text-muted-foreground"}`} />
        </div>
        <h3 className="text-lg font-medium mb-1">Click or drag file to this area to upload</h3>
        <p className="text-sm text-muted-foreground mb-6 max-w-sm">
          Support for a single or bulk upload. Strictly prohibited from uploading company data or other banned files.
        </p>
        <input
          ref={fileInputRef}
          type="file"
          accept=".pdf,.docx,.csv,.txt"
          multiple
          className="hidden"
          onChange={handleSelectFiles}
        />
        <Button
          variant="secondary"
          className="rounded-full px-6"
          onClick={openFileDialog}
          disabled={uploadMutation.isPending}
        >
          {uploadMutation.isPending ? (
            <>
              <Loader2 className="w-4 h-4 mr-2 animate-spin" />
              Uploading…
            </>
          ) : (
            "Select Files"
          )}
        </Button>
        {(validationError || uploadMutation.isError) && (
          <p className="mt-3 text-sm text-destructive">
            {validationError ?? String(uploadMutation.error?.message)}
          </p>
        )}
        <div className="mt-4 text-xs text-muted-foreground">
          Supported formats: PDF, DOCX, CSV, TXT (Max 50MB)
        </div>
      </div>

      <div className="space-y-4">
        <h3 className="font-medium text-lg border-b border-white/5 pb-4">
          Trained Documents ({documents.length})
        </h3>

        {isLoading && (
          <div className="flex items-center gap-2 text-muted-foreground py-8">
            <Loader2 className="w-5 h-5 animate-spin" />
            Loading…
          </div>
        )}
        {isError && (
          <div className="py-8 text-destructive">
            Failed to load documents. Check the backend and try again.
          </div>
        )}
        <AnimatePresence>
          {!isLoading && !isError && documents.map((doc) => (
            <motion.div
              key={doc.id}
              initial={{ opacity: 0, height: 0 }}
              animate={{ opacity: 1, height: "auto" }}
              exit={{ opacity: 0, height: 0 }}
              className="glass-card rounded-xl border-white/5 p-4 flex items-center gap-4"
            >
              <div className="w-10 h-10 rounded-lg bg-white/5 flex items-center justify-center shrink-0">
                <FileText className="w-5 h-5 text-muted-foreground" />
              </div>

              <div className="flex-1 min-w-0">
                <div className="flex items-center justify-between mb-1">
                  <span className="font-medium text-sm truncate">{doc.name}</span>
                  <span className="text-xs text-muted-foreground shrink-0 ml-2">
                    {formatSize(doc.size_bytes)}
                  </span>
                </div>

                {(doc.status === "uploaded" || doc.status === "processing") ? (
                  <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
                    <Loader2 className="w-3.5 h-3.5 animate-spin" />
                    {statusLabel(doc.status)}
                  </div>
                ) : doc.status === "embedding" ||
                  (typeof doc.chunks_total === "number" &&
                    doc.chunks_total > 0 &&
                    typeof doc.chunks_embedded === "number" &&
                    doc.chunks_embedded < doc.chunks_total) ? (
                  <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
                    <Loader2 className="w-3.5 h-3.5 animate-spin" />
                    {statusLabel(doc.status, doc.chunks_embedded, doc.chunks_total, doc.error_message)}
                  </div>
                ) : doc.status === "done" ? (
                  <div className="flex items-center gap-1.5 text-xs text-green-500">
                    <CheckCircle2 className="w-3.5 h-3.5" />
                    {statusLabel(doc.status, doc.chunks_embedded, doc.chunks_total, doc.error_message)}
                  </div>
                ) : (
                  <div className="flex items-center gap-1.5 text-xs text-destructive">
                    <AlertCircle className="w-3.5 h-3.5" />
                    {statusLabel(doc.status, doc.chunks_embedded, doc.chunks_total, doc.error_message)}
                  </div>
                )}
              </div>

              <div className="flex items-center gap-1 shrink-0">
                {doc.status === "error" && (
                  <Button
                    variant="ghost"
                    size="sm"
                    className="text-muted-foreground"
                    onClick={() => reprocessMutation.mutate(doc.id)}
                    disabled={reprocessMutation.isPending}
                  >
                    Retry
                  </Button>
                )}
                <Button
                  variant="ghost"
                  size="icon"
                  className="text-muted-foreground hover:text-destructive hover:bg-destructive/10"
                  onClick={() => deleteMutation.mutate(doc.id)}
                  disabled={deleteMutation.isPending}
                >
                  <Trash2 className="w-4 h-4" />
                </Button>
              </div>
            </motion.div>
          ))}
        </AnimatePresence>

        {!isLoading && !isError && documents.length === 0 && (
          <div className="text-center py-12 text-muted-foreground">
            <div className="w-16 h-16 rounded-full bg-white/5 flex items-center justify-center mx-auto mb-4">
              <FileText className="w-6 h-6 opacity-50" />
            </div>
            <p>No documents uploaded yet.</p>
          </div>
        )}

        {totalPages > 1 && (
          <div className="flex items-center justify-between pt-4 border-t border-white/5">
            <p className="text-sm text-muted-foreground">
              Showing {page * limit + 1}–{Math.min((page + 1) * limit, total)} of {total}
            </p>
            <div className="flex gap-2">
              <Button
                variant="outline"
                size="sm"
                onClick={() => setPage((p) => Math.max(0, p - 1))}
                disabled={page === 0 || isLoading}
              >
                Previous
              </Button>
              <Button
                variant="outline"
                size="sm"
                onClick={() => setPage((p) => Math.min(totalPages - 1, p + 1))}
                disabled={page >= totalPages - 1 || isLoading}
              >
                Next
              </Button>
            </div>
          </div>
        )}
      </div>
    </motion.div>
  );
}
