import type {
  AdminUser,
  AnalyticsBundle,
  AuditEntry,
  Notification,
  PlanTier,
  PlatformSettings,
  PlatformUser,
  Plan,
  Review,
  Ticket,
  TimePoint,
  Transaction,
} from "./types";

const PLANS: Plan[] = [
  { id: "free", name: "Free", price_usd: 0, queries_included: 15, features: ["1 bot", "Basic training"], is_active: true, is_one_time: true },
  { id: "starter", name: "Starter", price_usd: 5, queries_included: 700, features: ["3 bots", "Email handoff"], is_active: true, is_one_time: true },
  { id: "basic", name: "Basic", price_usd: 10, queries_included: 1400, features: ["5 bots", "Slack handoff"], is_active: true, is_one_time: true },
  { id: "standard", name: "Standard", price_usd: 15, queries_included: 2100, features: ["10 bots", "Custom branding"], is_active: true, is_one_time: true },
  { id: "pro", name: "Pro", price_usd: 25, queries_included: 3500, features: ["25 bots", "Advanced agentic"], is_active: true, is_one_time: true },
  { id: "business", name: "Business", price_usd: 50, queries_included: 7000, features: ["Unlimited bots", "GPT-5", "Priority support"], is_active: true, is_one_time: true },
];

const COUNTRIES = ["United States", "India", "United Kingdom", "Germany", "Canada", "Australia", "France", "Brazil", "Japan", "Singapore", "Netherlands", "Mexico"];
const BIZ_PREFIXES = ["Acme", "Nova", "Helio", "Quantum", "Apex", "Lumen", "Stellar", "Vertex", "Pulse", "Atlas", "Orbit", "Forge", "Onyx", "Cipher", "Vivid", "North", "South", "Iron", "Echo", "Pixel"];
const BIZ_SUFFIXES = ["Labs", "Studios", "Health", "Retail", "Logistics", "Bank", "Apparel", "Foods", "Tech", "Cloud", "Media", "Capital", "Education", "Wellness", "Robotics", "Insurance"];
const CONTACTS = ["Aarav Kumar", "Priya Sharma", "Liam Walker", "Olivia Martin", "Noah Chen", "Emma Müller", "Ethan Tanaka", "Sofia García", "James Wilson", "Ava Johnson", "Lucas Silva", "Mia Lee", "Mason Brown", "Isabella Costa", "Ben Davis", "Charlotte Singh", "Henry Park", "Amelia Rossi", "Alex Patel", "Zoe Nguyen"];

function seedRand(seed: number) {
  let s = seed >>> 0;
  return () => {
    s = (s * 1664525 + 1013904223) >>> 0;
    return s / 0xffffffff;
  };
}
const rand = seedRand(0xb01c91);
const pick = <T,>(arr: T[]) => arr[Math.floor(rand() * arr.length)];
const between = (a: number, b: number) => Math.floor(rand() * (b - a + 1)) + a;
const daysAgo = (d: number) => {
  const t = new Date();
  t.setDate(t.getDate() - d);
  t.setHours(between(0, 23), between(0, 59), between(0, 59));
  return t.toISOString();
};

function genUsers(n: number): PlatformUser[] {
  const out: PlatformUser[] = [];
  const planPool: PlanTier[] = ["free", "free", "free", "starter", "starter", "basic", "standard", "pro", "business"];
  for (let i = 0; i < n; i++) {
    const business = `${pick(BIZ_PREFIXES)} ${pick(BIZ_SUFFIXES)}`;
    const plan = pick(planPool);
    const planMeta = PLANS.find((p) => p.id === plan)!;
    const purchases = plan === "free" ? 1 : between(1, 6);
    const purchased = planMeta.queries_included * purchases;
    const used = Math.min(purchased, between(0, purchased));
    const statusRoll = rand();
    const status = statusRoll < 0.85 ? "active" : statusRoll < 0.93 ? "suspended" : "churned";
    out.push({
      id: `usr_${(i + 1).toString().padStart(4, "0")}`,
      business_name: business,
      email: `${business.toLowerCase().replace(/[^a-z]/g, "")}@example.com`,
      contact_name: pick(CONTACTS),
      country: pick(COUNTRIES),
      registered_at: daysAgo(between(0, 365)),
      last_active_at: status === "churned" ? daysAgo(between(45, 200)) : daysAgo(between(0, status === "suspended" ? 30 : 7)),
      plan,
      status,
      queries_used: used,
      queries_remaining: purchased - used,
      queries_purchased_total: purchased,
      total_spent_usd: planMeta.price_usd * purchases,
      bots_configured: between(1, 8),
    });
  }
  return out;
}

