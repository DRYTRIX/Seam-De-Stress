# Seam(De)Stress — Improvement Plan (Phase 0 audit)

**Date:** 2026-11-06  
**Scope:** Phase 0 audit + Phase 1 implementation in progress after owner decisions.  
**Rule used:** where this document or the original prompt disagree with the code, the code wins.

## Owner decisions (2026-11-06)

1. **Inventory:** reserve at line create/edit, **consume on pickup**.
2. **Cancel:** yes — release reservations and **restock** any prior consumption (incl. legacy).
3. **Discounts/VAT:** fix correctly — order discount allocated proportionally to line nets **before VAT**.
4. **Scope:** implement the backlog (Peppol = design doc only; multi-shop = document single-shop).

---

## 1. Architecture map (as shipped)

### 1.1 App shape

- **Factory:** `app/__init__.py:create_app()` — config from `FLASK_ENV`, extensions init, blueprint registration, Babel locale selector, CSRF, context processors.
- **Extensions:** `app/extensions.py` — `db`, `migrate`, `login_manager`, `csrf`, `babel`, `limiter`; SQLite `PRAGMA foreign_keys=ON` on connect.
- **Config:** `app/config.py` — `development` / `testing` / `production` (default). Env read only here.
- **Rendering:** server-rendered Jinja2 + Bootstrap 5 (vendored) + light vanilla JS + HTMX (`app/static/vendor/htmx/`). Not an SPA.
- **DB:** Postgres in Docker; SQLite for tests/local. Alembic under `migrations/versions/` (~20 revisions).
- **Auth:**
  - Staff/admin: Flask-Login sessions, Argon2, optional TOTP 2FA (`app/blueprints/auth/`).
  - Portal: unguessable `Order.portal_token` (`secrets.token_urlsafe(32)`), no Flask-Login.
  - API: hashed `ApiKey` + scopes (`app/blueprints/api/v1/`), CSRF-exempt blueprint.
- **Roles:** `admin` / `staff` (`app/constants.py`). No permissions table. Finance modules are admin-gated.

### 1.2 Blueprints (registered in `app/__init__.py:_register_blueprints`)

| Blueprint | Prefix | Gating | Notes |
|-----------|--------|--------|-------|
| `main` | `/` | staff (except `healthz` public) | dashboard, search, scan, uploads, healthz |
| `auth` | `/auth` | mixed | login, 2FA, forgot/reset, account |
| `clients` | `/clients` | staff; merge/anonymize/export admin | duplicate warning at create |
| `catalog` | `/catalog` | list staff; mutate admin | |
| `inventory` | `/inventory` | list/view staff; mutate admin | |
| `suppliers` | `/suppliers` | **admin only** | POs + partial receive |
| `orders` | `/orders` | staff; `delete_order` admin | hub: garments/lines/photos/tickets/receipt/portal/notify/reschedule/payment |
| `planning` | `/planning` | staff | week grid + DnD → `orders.reschedule` |
| `appointments` | `/appointments` | staff | week view, CRUD; **no conflict enforcement** |
| `settings` | `/settings` | admin | branding, capacity, closed dates, webhooks, API keys, Postgres backup download |
| `portal` | `/portal/<token>` | public (token) | status + messages + optional payment link |
| `invoices` | `/invoices` | **admin only** | snapshots, credit notes, PDF, CSV, payments |
| `users` | `/users` | admin | staff CRUD + self-lockout guards |
| `reports` | `/reports` | admin | turnaround, catalog usage, unpaid aging, staff productivity |
| `api.v1` | `/api/v1` | API key (`read`); `/docs` public | read-only JSON |

### 1.3 Models (`app/models/`)

`User`, `Shop`, `Client`, `Order` / `Garment` / `OrderLine` / `GarmentPhoto` / `OrderStatusLog` / `NotificationLog`, `PortalMessage`, `Appointment`, `ClosedDate`, `ServiceCatalogItem`, `InventoryItem` / `StockMovement`, `Supplier` / `PurchaseOrder` / `PurchaseOrderLine` / `StockReservation`, `Invoice` / `InvoiceLine`, `Settings`, `ApiKey`, `Webhook`.

**Order status flow** (`STATUS_TRANSITIONS` in `app/constants.py`):  
`received → in_progress → ready → picked_up`, with `cancelled` from received/in_progress/ready. Terminal states have empty transition sets. No cron/scheduler mutates status. Auto-notify on `ready` is synchronous on the staff status POST when `Settings.auto_notify_on_ready` is on.

