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

export interface TopupInfo {
  id: string;
  name: string;
  price: number;
  price_display: string;
  queries: number;
}

export interface PlansResponse {
  region: string;                // legacy: "in" | "global"
  country: string | null;        // ISO 3166-1 alpha-2
  currency: string;
  currency_symbol: string;
  gateway: "razorpay" | "stripe" | "phonepe";
  razorpay_key_id?: string;      // public Razorpay key for checkout.js
  plans: Plan[];
  topup: TopupInfo | null;       // paid-only $1/100-query add-on
  supports_upi: boolean;
}

export type CustomPlanStatus =
  | "pending" | "under_review" | "offer_made" | "accepted" | "rejected" | "closed";

export interface CustomPlanRequest {
  id: string;
  request_type: "more_queries" | "cost_concern" | "pay_as_you_go" | "other";
  message: string;
  requested_queries: number | null;
  status: CustomPlanStatus;
  admin_response: string | null;
  current_plan_id: string | null;
  current_remaining: number | null;
  created_at: string;
  updated_at: string;
}

export interface SubscriptionStatus {
  plan: string;
  plan_id: string;
  status: string;
  is_subscription: boolean;
  remaining_queries?: number;
  total_queries_purchased?: number;
  current_period_end: string | null;
  days_until_renewal: number | null;
  topup_eligible: boolean;
  topup_min_days?: number;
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