function genTransactions(users: PlatformUser[]): Transaction[] {
  const tx: Transaction[] = [];
  let id = 1;
  for (const u of users) {
    if (u.plan === "free") continue;
    const plan = PLANS.find((p) => p.id === u.plan)!;
    const count = Math.max(1, Math.round(u.total_spent_usd / plan.price_usd));
    for (let i = 0; i < count; i++) {
      const gateway = u.country === "India" ? (rand() > 0.4 ? "phonepe" : "stripe") : "stripe";
      const statusRoll = rand();
      const status = statusRoll < 0.93 ? "settled" : statusRoll < 0.97 ? "refunded" : "pending";
      tx.push({
        id: `tx_${id.toString().padStart(6, "0")}`,
        user_id: u.id,
        business_name: u.business_name,
        plan: u.plan,
        amount_usd: plan.price_usd,
        gateway,
        status,
        created_at: daysAgo(between(0, 240)),
      });
      id++;
    }
  }
  return tx.sort((a, b) => b.created_at.localeCompare(a.created_at));
}

function genReviews(users: PlatformUser[]): Review[] {
  const cats: Review["category"][] = ["general", "bug", "feature_request", "ux", "performance"];
  const samples = [
    "Bot picks up context across turns surprisingly well.",
    "Handoff to Slack would be useful for our team.",
    "Streaming sometimes hangs after 30 seconds.",
    "Love the agentic mode — saved us hours.",
    "Pricing per query feels fair vs monthly seats.",
    "Wish I could brand the widget more aggressively.",
    "Document indexing took ~3 minutes for a 40MB PDF, that's slower than I expected.",
    "Setup was painless. Up and running in 15 min.",
    "Spell-check on uploaded knowledge would be helpful.",
    "Got rate-limited mid-demo. Awkward.",
  ];
  const out: Review[] = [];
  for (let i = 0; i < 38; i++) {
    const u = pick(users);
    const r = (between(1, 10) <= 7 ? 5 : between(2, 4)) as Review["rating"];
    out.push({
      id: `rev_${(i + 1).toString().padStart(4, "0")}`,
      user_id: u.id,
      business_name: u.business_name,
      rating: r,
      category: pick(cats),
      text: pick(samples),
      status: pick(["new", "new", "reviewed", "resolved", "flagged"] as const),
      created_at: daysAgo(between(0, 90)),
    });
  }
  return out.sort((a, b) => b.created_at.localeCompare(a.created_at));
}

function genTickets(users: PlatformUser[]): Ticket[] {
  const subjects = [
    "Cannot upload PDF >10MB",
    "Billing receipt missing",
    "Widget not loading on Safari",
    "Need plan upgrade override",
    "Bot ignoring training docs",
    "PhonePe payment stuck pending",
    "Refund request for accidental purchase",
    "Streaming response cuts off",
    "Webhook signature invalid",
    "API rate limit too tight",
  ];
  const priorities: Ticket["priority"][] = ["low", "medium", "medium", "medium", "high", "urgent"];
  const statuses: Ticket["status"][] = ["open", "open", "in_progress", "resolved", "closed"];
  const types: Ticket["complaint_type"][] = ["billing", "technical", "feature", "abuse", "other"];
  const out: Ticket[] = [];
  for (let i = 0; i < 24; i++) {
    const u = pick(users);
    const created = daysAgo(between(0, 60));
    const status = pick(statuses);
    out.push({
      id: `tkt_${(i + 1).toString().padStart(4, "0")}`,
      user_id: u.id,
      business_name: u.business_name,
      subject: pick(subjects),
      complaint_type: pick(types),
      description:
        "Hi team — we've been hitting this issue across two workspaces. Detailed repro steps and a screen recording are attached. Could really use a fix before Friday.",
      priority: pick(priorities),
      status,
      created_at: created,
      updated_at: status === "open" ? created : daysAgo(between(0, 30)),
      resolved_at: status === "resolved" || status === "closed" ? daysAgo(between(0, 25)) : undefined,
      thread: [
        {
          id: `msg_${i}_0`,
          author: "user",
          author_name: u.business_name,
          body: "Filed via in-app support form.",
          created_at: created,
          internal: false,
        },
      ],
    });
  }
  return out.sort((a, b) => b.created_at.localeCompare(a.created_at));
}

