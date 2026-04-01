/**
 * Tests for the Login page component.
 */
import React from "react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import Login from "@/pages/auth/login";
import { mockSupabaseAuth } from "../setup";

// ── Helpers ───────────────────────────────────────────────────────────────────

function renderLogin() {
  return render(<Login />);
}

describe("Login page", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("renders email and password inputs", () => {
    renderLogin();
    expect(screen.getByLabelText(/email address/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/password/i)).toBeInTheDocument();
  });

  it("renders a sign-in submit button", () => {
    renderLogin();
    expect(screen.getByRole("button", { name: /sign in/i })).toBeInTheDocument();
  });

  it("renders a link to the sign-up page", () => {
    renderLogin();
    expect(screen.getByRole("link", { name: /sign up/i })).toBeInTheDocument();
  });

  it("shows error message when Supabase returns an auth error", async () => {
    mockSupabaseAuth.signInWithPassword.mockResolvedValueOnce({
      data: null,
      error: { message: "Invalid login credentials" },
    });

    const user = userEvent.setup();
    renderLogin();

    await user.type(screen.getByLabelText(/email address/i), "bad@example.com");
    await user.type(screen.getByLabelText(/password/i), "wrongpassword");
    await user.click(screen.getByRole("button", { name: /sign in/i }));

    await waitFor(() => {
      expect(screen.getByText(/invalid login credentials/i)).toBeInTheDocument();
    });
  });

  it("calls supabase.auth.signInWithPassword with the entered credentials", async () => {
    mockSupabaseAuth.signInWithPassword.mockResolvedValueOnce({
      data: { session: { access_token: "tok", user: { id: "x", email: "ok@example.com" } } },
      error: null,
    });

    const user = userEvent.setup();
    renderLogin();

    await user.type(screen.getByLabelText(/email address/i), "ok@example.com");
    await user.type(screen.getByLabelText(/password/i), "correctpassword");
    await user.click(screen.getByRole("button", { name: /sign in/i }));

    await waitFor(() => {
      expect(mockSupabaseAuth.signInWithPassword).toHaveBeenCalledWith({
        email: "ok@example.com",
        password: "correctpassword",
      });
    });
  });

  it("disables the submit button while signing in", async () => {
    // Delay resolution so button stays in loading state
    let resolve!: (v: unknown) => void;
    mockSupabaseAuth.signInWithPassword.mockReturnValueOnce(
      new Promise((res) => { resolve = res; })
    );

    const user = userEvent.setup();
    renderLogin();

    await user.type(screen.getByLabelText(/email address/i), "user@example.com");
    await user.type(screen.getByLabelText(/password/i), "password123");

    const submitBtn = screen.getByRole("button", { name: /sign in/i });
    await user.click(submitBtn);

    expect(submitBtn).toBeDisabled();

    // Resolve so React doesn't leak async state after the test
    resolve({ data: null, error: { message: "cancelled" } });
  });
});
