# SaaS mode (Render)

Self-hosted remains the default (`DEPLOYMENT_MODE=selfhosted`). SaaS mode runs
one shared app with **one Postgres schema per store**, path routing
`/s/<slug>/…`, Stripe Billing, and Resend email.

## Plans

| Plan   | Users | Storage | Monthly | Yearly (2 months free) |
|--------|-------|---------|---------|------------------------|
| Solo   | 1     | 1 GB    | €5      | €50                    |
| Team   | 3     | 3 GB    | €12     | €120                   |
| Studio | 5     | 5 GB    | €20     | €200                   |

Trial: 14 days, card required (Stripe Checkout). Failed payment → 7-day grace,
then locked until paid. When a subscription **ends** (owner closes the store in
Billing, or Stripe deletes the subscription) the store is locked, the owner is
emailed, and its schema + R2 files are **purged 60 days later** by the daily
job (`app/saas/lifecycle.py`; reminder email 7 days before). Owners can export
and reactivate until then; reactivation is a new Checkout without trial.
The platform row stays as `closed` so the slug is never reused.

## VAT and legal identity

`BILLING_VAT_MODE=exempt` (default) charges no VAT on subscriptions and shows
prices as final amounts; `standard` turns on Stripe Tax (`automatic_tax`).
Checkout always collects the billing address and optional business VAT number
so they appear on the customer's invoice. In Stripe → Settings → Billing →
Invoice template, add any mandatory exemption mention for your situation as
the default footer (ask your accountant which applies).

`PROVIDER_NAME`, `PROVIDER_ADDRESS`, `PROVIDER_EMAIL` (plus optional
`PROVIDER_ENTERPRISE_NUMBER` / `PROVIDER_VAT_NUMBER`) fill the Terms, Privacy
policy, DPA (`/dpa`) and footer. **Signup is closed until the three required
fields are set**, and legal pages are `noindex` until then. The texts are a
reasonable starting point, not legal advice — have them reviewed.

## Architecture

- `platform` schema: tenants, operators, Stripe event idempotency, audit log
- `t_<slug>` schema per store: identical to a self-hosted database
- Root domain: marketing site (`/`, `/features`, `/use-cases`, `/screenshots`,
  `/faq`, `/pricing`, `/signup`, `/terms`, `/privacy`), Stripe webhook, operator panel
- Store UI: `/s/<slug>/…` (SCRIPT_NAME so `url_for` stays correct)
- Marketing locale: `?lang=nl|fr|en` + `sds_lang` cookie (independent of staff UI language)
- Terms/Privacy are a **draft** Belgian/EU skeleton — counsel review before launch
- Session cookies are path-scoped to `/s/<slug>`; remember cookies are per-tenant.
  `load_user` requires `session["tenant_slug"]` to match the current store.
- Signup `/signup/status` requires a short-lived signed token; abandoned `pending`
  tenants are purged by `flask tenants purge-pending` (also from `run-daily`).

## Environment

See `env.example` (SaaS block) and `render.yaml`. Required:

- `DEPLOYMENT_MODE=saas`
- `DATABASE_URL` (Postgres)
- `SAAS_BASE_URL` (https, no trailing slash)
- `EMAIL_BACKEND=resend`, `RESEND_API_KEY`, `RESEND_FROM_ADDRESS`
- Stripe secret / publishable / webhook secret + six Price ids

SMS, WhatsApp, and Mollie are disabled in SaaS mode.

## Stripe setup

1. Create three Products (Solo / Team / Studio), each with monthly + yearly
   Prices, `tax_behavior=inclusive`, currency EUR.
2. Put the six Price ids in the env vars listed in `env.example`.
3. Webhook endpoint: `https://<SAAS_BASE_URL>/stripe/webhook`  
   Events: `checkout.session.completed`, `customer.subscription.*`,
   `invoice.paid`, `invoice.payment_failed`.
4. Customer Portal: allow payment methods, invoices, cancel — **not** plan
   changes (plan changes go through `/s/<slug>/billing` so user limits apply).

## Resend

Verify your sending domain. `RESEND_FROM_ADDRESS` is the platform From; the
shop name is the display name and Reply-To uses `Settings.company_email`.

## Region & file storage

