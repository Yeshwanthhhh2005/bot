/**
 * Coerce whatever shape the API returned in ``detail`` into a clean string
 * for display. Backends may return:
 *   - a plain string                       → use as-is
 *   - a Pydantic validation list           → join the per-field msg's
 *   - a 402-upgrade dict                   → nested `.detail` holds the message
 *   - anything else (unexpected)           → fall back to JSON.stringify
 *
 * Without this, an object-shaped ``detail`` ended up in ``new Error(obj)``
 * whose ``.message`` is the literal string "[object Object]" — which then
 * rendered as red text under file-upload + quota-exhausted flows.
 */
function _detailToString(detail: unknown, fallback: string): string {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return (
      detail
        .map((e: { msg?: string }) => e?.msg ?? "")
        .filter(Boolean)
        .join(". ") || fallback
    );
  }
  if (detail && typeof detail === "object") {
    // The 402 upgrade-required shape:
    //   { detail: "msg", remaining, upgrade_url, current_plan }
    const nested = (detail as { detail?: unknown }).detail;
    if (typeof nested === "string") return nested;
    const message = (detail as { message?: unknown }).message;
    if (typeof message === "string") return message;
    try {
      return JSON.stringify(detail);
    } catch {
      return fallback;
    }
  }
  return fallback;
}

export async function parseApiError(res: Response): Promise<string> {
  if (res.status === 402) {
    try {
      const data = await res.json();
      return _detailToString(
        data?.detail,
        "This feature requires a paid plan. Please upgrade.",
      );
    } catch {
      return "This feature requires a paid plan. Please upgrade.";
    }
  }
  if (res.status === 429) {
    const retryAfter = res.headers.get("Retry-After");
    return retryAfter
      ? `Too many requests. Please try again in ${retryAfter} seconds.`
      : "Too many requests. Please try again in a minute.";
  }
  try {
    const data = await res.json();
    return _detailToString(
      data?.detail,
      data?.message || res.statusText || "Request failed",
    );
  } catch {
    return res.statusText || "Request failed";
  }
}

export function is402(res: Response): boolean {
  return res.status === 402;
}