### 1.4 Services (`app/services/`)

| Module | Role |
|--------|------|
| `planning.py` | Daily loads, load levels, staff capacity, `get_time_slots`, `suggest_work_day` |
| `inventory.py` | `available_quantity`, reserve/release, atomic `record_movement`, `sync_order_line_stock`, `block_at_zero` |
| `notifications.py` | Email / SMS / WhatsApp channels, templates, `NotificationLog` |
| `pdf.py` | WeasyPrint + inline data URIs |
| `revenue.py` | Monthly revenue from invoices (incl. credit notes) |
| `webhooks.py` | HMAC-signed POST in a daemon thread |

### 1.5 Where the prompt / CLAUDE.md differ from the code

Trust the code:

1. **Extra modules beyond the original 7-milestone CLAUDE narrative:** appointments, suppliers/POs/reservations, reports, API v1, 2FA, webhooks, portal messages, credit notes, order payments/deposits, garment measurements, QR scan page, closed dates, per-weekday capacity, soft-delete orders, client merge/anonymize/export.
2. **`Shop` + `User.shop_id` exist** (`app/models/shop.py`, migration `e5f6a7b8c9d0_…`) but **no query scopes by shop**. `SHOP_SLUG` in config is unused. Half-feature.
3. **Inventory is both consumed and reserved** on line create (`orders/routes.py` ~489–510) — not “reserve until pickup” alone. See findings below.
4. **Order-level `discount_rate` / `discount_fixed`** exist on the model and affect `Order.subtotal`, but **have no form fields / UI** — only `line_discount_rate` is editable. Dead wiring.
5. **Invoice create copies raw `unit_price`/`quantity`**, ignoring line discounts and order-level discounts (`invoices/routes.py:134–146`).
6. **Webhooks already have HMAC** (`X-SeamDeStress-Signature`); they lack outbox/retries/delivery log (prompt assumed missing HMAC — incorrect).
7. **Backup download already exists** for Postgres (`settings.backup` → `pg_dump` gzip). Upload-volume backup and restore docs do not.
8. **`/healthz` already exists** (`main.routes.healthz`).
9. **Duplicate-client detection already exists** at create (`clients/routes.py` + `_find_duplicates`).
10. **Scan ticket QR → order** already exists (`main.scan` + topbar).
11. **HTMX is already vendored** and used lightly on order line create; planning uses `fetch` JSON.
12. **CLAUDE.md is stale** relative to commits after milestone 9 (appointments onward). Prefer this plan + the code.

---

## 2. Test coverage snapshot

### 2.1 Overall

Existing `.coverage` (last recorded run, **not** refreshed this audit):

- **~52%** line coverage on the modules it knows about (`3162` stmts / `1514` miss).
- **Newer modules are absent from that report entirely** (no data): `api/`, `appointments/`, `reports/`, `suppliers/`, `services/webhooks.py`, and several models (`shop`, `supplier`, `platform`, `appointment`, `portal_message`, `closed_date`). Treat 52% as a **lower bound on how stale the map is**, not as coverage of the full tree.

**Lowest covered (in report):**  
`settings/routes.py` 15%, `portal/routes.py` 16%, `clients/routes.py` 23%, `services/planning.py` 24%, `services/inventory.py` 28%, `invoices/routes.py` 38%, `auth/routes.py` 40%, `orders/routes.py` 49%.

**Strong areas:** catalog routes, users routes, planning routes (HTTP), pdf service, decorators, many fixtures.

### 2.2 Critical-path coverage matrix