All Render services and the database run in **Frankfurt** (`render.yaml`);
the region cannot be changed after creation. The database accepts internal
connections only (`ipAllowList: []`).

Photo and logo bytes go to **Cloudflare R2**, not Postgres (the database only
keeps metadata + `storage_key`). Object keys are `t_<slug>/<uuid>`, so a
store's files can be deleted by prefix.

1. Cloudflare → R2 → Create bucket, **Jurisdiction: European Union** (keeps
   data in the EU; the endpoint then contains `.eu.`).
2. R2 → Manage API tokens → create a token with **Object Read & Write**
   scoped to that bucket only.
3. Set `OBJECT_STORAGE_BUCKET`, `OBJECT_STORAGE_ENDPOINT_URL`
   (`https://<account-id>.eu.r2.cloudflarestorage.com`),
   `OBJECT_STORAGE_ACCESS_KEY_ID`, `OBJECT_STORAGE_SECRET_ACCESS_KEY` on both
   web and worker. Keep the bucket private (no public access / r2.dev URL);
   files are always served through the login-gated `/files/<id>` route.
4. Move existing inline files once: `flask tenants run storage-offload`
   (self-hosted: `flask storage-offload`). Postgres only returns the freed
   space to the OS after `VACUUM FULL stored_files` per schema (locks the
   table briefly — run off-hours).

Self-hosted keeps bytes in Postgres unless a bucket is configured.

## Google sign-in

Optional. Leave `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` empty to keep the
feature off platform-wide. When both are set:

1. In Google Cloud Console create an OAuth 2.0 Web client.
2. Authorized redirect URI: `https://<SAAS_BASE_URL>/auth/google/callback`
   (one central callback for every store).
3. Put the client id/secret in the env vars (see `env.example` / `render.yaml`).
4. Each shop admin still has to enable **Allow Google sign-in** under Settings.
5. New staff via Google must be invited first (Users → Invite). Existing users
   whose verified Google email matches are linked on first Google sign-in.
   Google sign-in skips 2FA.

## Deploys & migrations

- Render runs `scripts/migrate-saas.sh` as the web service's `preDeployCommand`
  (platform schema, then `flask tenants upgrade-all`); the web container itself
  boots with `SKIP_MIGRATIONS=1`. Pre-deploy needs a paid Render instance type.
- `upgrade-all` holds a Postgres advisory lock, skips stores already at head,
  keeps going when one store fails, and exits non-zero at the end — the
  release is aborted and the previous version keeps serving.
- Because a failed release can leave some stores migrated while old code is
  still live, **every tenant migration must be backward-compatible** with the
  previous release (add columns nullable/with defaults; drop in a later release).
- Provisioning a new store (Stripe webhook and success-page poll) is serialized
  per tenant with an advisory lock; only the call that actually provisions sends
  the welcome email. A store stuck in `provisioning` is retried by the next poll.
- Store URLs are capped at 40 characters so `t_<slug>` never hits Postgres's
  63-byte identifier truncation.

## Rate limiting

`RATELIMIT_DEFAULT` (default `1000 per hour`) is keyed per signed-in user per
store, per IP when anonymous. `/healthz`, `/stripe/webhook`, `/files/…`, the
manifest and service worker are exempt. A Redis outage disables limiting
instead of failing requests (`RATELIMIT_SWALLOW_ERRORS`).

## First operator

```bash
flask upgrade-platform
flask operator create --email you@example.com --password '…'
```

Open `/operator/`.

## CLI

```bash
flask tenants list
flask tenants create --slug atelier --name "Atelier" --email a@b.c --password '…'
flask tenants upgrade-all
flask tenants suspend atelier
flask tenants export atelier -o atelier.zip
flask tenants purge-pending --hours 48
flask tenants purge-ended            # reminders + purge (also in run-daily)
flask tenants purge atelier --yes    # erase a canceled store now (GDPR request)
flask tenants run webhooks-retry
flask tenants run-daily
```

## Self-hosted

Unchanged: `docker compose up`, free and unlimited, optional SMTP or your own
Resend key via `EMAIL_BACKEND=resend`. The former static marketing site
(`DrytrixPublicWebsiteSeamdestress`) is superseded for SaaS by the in-app
marketing pages; self-hosters can still point people at GitHub.
