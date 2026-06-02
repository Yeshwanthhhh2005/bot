# BotPlexus Admin Console

A **standalone** admin dashboard for the BotPlexus platform. This app lives in its own folder (`admin-client/`), has its own `package.json`, builds independently of the main `client/`, and is intended to be deployed to a separate subdomain (e.g. `admin.botgpt.com`) — completely separate from the user-facing app.

## What's in the box

- **Auth + RBAC** — dedicated login page with optional 2FA. Four admin roles:
  - **Super Admin** — full access
  - **Support Admin** — users, complaints, reviews, notifications
  - **Finance Admin** — revenue, subscriptions, billing
  - **Analytics Admin** — read-only analytics
- **Section 1 — Overview** — DAU/WAU/MAU, signups, queries, revenue, charts (user growth, revenue, queries, plan mix, signups). Auto-refreshes every 15s.
- **Section 2 — User Management** — searchable/filterable user table; per-user detail page with billing, reviews, tickets, notifications, plan override, query-balance reset, suspend/reactivate, delete.
- **Section 3 — Subscriptions & Revenue** — MRR/ARR/monthly revenue, revenue-by-plan donut, transactions table (filter + CSV export), plan editor.
- **Section 4 — Platform Analytics** — usage, peak hours, top users, top topics, bot performance, feature adoption, geo, device, retention (D7/D30), churn reasons.
- **Section 5 — Reviews & Feedback** — review list with rating/category/status filters; mark reviewed/resolved/flagged; internal notes; summary stats.
- **Section 6 — Complaints & Tickets** — ticket queue with priority/status/type filters; per-ticket detail with conversation thread, internal notes, status/priority changes, escalation; CSV export.
- **Section 7 — Notifications** — composer with title/body/type, target audience selector (all / users / plan / activity / signup range), schedule for later, preview, history log, cancel scheduled.
- **Section 8 — Platform Settings** — feature flags, plan config, maintenance mode, global announcement banner, admin account management (add/edit role/toggle 2FA/remove).
- **Section 9 — Audit Logs** — full action history (who/what/when/target/detail), filter by admin/type/date, full-text search, CSV export.

Every state-changing action is recorded to the audit log automatically.

## Tech stack

Matches the main BotPlexus client so the design language is identical:

- **React 19** + **Vite** + **TypeScript**
- **Tailwind CSS v4** + Shadcn (New-York style) + Inter font
- **TanStack React Query** for data fetching + cache
- **Wouter** for routing
- **Recharts** for charts
- **Lucide** icons
- **Sonner** for toasts

## Mock backend

The admin console currently runs against a **mock API layer** (`src/lib/api.ts`) backed by `localStorage`. The function signatures are designed to mirror what a future `/api/admin/*` REST surface would look like, so swapping the mock for live `fetch()` calls is a one-file change.

The seed data lives in `src/lib/mockData.ts` and includes ~120 fake businesses, transactions, reviews, tickets, notifications, plans, feature flags, and audit entries. To reset state, clear the `botgpt-admin-db-v1` localStorage key (or open DevTools → Application → Local Storage and delete it).

## Demo credentials

| Email                 | Role            | 2FA |
| --------------------- | --------------- | --- |
| `riya@botgpt.com`     | Super Admin     | yes |
| `karan@botgpt.com`    | Support Admin   | yes |
| `deepa@botgpt.com`    | Finance Admin   | no  |
| `neo@botgpt.com`      | Analytics Admin | no  |

Password: `Admin@123` · 2FA code (when prompted): `123456`

## Running locally

```bash
cd admin-client
npm install
npm run dev
# → http://localhost:5180
```

The port is `5180` (deliberately different from the main client's `5173`).

## Deploying

```bash
cd admin-client
npm run build
# → dist/ is a fully static bundle. Deploy to admin.botgpt.com behind your CDN.
```

Recommended hardening when going live:

- Serve only over HTTPS, with `Strict-Transport-Security` preload
- Restrict the admin subdomain to a VPN or IP allowlist at the edge
- Set the response header `X-Robots-Tag: noindex` (already in the HTML meta)
- Wire login + 2FA to the real backend; replace the mock `login()` / `verify2FA()` in `src/lib/api.ts`
- Replace the localStorage layer with `fetch("/api/admin/...")` calls

## Wiring to the real backend (later)

Each function in `src/lib/api.ts` corresponds to one endpoint. Replace the body — keep the return shape:

```ts
// Before (mock)
export async function listUsers(): Promise<PlatformUser[]> {
  await sleep(180);
  return [...db().users];
}

// After (live)
export async function listUsers(): Promise<PlatformUser[]> {
  const r = await fetch("/api/admin/users", { credentials: "include" });
  if (!r.ok) throw new Error(`Failed: ${r.status}`);
  return r.json();
}
```

The TanStack Query hooks already handle caching, refetch, and invalidation — no other code needs to change.

## Folder structure

```
admin-client/
  src/
    App.tsx              - top-level router + auth guard
    main.tsx             - React entry; QueryClient + AuthProvider + Toaster
    index.css            - design tokens (matches main client palette)
    lib/
      api.ts             - mock API + audit logger (swap for fetch later)
      mockData.ts        - seed data (~120 users, transactions, tickets, etc.)
      types.ts           - TypeScript types shared across the app
      csv.ts             - generic CSV export
      utils.ts           - cn(), formatters
    hooks/
      useAuth.tsx        - RBAC, 2FA, session
    components/
      ui/                - Shadcn primitives (button, card, table, ...)
      layout/            - AdminLayout / Sidebar / Header
      charts.tsx         - Recharts wrappers (Trend{Area,Line,Bar}, PieDonut)
      MetricCard.tsx
      StatusPill.tsx
      ConfirmDialog.tsx
      ExportButton.tsx
      RequireRole.tsx
      EmptyState.tsx
      AnnouncementStrip.tsx
    pages/
      Login.tsx
      Overview.tsx
      Users.tsx        / UserDetail.tsx
      Subscriptions.tsx
      Analytics.tsx
      Reviews.tsx
      Complaints.tsx   / ComplaintDetail.tsx
      Notifications.tsx
      Settings.tsx
      AuditLogs.tsx
      NotFound.tsx
```

## Known limitations of this scaffold

These are intentional — they will resolve once the real backend lands:

- **No real auth**: passwords and 2FA codes are checked client-side against constants.
- **No real-time push**: critical metrics use polling (15–30s `refetchInterval`) instead of websockets.
- **localStorage persistence**: resetting the browser clears all admin actions you took locally.
- **Notification "delivery"**: notifications are recorded but no actual email/in-app push fires.
- **Analytics numbers are seeded**: they're realistic-looking but not derived from real platform usage.
