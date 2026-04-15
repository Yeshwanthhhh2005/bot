/**
 * Tests for the EmbedWidget page component.
 */
import React from "react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor, fireEvent, act } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { AuthProvider } from "@/hooks/useAuth";
import EmbedWidget from "@/pages/dashboard/embed";
import { mockSupabaseAuth, mockSession } from "../setup";

// ── Helpers ───────────────────────────────────────────────────────────────────

const FAKE_PROJECT_ID = "aaaaaaaa-0000-0000-0000-000000000001";

// Stable mock instance — same spy across all tests, cleared in beforeEach
const writeTextMock = vi.fn().mockResolvedValue(undefined);

function makeQueryClient() {
  return new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
}

function renderEmbed() {
  const qc = makeQueryClient();
  return render(
    <QueryClientProvider client={qc}>
      <AuthProvider>
        <EmbedWidget />
      </AuthProvider>
    </QueryClientProvider>
  );
}

function mockFetchForEmbed() {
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

    if (u === "/api/projects") {
      return Promise.resolve({
        ok: true,
        status: 200,
        json: async () => [{ id: FAKE_PROJECT_ID, name: "Test Project" }],
        text: async () => JSON.stringify([{ id: FAKE_PROJECT_ID, name: "Test Project" }]),
      } as Response);
    }

    if (u.includes("/widget-config")) {
      return Promise.resolve({
        ok: true,
        status: 200,
        json: async () => ({
          bot_name: "Assistant",
          theme_color: "#6366f1",
          welcome_message: "Hi! How can I help?",
          avatar_url: "",
        }),
        text: async () => "{}",
      } as Response);
    }

    if (u.includes("/chatbot-config")) {
      return Promise.resolve({
        ok: true,
        status: 200,
        json: async () => ({ role: "customer_support", custom_role_name: "", role_description: "" }),
        text: async () => "{}",
      } as Response);
    }

    if (u.includes("/embed-status")) {
      return Promise.resolve({
        ok: true,
        status: 200,
        json: async () => ({ activated: false }),
        text: async () => "{}",
      } as Response);
    }

    // PUT saves and any other requests
    return Promise.resolve({
      ok: true,
      status: 200,
      json: async () => ({}),
      text: async () => "{}",
    } as Response);
  });
}

/** Wait until the component is fully loaded (heading visible) */
async function waitForEmbedLoaded() {
  await waitFor(
    () => expect(screen.getByText(/embed widget/i)).toBeInTheDocument(),
    { timeout: 3000 }
  );
}

describe("EmbedWidget page", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();

    // jsdom doesn't implement scrollIntoView — used by InlineChatPreview
    window.HTMLElement.prototype.scrollIntoView = vi.fn();

    mockSupabaseAuth.getSession.mockResolvedValue({
      data: { session: mockSession },
      error: null,
    });

    mockFetchForEmbed();

    writeTextMock.mockClear();
    Object.defineProperty(navigator, "clipboard", {
      writable: true,
      configurable: true,
      value: { writeText: writeTextMock },
    });
  });

  it("renders the Embed Widget heading after loading", async () => {
    renderEmbed();
    await waitForEmbedLoaded();
  });

  it("shows the embed code snippet containing the project ID", async () => {
    renderEmbed();
    await waitForEmbedLoaded();

    await waitFor(() => {
      const match = screen.queryByText(new RegExp(FAKE_PROJECT_ID));
      expect(match).not.toBeNull();
    });
  });

  it("copy button writes embed snippet containing project ID to clipboard", async () => {
    renderEmbed();
    await waitForEmbedLoaded();

    // The copy button text is "Copy Embed Snippet"
    const copyButton = await waitFor(() =>
      screen.getByRole("button", { name: /copy embed snippet/i })
    );

    // Use fireEvent to bypass user-event's pointer-event accessibility checks
    act(() => {
      fireEvent.click(copyButton);
    });

    expect(writeTextMock).toHaveBeenCalledOnce();
    const writtenText = writeTextMock.mock.calls[0][0] as string;
    expect(writtenText).toContain(FAKE_PROJECT_ID);
    expect(writtenText).toContain("widget.v1.js");
  });

  it("renders role selection buttons for all built-in roles", async () => {
    renderEmbed();
    await waitForEmbedLoaded();

    await waitFor(() => {
      expect(screen.getByText("Customer Support")).toBeInTheDocument();
      expect(screen.getByText("Sales Assistant")).toBeInTheDocument();
      expect(screen.getByText("Knowledge Base")).toBeInTheDocument();
      expect(screen.getByText("HR Assistant")).toBeInTheDocument();
      expect(screen.getByText("Tech Support")).toBeInTheDocument();
      expect(screen.getByText("Custom Role")).toBeInTheDocument();
    });
  });

  it("clicking a role button changes the active role description", async () => {
    const user = userEvent.setup();
    renderEmbed();
    await waitForEmbedLoaded();

    // Customer Support is the default — its description hint is shown in the description panel
    // (look for a phrase unique to the description, not the button label)
    await waitFor(() => {
      expect(
        screen.getAllByText(/customer queries|support tickets/i).length
      ).toBeGreaterThan(0);
    });

    // Click Sales Assistant
    const salesButton = await waitFor(() => screen.getByText("Sales Assistant"));
    await user.click(salesButton);

    // Sales Assistant description should now be visible ("Guides users through products")
    await waitFor(() => {
      expect(
        screen.getAllByText(/products.*pricing|guides users through products/i).length
      ).toBeGreaterThan(0);
    });
  });

  it("selecting Custom Role shows the custom role name input", async () => {
    const user = userEvent.setup();
    renderEmbed();
    await waitForEmbedLoaded();

    const customRoleButton = await waitFor(() => screen.getByText("Custom Role"));
    await user.click(customRoleButton);

    await waitFor(() => {
      expect(
        screen.getByPlaceholderText(/onboarding specialist|legal assistant/i)
      ).toBeInTheDocument();
    });
  });
});