function genTimeSeries(days: number, base: number, growth = 1.02, noise = 0.18): TimePoint[] {
  const out: TimePoint[] = [];
  let v = base / Math.pow(growth, days);
  for (let i = days - 1; i >= 0; i--) {
    v = v * growth * (1 + (rand() - 0.5) * noise);
    const d = new Date();
    d.setDate(d.getDate() - i);
    out.push({ date: d.toISOString().slice(0, 10), value: Math.max(0, Math.round(v)) });
  }
  return out;
}

function genAnalytics(users: PlatformUser[]): AnalyticsBundle {
  const userGrowth = genTimeSeries(60, users.length, 1.015, 0.08);
  let cum = 0;
  const cumulative = userGrowth.map((p) => ({ date: p.date, value: (cum += Math.round(p.value * 0.06)) }));

  return {
    user_growth: cumulative,
    revenue_trend: genTimeSeries(30, 4200, 1.03, 0.22),
    query_volume: genTimeSeries(30, 18000, 1.01, 0.25),
    signups_trend: genTimeSeries(30, 22, 1.02, 0.4),
    plan_distribution: PLANS.map((p) => ({
      plan: p.id,
      users: users.filter((u) => u.plan === p.id).length,
      revenue: users.filter((u) => u.plan === p.id).reduce((s, u) => s + u.total_spent_usd, 0),
    })),
    avg_queries_per_user_day: 14,
    avg_queries_per_user_month: 380,
    peak_hours: Array.from({ length: 24 }, (_, h) => ({
      hour: h,
      queries: Math.round(2000 + Math.sin((h - 4) / 4) * 1500 + rand() * 600),
    })),
    top_users: [...users]
      .sort((a, b) => b.queries_used - a.queries_used)
      .slice(0, 8)
      .map((u) => ({ user_id: u.id, business_name: u.business_name, queries: u.queries_used })),
    bot_avg_response_ms: 1280,
    handoff_rate_pct: 6.4,
    top_topics: [
      { topic: "Order status", count: 3210 },
      { topic: "Refund / return", count: 2410 },
      { topic: "Pricing & plans", count: 1890 },
      { topic: "Shipping info", count: 1530 },
      { topic: "Account access", count: 1220 },
      { topic: "Product specs", count: 980 },
      { topic: "Bug report", count: 540 },
    ],
    bot_satisfaction_pct: 87.3,
    feature_usage: [
      { feature: "Document training", usage_pct: 92, trend_pct: 4 },
      { feature: "Custom branding", usage_pct: 71, trend_pct: 6 },
      { feature: "Handoffs (Slack/Email)", usage_pct: 58, trend_pct: 12 },
      { feature: "Quick questions", usage_pct: 64, trend_pct: 3 },
      { feature: "Specific questions", usage_pct: 49, trend_pct: 8 },
      { feature: "Agentic mode (tools)", usage_pct: 34, trend_pct: 22 },
      { feature: "Webhooks", usage_pct: 18, trend_pct: 5 },
    ],
    geo_breakdown: COUNTRIES.map((c) => ({
      country: c,
      users: users.filter((u) => u.country === c).length,
    })).sort((a, b) => b.users - a.users),
    device_breakdown: [
      { device: "Desktop", pct: 64 },
      { device: "Mobile", pct: 28 },
      { device: "Tablet", pct: 8 },
    ],
    retention_day7: 62.1,
    retention_day30: 41.8,
    churn_reasons: [
      { reason: "Switched to in-house solution", pct: 28 },
      { reason: "Price", pct: 22 },
      { reason: "Missing feature", pct: 19 },
      { reason: "Performance issues", pct: 14 },
      { reason: "Unused / no business need", pct: 17 },
    ],
  };
}

function genNotifications(): Notification[] {
  return [
    {
      id: "nfn_0001",
      title: "Scheduled maintenance — Sat 02:00 UTC",
      message: "We'll be performing a routine database upgrade. Expect ~5 minutes of degraded performance on chat streaming.",
      type: "warning",
      audience: { kind: "all" },
      sent_at: daysAgo(3),
      delivery_status: "sent",
      recipient_count: 1248,
      created_by: "Riya (Super Admin)",
    },
    {
      id: "nfn_0002",
      title: "New pricing: query packs never expire",
      message: "We've moved away from monthly subscriptions. Any queries you purchase are yours forever. Tap the pricing page for the new grid.",
      type: "info",
      audience: { kind: "plan", plans: ["free", "starter"] },
      sent_at: daysAgo(8),
      delivery_status: "sent",
      recipient_count: 740,
      created_by: "Riya (Super Admin)",
    },
    {
      id: "nfn_0003",
      title: "We miss you — 50% off on Standard",
      message: "Haven't seen you in a while. Here's a one-time 50% off code for the Standard pack: COMEBACK50.",
      type: "info",
      audience: { kind: "activity", status: "churned" },
      scheduled_for: new Date(Date.now() + 86_400_000 * 2).toISOString(),
      delivery_status: "scheduled",
      recipient_count: 89,
      created_by: "Karan (Support Admin)",
    },
  ];
}

