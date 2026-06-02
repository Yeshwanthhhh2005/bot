# Payments Testing Guide

The BotPlexus billing layer now runs on **one-time query-pack purchases** —
no subscriptions, no monthly resets. This doc covers how to verify each
gateway end-to-end before going live.

---

## Pricing tiers (seeded by migration 016)

| Plan      | USD  | INR (₹83/$1)   | Queries added |
| --------- | ---- | -------------- | ------------- |
| Free      | $0   | ₹0             | 15 (signup)   |
| Starter   | $5   | ₹415           | 700           |
| Basic     | $10  | ₹830           | 1,400         |
| Standard  | $15  | ₹1,245         | 2,100         |
| Pro       | $25  | ₹2,075         | 3,500         |
| Business  | $50  | ₹4,150         | 7,000         |

Queries are a **lifetime balance** — they don't expire and don't reset
monthly. A user's `subscriptions.remaining_queries` is decremented by 1
on every successful chatbot turn and topped up on every successful
payment webhook (idempotent via `transactions.payment_id`).

The file-upload limit is **1 MB on Free** and per the plan column on
paid tiers (Starter 25 MB → Business 250 MB). All other feature flags
(streaming, handoff, …) follow the user's `last_paid_plan_id` so once
they've bought a tier they keep its features even after their balance
hits zero.

---

## Environment setup

Copy `.env.example` → `.env` and fill in:

```bash
# Stripe (cards, global)
STRIPE_SECRET_KEY=sk_test_...
STRIPE_WEBHOOK_SECRET=whsec_...

# PhonePe (UPI, India only)
PHONEPE_MERCHANT_ID=PGTESTPAYUAT86         # PhonePe sandbox test merchant
PHONEPE_SALT_KEY=96434309-7796-489d-8924-ab56988a6076
PHONEPE_SALT_INDEX=1
PHONEPE_ENV=sandbox

# Conversion + base URL
USD_TO_INR_RATE=83.0
PUBLIC_BASE_URL=https://your-tunnel.ngrok.io   # required for PhonePe callbacks
```

Run the migration:

```bash
alembic upgrade head     # applies 016_query_packs
```

---

## Testing Stripe (test mode)

1. Make sure the Stripe webhook is registered at
   `POST /api/webhooks/stripe` with these events:
   * `payment_intent.succeeded`
   * `payment_intent.payment_failed`
   * `checkout.session.completed`
   * `charge.refunded`
2. Forward webhooks locally with the Stripe CLI:
   ```bash
   stripe listen --forward-to localhost:5000/api/webhooks/stripe
   ```
   Copy the `whsec_…` it prints into `STRIPE_WEBHOOK_SECRET`.
3. Go to `/app/pricing`, pick any paid plan, click **Card**.
4. Use the test card:
   * Success: `4242 4242 4242 4242` / any future expiry / any CVC.
   * Decline: `4000 0000 0000 0002`.
   * 3DS challenge: `4000 0027 6000 3184`.
5. After the redirect:
   * `transactions` row flips to `status='success'`.
   * `subscriptions.remaining_queries` increases by `queries_included`.
   * The dashboard sidebar counter updates within ~10s (or sooner if
     `?billing=success` triggers an explicit `refresh()`).

**Idempotency:** replay the webhook with `stripe events resend <evt_id>`
— the transactions table's `UNIQUE(payment_gateway, payment_id)`
constraint plus the `_settle_transaction` guard make the second
delivery a no-op. Verify the balance does **not** double.

---

## Testing PhonePe UPI (sandbox)

PhonePe sandbox lives at `https://api-preprod.phonepe.com/apis/pg-sandbox`.

1. Sign up at <https://business.phonepe.com> and grab sandbox creds, or
   use PhonePe's public test merchant: `PGTESTPAYUAT86` / salt key
   `96434309-7796-489d-8924-ab56988a6076` / salt index `1`.
2. Expose your local server publicly so PhonePe can hit
   `/api/webhooks/phonepe`:
   ```bash
   ngrok http 5000
   # → set PUBLIC_BASE_URL=https://<id>.ngrok.io
   ```
