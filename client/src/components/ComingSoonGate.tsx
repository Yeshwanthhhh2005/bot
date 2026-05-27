import { ReactNode } from "react";
import { AlertTriangle } from "lucide-react";
import { FEATURE_FLAGS, FeatureFlags } from "@/config/featureFlags";

interface ComingSoonBannerProps {
  className?: string;
}

/**
 * The yellow "Coming Soon" notice shown at the top of any gated page.
 * Visually prominent but never obscures the page content underneath.
 */
export function ComingSoonBanner({ className = "" }: ComingSoonBannerProps) {
  return (
    <div
      role="status"
      aria-live="polite"
      className={
        "flex items-start gap-3 rounded-xl border border-amber-300/60 " +
        "bg-amber-50 dark:bg-amber-500/10 dark:border-amber-500/40 " +
        "px-4 py-3 mb-5 " +
        className
      }
    >
      <AlertTriangle className="w-5 h-5 shrink-0 mt-0.5 text-amber-600 dark:text-amber-400" />
      <div className="text-sm leading-relaxed text-amber-800 dark:text-amber-200">
        <span className="font-semibold">Coming Soon</span>
        {" — "}
        This feature is currently unavailable. We'll be launching it very soon, stay tuned!
      </div>
    </div>
  );
}

interface ComingSoonGateProps {
  flag: keyof FeatureFlags;
  children: ReactNode;
}

/**
 * Wraps a page. When ``FEATURE_FLAGS[flag]`` is false, prepends the yellow
 * "Coming Soon" banner and disables every interactive element inside the
 * page (buttons, inputs, forms, links, etc.) via ``pointer-events: none``
 * + reduced opacity. The UI stays visually intact; users see exactly what's
 * coming but can't interact with it.
 *
 * Flip the flag in [config/featureFlags.ts](src/config/featureFlags.ts) to
 * fully restore the page — no other code change needed.
 *
 * NOTE: child components should additionally short-circuit their network
 * calls via the ``useFeatureEnabled`` hook below, since ``pointer-events:
 * none`` only blocks user-initiated interactions — it doesn't stop a
 * ``useEffect`` from firing API calls on mount.
 */
export function ComingSoonGate({ flag, children }: ComingSoonGateProps) {
  const enabled = FEATURE_FLAGS[flag];

  if (enabled) {
    return <>{children}</>;
  }

  return (
    <div className="relative">
      <ComingSoonBanner />
      {/* aria-disabled + tabIndex=-1 communicate the disabled state to AT;
          pointer-events: none blocks clicks/typing; opacity makes it visually
          obvious without hiding anything. */}
      <div
        aria-disabled
        // Use an inline style for pointer-events because Tailwind's class
        // may be overridden by deeper interactive components.
        style={{ pointerEvents: "none", userSelect: "none" }}
        className="opacity-60"
      >
        {children}
      </div>
    </div>
  );
}

/**
 * Hook for child components that need to know if their feature is live so
 * they can skip API calls / side effects while gated. Pages that use
 * ``ComingSoonGate`` should call this and bail out of their data-fetch
 * hooks when it returns ``false``.
 */
export function useFeatureEnabled(flag: keyof FeatureFlags): boolean {
  return FEATURE_FLAGS[flag];
}

export default ComingSoonGate;
