# SaaS mode (Render)

Self-hosted remains the default (`DEPLOYMENT_MODE=selfhosted`). SaaS mode runs
one shared app with **one Postgres schema per store**, path routing
`/s/<slug>/…`, Stripe Billing, and Resend email.

## Plans (VAT included)

| Plan   | Users | Storage | Monthly | Yearly (2 months free) |
|--------|-------|---------|---------|------------------------|
| Solo   | 1     | 1 GB    | €5      | €50                    |
| Team   | 3     | 3 GB    | €12     | €120                   |
| Studio | 5     | 5 GB    | €20     | €200                   |

Trial: 14 days, card required (Stripe Checkout). Failed payment → 7-day grace,
then locked until paid. Data is never auto-deleted.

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
flask tenants run webhooks-retry
flask tenants run-daily
```

## Self-hosted

Unchanged: `docker compose up`, free and unlimited, optional SMTP or your own
Resend key via `EMAIL_BACKEND=resend`. The former static marketing site
(`DrytrixPublicWebsiteSeamdestress`) is superseded for SaaS by the in-app
marketing pages; self-hosters can still point people at GitHub.
