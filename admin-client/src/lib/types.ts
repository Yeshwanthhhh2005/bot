export type AdminRole = "super_admin" | "support_admin" | "finance_admin" | "analytics_admin";

export interface AdminUser {
  id: string;
  email: string;
  name: string;
  role: AdminRole;
  twofa_enabled: boolean;
  created_at: string;
  last_login_at: string | null;
}

export type AccountStatus = "active" | "suspended" | "churned";
export type PlanTier = "free" | "starter" | "basic" | "standard" | "pro" | "business";

export interface PlatformUser {
  id: string;
  business_name: string;
  email: string;
  contact_name: string;
  country: string;
  registered_at: string;
  last_active_at: string;
  plan: PlanTier;
  status: AccountStatus;
  queries_used: number;
  queries_remaining: number;
  queries_purchased_total: number;
  total_spent_usd: number;
  bots_configured: number;
  notes?: string;
}

export interface Plan {
  id: PlanTier;
  name: string;
  price_usd: number;
  price_inr: number;
  discount_percent: number;
  discount_label: string | null;
  discount_until?: string | null;
  discount_expired?: boolean;
  effective_price_inr: number;
  queries_included: number;
  features?: string[];
  is_active: boolean;
  is_one_time: boolean;
  is_addon?: boolean;
}

export interface Transaction {
  id: string;
  user_id: string;
  business_name: string;
  plan: PlanTier;
  amount_usd: number;
  gateway: "stripe" | "phonepe";
  status: "settled" | "pending" | "refunded" | "failed";
  created_at: string;
}

export interface Review {
  id: string;
  user_id: string;
  business_name: string;
  rating: 1 | 2 | 3 | 4 | 5;
  category: "general" | "bug" | "feature_request" | "ux" | "performance";
  text: string;
  attachment_url?: string;
  status: "new" | "reviewed" | "resolved" | "flagged";
  admin_note?: string;
  created_at: string;
}

export type TicketPriority = "low" | "medium" | "high" | "urgent";
export type TicketStatus = "open" | "in_progress" | "resolved" | "closed";

export interface TicketMessage {
  id: string;
  author: "admin" | "user";
  author_name: string;
  body: string;
  created_at: string;
  internal: boolean;
}

export interface Ticket {
  id: string;
  user_id: string;
  business_name: string;
  subject: string;
  complaint_type: "billing" | "technical" | "feature" | "abuse" | "other";
  description: string;
  attachment_url?: string;
  priority: TicketPriority;
  status: TicketStatus;
  created_at: string;
  updated_at: string;
  resolved_at?: string;
  thread: TicketMessage[];
}

export type NotifType = "info" | "warning" | "critical";
export type NotifAudience =
  | { kind: "all" }
  | { kind: "users"; user_ids: string[] }
  | { kind: "plan"; plans: PlanTier[] }
  | { kind: "activity"; status: AccountStatus }
  | { kind: "signup_range"; from: string; to: string };

export interface Notification {
  id: string;
  title: string;
  message: string;
  type: NotifType;
  audience: NotifAudience;
  scheduled_for?: string;
  sent_at?: string;
  delivery_status: "draft" | "scheduled" | "sent" | "cancelled" | "failed";
  recipient_count: number;
  created_by: string;
}

export interface AuditEntry {
  id: string;
  admin_id: string;
  admin_name: string;
  admin_role: AdminRole;
  action: string;
  target_type: "user" | "ticket" | "review" | "plan" | "notification" | "settings" | "admin" | "system";
  target_id?: string;
  target_label?: string;
  detail?: string;
  created_at: string;
}

export interface FeatureFlag {
  key: string;
  label: string;
  description: string;
  enabled: boolean;
  coming_soon: boolean;
}

export interface PlatformSettings {
  maintenance_mode: {
    enabled: boolean;
    message: string;
  };
  announcement_banner: {
    enabled: boolean;
    message: string;
    severity: "info" | "warning" | "critical";
  };
  feature_flags: FeatureFlag[];
}

export interface OverviewMetrics {
  total_users: number;
  dau: number;
  wau: number;
  mau: number;
  signups_today: number;
  signups_week: number;
  signups_month: number;
  queries_total: number;
  queries_month: number;
  revenue_total: number;
  revenue_month: number;
  revenue_prev_month: number;
  active_subscriptions: number;
  open_complaints: number;
  pending_complaints: number;
  avg_rating: number;
}

export interface TimePoint {
  date: string;
  value: number;
}

export interface AnalyticsBundle {
  user_growth: TimePoint[];
  revenue_trend: TimePoint[];
  query_volume: TimePoint[];
  signups_trend: TimePoint[];
  plan_distribution: { plan: PlanTier; users: number; revenue: number }[];
  avg_queries_per_user_day: number;
  avg_queries_per_user_month: number;
  peak_hours: { hour: number; queries: number }[];
  top_users: { user_id: string; business_name: string; queries: number }[];
  bot_avg_response_ms: number;
  handoff_rate_pct: number;
  top_topics: { topic: string; count: number }[];
  bot_satisfaction_pct: number | null;
  feature_usage: { feature: string; usage_pct: number; trend_pct: number }[];
  geo_breakdown: { country: string; users: number }[];
  device_breakdown: { device: string; pct: number }[];
  retention_day7: number;
  retention_day30: number;
  churn_reasons: { reason: string; pct: number }[];
}
