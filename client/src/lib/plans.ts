export interface PlanFeatures {
  streaming: boolean;
  handoff: boolean;
  export: boolean;
  remove_branding: boolean;
  url_scraping: boolean;
  agentic: boolean;
  api_keys: number;
  themes: string;
  support: string;
  rate_limit_per_min: number;
  max_scrape_pages: number;
}

export interface Plan {
  id: string;
  name: string;
  price: number;
  price_display: string;
  period: string;
  query_limit: number;
  document_limit: number;
  project_limit: number;
  max_file_size_mb: number;
  features: PlanFeatures;
}

export interface PlansResponse {
  region: string;
  currency: string;
  currency_symbol: string;
  plans: Plan[];
}

export function detectRegion(): string {
  try {
    const tz = Intl.DateTimeFormat().resolvedOptions().timeZone || "";
    if (
      tz.includes("Calcutta") ||
      tz.includes("Kolkata") ||
      tz.includes("Asia/Colombo")
    )
      return "in";
    const lang = navigator.language || "";
    if (
      lang.startsWith("hi") ||
      lang.startsWith("ta") ||
      lang.startsWith("te") ||
      lang.startsWith("mr") ||
      lang.startsWith("bn") ||
      lang.startsWith("gu") ||
      lang.startsWith("kn") ||
      lang.startsWith("ml")
    )
      return "in";
  } catch {}
  return "global";
}

export function formatQueryLimit(limit: number): string {
  if (limit >= 999999999) return "Unlimited";
  return limit.toLocaleString();
}

export function formatDocLimit(limit: number): string {
  if (limit >= 999999) return "Unlimited";
  return limit.toLocaleString();
}

export function formatProjectLimit(limit: number): string {
  if (limit >= 9999) return "Unlimited";
  return limit.toLocaleString();
}

export function supportLabel(level: string): string {
  const map: Record<string, string> = {
    none: "",
    email: "Email support",
    priority_email: "Priority support",
    slack: "Slack support",
    dedicated: "Dedicated support",
    dedicated_sla: "Dedicated + SLA",
  };
  return map[level] ?? level;
}