| Path | Verdict | Evidence |
|------|---------|----------|
| Order status transitions | **PARTIAL** | `test_orders.test_status_transition_and_invalid_status`, `test_client_lifecycle.test_status_transition_rejected`, auto-notify-on-ready tests. **No HTTP cancel → side-effects test** (stock/reservations). |
| VAT math (mixed 21%/6%, no discount) | **COVERED** | `test_order_models`, `test_invoices` totals / CSV VAT split. |
| Discount math (line % / order % / fixed) | **MISSING** | Zero `discount` matches under `tests/`. Fields exist; behavior wrong (see §3). |
| Invoice numbering + collision retry | **COVERED** | `test_invoices.test_create_invoice_retries_on_number_collision` (+ sequential/format tests). No locked-sequence test (feature absent). |
| Inventory consume on create/edit/delete | **COVERED** | `test_orders` inventory line tests. |
| Reservations + cancel release | **PARTIAL** | Create/delete/picked_up covered in `test_suppliers`. Named `test_release_reservations_on_cancel_and_picked_up` **only posts `picked_up`**, not `cancelled`. Cancel does **not** restock (see §3). |
| Portal token / revoke / regenerate | **COVERED** | `test_portal.py`. |
| Role gates (invoices/settings/users/suppliers/reports) | **COVERED** where tested | Staff denied admin modules in respective test modules. |
| Appointment conflict enforcement | **MISSING** | Slot helper tested; create route does not reject overlaps. |
| Webhooks delivery | **MISSING** | No tests for `dispatch_webhook` / HMAC / failure. |
| Reports numeric correctness | **PARTIAL** | Pages return 200 + admin gate only (`test_reports.py`). |
| PO partial receive | **COVERED** | `test_suppliers.test_partial_receive_keeps_ordered_status`. |
| Payments / credit notes | **COVERED** | `test_payments.py`. |
| GDPR anonymize | **PARTIAL** | Client fields + portal revoke tested; related entities not scrubbed (see §3). |
| Upload abuse cases | **PARTIAL** | Happy-path photo/logo only. |
| API key auth | **MISSING** | No `/api/v1` tests. |

---

## 3. Findings — bugs, security, integrity

Severity: **P0** = money/stock/auth correctness under normal shop use; **High/Med/Low** within the narrative below map to backlog P0–P2.

### 3.1 Money / stock integrity

| Sev | Location | Issue |
|-----|----------|--------|
| **P0** | `app/models/order.py:78–95` | **Order-level discount does not reduce VAT.** `subtotal` applies `discount_rate` / `discount_fixed`; `vat_total` still sums full line VAT. Example: lines €100@21% + €50@6% → undisc. total €174; after 10% order discount code returns **€159** (VAT still €24) instead of ~**€156.60**. Also: order-level fields have **no UI** (only DB/property). |
| **P0** | `app/models/order.py:200–209` + `app/blueprints/invoices/routes.py:134–146` | **Line discount not snapshotted into invoices.** `OrderLine.line_total` respects `line_discount_rate`, but invoice create copies raw `unit_price`/`quantity`. Order total ≠ invoice total when any line discount is set. |
| **P0** | `app/blueprints/orders/routes.py:489–510` + `app/services/inventory.py:24–34,37–59` | **Stock double-count: consume *and* reserve.** Line create calls `sync_order_line_stock` (decrements `quantity_on_hand`) then `reserve_stock`. `available_quantity = on_hand − active reservations`, so qty 3 on hand 25 → available **19**, not 22. Locked in by `tests/test_suppliers.py:171–173`. |
| **P0** | `app/blueprints/orders/routes.py:260–261` | **Cancel releases reservations but does not restock** consumed quantity. Soft-delete (`delete_order`, ~300–311) also does not restock. Cancelled work permanently depletes stock unless staff manually adjust. |
| Med | `app/models/invoice.py:43–52`, `invoices/routes.py:107–128` | Numbering is read-max + insert with unique retry (5×). Adequate for one shop; not a locked sequence row. Concurrent failure surfaces as flash after 5 collisions. |
| Med | `app/blueprints/suppliers/routes.py:253–259` | PO receive increments stock via `record_movement` but **never writes cost into `InventoryItem`** (no average/last cost column). `unit_cost` stays on PO line only — inventory valuation incomplete. |

### 3.2 Authorization / portal / uploads

