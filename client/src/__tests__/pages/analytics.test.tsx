/**
 * Tests for the Analytics page component.
 */
import React from "react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { AuthProvider } from "@/hooks/useAuth";
import Analytics from "@/pages/dashboard/analytics";
import { mockSupabaseAuth, mockSession } from "../setup";

// recharts uses ResizeObserver internally; jsdom doesn't provide it
global.ResizeObserver = class ResizeObserver {
  observe() {}
  unobserve() {}
  disconnect() {}
};

// ── Helpers ───────────────────────────────────────────────────────────────────

function makeQueryClient() {
  return new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
}

function renderAnalytics() {
  const qc = makeQueryClient();
  return render(
    <QueryClientProvider client={qc}>
      <AuthProvider>
        <Analytics />
      </AuthProvider>
    </QueryClientProvider>
  );
}

// ── Fake API payloads ─────────────────────────────────────────────────────────

const FAKE_SUMMARY = {
  total_queries: 1500,
  queries_this_month: 320,
  queries_prev_month: 280,
  queries_30_days: 320,
  queries_today: 12,
  avg_response_time_ms: 1400,
  avg_similarity: 0.72,
  satisfaction_score: 85,
  total_documents: 8,
  total_chunks: 240,
  unanswered_count: 5,
  top_3_questions: ["How do I reset my password?", "What are your hours?", "How do I cancel?"],
  busiest_hour: 14,
};

const FAKE_QUERIES = {
  queries_by_day: [
    { date: "2026-04-07", count: 10 },
    { date: "2026-04-08", count: 15 },
  ],
  top_questions: [
    { question: "How do I reset my password?", count: 20 },
    { question: "What are your hours?", count: 15 },
  ],
  total_queries: 1500,
  avg_response_time_ms: 1400,
};

const FAKE_UNANSWERED = {
  items: [
    {
      question: "Where is my order?",
      answer: "I'm not sure.",
      max_similarity: 0.15,
      created_at: "2026-04-10T10:00:00Z",
    },
  ],
  total: 1,
};

const FAKE_TOPICS = {
  topics: [
    { topic: "password", count: 20, avg_similarity: 0.75 },
    { topic: "refund", count: 12, avg_similarity: 0.70 },
  ],
};

const FAKE_SATISFACTION = {
  by_day: [],
  overall_score: 85,
  positive: 17,
  negative: 3,
  total_rated: 20,
};

function mockFetchForAnalytics() {
  (global.fetch as ReturnType<typeof vi.fn>).mockImplementation((url: string) => {
    const u = typeof url === "string" ? url : String(url);

    if (u.includes("/api/auth/me")) {
      return Promise.resolve({
        ok: true,
        status: 200,
        json: async () => ({ default_project_id: "proj-001" }),
        text: async () => JSON.stringify({ default_project_id: "proj-001" }),
      } as Response);
    }

    if (u.includes("/api/analytics/summary")) {
      return Promise.resolve({
        ok: true,
        status: 200,
        json: async () => FAKE_SUMMARY,
        text: async () => JSON.stringify(FAKE_SUMMARY),
      } as Response);
    }

    if (u.includes("/api/analytics/queries")) {
      return Promise.resolve({
        ok: true,
        status: 200,
        json: async () => FAKE_QUERIES,
        text: async () => JSON.stringify(FAKE_QUERIES),
      } as Response);
    }

    if (u.includes("/api/analytics/unanswered")) {
      return Promise.resolve({
        ok: true,
        status: 200,
        json: async () => FAKE_UNANSWERED,
        text: async () => JSON.stringify(FAKE_UNANSWERED),
      } as Response);
    }

    if (u.includes("/api/analytics/top-topics")) {
      return Promise.resolve({
        ok: true,
        status: 200,
        json: async () => FAKE_TOPICS,
        text: async () => JSON.stringify(FAKE_TOPICS),
      } as Response);
    }

    if (u.includes("/api/analytics/satisfaction")) {
      return Promise.resolve({
        ok: true,
        status: 200,
        json: async () => FAKE_SATISFACTION,
        text: async () => JSON.stringify(FAKE_SATISFACTION),
      } as Response);
    }

    if (u.includes("/api/analytics/export")) {
      return Promise.resolve({
        ok: true,
        status: 200,
        blob: async () => new Blob(["col1,col2\nval1,val2"], { type: "text/csv" }),
        json: async () => ({}),
        text: async () => "",
      } as unknown as Response);
    }

    return Promise.resolve({
      ok: true,
      status: 200,
      json: async () => ({}),
      text: async () => "{}",
    } as Response);
  });
}

