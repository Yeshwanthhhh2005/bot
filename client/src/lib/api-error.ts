export async function parseApiError(res: Response): Promise<string> {
  if (res.status === 402) {
    try {
      const data = await res.json();
      return data.detail || "This feature requires a paid plan. Please upgrade.";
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
    const detail = data?.detail;
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail))
      return detail.map((e: { msg?: string }) => e?.msg ?? "").filter(Boolean).join(". ") || res.statusText;
    return data?.message || res.statusText || "Request failed";
  } catch {
    return res.statusText || "Request failed";
  }
}

export function is402(res: Response): boolean {
  return res.status === 402;
}