| Sev | Location | Issue |
|-----|----------|--------|
| Med | `orders/routes.py:316–334` | `reschedule` is `@login_required` only (any staff, any order). Expected for single-shop staff; flag if role split ever tightens. CSRF via header is present. |
| Low | `portal/routes.py` | Token entropy strong; revoke/soft-delete checked. No dedicated portal rate limit (inherits default `200/hour`). |
| Low | `api/v1/routes.py:60–77` | `/api/v1/docs` is public OpenAPI stub (no secrets). Data routes require key + `60/min`. **Untested.** |
| Low | `main/routes.py:133–141` | Public `/healthz` exposes DB up/down — fine for orchestration; info disclosure if app is internet-facing without a reverse-proxy ACL. |
| OK | Invoices/reports/settings/users/suppliers | Admin-gated; staff finance leakage not found on those blueprints. |
| OK | Portal IDOR | Access by secret token only; no numeric order id in portal URL. |
| OK | `uploads.py` garment photos | Pillow format allowlist, EXIF transpose, JPEG re-encode (GPS stripped as side effect of re-encode), UUID paths, `MAX_CONTENT_LENGTH` ~15 MB. |
| Low | `uploads.py:56–76` `save_logo` | Extension taken from filename; content still opened with format allowlist. Logo may retain EXIF if saved as PNG (transpose only, no strip). |

### 3.3 Thin / incomplete modules

| Sev | Location | Issue |
|-----|----------|--------|
| High | `appointments/routes.py:97–111,123–132` vs `planning.get_time_slots:114–153` | Slot conflict / closed-day / capacity helpers exist and are unit-tested, but **create/edit never call them**. Double-booking and closed-day bookings allowed. |
| High | `services/webhooks.py:14–45` | Fire-and-forget daemon thread; HMAC present; **no retries, no outbox, no per-delivery log** (only `last_status_code` / `last_delivered_at` on `Webhook`). Process exit can drop in-flight sends. |
| Med | `services/notifications.py` (~200+) | Consent checked on notify routes; failures logged. Status `"sent"` means channel `.send()` returned OK, not carrier delivery. No retry/outbox. |
| Med | `clients/routes.py:158–179` | **Anonymize** clears client PII + revokes portal; does **not** clear `PortalMessage.body`, `NotificationLog` recipient/content, `Appointment` rows, or delete `GarmentPhoto` files. No retention setting. |
| Med | Reports | Admin pages load; **no CSV export**; numbers not fixture-asserted. |
| Low | `Shop` / `User.shop_id` | Schema without tenant filtering — risk if operators assume multi-shop isolation. |
| Low | N+1 | No `joinedload`/`selectinload` anywhere in `app/`. Dashboard / planning / order detail / client history will lazy-load `client`, garments, lines. Fine at tiny volume; will hurt as data grows. |

### 3.4 Already in good shape (do not false-flag)

- Money columns are `Numeric` / `Decimal` in Python models; invoice lines are snapshot rows (when discounts aren’t involved).
- Status changes are staff-driven; webhooks/auto-notify are request-scoped, not cron.
- SMTP/Twilio missing → log failure, don’t crash.
- Invoice collision retry exists and is tested.
- Atomic stock `UPDATE … quantity_on_hand = quantity_on_hand + :delta`.
- Portal token entropy + revoke; production `SECRET_KEY` fail-fast.
- Staff cannot open invoices/settings/users/suppliers/reports (tested).
- PO partial receive works.
- Backup download for Postgres exists (admin settings).
- Scan page + suggest work day + workload panel at intake already exist in some form.

---

## 4. Decisions needed from you (do not guess)

Before implementing the matching backlog items:

1. **Inventory model:** On line create, should stock be **(A) consume immediately** (current movement behavior), **(B) reserve only until pickup/cancel**, or **(C) reserve at intake and consume on picked_up**? Today is accidentally **A+B**. Pick one.
2. **Cancel / soft-delete:** Should materials **restock** when an order is cancelled (and when a cancelled order is soft-deleted)? Strongly recommended yes if (A) or (C).
3. **Discounts / VAT (Belgian B2C alterations):** Preferred rule for order-level % and fixed discounts across mixed 6%/21% lines — e.g. **proportional allocation of discount to lines before VAT**, vs **discount after VAT**, vs **staff-only line discounts** (and drop unused order-level columns)?
4. **Peppol:** For B2B clients, is **UBL/BIS 3.0 file export** enough for now, or do you need an **access-point** path later? (Design only until you say go.)
5. **Multi-shop:** **Remove** the half-feature (`Shop` / `shop_id` / `SHOP_SLUG`) or keep schema and document “single shop only until scoped”?

---

## 5. Prioritized backlog

Effort: **S** ≤ ~0.5 day, **M** ~1–2 days, **L** multi-day / multi-PR.

### P0 — Correctness & safety

