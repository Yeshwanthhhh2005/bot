import { useState, useEffect, useCallback } from "react";
import { motion } from "framer-motion";
import {
  Users, Search, Download, Mail, Phone, Building2,
  Tag, Loader2, AlertCircle, ChevronLeft, ChevronRight,
} from "lucide-react";
import { useAuth } from "@/hooks/useAuth";
import { usePlan } from "@/hooks/usePlan";
import { parseApiError } from "@/lib/api-error";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";

interface Lead {
  id: string;
  session_id: string | null;
  name: string | null;
  email: string | null;
  phone: string | null;
  company: string | null;
  intent: string | null;
  created_at: string;
}

function timeAgo(iso: string): string {
  const diff = Math.floor((Date.now() - new Date(iso).getTime()) / 1000);
  if (diff < 60) return "just now";
  if (diff < 3600) return `${Math.floor(diff / 60)}m ago`;
  if (diff < 86400) return `${Math.floor(diff / 3600)}h ago`;
  if (diff < 86400 * 30) return `${Math.floor(diff / 86400)}d ago`;
  return new Date(iso).toLocaleDateString();
}

const PAGE_SIZE = 20;

export default function Leads() {
  const { token, projectId } = useAuth();
  const { canUse } = usePlan();
  const [leads, setLeads] = useState<Lead[]>([]);
  const [total, setTotal] = useState(0);
  const [withEmail, setWithEmail] = useState(0);
  const [withCompany, setWithCompany] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [search, setSearch] = useState("");
  const [searchInput, setSearchInput] = useState("");
  const [page, setPage] = useState(0);
  const [exporting, setExporting] = useState(false);

  const headers = { Authorization: `Bearer ${token}` };

  const fetchLeads = useCallback(() => {
    if (!token || !projectId) return;
    setLoading(true);
    setError(null);
    const params = new URLSearchParams({
      limit: String(PAGE_SIZE),
      offset: String(page * PAGE_SIZE),
    });
    if (search) params.set("search", search);
    fetch(`/api/projects/${projectId}/leads?${params}`, { headers })
      .then((r) => {
        if (!r.ok) throw new Error("Failed to load leads");
        return r.json();
      })
      .then((d) => {
        setLeads(d.leads ?? []);
        setTotal(d.total ?? 0);
        setWithEmail(d.with_email ?? 0);
        setWithCompany(d.with_company ?? 0);
      })
      .catch((e) => setError(e instanceof Error ? e.message : "Failed to load leads"))
      .finally(() => setLoading(false));
  }, [token, projectId, page, search]);

  useEffect(() => { fetchLeads(); }, [fetchLeads]);

  const handleSearch = () => {
    setPage(0);
    setSearch(searchInput);
  };

  const exportCsv = async () => {
    if (!token || !projectId) return;
    setExporting(true);
    try {
      const res = await fetch(`/api/projects/${projectId}/leads/export`, { headers });
      if (!res.ok) {
        const msg = await parseApiError(res);
        throw new Error(msg);
      }
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `leads-${projectId}.csv`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Export failed");
    } finally {
      setExporting(false);
    }
  };

  const totalPages = Math.ceil(total / PAGE_SIZE);

  return (
    <motion.div initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} className="space-y-6 max-w-5xl">
      {/* Header */}
      <div className="flex items-center justify-between flex-wrap gap-3">
        <div>
          <h1 className="text-3xl font-semibold tracking-tight">Leads</h1>
          <p className="text-muted-foreground mt-1">
            Contact information captured by your chatbot via AI Actions.
          </p>
        </div>
        <Button
          onClick={exportCsv}
          disabled={exporting || total === 0 || !canUse("export")}
          variant="outline"
          className="gap-2"
          title={!canUse("export") ? "Upgrade to Pro to export leads" : undefined}
        >
          {exporting ? <Loader2 className="w-4 h-4 animate-spin" /> : <Download className="w-4 h-4" />}
          Export CSV
        </Button>
      </div>

      {/* Stats */}
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
        {[
          { label: "Total Leads", value: total, icon: Users },
          { label: "With Email", value: withEmail, icon: Mail },
          { label: "With Company", value: withCompany, icon: Building2 },
        ].map(({ label, value, icon: Icon }) => (
          <div key={label} className="glass-card rounded-xl border-border p-4 flex items-center gap-4">
            <div className="w-10 h-10 rounded-lg bg-primary/10 flex items-center justify-center flex-shrink-0">
              <Icon className="w-5 h-5 text-primary" />
            </div>
            <div>
              <p className="text-2xl font-semibold">{value}</p>
              <p className="text-xs text-muted-foreground">{label}</p>
            </div>
          </div>
        ))}
      </div>

      {error && (
        <div className="flex items-center gap-2 text-amber-500 bg-amber-500/10 rounded-lg px-4 py-3">
          <AlertCircle className="w-4 h-4" />
          <span>{error}</span>
        </div>
      )}

      {/* Search + table */}
      <div className="glass-card rounded-2xl border-border overflow-hidden">
        <div className="p-4 border-b border-border flex gap-2">
          <Input
            placeholder="Search name, email, or company…"
            value={searchInput}
            onChange={(e) => setSearchInput(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && handleSearch()}
            className="flex-1"
          />
          <Button onClick={handleSearch} variant="outline" className="gap-1">
            <Search className="w-4 h-4" />
            Search
          </Button>
        </div>

        {loading ? (
          <div className="flex justify-center py-12">
            <Loader2 className="w-5 h-5 animate-spin text-muted-foreground" />
          </div>
        ) : leads.length === 0 ? (
          <div className="text-center py-14 text-muted-foreground">
            <Users className="w-10 h-10 mx-auto mb-3 opacity-30" />
            <p className="text-sm">
              {search ? "No leads match your search." : "No leads captured yet. Enable AI Actions in Behavior settings to start collecting leads."}
            </p>
          </div>
        ) : (
          <>
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b border-border bg-muted/40">
                    <th className="text-left px-4 py-3 font-medium text-muted-foreground">Name</th>
                    <th className="text-left px-4 py-3 font-medium text-muted-foreground">
                      <span className="flex items-center gap-1"><Mail className="w-3.5 h-3.5" /> Email</span>
                    </th>
                    <th className="text-left px-4 py-3 font-medium text-muted-foreground hidden sm:table-cell">
                      <span className="flex items-center gap-1"><Phone className="w-3.5 h-3.5" /> Phone</span>
                    </th>
                    <th className="text-left px-4 py-3 font-medium text-muted-foreground hidden md:table-cell">
                      <span className="flex items-center gap-1"><Building2 className="w-3.5 h-3.5" /> Company</span>
                    </th>
                    <th className="text-left px-4 py-3 font-medium text-muted-foreground hidden lg:table-cell">
                      <span className="flex items-center gap-1"><Tag className="w-3.5 h-3.5" /> Intent</span>
                    </th>
                    <th className="text-left px-4 py-3 font-medium text-muted-foreground">Captured</th>
                  </tr>
                </thead>
                <tbody>
                  {leads.map((lead) => (
                    <tr key={lead.id} className="border-b border-border last:border-0 hover:bg-muted/30 transition-colors">
                      <td className="px-4 py-3 font-medium">
                        {lead.name || <span className="text-muted-foreground/50">—</span>}
                      </td>
                      <td className="px-4 py-3 text-primary">
                        {lead.email
                          ? <a href={`mailto:${lead.email}`} className="hover:underline">{lead.email}</a>
                          : <span className="text-muted-foreground/50">—</span>
                        }
                      </td>
                      <td className="px-4 py-3 hidden sm:table-cell">
                        {lead.phone || <span className="text-muted-foreground/50">—</span>}
                      </td>
                      <td className="px-4 py-3 hidden md:table-cell">
                        {lead.company || <span className="text-muted-foreground/50">—</span>}
                      </td>
                      <td className="px-4 py-3 hidden lg:table-cell">
                        {lead.intent
                          ? <span className="inline-flex items-center px-2 py-0.5 rounded-full text-xs bg-primary/10 text-primary font-medium">{lead.intent}</span>
                          : <span className="text-muted-foreground/50">—</span>
                        }
                      </td>
                      <td className="px-4 py-3 text-muted-foreground text-xs">{timeAgo(lead.created_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            {/* Pagination */}
            {totalPages > 1 && (
              <div className="flex items-center justify-between px-4 py-3 border-t border-border">
                <p className="text-xs text-muted-foreground">
                  {page * PAGE_SIZE + 1}–{Math.min((page + 1) * PAGE_SIZE, total)} of {total}
                </p>
                <div className="flex gap-1">
                  <Button
                    variant="outline" size="icon"
                    onClick={() => setPage((p) => Math.max(0, p - 1))}
                    disabled={page === 0}
                  >
                    <ChevronLeft className="w-4 h-4" />
                  </Button>
                  <Button
                    variant="outline" size="icon"
                    onClick={() => setPage((p) => Math.min(totalPages - 1, p + 1))}
                    disabled={page >= totalPages - 1}
                  >
                    <ChevronRight className="w-4 h-4" />
                  </Button>
                </div>
              </div>
            )}
          </>
        )}
      </div>
    </motion.div>
  );
}
