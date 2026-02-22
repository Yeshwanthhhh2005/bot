import { useState } from "react";
import { motion, AnimatePresence } from "framer-motion";
import { UploadCloud, FileText, CheckCircle2, Trash2, AlertCircle } from "lucide-react";
import { Button } from "@/components/ui/button";

export default function FileUpload() {
  const [isDragging, setIsDragging] = useState(false);
  const [files, setFiles] = useState<{ name: string; size: string; status: "uploading" | "ready" | "error"; progress: number }[]>([
    { name: "company-policies.pdf", size: "2.4 MB", status: "ready", progress: 100 },
    { name: "pricing-faq.docx", size: "1.1 MB", status: "ready", progress: 100 }
  ]);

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
    
    // Mock upload simulation
    const newFile = {
      name: e.dataTransfer.files[0]?.name || "new-document.pdf",
      size: "1.8 MB",
      status: "uploading" as const,
      progress: 0
    };
    
    setFiles([newFile, ...files]);
    
    // Simulate progress
    let prog = 0;
    const interval = setInterval(() => {
      prog += 10;
      setFiles(current => 
        current.map(f => f.name === newFile.name 
          ? { ...f, progress: prog, status: prog >= 100 ? "ready" : "uploading" } 
          : f
        )
      );
      if (prog >= 100) clearInterval(interval);
    }, 300);
  };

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

      {/* Upload Zone */}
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
          Support for a single or bulk upload. Strictly prohibited from uploading company data or other band files.
        </p>
        <Button variant="secondary" className="rounded-full px-6">Select Files</Button>
        <div className="mt-4 text-xs text-muted-foreground">
          Supported formats: PDF, DOCX, CSV, TXT (Max 50MB)
        </div>
      </div>

      {/* File List */}
      <div className="space-y-4">
        <h3 className="font-medium text-lg border-b border-white/5 pb-4">Trained Documents ({files.length})</h3>
        
        <AnimatePresence>
          {files.map((file, i) => (
            <motion.div 
              key={file.name + i}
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
                  <span className="font-medium text-sm truncate">{file.name}</span>
                  <span className="text-xs text-muted-foreground">{file.size}</span>
                </div>
                
                {file.status === "uploading" ? (
                  <div className="w-full h-1.5 bg-black/40 rounded-full overflow-hidden">
                    <div 
                      className="h-full bg-primary transition-all duration-300" 
                      style={{ width: `${file.progress}%` }} 
                    />
                  </div>
                ) : file.status === "ready" ? (
                  <div className="flex items-center gap-1.5 text-xs text-green-500">
                    <CheckCircle2 className="w-3.5 h-3.5" />
                    Trained & Ready
                  </div>
                ) : (
                  <div className="flex items-center gap-1.5 text-xs text-destructive">
                    <AlertCircle className="w-3.5 h-3.5" />
                    Processing Failed
                  </div>
                )}
              </div>

              <Button variant="ghost" size="icon" className="shrink-0 text-muted-foreground hover:text-destructive hover:bg-destructive/10" onClick={() => setFiles(files.filter(f => f !== file))}>
                <Trash2 className="w-4 h-4" />
              </Button>
            </motion.div>
          ))}
        </AnimatePresence>

        {files.length === 0 && (
          <div className="text-center py-12 text-muted-foreground">
            <div className="w-16 h-16 rounded-full bg-white/5 flex items-center justify-center mx-auto mb-4">
              <FileText className="w-6 h-6 opacity-50" />
            </div>
            <p>No documents uploaded yet.</p>
          </div>
        )}
      </div>
    </motion.div>
  );
}