#### P0-1. Fix discount + VAT rules and invoice snapshot fidelity
- **Problem:** Order totals with discounts misstate VAT; invoices ignore line discounts; order-level discount fields unused in UI but active in math.
- **Proposed change:** After your decision in §4.3: implement one explicit rounding rule; apply it in `Order.subtotal` / `vat_total` / `total` (or replace with per-line allocation helpers); when creating `InvoiceLine`, snapshot **post-discount** unit/net (or store discount fields on invoice lines); add UI only if order-level discounts are kept; document the rule in code docstring + tests.
- **Files:** `app/models/order.py`, `app/models/invoice.py`, `app/blueprints/invoices/routes.py`, `app/blueprints/orders/forms.py` (+ templates), `tests/test_order_models.py`, `tests/test_invoices.py`, i18n catalogs if new strings.
- **Migration:** **Y** if invoice lines gain discount columns or order-level fields are dropped; **N** if only property/snapshot math changes.
- **Test plan:** Mixed 21%/6% with line %, order %, fixed discount, combinations; assert order total == sum of invoice lines when invoicing that order; cent quantization cases.
- **Effort:** **M**

#### P0-2. Untangle inventory consume vs reserve; restock on cancel
- **Problem:** Double-counting available stock; cancel/soft-delete leave stock depleted.
- **Proposed change:** Implement the chosen model from §4.1–4.2 in `app/services/inventory.py` + order status/delete/line routes. Update `available_quantity` semantics and all call sites. Rewrite `tests/test_suppliers.py` assertions that currently encode the double-count. Add cancel + soft-delete restock tests.
- **Files:** `app/services/inventory.py`, `app/blueprints/orders/routes.py`, possibly `app/models/supplier.py` (`StockReservation`), `tests/test_suppliers.py`, `tests/test_orders.py`, `tests/test_client_lifecycle.py`.
- **Migration:** **N** unless reservation lifecycle columns need status (`reserved`/`consumed`); prefer reusing `released_at` + movement reasons.
- **Test plan:** create → available; cancel → on_hand restored + reservation released; pickup → final consumption (if model C) or reservation release only (if model A with consume-at-create); edit/delete line consistency; `block_at_zero`.
- **Effort:** **M**

#### P0-3. Close appointment booking integrity gap
- **Problem:** `get_time_slots` unused by routes; overlaps and closed days bookable.
- **Proposed change:** Validate on create/edit against closed dates, weekday/zero capacity, and overlapping appointments for the same staff (and optionally shop-wide). Surface conflicts in the form UI (disable or warn using existing helper).
- **Files:** `app/blueprints/appointments/routes.py`, `forms.py`, templates, `app/services/planning.py`, `tests/test_appointments.py`.
- **Migration:** **N**
- **Test plan:** overlap rejected; closed date rejected; capacity-0 weekday rejected; non-overlapping OK; edit moving into conflict rejected.
- **Effort:** **M**

#### P0-4. Critical-path tests for cancel, discounts, API auth
- **Problem:** Gaps hide the P0 bugs above and leave API untested.
- **Proposed change:** Add tests first (or alongside) for: HTTP cancel → stock/reservation; discount fixtures; `/api/v1` missing/invalid/scoped keys; optionally refresh coverage for new modules.
- **Files:** `tests/test_orders.py`, `tests/test_order_models.py`, `tests/test_api.py` (new), maybe `tests/test_webhooks.py`.
- **Migration:** **N**
- **Test plan:** pytest green; new cases fail before fix, pass after.
- **Effort:** **S–M** (can split per item)

---

### P1 — Module maturity & counter UX

#### P1-1. Webhook outbox + retries + admin delivery log
- **Problem:** Daemon-thread fire-and-forget; lost on crash; no history.
- **Proposed change:** `WebhookDelivery` (or outbox) table; enqueue on event; worker via `flask` CLI / entrypoint loop **or** retry on next request with backoff (ask before adding a process). Keep HMAC. Admin UI list of recent deliveries under Settings → Webhooks.
- **Files:** `app/services/webhooks.py`, `app/models/platform.py`, `settings` routes/templates, new migration, `tests/test_webhooks.py`, `scripts/entrypoint.sh` if worker.
- **Migration:** **Y**
- **Test plan:** enqueue; success marks delivered; 5xx retries; signature header stable; inactive hook skipped.
- **Effort:** **L**

