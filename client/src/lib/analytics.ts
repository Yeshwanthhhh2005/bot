/**
 * Client-side analytics helper (v1).
 *
 * track() is a fire-and-forget wrapper. In development it logs to the console.
 * In production it can be wired to any analytics provider (PostHog, Amplitude,
 * Segment, etc.) by adding a call inside the function body — the event schema
 * is stable regardless of provider.
 *
 * Usage:
 *   import { track } from "@/lib/analytics";
 *   track("agent_tab_viewed", { tab: "tools" });
 */

const IS_DEV = import.meta.env.DEV;

export function track(event: string, properties?: Record<string, unknown>): void {
  try {
    if (IS_DEV) {
      console.debug("[analytics]", event, properties ?? {});
    }
    // Future: window.posthog?.capture(event, properties);
  } catch {
    // analytics must never break the UI
  }
}