function genAdmins(): AdminUser[] {
  return [
    { id: "adm_001", email: "riya@botgpt.com", name: "Riya Mehta", role: "super_admin", twofa_enabled: true, created_at: daysAgo(420), last_login_at: daysAgo(0) },
    { id: "adm_002", email: "karan@botgpt.com", name: "Karan Singh", role: "support_admin", twofa_enabled: true, created_at: daysAgo(180), last_login_at: daysAgo(1) },
    { id: "adm_003", email: "deepa@botgpt.com", name: "Deepa Iyer", role: "finance_admin", twofa_enabled: false, created_at: daysAgo(120), last_login_at: daysAgo(2) },
    { id: "adm_004", email: "neo@botgpt.com", name: "Neo Park", role: "analytics_admin", twofa_enabled: false, created_at: daysAgo(60), last_login_at: daysAgo(0) },
  ];
}

function genAudit(): AuditEntry[] {
  return [
    { id: "aud_001", admin_id: "adm_001", admin_name: "Riya Mehta", admin_role: "super_admin", action: "Suspended user", target_type: "user", target_id: "usr_0042", target_label: "Pulse Logistics", detail: "Spam reports from 3 customers", created_at: daysAgo(0) },
    { id: "aud_002", admin_id: "adm_002", admin_name: "Karan Singh", admin_role: "support_admin", action: "Resolved ticket", target_type: "ticket", target_id: "tkt_0008", target_label: "Widget not loading on Safari", created_at: daysAgo(1) },
    { id: "aud_003", admin_id: "adm_003", admin_name: "Deepa Iyer", admin_role: "finance_admin", action: "Refunded transaction", target_type: "user", target_id: "usr_0019", target_label: "Orbit Cloud", detail: "Duplicate purchase, $25 USD refunded", created_at: daysAgo(2) },
    { id: "aud_004", admin_id: "adm_001", admin_name: "Riya Mehta", admin_role: "super_admin", action: "Toggled feature flag", target_type: "settings", target_id: "agentic_mode", target_label: "Agentic mode → on (all tiers)", created_at: daysAgo(4) },
    { id: "aud_005", admin_id: "adm_001", admin_name: "Riya Mehta", admin_role: "super_admin", action: "Sent broadcast", target_type: "notification", target_id: "nfn_0001", target_label: "Scheduled maintenance — Sat 02:00 UTC", created_at: daysAgo(3) },
  ];
}

function genSettings(): PlatformSettings {
  return {
    maintenance_mode: { enabled: false, message: "We're upgrading the database. Back in ~5 minutes." },
    announcement_banner: {
      enabled: true,
      message: "Query packs never expire — see the new pricing grid.",
      severity: "info",
    },
    feature_flags: [
      { key: "agentic_mode", label: "Agentic Mode", description: "Tool-calling agentic chat loop", enabled: true, coming_soon: false },
      { key: "agentic_handoff_email", label: "Email handoff", description: "Bots can email a human teammate", enabled: true, coming_soon: false },
      { key: "agentic_handoff_slack", label: "Slack handoff", description: "Bots can post into a Slack channel", enabled: true, coming_soon: false },
      { key: "voice_calls", label: "Voice agent (beta)", description: "Inbound voice support for bots", enabled: false, coming_soon: true },
      { key: "multi_lang_auto", label: "Auto-translate", description: "Translate responses to the visitor's language", enabled: false, coming_soon: true },
      { key: "agentic_browse", label: "Web browsing tool", description: "Let the bot fetch live web pages", enabled: false, coming_soon: true },
    ],
  };
}

export function buildSeed() {
  const users = genUsers(120);
  const admins = genAdmins();
  return {
    admins,
    users,
    plans: PLANS,
    transactions: genTransactions(users),
    reviews: genReviews(users),
    tickets: genTickets(users),
    notifications: genNotifications(),
    audit: genAudit(),
    settings: genSettings(),
    analytics: genAnalytics(users),
  };
}
