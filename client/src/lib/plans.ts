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
  period: string;          // "one-time" for query packs, kept flexible
  queries_included: number; // queries delivered per purchase
  query_limit: number;      // legacy alias, equals queries_included
  document_limit: number;
  project_limit: number;
  max_file_size_mb: number;
  features: PlanFeatures;
}

export interface PlansResponse {
  region: string;                // legacy: "in" | "global"
  country: string | null;        // ISO 3166-1 alpha-2
  currency: string;
  currency_symbol: string;
  gateway: "stripe" | "phonepe";
  plans: Plan[];
  supports_upi: boolean;
}

export interface QueryBalance {
  remaining: number;
  purchased: number;
  used: number;
  current_bundle?: number;
}

// `detectRegion()` (timezone/language heuristic) was removed in favor of
// server-side IP geolocation. Import `useDetectedRegion` from `@/lib/region`
// instead — the result is shared across the session via sessionStorage so
// the user sees the same currency from pricing page through checkout.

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
