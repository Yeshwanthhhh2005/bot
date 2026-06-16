/**
 * BotPlexus Admin API client.
 *
 * Hits the real FastAPI server at /api/admin/*. The function signatures are
 * the same as the original mock layer — the rest of the frontend doesn't
 * need to know whether data comes from localStorage or Postgres.
 *
 * Auth: an access token from /api/admin/auth/login is stored in
 * sessionStorage and attached to every request as `Authorization: Bearer …`.
 */
import type {
  AdminUser,
  AnalyticsBundle,
  AuditEntry,
  Notification,
  NotifAudience,
  NotifType,
  PlatformSettings,
  PlatformUser,
  Plan,
  PlanTier,
  Review,
  Ticket,
  Transaction,
  OverviewMetrics,
  TicketStatus,
  TicketPriority,
  AdminRole,
} from "./types";

const TOKEN_KEY = "botgpt-admin-token-v1";

const API_BASE = (import.meta.env.VITE_ADMIN_API_BASE as string | undefined) ?? "";

export function getToken(): string | null {
  return sessionStorage.getItem(TOKEN_KEY);
}
export function setToken(t: string | null) {
  if (t) sessionStorage.setItem(TOKEN_KEY, t);
  else sessionStorage.removeItem(TOKEN_KEY);
}

class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

