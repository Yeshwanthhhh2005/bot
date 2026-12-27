# Deploying BotPlexus on Vercel

BotPlexus runs on Vercel as two projects from this one repo:

| Vercel project | Root directory | What it runs | Domain |
|---|---|---|---|
| Main | repo root | The existing `Dockerfile` on Vercel's Container Runtime (beta): FastAPI backend, website, dashboard, `widget.js` | botplexus.com, www.botplexus.com |
| Admin | `admin-client/` | The admin console as a static Vite site; `/api/*` is proxied to botplexus.com | your admin domain |

The database (Neon) and login (Supabase Auth) don't change. Uploaded files move
from Google Cloud Storage to Supabase Storage.

## What runs differently on Vercel

- **Scale to zero.** The container stops after 5 minutes without traffic. The
  first visit after that waits for a cold start: the app connects to Neon and
  loads its schema before answering.
- **Uploads are capped at 4 MB per file.** Vercel rejects request bodies over
  4.5 MB. The dashboard sends one file per request and enforces 4 MB.
- **Document processing finishes inside the upload request**
  (`BACKGROUND_INLINE=true`), because Vercel can freeze an instance once the
  response is sent. Uploads take longer to return, but they aren't left
  half-processed.
- **Periodic jobs run once a day.** On an always-on server, loops handle
  URL auto-sync, stuck-document recovery, webhook retries, data retention and
  subscription expiry. On Vercel, a daily cron calls
  `/api/internal/cron/daily` at 20:30 UTC (02:00 IST), the most often the Hobby
  plan allows. For more frequent runs, point a free external scheduler
  (cron-job.org, a GitHub Actions schedule) at the same URL with the header
  `Authorization: Bearer <CRON_SECRET>`.
- **Requests time out after 300 seconds** (Hobby maximum). A large sitemap
  scrape can hit this; pages still processing are retried by the recovery job.

## Free-plan limits to keep in mind

- **Terms:** Vercel's Hobby plan is "for your personal or non-commercial use"
  (Vercel Terms of Service, section 4). Taking paid subscriptions is commercial
  use, and Vercel can remove Hobby deployments. Moving to Pro ($20/month) is
  the supported path once BotPlexus has paying customers.
- **Monthly quotas (Hobby):** 4 Active CPU-hours, 360 GB-hours of provisioned
  memory, 1,000,000 function invocations, 100 GB data transfer. When a quota
  runs out, the feature stops until 30 days have passed. Don't add keep-warm
  pings: an instance kept awake around the clock uses up the memory quota in
  about a week.

## One-time setup

### 1. Supabase Storage (replaces the Google Cloud bucket)

1. Supabase dashboard > project `vypkpyvanhnpmfpexxcm` > **Storage** > **New
   bucket**: name `botplexus-uploads`, **Private**.
2. **Storage > Settings > S3 Connection**: turn on S3 access and note the
   **Region**.
3. Same page > **S3 Access Keys > New access key**: copy the access key ID and
   the secret.
4. In `vercel.env` (one folder above the repo, not in git), fill in
   `S3_REGION`, `AWS_ACCESS_KEY_ID` and `AWS_SECRET_ACCESS_KEY`. The app
   refuses to start without the two keys.

Files uploaded before the move stay in the old GCS bucket, which can't be
reached while GCP billing is off. Their text chunks and embeddings are in Neon,
so the chatbot still answers from them. Only downloading or reprocessing those
old originals fails.

### 2. Main project

1. Push this branch to GitHub, or deploy from this folder with the CLI
   (`npx vercel@latest`, then `npx vercel@latest --prod`). `.vercelignore`
   keeps `node_modules`, `dist` and `admin-client` out of the upload.
2. Vercel dashboard > **Add New > Project** > import the repo. Leave Root
   Directory as the repo root. `vercel.json` selects the Container framework,
   region `sin1` (Singapore, next to the Neon database) and the daily cron.
3. **Settings > Environment Variables** > paste the full contents of
   `vercel.env` (Production). `PORT=5000` is required: Vercel routes to port 80
   unless `PORT` is set, and the container runs as a non-root user that can't
   bind port 80.
4. Deploy. Then check the deployment:
   - `https://<project>.vercel.app/api/health` returns `"database": "connected"`.
   - `https://<project>.vercel.app/?stay=1` loads the site. Without `?stay=1`
     it redirects to botplexus.com, because Razorpay only accepts checkout on
     the registered domain.
   - Upload a small PDF in the dashboard and confirm it reaches "done".

### 3. Admin project

1. **Add New > Project** > same repo > **Root Directory: `admin-client`**.
   `admin-client/vercel.json` selects Vite, builds to `dist`, and proxies
   `/api/*` to `https://botplexus.com`. No environment variables are needed.
2. Deploy, then add your admin domain under **Settings > Domains**.

### 4. Point the domains at Vercel

1. Main project > **Settings > Domains**: add `botplexus.com` and
   `www.botplexus.com`. Vercel shows the DNS records to create.
2. In Cloudflare DNS, create those records as **DNS only** (grey cloud), and
   remove the Worker routes that forwarded traffic to Cloud Run. With
   Cloudflare's proxy in front, Vercel sees Cloudflare's IP instead of the
   visitor's, which breaks per-visitor rate limiting.
3. Once botplexus.com loads from Vercel, re-test login, one widget chat and a
   checkout.

Nothing else needs changing: the Razorpay webhook
(`https://botplexus.com/api/webhooks/razorpay`) and the Supabase Auth redirect
URLs use the domain, which stays the same. Keep `SUPABASE_JWT_SECRET`
unchanged: it is also the key that encrypts saved secrets in Neon.

## Redeploying

Push to the production branch, or run `npx vercel@latest --prod` from the repo
root. Environment variable changes need a redeploy before they apply.
