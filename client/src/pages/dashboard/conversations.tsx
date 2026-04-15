import { useState, useEffect, useCallback } from "react";
import { motion } from "framer-motion";
import { MessageSquare, ThumbsUp, ThumbsDown, Loader2, AlertCircle, Download, Calendar } from "lucide-react";
import { useAuth } from "@/hooks/useAuth";
import { Button } from "@/components/ui/button";

interface Session {
  id: string;
  source: string;
  created_at: string;
  updated_at: string;
  message_count: number;
  last_message: string | null;
}

interface Message {
  id: string;
  role: "user" | "assistant";
  content: string;
  satisfaction: number | null;
  response_time_ms: number | null;
  created_at: string;
}

export default function Conversations() {
  const { token, projectId } = useAuth();
  const pid = projectId ?? "";

  const [sessions, setSessions] = useState<Session[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [selectedSession, setSelectedSession] = useState<string | null>(null);
  const [messages, setMessages] = useState<Message[]>([]);
  const [messagesLoading, setMessagesLoading] = useState(false);
  const [messagesError, setMessagesError] = useState<string | null>(null);
  const [dateFilter, setDateFilter] = useState("7");
  const [offset, setOffset] = useState(0);
  const LIMIT = 20;

  const fetchSessions = useCallback(() => {
    if (!pid || !token) return;
    setLoading(true);
    setError(null);
    fetch(`/api/sessions?project_id=${pid}&limit=${LIMIT}&offset=${offset}&days=${dateFilter}`, {
      headers: { Authorization: `Bearer ${token}` },
    })
      .then((r) => {
        if (!r.ok) throw new Error(r.statusText);
        return r.json();
      })
      .then((data) => {
        setSessions(data.items || []);
        setTotal(data.total || 0);
      })
      .catch((e) => setError(e instanceof Error ? e.message : "Failed to load"))
      .finally(() => setLoading(false));
  }, [pid, token, offset, dateFilter]);

  useEffect(() => {
    fetchSessions();
  }, [fetchSessions]);

  // Auto-open session from ?session= URL param (deep-link from Handoffs page)
  useEffect(() => {
    if (sessions.length === 0 || selectedSession) return;
    const sid = new URLSearchParams(window.location.search).get("session");
    if (sid) openSession(sid);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sessions.length]);

  const openSession = (id: string) => {
    setSelectedSession(id);
    setMessagesLoading(true);
    setMessagesError(null);
    fetch(`/api/sessions/${id}/messages`, {
      headers: { Authorization: `Bearer ${token}` },
    })
      .then((r) => {
        if (!r.ok) throw new Error(r.statusText || "Failed to load messages");
        return r.json();
      })
      .then((data) => setMessages(Array.isArray(data) ? data : []))
      .catch((e) => { setMessages([]); setMessagesError(e instanceof Error ? e.message : "Failed to load messages"); })
      .finally(() => setMessagesLoading(false));
  };

  const exportCsv = () => {
    if (!selectedSession || messages.length === 0) return;
    const rows = [["role", "content", "satisfaction", "response_time_ms", "created_at"]];
    messages.forEach((m) =>
      rows.push([m.role, `"${m.content.replace(/"/g, '""')}"`, String(m.satisfaction ?? ""), String(m.response_time_ms ?? ""), m.created_at])
    );
    const csv = rows.map((r) => r.join(",")).join("\n");
    const blob = new Blob([csv], { type: "text/csv" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `conversation-${selectedSession.slice(0, 8)}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const satisfactionCount = messages.reduce(
    (acc, m) => {
      if (m.satisfaction === 1) acc.positive++;
      if (m.satisfaction === -1) acc.negative++;
      return acc;
    },
    { positive: 0, negative: 0 }
  );

  return (
    <motion.div initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} className="space-y-6 max-w-6xl">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-3xl font-semibold tracking-tight">Conversations</h1>
          <p className="text-muted-foreground mt-1">Browse chat sessions and transcripts.</p>
        </div>
        <div className="flex items-center gap-3">
          {loading && <Loader2 className="w-4 h-4 animate-spin text-muted-foreground" />}
          <select
            value={dateFilter}
            onChange={(e) => { setDateFilter(e.target.value); setOffset(0); }}
            className="bg-background border border-input rounded-lg px-3 py-2 text-sm focus:outline-none"
          >
            <option value="7">Last 7 days</option>
            <option value="30">Last 30 days</option>
            <option value="90">Last 90 days</option>
          </select>
        </div>
      </div>

      {error && (
        <div className="flex items-center gap-2 text-amber-500 bg-amber-500/10 rounded-lg px-4 py-3">
          <AlertCircle className="w-4 h-4" />
          <span>{error}</span>
        </div>
      )}

      <div className="grid lg:grid-cols-5 gap-6">
        {/* Session list */}
        <div className="lg:col-span-2 space-y-2">
          <p className="text-xs text-muted-foreground uppercase tracking-wide mb-3">
            {total} session{total !== 1 ? "s" : ""}
          </p>
          {sessions.length === 0 && !loading && (
            <p className="text-sm text-muted-foreground">No conversations in this period.</p>
          )}
          {sessions.map((s) => (
            <div
              key={s.id}
              onClick={() => openSession(s.id)}
              className={`glass-card rounded-xl p-4 cursor-pointer border transition-all ${
                selectedSession === s.id ? "border-primary/50 bg-primary/5" : "border-border hover:border-primary/30"
              }`}
            >
              <div className="flex items-start justify-between gap-2">
                <div className="flex-1 min-w-0">
                  <p className="text-sm text-foreground/80 line-clamp-2">
                    {s.last_message || "No messages yet"}
                  </p>
                  <div className="flex items-center gap-2 mt-1">
                    <MessageSquare className="w-3 h-3 text-muted-foreground" />
                    <span className="text-xs text-muted-foreground">{s.message_count} msg{s.message_count !== 1 ? "s" : ""}</span>
                    <span className="text-xs text-muted-foreground">· {s.source}</span>
                  </div>
                </div>
                <div className="flex items-center gap-1 flex-shrink-0">
                  <Calendar className="w-3 h-3 text-muted-foreground" />
                  <span className="text-xs text-muted-foreground">
                    {new Date(s.updated_at).toLocaleDateString("en-US", { month: "short", day: "numeric" })}
                  </span>
                </div>
              </div>
            </div>
          ))}
          {total > LIMIT && (
            <div className="flex gap-2 pt-2">
              <Button variant="outline" size="sm" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - LIMIT))}>
                Previous
              </Button>
              <Button variant="outline" size="sm" disabled={offset + LIMIT >= total} onClick={() => setOffset(offset + LIMIT)}>
                Next
              </Button>
            </div>
          )}
        </div>

        {/* Transcript */}
        <div className="lg:col-span-3 glass-card rounded-2xl border-border flex flex-col" style={{ minHeight: "500px" }}>
          {!selectedSession ? (
            <div className="flex-1 flex items-center justify-center text-muted-foreground text-sm">
              Select a conversation to view the transcript
            </div>
          ) : messagesLoading ? (
            <div className="flex-1 flex items-center justify-center">
              <Loader2 className="w-5 h-5 animate-spin text-muted-foreground" />
            </div>
          ) : (
            <>
              <div className="flex items-center justify-between p-4 border-b border-border">
                <div className="flex items-center gap-3">
                  <span className="text-sm font-medium">{messages.length} messages</span>
                  {satisfactionCount.positive > 0 && (
                    <span className="flex items-center gap-1 text-xs text-green-400">
                      <ThumbsUp className="w-3 h-3" /> {satisfactionCount.positive}
                    </span>
                  )}
                  {satisfactionCount.negative > 0 && (
                    <span className="flex items-center gap-1 text-xs text-red-400">
                      <ThumbsDown className="w-3 h-3" /> {satisfactionCount.negative}
                    </span>
                  )}
                </div>
                <Button variant="outline" size="sm" onClick={exportCsv} className="gap-1">
                  <Download className="w-3 h-3" /> Export CSV
                </Button>
              </div>
              <div className="flex-1 overflow-y-auto p-4 space-y-3">
                {messagesError ? (
                  <div className="flex items-center gap-2 text-amber-500 bg-amber-500/10 rounded-lg px-3 py-2.5 text-sm">
                    <AlertCircle className="w-4 h-4 shrink-0" />
                    <span>{messagesError}</span>
                  </div>
                ) : messages.length === 0 ? (
                  <p className="text-sm text-muted-foreground">No messages in this session.</p>
                ) : (
                  messages.map((m) => (
                    <div key={m.id} className={`flex ${m.role === "user" ? "justify-end" : "justify-start"}`}>
                      <div
                        className={`max-w-[80%] rounded-xl px-4 py-2.5 text-sm ${
                          m.role === "user"
                            ? "bg-primary/20 text-foreground"
                            : "bg-muted text-foreground/90"
                        }`}
                      >
                        <p className="leading-relaxed">{m.content}</p>
                        <div className="flex items-center gap-2 mt-1">
                          <span className="text-xs text-muted-foreground">
                            {new Date(m.created_at).toLocaleTimeString("en-US", { hour: "2-digit", minute: "2-digit" })}
                          </span>
                          {m.role === "assistant" && m.response_time_ms && (
                            <span className="text-xs text-muted-foreground">{(m.response_time_ms / 1000).toFixed(1)}s</span>
                          )}
                          {m.satisfaction === 1 && <ThumbsUp className="w-3 h-3 text-green-400" />}
                          {m.satisfaction === -1 && <ThumbsDown className="w-3 h-3 text-red-400" />}
                        </div>
                      </div>
                    </div>
                  ))
                )}
              </div>
            </>
          )}
        </div>
      </div>
    </motion.div>
  );
}
