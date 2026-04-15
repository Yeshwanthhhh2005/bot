/**
 * Vitest global setup file.
 * - Imports @testing-library/jest-dom matchers (toBeInTheDocument, etc.)
 * - Mocks the Supabase client so tests never hit a real Supabase project
 * - Provides a global fetch mock backed by vi.fn()
 */
import "@testing-library/jest-dom";
import React from "react";
import { vi } from "vitest";

// ── Mock Supabase ─────────────────────────────────────────────────────────────
// The real client reads VITE_SUPABASE_URL / VITE_SUPABASE_ANON_KEY from env.
// In jsdom those vars are undefined, so we replace the entire module.

const mockSession = {
  access_token: "fake-access-token",
  user: { id: "00000000-0000-0000-0000-000000000042", email: "test@example.com" },
};

const mockSupabaseAuth = {
  getSession: vi.fn().mockResolvedValue({ data: { session: null }, error: null }),
  onAuthStateChange: vi.fn().mockReturnValue({
    data: { subscription: { unsubscribe: vi.fn() } },
  }),
  signInWithPassword: vi.fn().mockResolvedValue({ data: { session: mockSession }, error: null }),
  signOut: vi.fn().mockResolvedValue({ error: null }),
  resetPasswordForEmail: vi.fn().mockResolvedValue({ error: null }),
};

vi.mock("@/lib/supabase", () => ({
  supabase: {
    auth: mockSupabaseAuth,
  },
}));

// ── Mock wouter navigation ─────────────────────────────────────────────────────
vi.mock("wouter", async (importOriginal) => {
  const actual = await importOriginal<typeof import("wouter")>();
  return {
    ...actual,
    useLocation: vi.fn().mockReturnValue(["/", vi.fn()]),
    Link: ({ children, href }: { children: React.ReactNode; href: string }) =>
      // eslint-disable-next-line @typescript-eslint/no-explicit-any
      (React as any).createElement("a", { href }, children),
  };
});

// ── Global fetch mock ─────────────────────────────────────────────────────────
// Tests that need specific responses should override this via vi.mocked(fetch)
global.fetch = vi.fn().mockResolvedValue({
  ok: true,
  status: 200,
  json: async () => ({ default_project_id: "00000000-0000-0000-0000-000000000001" }),
  text: async () => JSON.stringify({ default_project_id: "00000000-0000-0000-0000-000000000001" }),
} as Response);

// ── Silence framer-motion animation warnings in jsdom ────────────────────────
Object.defineProperty(window, "matchMedia", {
  writable: true,
  value: vi.fn().mockImplementation((query: string) => ({
    matches: false,
    media: query,
    onchange: null,
    addListener: vi.fn(),
    removeListener: vi.fn(),
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
    dispatchEvent: vi.fn(),
  })),
});

// Re-export for use in individual test files
export { mockSupabaseAuth, mockSession };