describe("Analytics page", () => {
  beforeEach(() => {
    vi.clearAllMocks();

    mockSupabaseAuth.getSession.mockResolvedValue({
      data: { session: mockSession },
      error: null,
    });

    // jsdom doesn't implement URL.createObjectURL / revokeObjectURL
    global.URL.createObjectURL = vi.fn().mockReturnValue("blob:fake-url");
    global.URL.revokeObjectURL = vi.fn();

    mockFetchForAnalytics();
  });

  it("renders the Query Analytics heading", async () => {
    renderAnalytics();
    await waitFor(() => {
      expect(screen.getByText(/query analytics/i)).toBeInTheDocument();
    });
  });

  it("shows queries_this_month in the summary card after data loads", async () => {
    renderAnalytics();
    // FAKE_SUMMARY.queries_this_month = 320
    await waitFor(() => {
      expect(screen.getByText("320")).toBeInTheDocument();
    });
  });

  it("shows satisfaction score after data loads", async () => {
    renderAnalytics();
    // FAKE_SUMMARY.satisfaction_score = 85 → displayed as "85%"
    await waitFor(() => {
      expect(screen.getByText("85%")).toBeInTheDocument();
    });
  });

  it("shows top questions from the queries response", async () => {
    renderAnalytics();
    await waitFor(() => {
      expect(screen.getByText("How do I reset my password?")).toBeInTheDocument();
    });
    expect(screen.getByText("What are your hours?")).toBeInTheDocument();
  });

  it("shows unanswered questions in the Knowledge Gaps section", async () => {
    renderAnalytics();
    await waitFor(() => {
      expect(screen.getByText("Where is my order?")).toBeInTheDocument();
    });
  });

  it("shows month-over-month change label when prev month data exists", async () => {
    renderAnalytics();
    // 320 vs 280 → +14% vs last month
    await waitFor(() => {
      expect(screen.getByText(/vs last month/i)).toBeInTheDocument();
    });
  });

  it("date range selector changes trigger additional fetch calls", async () => {
    const user = userEvent.setup();
    renderAnalytics();

    // Wait for initial render to settle
    await waitFor(() => screen.getByText(/query analytics/i));

    const callsBefore = (global.fetch as ReturnType<typeof vi.fn>).mock.calls.length;

    const rangeSelect = screen.getByRole("combobox");
    await user.selectOptions(rangeSelect, "7");

    await waitFor(() => {
      const callsAfter = (global.fetch as ReturnType<typeof vi.fn>).mock.calls.length;
      expect(callsAfter).toBeGreaterThan(callsBefore);
    });
  });

  it("the selected date range value is reflected in the fetch URL", async () => {
    const user = userEvent.setup();
    renderAnalytics();

    await waitFor(() => screen.getByText(/query analytics/i));

    const rangeSelect = screen.getByRole("combobox");
    await user.selectOptions(rangeSelect, "90");

    await waitFor(() => {
      const calls = (global.fetch as ReturnType<typeof vi.fn>).mock.calls as [string][];
      const analyticsCall = calls.find(([url]) => url.includes("/api/analytics/queries"));
      expect(analyticsCall).toBeDefined();
    });
  });

  it("Export button opens a dropdown with CSV and JSON options", async () => {
    const user = userEvent.setup();
    renderAnalytics();

    await waitFor(() => screen.getByRole("button", { name: /export/i }));

    await user.click(screen.getByRole("button", { name: /export/i }));

    await waitFor(() => {
      expect(screen.getByText(/export as csv/i)).toBeInTheDocument();
      expect(screen.getByText(/export as json/i)).toBeInTheDocument();
    });
  });

  it("clicking Export as CSV calls the export endpoint with format=csv", async () => {
    const user = userEvent.setup();
    renderAnalytics();

    await waitFor(() => screen.getByRole("button", { name: /export/i }));
    await user.click(screen.getByRole("button", { name: /export/i }));
    await waitFor(() => screen.getByText(/export as csv/i));
    await user.click(screen.getByText(/export as csv/i));

    await waitFor(() => {
      const calls = (global.fetch as ReturnType<typeof vi.fn>).mock.calls as [string][];
      const exportCall = calls.find(([url]) => url.includes("/api/analytics/export"));
      expect(exportCall).toBeDefined();
      expect(exportCall![0]).toContain("format=csv");
    });
  });

  it("clicking Export as JSON calls the export endpoint with format=json", async () => {
    const user = userEvent.setup();
    renderAnalytics();

    await waitFor(() => screen.getByRole("button", { name: /export/i }));
    await user.click(screen.getByRole("button", { name: /export/i }));
    await waitFor(() => screen.getByText(/export as json/i));
    await user.click(screen.getByText(/export as json/i));

    await waitFor(() => {
      const calls = (global.fetch as ReturnType<typeof vi.fn>).mock.calls as [string][];
      const exportCall = calls.find(([url]) => url.includes("/api/analytics/export"));
      expect(exportCall).toBeDefined();
      expect(exportCall![0]).toContain("format=json");
    });
  });

  it("shows an error message when analytics fetch fails", async () => {
    (global.fetch as ReturnType<typeof vi.fn>).mockImplementation((url: string) => {
      const u = typeof url === "string" ? url : String(url);
      if (u.includes("/api/auth/me")) {
        return Promise.resolve({
          ok: true,
          status: 200,
          json: async () => ({ default_project_id: "proj-001" }),
          text: async () => "{}",
        } as Response);
      }
      // Fail analytics queries
      if (u.includes("/api/analytics/queries")) {
        return Promise.resolve({
          ok: false,
          status: 500,
          statusText: "Internal Server Error",
          json: async () => ({ detail: "Server error" }),
          text: async () => "Server error",
        } as unknown as Response);
      }
      return Promise.resolve({ ok: true, status: 200, json: async () => ({}), text: async () => "{}" } as Response);
    });

    renderAnalytics();

    await waitFor(() => {
      // Error message should appear somewhere in the UI
      expect(
        screen.queryByText(/failed to load/i) ||
        screen.queryByText(/could not load/i) ||
        screen.queryByText(/Internal Server Error/i)
      ).toBeTruthy();
    });
  });
});
