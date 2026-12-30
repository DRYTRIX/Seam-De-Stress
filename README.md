# Seam(De)Stress

<div align="center">

### Order management & destressing for alterations shops

**Track clients. Plan the workload. Quote and invoice. All in one place.**

[![CI](https://github.com/DRYTRIX/Seam-De-Stress/actions/workflows/ci.yml/badge.svg)](https://github.com/DRYTRIX/Seam-De-Stress/actions/workflows/ci.yml)
[![License: AGPL v3](https://img.shields.io/badge/License-AGPL%20v3-blue.svg)](LICENSE)

**[Website](https://seam-de-stress.drytrix.com/)** · **[Features](https://seam-de-stress.drytrix.com/features)** · **[Getting started](https://seam-de-stress.drytrix.com/getting-started)** · **[FAQ](https://seam-de-stress.drytrix.com/faq)**

[🎯 What is it?](#-what-is-it) • [🚀 Quick Start](#-quick-start) • [✨ Features](#-features) • [📸 Screenshots](#-screenshots) • [⚙️ Configuration](#️-configuration) • [🧵 Tech Stack](#-tech-stack) • [🛠️ Development](#️-development) • [🌍 Translations](#-translations)

---

</div>

## 🎯 What is it?

Seam(De)Stress is a **self-hosted order-management tool for a seamstress or
alterations shop**. It replaces the paper ticket book and the mental math at
the counter: intake a garment in under a minute, see at a glance whether this
week is already overbooked, and hand the client a printable ticket with a QR
code they can use to check status from their phone — no account required.

**Perfect for:**
- ✂️ **Alterations & tailoring shops** juggling dozens of garments a week
- 🧵 **Solo seamstresses** who need the counter workflow to be fast, not fussy
- 📅 **Anyone drowning in due dates** — the workload calendar exists so nothing
  gets promised for a day that's already full

## 🚀 Quick Start

```bash
git clone <this-repo-url> seamdestress
cd seamdestress
cp env.example .env
# edit .env — at minimum set SECRET_KEY and the POSTGRES_*/ADMIN_* values
docker compose up -d
```

The app is now running at `http://localhost:5000`. Migrations run
automatically on startup. To create the initial admin user:

```bash
docker compose exec app flask seed
```

To also load a realistic demo dataset (a service catalog, inventory,
clients, orders in every status, one invoice) on top of that, pass `--demo`:

```bash
docker compose exec app flask seed --demo
```

Sign in with the `ADMIN_USERNAME` / `ADMIN_PASSWORD` you set in `.env`
(defaults to `admin` / `changeme123` — change this before exposing the app).

For local development with live reload instead of the production image:

```bash
docker compose -f docker-compose.yml -f docker-compose.dev.yml up
```

## ✨ Features

- **Fast intake** — search or create a client, add garments, tap alterations
  from a searchable, most-used-first service catalog (or type a custom
  line), see the running total, upload garment photos from a phone, and
  print a ticket — all without leaving the order screen.
- **Service catalog** — admin-managed price list by category, with default
  price, VAT rate, and estimated work minutes per alteration; seeded with
  ~30 realistic Belgian alteration prices out of the box.
- **Inventory & suppliers** — track materials with quantity on hand,
  reservations at intake that consume on pickup, low-stock indicators,
  purchase orders with partial receive, and weighted average cost.
  Materials can be picked on an order line just like catalog services.
- **Garments & photos** — each order holds one or more garments (type,
  color, brand, measurements) with EXIF-corrected, thumbnailed photos
  stored on a mounted volume.
- **Garment tickets & receipts** — a printable per-garment ticket (label-
  width or A4) with a QR code back to the staff order view, plus a
  separate client receipt with a QR code to the online tracking page.
- **Workload planning** — a weekly calendar that charges each order's
  estimated minutes against a configurable daily capacity, with an overdue
  panel, an express lane, a workload preview right on the intake form so
  you never promise a day that's already full, and drag-and-drop (including
  touch/Pointer Events) or a per-card date control to reschedule an order
  to a different day directly on the calendar.
- **Dashboard** — today's pickups, due-soon and overdue counts, one-click
  status advances, and a recent-activity feed.
- **Appointments** — fitting / pickup slots on a week calendar with
  closed-day and overlap checks, optional staff assignment and capacity.
- **Client portal** — a tokenized, no-login tracking page per order: shop
  branding, a status timeline, portal messaging, optional Mollie "Pay
  now" (or a custom payment-link template), itemized alterations (prices
  optional), and shop address/hours. Links are revocable and regenerable.
- **Notifications** — email, SMS, and WhatsApp (Twilio) for ready /
  reminder / overdue chase, with consent, editable templates, auto-notify
  on ready, resend from the order history, and a background worker that
  runs reminders and webhook retries. The app keeps working without SMTP
  or Twilio configured.
- **Invoicing** — multi-order invoices, credit notes, deposits/payments,
  branded WeasyPrint PDF, UBL-BIS 3.0 XML download for B2B clients
  (Peppol Phase A), CSV export, and locked yearly sequences. Admin-only.
- **Settings & branding** — shop name, address, phone, opening hours, logo,
  VAT number and IBAN, daily planning capacity, invoice numbering format,
  notification templates, and whether the client portal shows prices — all
  editable from the app, no redeploy needed.
- **User management** — admins can create, edit, and deactivate staff and
  admin accounts from the app (no shell/database access needed), and any
  user can reset a forgotten password via an emailed link.
- **Search** — the topbar search box looks across client name/phone/email,
  order codes (and the client name on an order), and garment description/
  brand/color in one go.
- **Staff PWA / tablet** — installable as a Progressive Web App (Add to
  Home Screen on iOS/Android — no App Store). Larger floor controls,
  live QR scan with photo fallback, and touch-friendly planning. Needs
  HTTPS in production; offline only caches static assets, not order data.
- **Reports & API** — admin reports (turnaround, catalog usage, unpaid
  aging, staff productivity) with CSV export; read/write JSON API under
  `/api/v1` keyed by scoped API keys; HMAC-signed webhooks with an outbox
  and retries.
- **2FA & GDPR** — optional TOTP for staff, client merge/anonymize/export,
  and a retention purge for aged operational PII.
- **Multilingual** — Dutch (default), French, and English across the
  portal, documents, shell, and back-office screens; documents use the
  *client's* language regardless of which staff member is logged in.

See [CLAUDE.md](CLAUDE.md) for architecture decisions, [docs/BACKUP_RESTORE.md](docs/BACKUP_RESTORE.md)
for backups, [docs/PEPPOL_DESIGN.md](docs/PEPPOL_DESIGN.md) for e-invoicing,
and [docs/MULTI_SHOP.md](docs/MULTI_SHOP.md) for the single-shop stance.

## 📸 Screenshots

| | |
|---|---|
| **Today**<br>![Today](screenshots/dashboard.png) | **Orders**<br>![Orders](screenshots/orders.png) |
| **Order page**<br>![Order page](screenshots/order.png) | **Garment tickets**<br>![Garment tickets](screenshots/tickets.png) |
| **Clients**<br>![Clients](screenshots/clients.png) | **Planning**<br>![Planning](screenshots/planning.png) |
| **Price list**<br>![Price list](screenshots/catalog.png) | **Stock**<br>![Stock](screenshots/inventory.png) |
| **Invoices**<br>![Invoices](screenshots/invoices.png) | **Settings**<br>![Settings](screenshots/settings.png) |
| **Client portal tracking**<br>![Client portal tracking](screenshots/tracking.png) | **Login**<br>![Login](screenshots/login.png) |

## ⚙️ Configuration

All configuration is via environment variables — copy `env.example` to `.env`
and adjust. Key variables:

| Variable | Default | Description |
|---|---|---|
| `SECRET_KEY` | _(none — required)_ | Flask session/CSRF signing key. Generate a long random string. |
| `SESSION_COOKIE_SECURE` | `true` | Set `false` only for local HTTP development. |
| `DATABASE_URL` | _(built from `POSTGRES_*`)_ | Full SQLAlchemy URL; overrides the `POSTGRES_*` vars if set. |
| `POSTGRES_DB` / `POSTGRES_USER` / `POSTGRES_PASSWORD` | `seamdestress` | Database credentials used by `docker-compose.yml`. |
| `DEPLOYMENT_MODE` | `selfhosted` | `selfhosted` (default) or `saas` — see [docs/SAAS.md](docs/SAAS.md). |
| `EMAIL_BACKEND` | `smtp` | `smtp` or `resend` (SaaS uses Resend). |
| `UPLOAD_FOLDER` | `/data/uploads` | Legacy disk path; photos/logos now live in Postgres (`stored_files`). Only needed when migrating old files. |
| `MAX_CONTENT_LENGTH_MB` | `15` | Upload size limit. |
| `DEFAULT_LOCALE` | `nl` | Default UI/document language: `nl`, `fr`, or `en`. Staff can change their own in **My account**; clients get their own `preferred_language` on documents and the portal. |
| `DEFAULT_TIMEZONE` | `Europe/Brussels` | Used for due dates and scheduling. |
| `DEFAULT_VAT_RATE` | `21` | Belgian standard rate; each catalog item can override it (e.g. 6% for repairs). |
| `LOGIN_RATE_LIMIT` | `10 per minute` | Login attempts allowed per IP. |
| `ADMIN_USERNAME` / `ADMIN_PASSWORD` / `ADMIN_EMAIL` / `ADMIN_FULL_NAME` | `admin` / `changeme123` / ... | Initial admin user created by `flask seed` (with or without `--demo`). |
| `SMTP_HOST` / `SMTP_PORT` / `SMTP_USERNAME` / `SMTP_PASSWORD` / `SMTP_USE_TLS` / `SMTP_FROM_ADDRESS` | _(empty)_ | Outgoing mail for "your garment is ready" notifications and password resets. Leave `SMTP_HOST` empty to run without email — notify attempts are logged as failed instead of erroring. |
| `TWILIO_ACCOUNT_SID` / `TWILIO_AUTH_TOKEN` / `TWILIO_FROM_NUMBER` / `TWILIO_WHATSAPP_FROM` | _(empty)_ | SMS / WhatsApp via Twilio. Leave `TWILIO_ACCOUNT_SID` empty to disable both. |
| `MOLLIE_API_KEY` | _(empty)_ | Mollie payments for the portal "Pay now" button. Empty disables Mollie; Settings `payment_link_template` remains as a fallback. |
| `WORKER_WEBHOOK_INTERVAL_SECONDS` / `WORKER_REMINDER_HOUR` | `60` / `9` | Compose `worker` sidecar: webhook retry interval and daily reminder/purge hour (`Europe/Brussels`). |
| `LOG_FORMAT` / `SENTRY_DSN` | `text` / _(empty)_ | `json` for structured logs; optional Sentry/GlitchTip DSN. |
| `ENABLE_TELEMETRY` | _(unset)_ | Ops override for the anonymous install census. Leave unset so **Settings → Privacy** controls opt-in. Official images bake `CENSUS_URL` at build time (same receiver as TimeTracker: `https://analytics.timetracker.drytrix.com`). |

Shop branding (name, address, phone, opening hours, logo, VAT number, IBAN),
the daily planning capacity, invoice numbering format, notification
templates, and the client-portal price-visibility toggle are configured
from **Settings** in the app itself (admin-only), not environment
variables. See `env.example` for the complete list of env vars.

### Anonymous install census

Self-hosted installs can optionally share anonymous usage statistics with the
DryTrix install census (same service/URL as TimeTracker). The receiver looks up
a country from the IP address of the ping, on the server itself, and stores only
the country, never the address. Off by default —
enable under **Settings → Privacy**. Official Docker release images embed the
census base URL at build time from the repo `CENSUS_URL` secret; local/dev
builds keep a placeholder and never phone home. The compose `worker` sends a
daily heartbeat when opted in (`flask send-census`). SaaS mode never sends
census pings. Deploy the Census receiver with an updated
`apps/seamdestress.yaml` manifest **before** shipping clients that report
new dimension keys.

## 🧵 Tech Stack

- **Python 3.12, Flask, SQLAlchemy 2.x, Alembic** — backend & migrations
- **PostgreSQL** — database (SQLite supported for local dev only)
- **Bootstrap 5** (vendored, no CDN) + a little vanilla JS — frontend, no
  SPA framework
- **Flask-Login, Flask-WTF, Flask-Limiter, Argon2** — auth & session security
- **Flask-Babel** — Dutch/French/English translations
- **WeasyPrint** — invoice PDFs; garment tickets and the client receipt are
  print-styled HTML instead (no PDF dependency needed for those)
- **Pillow, qrcode** — photo thumbnailing and QR code generation
- **Gunicorn** behind Docker — production serving

## 🛠️ Development

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
cp env.example .env   # and set DB_DRIVER=sqlite for a dependency-free local DB
flask db upgrade
flask seed --demo
flask run --debug
```

Run the test suite and linter:

```bash
pytest -q                              # add --cov=app --cov-report=term-missing for coverage
ruff check .
```

See [CLAUDE.md](CLAUDE.md) for architecture decisions and conventions.

### Install on a phone or tablet (staff PWA)

The staff UI is a Progressive Web App. After deploying over **HTTPS**:

1. Open the site in Safari (iOS) or Chrome (Android).
2. Sign in as staff/admin.
3. **iOS:** Share → **Add to Home Screen**.
4. **Android/Chrome:** use the browser install prompt, or the in-app
   “Install Seam(De)Stress” banner when it appears.

The home-screen icon opens in standalone mode. A service worker caches
CSS/JS/fonts for a faster shell; creating and editing orders still needs
a network connection to the server.

## 🌍 Translations

UI strings live in `app/translations/{nl,fr}/LC_MESSAGES/messages.po`
(English is the source text itself — no catalog needed). After changing a
translatable string in a template or route:

```bash
pybabel extract -F babel.cfg -k lazy_gettext -k _l -o app/translations/messages.pot .
pybabel update -i app/translations/messages.pot -d app/translations
# fill in any new/blank msgstr entries in the .po files, then:
pybabel compile -d app/translations
```

## SaaS hosting

The same codebase can run as a multi-tenant SaaS (`DEPLOYMENT_MODE=saas`) on
Render with Stripe billing and Resend email. Self-hosting stays free and
unlimited. The hosted product includes an in-app marketing site (features,
pricing, signup, legal drafts); the older static
`DrytrixPublicWebsiteSeamdestress` site is superseded for SaaS. Details:
[docs/SAAS.md](docs/SAAS.md).

## Support the project

Self-hosted Seam(De)Stress is free and stays free: no licence key, no feature gates. If it saves your shop time at the counter, you can [buy me a coffee](https://buymeacoffee.com/drytrix). Bug reports, translations and pull requests help just as much.

## License

Licensed under the [GNU Affero General Public License v3.0](LICENSE). In
short: you're free to run, study, modify, and redistribute this software —
but if you run a modified version as a network service, you must make that
version's source available to its users too.

---

<p align="center">
  <a href="https://drytrix.com/?utm_source=github&amp;utm_medium=readme&amp;utm_campaign=seam-de-stress">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="https://drytrix.com/assets/images/drytrix-logo-dark.svg?v=2">
      <img src="https://drytrix.com/assets/images/drytrix-logo.svg?v=2" alt="DryTrix" height="32">
    </picture>
  </a>
  <br>
  <sub>Made in Belgium by <a href="https://drytrix.com/?utm_source=github&amp;utm_medium=readme&amp;utm_campaign=seam-de-stress">DryTrix</a>: free, open-source software.</sub>
</p>
