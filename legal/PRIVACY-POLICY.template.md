# Privacy Policy — TEMPLATE

> ⚠️  This is a **template**. Have an attorney review and customise before
> publishing. Replace every placeholder in square brackets. This document
> is not legal advice.

_Last updated: [DATE]._

## 1. Who we are

[COMPANY NAME] ("we", "us", "our") operates the BotPlexus platform at
[DOMAIN]. We are the data controller for your account information and a
data processor for the content you ingest into your chatbot.

## 2. What we collect

**Account data (controller):** name, email, hashed password (via Supabase),
billing address, payment metadata returned by Stripe.

**Workspace data (processor):** documents you upload, chat transcripts,
customer profiles, custom CSS, tool configurations, and any data your
chatbot users submit through the widget.

**Operational data:** logs (request paths, latencies, error messages, IP
addresses for rate-limiting), Sentry error reports.

## 3. How we use it

- To provide the service: store and retrieve your data, run the chatbot
  pipeline, send transactional emails.
- To operate the service: monitor reliability, debug errors, prevent abuse.
- To bill you: process payments through Stripe.
- To communicate with you: account and product notifications.

We do not sell your data. We do not use customer data to train models.

## 4. Sub-processors

| Sub-processor | Purpose | Region |
|---------------|---------|--------|
| Neon | Postgres database | [REGION] |
| Supabase | Authentication | [REGION] |
| OpenAI | Embeddings, chat completion | US |
| Anthropic | Optional: alternate LLM provider | US |
| Stripe | Payments | Global |
| Sentry | Error tracking | US/EU |
| [Object store] | File storage | [REGION] |
| Resend | Transactional email | US |

A current list is maintained at [/legal/subprocessors](#).

## 5. Data retention

- Account data: retained while your account is active; deleted 30 days
  after account closure (or sooner on request).
- Workspace data: retained per your project's `retention_days` setting
  (default 180 days). You can shorten it in Settings → Privacy.
- Backups: up to 30 days, then irrevocably purged.

## 6. Your rights (GDPR / CCPA / others)

- **Access:** request a copy of your data — we'll respond within 30 days.
- **Erasure:** delete your account, or delete an individual customer record
  via Dashboard → Customers → Delete. We cascade through every PII table.
- **Portability:** Dashboard → Customers → Export returns a JSON file.
- **Restriction / objection:** contact privacy@[DOMAIN].
- **Complain:** to your local supervisory authority (EU: your DPA; UK: ICO;
  CA: California AG).

## 7. International transfers

We rely on Standard Contractual Clauses where applicable. Sub-processor
SCCs are linked in our DPA available at [URL].

## 8. Security

See [/docs/SECURITY.md](../docs/SECURITY.md). Vulnerability reports go to
security@[DOMAIN].

## 9. Children

The service is not directed at users under 16. We do not knowingly collect
data from children.

## 10. Changes

We will post material changes to this page at least 30 days before they
take effect.

## 11. Contact

privacy@[DOMAIN]
[POSTAL ADDRESS]