3. Switch the pricing page to **₹ INR** (currency toggle). The
   "UPI / PhonePe / GPay" button appears when `supports_upi=true` in
   the `/api/billing/plans` response.
4. Click it — you'll be redirected to the PhonePe hosted payment page.
5. Sandbox test instruments:
   * **UPI Intent**: enter any UPI ID ending in `@ybl` (e.g. `test@ybl`).
   * **Card**: `4242 4242 4242 4242`, expiry `12/25`, CVC `123`.
   * PhonePe's sandbox auto-marks the transaction as SUCCESS within ~5s.
6. PhonePe redirects the browser back to `/app/pricing?billing=success`
   **and** fires an S2S callback to `/api/webhooks/phonepe`.
7. The webhook:
   * Verifies `X-VERIFY` via `sha256(body + saltKey)###saltIndex`.
   * Re-checks the transaction status via the PhonePe Status API
     (defence-in-depth — replay-safe even if signature check is bypassed).
   * Settles the `transactions` row and credits queries.

**Common failure modes:**

* **PhonePe redirect succeeds but queries don't credit** → callback
  hasn't reached your server. Check `PUBLIC_BASE_URL` is reachable
  from the public internet and matches the URL passed in
  `initiate_payment(callback_url=...)`.
* **`Invalid signature` 400 on callback** → `PHONEPE_SALT_KEY` /
  `PHONEPE_SALT_INDEX` don't match the merchant credentials. Sandbox
  and prod salts are different.
* **PhonePe returns `BAD_REQUEST` on init** → most often
  `merchantTransactionId` is too long (≤38 chars) or `amount` is
  ≤ 0 paise.

---

## Manual smoke test (curl)

```bash
# Authenticated as a test user — token from /api/auth/debug-token
TOKEN=eyJ...

# 1) Inspect the current balance
curl -H "Authorization: Bearer $TOKEN" http://localhost:5000/api/billing/balance
# → {"remaining": 15, "purchased": 0, "used": 0}

# 2) Trigger a chat query (decrement)
curl -X POST -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"project_id":"...","message":"hi"}' \
  http://localhost:5000/api/query
# → balance: remaining drops to 14

# 3) Burn the last 14 queries and verify 402 on the 15th
for i in $(seq 1 14); do
  curl -X POST -H "Authorization: Bearer $TOKEN" \
    -H "Content-Type: application/json" \
    -d '{"project_id":"...","message":"q"}' \
    http://localhost:5000/api/query
done
curl -X POST -H "Authorization: Bearer $TOKEN" -d '...' http://localhost:5000/api/query
# → HTTP 402
# → {"detail": {"detail": "You've used all your queries. Top up to continue.", ...}}

# 4) Buy a Starter pack via Stripe (returns checkout URL)
curl -X POST -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"plan_id":"starter","success_url":"http://localhost:5173/app/pricing?billing=success","cancel_url":"http://localhost:5173/app/pricing","region":"global"}' \
  http://localhost:5000/api/billing/checkout/stripe

# 5) Complete payment in browser, then verify
curl -H "Authorization: Bearer $TOKEN" http://localhost:5000/api/billing/balance
# → {"remaining": 700, "purchased": 700, "used": 15}

# 6) Check transactions
curl -H "Authorization: Bearer $TOKEN" http://localhost:5000/api/billing/transactions
```

---

## Production checklist

- [ ] `STRIPE_SECRET_KEY` switched to `sk_live_...`
- [ ] Stripe webhook endpoint registered for the **live** account
- [ ] `PHONEPE_ENV=production` and prod merchant credentials in place
- [ ] `PUBLIC_BASE_URL` set to the real HTTPS hostname
- [ ] `MOCK_BILLING=false` (the config validator refuses prod boot otherwise)
- [ ] Migration `016` applied to the production database
- [ ] A test purchase on each gateway has actually fired the webhook in
      prod (Stripe + PhonePe both deliver to the live URL — verify in
      both dashboards under "Webhooks → Recent deliveries").