async function request<T>(
  method: string,
  path: string,
  body?: unknown,
  opts?: { auth?: boolean }
): Promise<T> {
  const headers: Record<string, string> = {};
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (opts?.auth !== false) {
    const token = getToken();
    if (token) headers["Authorization"] = `Bearer ${token}`;
  }
  const res = await fetch(`${API_BASE}${path}`, {
    method,
    headers,
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });

  if (res.status === 401 && opts?.auth !== false) {
    setToken(null);
    // Trigger a soft reload to bounce back to login.
    if (typeof window !== "undefined") {
      const onLogin = window.location.pathname === "/login";
      if (!onLogin) window.location.href = "/login";
    }
  }

  if (!res.ok) {
    let detail = res.statusText;
    try {
      const data = await res.json();
      detail = (data && (data.detail || data.message)) || detail;
      if (Array.isArray(detail)) detail = detail.map((d) => d.msg ?? JSON.stringify(d)).join("; ");
    } catch {
      // fall through
    }
    throw new ApiError(res.status, String(detail));
  }
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

// ── auth ──────────────────────────────────────────────────────────────────────

export async function login(
  email: string,
  password: string
): Promise<{ needs2FA: true; pendingToken: string } | { needs2FA: false; admin: AdminUser }> {
  const data = await request<{
    access_token?: string;
    needs_2fa?: boolean;
    pending_token?: string;
    admin?: AdminUser;
  }>("POST", "/api/admin/auth/login", { email, password }, { auth: false });
  if (data.needs_2fa && data.pending_token) {
    return { needs2FA: true, pendingToken: data.pending_token };
  }
  if (!data.access_token || !data.admin) throw new Error("Malformed login response");
  setToken(data.access_token);
  return { needs2FA: false, admin: data.admin };
}

export async function verify2FA(pendingToken: string, code: string): Promise<AdminUser> {
  const data = await request<{ access_token: string; admin: AdminUser }>(
    "POST",
    "/api/admin/auth/verify-2fa",
    { pending_token: pendingToken, code },
    { auth: false }
  );
  setToken(data.access_token);
  return data.admin;
}

export async function fetchCurrentAdmin(): Promise<AdminUser | null> {
  if (!getToken()) return null;
  try {
    return await request<AdminUser>("GET", "/api/admin/auth/me");
  } catch (err) {
    if ((err as ApiError).status === 401) return null;
    throw err;
  }
}

export async function logout(): Promise<void> {
  try {
    await request("POST", "/api/admin/auth/logout");
  } catch {
    // best-effort
  }
  setToken(null);
}

// ── overview & analytics ──────────────────────────────────────────────────────

export async function getOverviewMetrics(): Promise<OverviewMetrics> {
  return request("GET", "/api/admin/overview");
}

export async function getAnalytics(): Promise<AnalyticsBundle> {
  return request("GET", "/api/admin/analytics");
}

// ── users ─────────────────────────────────────────────────────────────────────

export async function listUsers(): Promise<PlatformUser[]> {
  const data = await request<{ users: PlatformUser[] }>("GET", "/api/admin/users?limit=1000");
  return data.users;
}
export async function getUser(id: string): Promise<PlatformUser | null> {
  try {
    return await request<PlatformUser>("GET", `/api/admin/users/${id}`);
  } catch (err) {
    if ((err as ApiError).status === 404) return null;
    throw err;
  }
}
async function patchStatus(id: string, status: PlatformUser["status"]) {
  await request("PATCH", `/api/admin/users/${id}/status`, { status });
}
export async function suspendUser(id: string) { await patchStatus(id, "suspended"); return getUser(id); }
export async function reactivateUser(id: string) { await patchStatus(id, "active"); return getUser(id); }
export async function resetQueryLimit(id: string, queries: number) {
  await request("POST", `/api/admin/users/${id}/reset-queries`, { queries });
  return getUser(id);
}
export async function overrideUserPlan(id: string, plan: PlanTier) {
  await request("POST", `/api/admin/users/${id}/override-plan`, { plan });
  return getUser(id);
}
export async function deleteUser(id: string) {
  await request("DELETE", `/api/admin/users/${id}`);
}
// Unused in real-data mode but keep signature so UserDetail compiles.
// eslint-disable-next-line @typescript-eslint/no-unused-vars
export async function updateUser(id: string, patch: Partial<PlatformUser>, _note?: string) {
  if (patch.status) await patchStatus(id, patch.status);
  if (patch.plan) await overrideUserPlan(id, patch.plan);
  return getUser(id);
}

// ── transactions & plans ──────────────────────────────────────────────────────

export async function listTransactions(): Promise<Transaction[]> {
  const data = await request<{ transactions: Transaction[] }>(
    "GET",
    "/api/admin/billing/transactions?limit=2000"
  );
  return data.transactions;
}
export async function listPlans(): Promise<Plan[]> {
  const data = await request<{ plans: Plan[] }>("GET", "/api/admin/billing/plans");
  return data.plans;
}
export async function updatePlan(id: PlanTier, patch: Partial<Plan>) {
  const body: Record<string, unknown> = {};
  if (patch.price_inr !== undefined) body.price_inr = patch.price_inr;
  if (patch.price_usd !== undefined) body.price_usd = patch.price_usd;
  if (patch.discount_percent !== undefined) body.discount_percent = patch.discount_percent;
  if (patch.discount_label !== undefined) body.discount_label = patch.discount_label ?? "";
  if (patch.discount_until !== undefined) body.discount_until = patch.discount_until ?? "";
  if (patch.queries_included !== undefined) body.queries_included = patch.queries_included;
  if (patch.is_active !== undefined) body.is_active = patch.is_active;
  await request("PATCH", `/api/admin/billing/plans/${id}`, body);
  const all = await listPlans();
  return all.find((p) => p.id === id) ?? (patch as Plan);
}

// ── reviews ───────────────────────────────────────────────────────────────────

export async function listReviews(): Promise<Review[]> {
  const data = await request<{ reviews: Review[] }>("GET", "/api/admin/reviews?limit=500");
  return data.reviews;
}
export async function updateReview(id: string, patch: Partial<Review>) {
  const body: Record<string, unknown> = {};
  if (patch.status) body.status = patch.status;
  if (patch.admin_note !== undefined) body.admin_note = patch.admin_note;
  await request("PATCH", `/api/admin/reviews/${id}`, body);
  const all = await listReviews();
  return all.find((r) => r.id === id) ?? ({ id, ...patch } as Review);
}

// ── tickets ───────────────────────────────────────────────────────────────────

export async function listTickets(): Promise<Ticket[]> {
  const data = await request<{ tickets: Ticket[] }>("GET", "/api/admin/complaints?limit=500");
  return data.tickets.map((t) => ({ ...t, thread: t.thread ?? [] }));
}
export async function getTicket(id: string): Promise<Ticket | null> {
  try {
    return await request<Ticket>("GET", `/api/admin/complaints/${id}`);
  } catch (err) {
    if ((err as ApiError).status === 404) return null;
    throw err;
  }
}
export async function setTicketStatus(id: string, status: TicketStatus) {
  await request("PATCH", `/api/admin/complaints/${id}/status`, { status });
  return getTicket(id);
}
export async function updateTicket(id: string, patch: Partial<Ticket>) {
  if (patch.status) await request("PATCH", `/api/admin/complaints/${id}/status`, { status: patch.status });
  if (patch.priority) await request("PATCH", `/api/admin/complaints/${id}/priority`, { priority: patch.priority });
  return getTicket(id);
}
export async function postTicketReply(
  id: string,
  body: string,
  internal: boolean,
  _authorName: string
) {
  await request("POST", `/api/admin/complaints/${id}/reply`, { body, internal });
  return getTicket(id);
}

// ── notifications (broadcasts) ────────────────────────────────────────────────

export async function listNotifications(): Promise<Notification[]> {
  const data = await request<{ notifications: Notification[] }>("GET", "/api/admin/notifications");
  return data.notifications;
}
export async function sendNotification(
  input: Omit<Notification, "id" | "delivery_status" | "recipient_count">
) {
  const body: Record<string, unknown> = {
    title: input.title,
    message: input.message,
    type: input.type,
    audience: normalizeAudience(input.audience),
  };
  if (input.scheduled_for) body.scheduled_for = input.scheduled_for;
  await request("POST", "/api/admin/notifications", body);
}
export async function cancelScheduledNotification(id: string) {
  await request("POST", `/api/admin/notifications/${id}/cancel`);
}

function normalizeAudience(a: NotifAudience): Record<string, unknown> {
  // The backend uses `from` (a Python reserved-ish word) via an alias.
  // The FE type's `signup_range` already matches; pass-through is fine.
  return a as unknown as Record<string, unknown>;
}

// ── settings ─────────────────────────────────────────────────────────────────

export async function getSettings(): Promise<PlatformSettings> {
  return request("GET", "/api/admin/settings");
}
export async function updateSettings(patch: Partial<PlatformSettings>) {
  await request("PATCH", "/api/admin/settings", patch);
  return getSettings();
}
export async function setFeatureFlag(key: string, enabled: boolean) {
  await request("PATCH", `/api/admin/settings/flags/${encodeURIComponent(key)}`, { enabled });
  const s = await getSettings();
  return s.feature_flags.find((f) => f.key === key)!;
}

// ── admin accounts ────────────────────────────────────────────────────────────

export async function listAdmins(): Promise<AdminUser[]> {
  const data = await request<{ admins: AdminUser[] }>("GET", "/api/admin/admins");
  return data.admins;
}
export async function createAdmin(
  input: Omit<AdminUser, "id" | "created_at" | "last_login_at"> & { temporary_password?: string }
) {
  await request("POST", "/api/admin/admins", {
    email: input.email,
    name: input.name,
    role: input.role,
    twofa_enabled: input.twofa_enabled,
    temporary_password: input.temporary_password ?? "TempPass" + Math.random().toString(36).slice(2, 10) + "!1",
  });
  const all = await listAdmins();
  return all.find((a) => a.email.toLowerCase() === input.email.toLowerCase())!;
}
export async function updateAdmin(id: string, patch: Partial<AdminUser> & { password?: string }) {
  const body: Record<string, unknown> = {};
  if (patch.role) body.role = patch.role as AdminRole;
  if (patch.name) body.name = patch.name;
  if (patch.twofa_enabled !== undefined) body.twofa_enabled = patch.twofa_enabled;
  if (patch.password) body.password = patch.password;
  await request("PATCH", `/api/admin/admins/${id}`, body);
  const all = await listAdmins();
  return all.find((a) => a.id === id)!;
}
export async function deleteAdmin(id: string) {
  await request("DELETE", `/api/admin/admins/${id}`);
}

// ── audit ────────────────────────────────────────────────────────────────────

export async function listAudit(): Promise<AuditEntry[]> {
  const data = await request<{ entries: AuditEntry[] }>("GET", "/api/admin/audit?limit=1000");
  return data.entries;
}

// ── custom-plan negotiation tickets ──────────────────────────────────────────

export interface AdminCustomPlanRequest {
  id: string;
  user_id: string;
  email: string;
  request_type: "more_queries" | "cost_concern" | "pay_as_you_go" | "other";
  message: string;
  requested_queries: number | null;
  status: "pending" | "under_review" | "offer_made" | "accepted" | "rejected" | "closed";
  admin_response: string | null;
  created_at: string | null;
  updated_at: string | null;
  customer: {
    plan_id: string;
    remaining_queries: number;
    total_queries_used: number;
    is_unlimited: boolean;
    custom_plan: boolean;
    custom_note: string | null;
    custom_monthly_inr_paise: number | null;
    payg_enabled: boolean;
    payg_balance_paise: number;
    payg_rate_paise_per_query: number;
    payg_queries_used: number;
    payg_charged_paise: number;
  };
}

export interface ApplyOverrideBody {
  is_unlimited?: boolean;
  set_queries?: number;
  custom_monthly_inr_paise?: number;
  custom_note?: string;
  payg_enabled?: boolean;
  payg_rate_paise_per_query?: number;
  admin_response: string;
  status?: string;
}

export async function listCustomPlans(status?: string): Promise<AdminCustomPlanRequest[]> {
  const q = status ? `?status=${encodeURIComponent(status)}` : "";
  const data = await request<{ requests: AdminCustomPlanRequest[] }>("GET", `/api/admin/custom-plans${q}`);
  return data.requests;
}
export async function respondCustomPlan(id: string, body: { status: string; admin_response: string }) {
  await request("POST", `/api/admin/custom-plans/${id}/respond`, body);
}
export async function applyCustomPlan(id: string, body: ApplyOverrideBody) {
  await request("POST", `/api/admin/custom-plans/${id}/apply`, body);
}

// ── LLM cost & usage ──────────────────────────────────────────────────────────

export interface LlmUsageWindow { cost_usd: number; tokens: number; queries: number; }
export interface LlmUsage {
  totals: { today: LlmUsageWindow; month: LlmUsageWindow; all_time: LlmUsageWindow };
  daily: { day: string; cost_usd: number; tokens: number; queries: number }[];
  by_customer: { email: string; cost_usd: number; tokens: number; queries: number }[];
  by_project: { project: string; email: string; cost_usd: number; tokens: number; queries: number }[];
  by_tier: { tier: string; queries: number; total_cost_usd: number; avg_cost_usd: number }[];
}
export function getLlmUsage(): Promise<LlmUsage> {
  return request<LlmUsage>("GET", "/api/admin/llm-usage");
}

export interface NeonHealth {
  status: "online" | "offline";
  label: string;
  console_url: string;
  host: string | null;
  region: string | null;
  version: string | null;
  db_size_bytes: number | null;
  db_size_pretty: string | null;
  active_connections: number | null;
  max_connections: number | null;
  tables: { name: string; size_bytes: number; size_pretty: string; rows: number }[];
  latency_ms: number | null;
  error: string | null;
}
export interface SupabaseHealth {
  status: "online" | "offline";
  label: string;
  url: string | null;
  project_ref: string | null;
  dashboard_url: string;
  gotrue_version: string | null;
  auth_users: number | null;
  latency_ms: number | null;
  error: string | null;
}
export interface DatabaseHealth {
  neon: NeonHealth;
  supabase: SupabaseHealth;
  checked_at: string;
}
export function getDatabaseHealth(): Promise<DatabaseHealth> {
  return request<DatabaseHealth>("GET", "/api/admin/database");
}

// ── Email marketing ──────────────────────────────────────────────────────────
export interface Campaign {
  id: string;
  name: string;
  subject: string;
  from_name: string;
  status: "draft" | "sending" | "paused" | "done";
  daily_cap: number;
  sent_today: number;
  created_at: string;
  total: number;
  sent: number;
  pending: number;
  failed: number;
}
export interface CampaignDetail {
  campaign: {
    id: string; name: string; subject: string; body_html: string; from_name: string;
    status: Campaign["status"]; daily_cap: number; sent_today: number; created_at: string;
  };
  counts: { total: number; pending: number; sent: number; failed: number; skipped: number; unsubscribed: number };
  recipients_sample: { email: string; name: string; status: string; error: string | null; sent_at: string | null }[];
  email_enabled: boolean;
}
export interface BatchResult {
  sent: number; failed: number; skipped: number; remaining: number;
  sent_today: number; daily_cap: number; capped: boolean; status: string; email_enabled: boolean;
}
export interface ImportResult { added: number; duplicates: number; invalid: number; suppressed: number; total_now: number; }
export interface CampaignInput { name: string; subject: string; body_html: string; from_name: string; daily_cap: number; }

export function getMarketingStatus() {
  return request<{ email_enabled: boolean; from_email: string; base_url: string }>("GET", "/api/admin/marketing/status");
}
export function listCampaigns() {
  return request<{ campaigns: Campaign[]; email_enabled: boolean }>("GET", "/api/admin/marketing/campaigns");
}
export function createCampaign(body: CampaignInput) {
  return request<{ id: string }>("POST", "/api/admin/marketing/campaigns", body);
}
export function getCampaign(id: string) {
  return request<CampaignDetail>("GET", `/api/admin/marketing/campaigns/${id}`);
}
export function updateCampaign(id: string, body: CampaignInput) {
  return request("PATCH", `/api/admin/marketing/campaigns/${id}`, body);
}
export function deleteCampaign(id: string) {
  return request("DELETE", `/api/admin/marketing/campaigns/${id}`);
}
export function importRecipients(id: string, raw: string) {
  return request<ImportResult>("POST", `/api/admin/marketing/campaigns/${id}/recipients`, { raw });
}
export function startCampaign(id: string) {
  return request<{ ok: boolean; status: string }>("POST", `/api/admin/marketing/campaigns/${id}/start`);
}
export function pauseCampaign(id: string) {
  return request<{ ok: boolean; status: string }>("POST", `/api/admin/marketing/campaigns/${id}/pause`);
}
export function sendBatch(id: string) {
  return request<BatchResult>("POST", `/api/admin/marketing/campaigns/${id}/send-batch`);
}
export function testCampaign(id: string, email: string) {
  return request("POST", `/api/admin/marketing/campaigns/${id}/test`, { email });
}
export function listSuppression() {
  return request<{ suppression: { email: string; reason: string; created_at: string }[]; total: number }>("GET", "/api/admin/marketing/suppression");
}
export function addSuppression(email: string) {
  return request("POST", "/api/admin/marketing/suppression", { email });
}
export function removeSuppression(email: string) {
  // email is in the path; encode so the '@' and '.' survive routing
  return request("DELETE", `/api/admin/marketing/suppression/${encodeURIComponent(email)}`);
}

// ── legacy no-ops kept for API parity with the old mock layer ────────────────
export function resetDatabase() {
  /* no-op in real-data mode */
}
export function setAuditActor() {
  /* server tracks the actor from the bearer token; no-op on the client */
}
