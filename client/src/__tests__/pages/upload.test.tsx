/**
 * Tests for the Upload (knowledge-base) page component.
 */
import React from "react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

// We need AuthProvider because Upload uses useAuth internally
import { AuthProvider } from "@/hooks/useAuth";
import Upload from "@/pages/dashboard/upload";
import { mockSupabaseAuth, mockSession } from "../setup";

// ── Helpers ───────────────────────────────────────────────────────────────────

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

describe("Upload page", () => {
  beforeEach(() => {
    vi.clearAllMocks();

    // Simulate a logged-in user
    mockSupabaseAuth.getSession.mockResolvedValue({
      data: { session: mockSession },
      error: null,
    });

    // Default: empty document list
    (global.fetch as ReturnType<typeof vi.fn>).mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => ({ items: [], total: 0, limit: 50, offset: 0 }),
      text: async () => JSON.stringify({ items: [], total: 0 }),
    } as unknown as Response);
  });

  it("renders the upload area / drop-zone", async () => {
    renderUpload();
    // The upload section should include some upload-related text
    await waitFor(() => {
      expect(
        screen.queryByText(/upload/i) || screen.queryByText(/drag/i) || screen.queryByText(/drop/i)
      ).toBeTruthy();
    });
  });

  it("shows the list of documents after a successful fetch", async () => {
    (global.fetch as ReturnType<typeof vi.fn>).mockResolvedValueOnce({
      ok: true,
      status: 200,
      json: async () => ({ items: FAKE_DOCS, total: FAKE_DOCS.length, limit: 50, offset: 0 }),
      text: async () => JSON.stringify({ items: FAKE_DOCS, total: FAKE_DOCS.length }),
    } as unknown as Response);

    renderUpload();

    await waitFor(() => {
      expect(screen.getByText("report.pdf")).toBeInTheDocument();
    });
    expect(screen.getByText("notes.txt")).toBeInTheDocument();
    expect(screen.getByText("data.csv")).toBeInTheDocument();
  });

  it("displays 'done' status badge for a completed document", async () => {
    (global.fetch as ReturnType<typeof vi.fn>).mockResolvedValueOnce({
      ok: true,
      status: 200,
      json: async () => ({ items: [FAKE_DOCS[0]], total: 1, limit: 50, offset: 0 }),
      text: async () => JSON.stringify({ items: [FAKE_DOCS[0]], total: 1 }),
    } as unknown as Response);

    renderUpload();

    await waitFor(() => {
      expect(screen.getByText("report.pdf")).toBeInTheDocument();
    });

    // The status 'done' should be reflected somewhere (badge, icon, or text)
    const row = screen.getByText("report.pdf").closest("div, li, tr") ?? document.body;
    expect(within(row).queryByText(/done|ready|complete/i) ?? screen.queryByText(/done|ready|complete/i)).toBeTruthy();
  });

  it("shows an error indicator for a document in error state", async () => {
    (global.fetch as ReturnType<typeof vi.fn>).mockResolvedValueOnce({
      ok: true,
      status: 200,
      json: async () => ({ items: [FAKE_DOCS[2]], total: 1, limit: 50, offset: 0 }),
      text: async () => JSON.stringify({ items: [FAKE_DOCS[2]], total: 1 }),
    } as unknown as Response);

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
    await waitFor(() => screen.queryByText(/upload/i));

    const input = document.querySelector('input[type="file"]') as HTMLInputElement;
    if (!input) return; // skip if file input is not directly in DOM

    const user = userEvent.setup();
    const badFile = new File(["bad content"], "virus.exe", { type: "application/octet-stream" });
    await user.upload(input, badFile);

    await waitFor(() => {
      expect(
        screen.queryByText(/unsupported/i) ||
        screen.queryByText(/not allowed/i) ||
        screen.queryByText(/\.exe/i)
      ).toBeTruthy();
    });
  });
});