#### P1-2. Notification delivery clarity + optional retry
- **Problem:** Staff see “sent” without provider-level certainty; no retry UI.
- **Proposed change:** Clear flash when consent missing / recipient blank; store channel response snippet; admin/order UI to resend from `NotificationLog`; align SMS/WhatsApp success criteria. Outbox optional (share with webhooks if built).
- **Files:** `app/services/notifications.py`, `orders/routes.py` + templates, i18n.
- **Migration:** **Y** if new columns on `NotificationLog`.
- **Test plan:** missing email/phone flashes; failed SMTP remains `failed`; resend creates new log row.
- **Effort:** **M**

#### P1-3. Reports: assert numbers + CSV export
- **Problem:** Smoke-only tests; no export.
- **Proposed change:** Fixture-based expected values for turnaround, catalog usage, unpaid aging, staff productivity; CSV download per report (admin).
- **Files:** `app/blueprints/reports/`, templates, `tests/test_reports.py`, i18n.
- **Migration:** **N**
- **Test plan:** known fixture → exact aggregates; CSV columns/rows; staff 403.
- **Effort:** **M**

#### P1-4. Suppliers: cost → inventory value
- **Problem:** `unit_cost` on PO lines never feeds item valuation.
- **Proposed change:** Add `InventoryItem.average_cost` (or `last_cost`) updated on receive (weighted average); show on inventory view; optional value = qty × cost on list.
- **Files:** `app/models/inventory.py`, `suppliers/routes.py` receive path, inventory templates, migration, tests.
- **Migration:** **Y**
- **Test plan:** partial receives update average correctly; Decimal only.
- **Effort:** **M**

#### P1-5. GDPR anonymize completeness + retention setting
- **Problem:** Messages, notification logs, appointments, photos survive anonymize.
- **Proposed change:** Extend anonymize to scrub/delete related PII (message bodies, notification recipient fields, cancel/anonymize appointments, delete photo files + rows); add `Settings.data_retention_days` (or similar) **with staff-driven purge action** (no silent cron changing orders — a manual or explicit CLI purge is OK).
- **Files:** `clients/routes.py`, `settings`, uploads helper, migration, `test_client_lifecycle.py`.
- **Migration:** **Y** (settings column)
- **Test plan:** after anonymize, export/json and DB queries show no residual PII in related tables; photos gone from disk.
- **Effort:** **M**

#### P1-6. Counter intake UX polish
- **Problem:** Intake can still be slower than necessary; capacity warning exists but can be clearer.
- **Proposed change:** Keyboard-first tab order / autofocus on new order; recent clients shortcut list; strengthen promised-date default from `suggest_work_day` on **create** (already on edit/view); amplify over-capacity styling on intake workload panel (already present in `orders/form.html`).
- **Files:** `orders` forms/templates/routes, `clients` partials, maybe small JS in `app.js`, i18n.
- **Migration:** **N**
- **Test plan:** create order with empty promised/scheduled gets suggestion when capacity allows; duplicate warning still flashes.
- **Effort:** **S–M**

#### P1-7. Workshop / tablet UX — ✅ done (staff PWA pass)
- **Shipped:** Installable staff PWA (`/manifest.webmanifest`, `/sw.js`,
  Add-to-Home-Screen hint); larger next-status / payment tap targets on
  order view + dashboard rows; live camera QR scan with photo fallback;
  planning Pointer Events drag + per-card date move control; narrower
  order-line form stacking; viewport meta on ticket/receipt print pages.
- **Files:** `base.html`, `main/routes.py`, `app.css`, `app.js`,
  `planning.js`, `orders/view.html`, `main/scan.html`, `_order_row.html`,
  `tests/test_pwa.py`.
- **Migration:** **N**

#### P1-8. Portal rate limit + upload hardening tests
- **Problem:** Portal relies on default limiter; upload abuse untested; logo EXIF.
- **Proposed change:** Explicit stricter limit on portal GET/POST; strip EXIF on logo PNG path if keeping metadata-free policy; tests for wrong MIME / oversize / path traversal on uploads route.
- **Files:** `portal/routes.py`, `uploads.py`, `tests/…`
- **Migration:** **N**
- **Effort:** **S**

