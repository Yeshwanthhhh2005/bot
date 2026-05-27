// Centralized feature flags.
//
// Flip a flag to `true` to unlock that feature end-to-end:
//   - the yellow "Coming Soon" badge in the sidebar disappears
//   - the "Coming Soon" banner inside the page disappears
//   - the page's interactive elements become clickable again (and its
//     network calls fire normally)
//
// No other code change is needed when flipping a flag — every guard in the
// app reads from this file.

export interface FeatureFlags {
  agenticBot:   boolean;
  templates:    boolean;
  integrations: boolean;
  webhooks:     boolean;
  actions:      boolean;
  apiKeys:      boolean;
}

export const FEATURE_FLAGS: FeatureFlags = {
  agenticBot:   false,
  templates:    false,
  integrations: false,
  webhooks:     false,
  actions:      false,
  apiKeys:      false,
};

// Map dashboard hrefs to their feature flag. Used by the sidebar to decide
// whether to render the "Coming Soon" badge next to a nav item, and by the
// page-level gate to look up its own flag when wrapping itself. Keep this
// table in sync with FEATURE_FLAGS when adding/removing flagged routes.
export const FLAG_BY_HREF: Record<string, keyof FeatureFlags> = {
  "/app/agent":        "agenticBot",
  "/app/templates":    "templates",
  "/app/integrations": "integrations",
  "/app/webhooks":     "webhooks",
  "/app/actions":      "actions",
  "/app/api-keys":     "apiKeys",
};

export function isComingSoon(flagKey: keyof FeatureFlags): boolean {
  return FEATURE_FLAGS[flagKey] === false;
}

export function isComingSoonByHref(href: string): boolean {
  const key = FLAG_BY_HREF[href];
  return key !== undefined && !FEATURE_FLAGS[key];
}

// Endpoints the global layout (sidebar, notification bell, plan/usage chip,
// project switcher, auth) needs on EVERY page — never block these even if the
// user is on a gated route. Order doesn't matter; first match wins.
const _NEVER_BLOCK: RegExp[] = [
  /^\/api\/auth(\/|$)/,
  /^\/api\/projects(\?|$)/,         // project list / current project
  /^\/api\/settings\/usage/,        // QueryCounter chip
  /^\/api\/billing\/(usage|plan)/,
  /^\/api\/notifications/,          // bell + dropdown
  /^\/api\/onboarding/,
  /^\/api\/me(\/|$|\?)/,
];

/**
 * True when an outgoing request should be intercepted because the user is
 * currently viewing a gated page that exclusively owns this request.
 *
 * Shared/layout endpoints (auth, projects, plan, notifications, …) are
 * whitelisted so the sidebar, bell, and plan chip keep working.
 *
 * Called from ``fetchWithAuthRetry`` in ``lib/queryClient`` and from any raw
 * ``fetch`` wrappers; pages that issue fetches don't need to be edited.
 */
export function shouldBlockGatedRequest(url: string): boolean {
  if (typeof window === "undefined") return false;
  const path = window.location.pathname || "";
  // Find the longest matching gated prefix (so "/app/api-keys/123" matches
  // "/app/api-keys" before any shorter accidental prefix).
  let matchedHref: string | null = null;
  for (const href of Object.keys(FLAG_BY_HREF)) {
    if (path === href || path.startsWith(href + "/")) {
      if (matchedHref === null || href.length > matchedHref.length) {
        matchedHref = href;
      }
    }
  }
  if (matchedHref === null) return false;
  const flagKey = FLAG_BY_HREF[matchedHref];
  if (FEATURE_FLAGS[flagKey]) return false; // feature is live — let it through
  // On a gated page: allow shared layout endpoints, block everything else.
  return !_NEVER_BLOCK.some((re) => re.test(url));
}
