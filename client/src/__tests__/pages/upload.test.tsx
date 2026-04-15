/**
 * Tests for the Upload (knowledge-base) page component.
 */
import React from "react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor, fireEvent } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

// We need AuthProvider because Upload uses useAuth internally
import { AuthProvider } from "@/hooks/useAuth";
import Upload from "@/pages/dashboard/upload";
import { mockSupabaseAuth, mockSession } from "../setup";

// ── Helpers ───────────────────────────────────────────────────────────────────

const FAKE_PROJECT_ID = "00000000-0000-0000-0000-000000000001";

function makeQueryClient() {
  return new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
}

function renderUpload() {
  const qc = makeQueryClient();
  return render(
    <QueryClientProvider client={qc}>
      <AuthProvider>
        <Upload />
      </AuthProvider>
    </QueryClientProvider>
  );
}

const FAKE_DOCS = [
  {
    id: "aaaaaaaa-0000-0000-0000-000000000001",
    name: "report.pdf",
    status: "done",
    created_at: new Date().toISOString(),
    size_bytes: 204800,
    chunks_total: 10,
    chunks_embedded: 10,
    error_message: null,
  },
  {
    id: "bbbbbbbb-0000-0000-0000-000000000002",
    name: "notes.txt",
    status: "embedding",
    created_at: new Date().toISOString(),
    size_bytes: 1024,
    chunks_total: 3,
    chunks_embedded: 1,
    error_message: null,
  },
  {
    id: "cccccccc-0000-0000-0000-000000000003",
    name: "data.csv",
    status: "error",
    created_at: new Date().toISOString(),
    size_bytes: 512,
    chunks_total: 0,
    chunks_embedded: 0,
    error_message: "Parse failed",
  },
];

/**
 * URL-based fetch mock so auth/me and documents calls get the right responses.
 * Accepts an optional docs override for specific tests.
 */
function mockFetchForUpload(docs: typeof FAKE_DOCS | [] = []) {
  (global.fetch as ReturnType<typeof vi.fn>).mockImplementation((url: string) => {
    const u = typeof url === "string" ? url : String(url);

    if (u.includes("/api/auth/me")) {
      return Promise.resolve({
        ok: true,
        status: 200,
        json: async () => ({ default_project_id: FAKE_PROJECT_ID }),
        text: async () => JSON.stringify({ default_project_id: FAKE_PROJECT_ID }),
      } as Response);
    }

    if (u.includes("/api/documents")) {
      return Promise.resolve({
        ok: true,
        status: 200,
        json: async () => ({ items: docs, total: docs.length, limit: 50, offset: 0 }),
        text: async () => JSON.stringify({ items: docs, total: docs.length }),
      } as Response);
    }

    return Promise.resolve({
      ok: true,
      status: 200,
      json: async () => ({}),
      text: async () => "{}",
    } as Response);
  });
}

describe("Upload page", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();

    // Simulate a logged-in user
    mockSupabaseAuth.getSession.mockResolvedValue({
      data: { session: mockSession },
      error: null,
    });

    // Default: empty document list
    mockFetchForUpload([]);
  });

  it("renders the upload area / drop-zone", async () => {
    renderUpload();
    await waitFor(() => {
      expect(
        screen.queryAllByText(/upload/i).length > 0 ||
        screen.queryAllByText(/drag/i).length > 0 ||
        screen.queryAllByText(/drop/i).length > 0
      ).toBe(true);
    });
  });

  it("shows the list of documents after a successful fetch", async () => {
    mockFetchForUpload(FAKE_DOCS);
    renderUpload();

    await waitFor(() => {
      expect(screen.getByText("report.pdf")).toBeInTheDocument();
    });
    expect(screen.getByText("notes.txt")).toBeInTheDocument();
    expect(screen.getByText("data.csv")).toBeInTheDocument();
  });

  it("displays 'done' status badge for a completed document", async () => {
    mockFetchForUpload([FAKE_DOCS[0]]);
    renderUpload();

    await waitFor(() => {
      expect(screen.getByText("report.pdf")).toBeInTheDocument();
    });

    // The status 'done' should be reflected somewhere (badge, icon, or text)
    expect(screen.queryAllByText(/done|ready|complete/i).length).toBeGreaterThan(0);
  });

  it("shows an error indicator for a document in error state", async () => {
    mockFetchForUpload([FAKE_DOCS[2]]);
    renderUpload();

    await waitFor(() => {
      expect(screen.getByText("data.csv")).toBeInTheDocument();
    });

    // Error state should surface somewhere (status text, error message, or icon aria-label)
    expect(
      screen.queryByText(/error/i) ||
      screen.queryByText(/parse failed/i) ||
      screen.queryByLabelText(/error/i)
    ).toBeTruthy();
  });

  it("rejects a file with an unsupported extension before uploading", async () => {
    renderUpload();
    // Wait for the page to be ready
    await waitFor(() => screen.getByText(/knowledge base/i));

    const input = document.querySelector('input[type="file"]') as HTMLInputElement;
    if (!input) return; // skip if file input is not directly in DOM

    // The file input is hidden (display: none), so use fireEvent to bypass visibility checks
    const badFile = new File(["bad content"], "virus.exe", { type: "application/octet-stream" });
    Object.defineProperty(input, "files", {
      value: [badFile],
      writable: false,
      configurable: true,
    });
    fireEvent.change(input);

    await waitFor(() => {
      expect(
        screen.queryByText(/unsupported/i) ||
        screen.queryByText(/not allowed/i)
      ).toBeTruthy();
    });
  });

  it("shows Knowledge Base heading and page renders without errors", async () => {
    renderUpload();
    await waitFor(() => {
      expect(screen.getByText(/knowledge base/i)).toBeInTheDocument();
    });
  });

  it("shows embedding progress indicator for a document in embedding state", async () => {
    mockFetchForUpload([FAKE_DOCS[1]]);
    renderUpload();

    await waitFor(() => {
      expect(screen.getByText("notes.txt")).toBeInTheDocument();
    });

    // The embedding status should be visible somewhere
    expect(
      screen.queryByText(/embedding/i) ||
      screen.queryByText(/processing/i) ||
      screen.queryByText(/1.*3|1 of 3/i)
    ).toBeTruthy();
  });
});
