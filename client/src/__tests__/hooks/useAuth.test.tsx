/**
 * Tests for the useAuth hook and AuthProvider.
 */
import React from "react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { renderHook, act, waitFor } from "@testing-library/react";
import { AuthProvider, useAuth } from "@/hooks/useAuth";
import { mockSupabaseAuth, mockSession } from "../setup";

// Wrapper that provides AuthProvider context
function wrapper({ children }: { children: React.ReactNode }) {
  return <AuthProvider>{children}</AuthProvider>;
}

describe("useAuth", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();

    // Default: no active session
    mockSupabaseAuth.getSession.mockResolvedValue({
      data: { session: null },
      error: null,
    });
    mockSupabaseAuth.onAuthStateChange.mockReturnValue({
      data: { subscription: { unsubscribe: vi.fn() } },
    });
  });

  it("throws if used outside AuthProvider", () => {
    // Suppress React error boundary noise
    const spy = vi.spyOn(console, "error").mockImplementation(() => {});
    expect(() => renderHook(() => useAuth())).toThrow(
      "useAuth must be used inside AuthProvider"
    );
    spy.mockRestore();
  });

  it("starts unauthenticated — user and token are null", async () => {
    const { result } = renderHook(() => useAuth(), { wrapper });

    await waitFor(() => expect(result.current.isLoading).toBe(false));

    expect(result.current.user).toBeNull();
    expect(result.current.token).toBeNull();
  });

  it("populates user and token after a Supabase session is detected", async () => {
    // Simulate getSession returning a live session
    mockSupabaseAuth.getSession.mockResolvedValueOnce({
      data: { session: mockSession },
      error: null,
    });

    const { result } = renderHook(() => useAuth(), { wrapper });

    await waitFor(() => expect(result.current.isLoading).toBe(false));

    expect(result.current.user).not.toBeNull();
    expect(result.current.user?.email).toBe("test@example.com");
    expect(result.current.token).toBe("fake-access-token");
  });

  it("clears user and token after logout", async () => {
    // Start with an active session
    mockSupabaseAuth.getSession.mockResolvedValueOnce({
      data: { session: mockSession },
      error: null,
    });

    const { result } = renderHook(() => useAuth(), { wrapper });
    await waitFor(() => expect(result.current.isLoading).toBe(false));

    // Log out
    await act(async () => {
      await result.current.logout();
    });

    expect(result.current.user).toBeNull();
    expect(result.current.token).toBeNull();
  });

  it("exposes isLoading=true initially then false once session resolves", async () => {
    // Delay session resolution so we can observe the loading state
    let resolveSession!: (v: unknown) => void;
    mockSupabaseAuth.getSession.mockReturnValueOnce(
      new Promise((res) => { resolveSession = res; })
    );

    const { result } = renderHook(() => useAuth(), { wrapper });

    expect(result.current.isLoading).toBe(true);

    act(() => {
      resolveSession({ data: { session: null }, error: null });
    });
    await waitFor(() => expect(result.current.isLoading).toBe(false));
  });
});