#### P1-9. Belgian e-invoicing (Peppol) — design only
- **Problem:** B2B clients may eventually need structured invoices; nothing in code today.
- **Proposed design (do not implement without go-ahead):**
  1. Mark client as `is_business` + VAT number (partially exists via settings company VAT; client-level VAT may be needed).
  2. **Phase A:** Generate UBL-BIS 3.0 XML download from issued invoice (pure export, no network).
  3. **Phase B:** Optional access-point provider (Peppol) behind a settings flag; outbox reuse from P1-1.
  4. Keep HTML/WeasyPrint PDF as the human copy.
- **Migration:** Y when implemented.
- **Effort:** design **S**; implement A **L**; B **L+**

---

### P2 — Platform

#### P2-1. Multi-shop: remove or scope (approval required)
- **Problem:** `Shop` / `User.shop_id` / `SHOP_SLUG` imply tenancy that does not exist.
- **Proposed change:** Either (a) document single-shop only and stop seeding unused shop UX, or (b) concrete scoping plan (every tenant table gets `shop_id`, `Settings` per shop, login binds shop, queries filter). **Do not start (b) without approval.**
- **Migration:** Y for (b); optional cleanup migration for (a).
- **Effort:** (a) **S**; (b) **L**

#### P2-2. Backups: document + test restore (Postgres + uploads)
- **Problem:** Admin can download `pg_dump` gzip; no restore runbook; uploads volume not included.
- **Proposed change:** `docs/BACKUP_RESTORE.md` with compose volume paths, restore commands, and a scripted dry-run; optional tarball of `UPLOAD_FOLDER` alongside SQL.
- **Files:** `docs/`, maybe `scripts/backup.sh`, settings UI copy.
- **Migration:** **N**
- **Effort:** **S**

#### P2-3. Observability
- **Problem:** Mostly unstructured logs; healthz exists; no error-reporting hook.
- **Proposed change:** Structured JSON logging option via config; optional Sentry/GlitchTip DSN env (ask before adding dependency); keep `/healthz` as-is or split liveness/readiness.
- **Files:** `app/__init__.py`, `config.py`, maybe tiny `app/logging.py`.
- **Migration:** **N**
- **Effort:** **S–M**

#### P2-4. N+1 + indexes
- **Problem:** No eager loads; some hot filters may lack composite indexes.
- **Proposed change:** `selectinload` on dashboard lists, planning week orders, order detail garments/lines, client order history; add indexes only where `EXPLAIN` on Postgres justifies (e.g. `(status, promised_date)` / `(deleted_at, status)`).
- **Files:** route/service query sites, new Alembic revision, tests that don’t assert query counts unless useful.
- **Migration:** **Y** (indexes)
- **Effort:** **M**

#### P2-5. Invoice numbering hardened sequence (optional)
- **Problem:** Retry-based numbering is good enough for one till; not bulletproof under parallel admin tabs.
- **Proposed change:** `invoice_sequences(year)` row with `SELECT … FOR UPDATE` (Postgres) or equivalent; keep format string.
- **Files:** `invoice.py`, invoices routes, migration, tests.
- **Migration:** **Y**
- **Effort:** **S–M**

#### P2-6. Refresh CLAUDE.md / README to match shipped modules
- **Problem:** Docs lag appointments/suppliers/reports/API/2FA.
- **Proposed change:** Update architecture + milestone notes; link to this plan.
- **Migration:** **N**
- **Effort:** **S**

---

## 6. Suggested implementation order (after approval)

1. **P0-4 tests** (failing) → **P0-1 discounts** → **P0-2 inventory** → **P0-3 appointments**  
2. **P1-5 GDPR** and **P1-8** hardening (compliance/safety adjacent)  
3. **P1-1 / P1-2** delivery reliability (share outbox design if both approved)  
4. **P1-3 / P1-4 / P1-6** maturity + counter feel (P1-7 shipped with staff PWA)  
5. **P1-9** Peppol design review → implement only with explicit go-ahead  
6. **P2-*** as capacity allows; **P2-1** only after §4.5 decision  

Each Phase 1+ item will: tests first → minimal change → full `pytest` + `ruff` → short summary (what/why/migration/manual counter checks/left out).

---

## 7. Stop — awaiting approval

Phase 0 ends here. Please:

1. Confirm or reorder the backlog.  
2. Answer the decisions in §4 (especially inventory model and discount/VAT rule).  
3. Tell me which single backlog item to implement first (default recommendation: **P0-1** after you pick the VAT rule, or **P0-2** if stock accuracy at the counter hurts more today).
