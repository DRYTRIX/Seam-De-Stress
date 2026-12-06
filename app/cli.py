import os
from datetime import date, timedelta
from decimal import Decimal

import click

from app.extensions import db
from app.models.catalog import ServiceCatalogItem
from app.models.client import Client
from app.models.inventory import InventoryItem
from app.models.invoice import Invoice, InvoiceLine
from app.models.order import Garment, Order, OrderLine, OrderStatusLog
from app.models.user import User
from app.seed_data import DEMO_CLIENTS, DEMO_ORDERS, INVENTORY_SEED

DEFAULT_ADMIN_PASSWORD = "changeme123"


def register_cli(app):
    @app.cli.command("seed")
    @click.option(
        "--demo",
        is_flag=True,
        default=False,
        help="Also seed demo/mock data: service catalog, inventory, clients, orders, and an invoice.",
    )
    def seed(demo):
        """Create the initial admin user. Pass --demo to also fill the app
        with example catalog/inventory/client/order data for exploring it."""
        _ensure_admin_user()
        if demo:
            _ensure_catalog()
            _ensure_demo_inventory()
            _ensure_demo_clients()
            _ensure_demo_orders()
            _ensure_demo_invoice()
        click.echo("Seed complete.")

    @app.cli.command("webhooks-retry")
    def webhooks_retry():
        """Process due webhook outbox rows (backoff retries)."""
        from app.services.webhooks import process_pending_webhook_deliveries

        n = process_pending_webhook_deliveries(limit=100)
        click.echo(f"Processed {n} webhook delivery attempt(s).")

    @app.cli.command("notify-reminders")
    def notify_reminders():
        """Send promised-date, overdue, pickup, and review reminders."""
        from datetime import datetime, timezone

        from app.constants import ACTIVE_ORDER_STATUSES, ORDER_STATUS_PICKED_UP, ORDER_STATUS_READY
        from app.models.order import NotificationLog, Order
        from app.models.settings import Settings
        from app.services.notifications import notify_order

        today = date.today()
        tomorrow = today + timedelta(days=1)
        start_of_day = datetime.combine(today, datetime.min.time()).replace(tzinfo=timezone.utc)
        settings = Settings.get_solo()
        channel = settings.auto_notify_channel or "email"
        if channel not in ("email", "sms", "whatsapp"):
            channel = "email"

        reminder_count = 0
        chase_count = 0
        pickup_count = 0
        review_count = 0

        def _already(order_id, template_key, since=None):
            q = NotificationLog.query.filter(
                NotificationLog.order_id == order_id,
                NotificationLog.template_key == template_key,
            )
            if since is not None:
                q = q.filter(NotificationLog.created_at >= since)
            return q.first() is not None

        for order in Order.query.filter(
            Order.promised_date == tomorrow,
            Order.deleted_at.is_(None),
            Order.status.in_(ACTIVE_ORDER_STATUSES),
        ):
            if not order.client.consent_notifications:
                continue
            if _already(order.id, "promised_date_reminder", start_of_day):
                continue
            notify_order(order, "promised_date_reminder", channel=channel)
            reminder_count += 1

        for order in Order.query.filter(
            Order.promised_date < today,
            Order.promised_date.isnot(None),
            Order.deleted_at.is_(None),
            Order.status.in_(ACTIVE_ORDER_STATUSES),
        ):
            if not order.client.consent_notifications:
                continue
            if _already(order.id, "overdue_chase", start_of_day):
                continue
            notify_order(order, "overdue_chase", channel=channel)
            chase_count += 1

        pickup_days = settings.pickup_reminder_days or 0
        if pickup_days > 0:
            cutoff = datetime.now(timezone.utc) - timedelta(days=pickup_days)
            for order in Order.query.filter(
                Order.status == ORDER_STATUS_READY,
                Order.deleted_at.is_(None),
                Order.updated_at <= cutoff,
            ):
                if not order.client.consent_notifications:
                    continue
                if _already(order.id, "pickup_reminder"):
                    continue
                notify_order(order, "pickup_reminder", channel=channel)
                pickup_count += 1

        if settings.review_request_enabled and (settings.review_url or "").strip():
            delay = settings.review_request_delay_days or 2
            cutoff = datetime.now(timezone.utc) - timedelta(days=delay)
            for order in Order.query.filter(
                Order.status == ORDER_STATUS_PICKED_UP,
                Order.deleted_at.is_(None),
                Order.updated_at <= cutoff,
            ):
                if not order.client.consent_notifications:
                    continue
                if _already(order.id, "review_request"):
                    continue
                notify_order(
                    order,
                    "review_request",
                    channel=channel,
                    review_url=settings.review_url.strip(),
                )
                review_count += 1

        db.session.commit()
        click.echo(
            f"Sent {reminder_count} promised-date, {chase_count} overdue, "
            f"{pickup_count} pickup, {review_count} review reminder(s)."
        )

    @app.cli.command("purge-retention")
    def purge_retention():
        """Delete operational PII for anonymized clients past the retention window."""
        from app.models.settings import Settings
        from app.services.retention import purge_expired

        settings = Settings.get_solo()
        result = purge_expired(settings)
        click.echo(
            "Purged for {clients} client(s): {messages} message(s), "
            "{notifications} notification(s), {appointments} appointment(s).".format(**result)
        )

    @app.cli.command("storage-offload")
    @click.option("--batch-size", default=50, show_default=True)
    def storage_offload(batch_size):
        """Move inline stored_files bytes into object storage (R2)."""
        from app.models.stored_file import StoredFile
        from app.services import object_storage

        if not object_storage.is_enabled():
            raise click.ClickException("OBJECT_STORAGE_BUCKET is not configured.")
        moved = 0
        while True:
            rows = (
                StoredFile.query.filter(
                    StoredFile.storage_key.is_(None), StoredFile.data.isnot(None)
                )
                .order_by(StoredFile.id)
                .limit(batch_size)
                .all()
            )
            if not rows:
                break
            for row in rows:
                key = object_storage.new_key()
                object_storage.put(key, bytes(row.data), row.content_type)
                row.storage_key = key
                row.data = None
            # Commit per batch so a crash mid-run keeps finished rows offloaded.
            db.session.commit()
            moved += len(rows)
        click.echo(f"Offloaded {moved} file(s).")

    @app.cli.command("export-data")
    @click.option("--output", "-o", default="seamdestress-export.zip", help="Output zip path.")
    def export_data(output):
        """Export all shop data (JSON + stored files) to a zip archive."""
        import os

        from app.services.export import write_export_zip

        with open(output, "wb") as handle:
            write_export_zip(handle)
        click.echo(f"Wrote {output} ({os.path.getsize(output)} bytes).")

    @app.cli.command("mark-daily-jobs")
    def mark_daily_jobs():
        """Record that today's daily worker jobs have run (idempotency marker)."""
        from datetime import date

        from app.models.settings import Settings

        settings = Settings.get_solo()
        today = date.today().isoformat()
        if settings.last_daily_jobs_date == today:
            click.echo(f"Daily jobs already marked for {today}.")
            return
        settings.last_daily_jobs_date = today
        db.session.commit()
        click.echo(f"Marked daily jobs for {today}.")

    @app.cli.command("daily-jobs-done")
    def daily_jobs_done():
        """Exit 0 if today's daily jobs marker is set; used by the worker script."""
        import sys
        from datetime import date

        from app.models.settings import Settings

        settings = Settings.get_solo()
        today = date.today().isoformat()
        if settings.last_daily_jobs_date == today:
            sys.exit(0)
        sys.exit(1)

    @app.cli.command("send-census")
    def send_census_cmd():
        """Send anonymous install census heartbeat (self-hosted, opt-in only)."""
        from app.services.census import run_scheduled_census

        result = run_scheduled_census()
        if result.get("skipped"):
            click.echo("Census skipped (disabled, SaaS, or no census URL).")
            return
        click.echo(
            "Census: first_seen=%(first_seen)s upgraded=%(upgraded)s heartbeat=%(heartbeat)s"
            % result
        )


def _ensure_admin_user():
    username = os.environ.get("ADMIN_USERNAME", "admin")
    existing = User.query.filter_by(username=username).first()
    if existing:
        click.echo(f"Admin user '{username}' already exists, skipping.")
        return

    user = User(
        username=username,
        email=os.environ.get("ADMIN_EMAIL", "admin@example.com"),
        full_name=os.environ.get("ADMIN_FULL_NAME", "Shop Owner"),
        role="admin",
        preferred_language="nl",
    )
    password = os.environ.get("ADMIN_PASSWORD")
    if not password:
        from flask import current_app

        if not current_app.debug and not current_app.testing:
            raise click.ClickException(
                "ADMIN_PASSWORD is required in production. Refusing to create an "
                "admin account with the well-known default password."
            )
        password = DEFAULT_ADMIN_PASSWORD
    user.set_password(password)
    db.session.add(user)
    db.session.commit()
    click.echo(f"Created admin user '{username}'.")
    if password == DEFAULT_ADMIN_PASSWORD:
        click.secho(
            "WARNING: ADMIN_PASSWORD was not set — this account was created with the "
            "well-known default password. Set ADMIN_PASSWORD before deploying, or change "
            "this account's password immediately from the account page.",
            fg="yellow",
        )


def _ensure_catalog():
    from app.services.onboarding import seed_starter_catalog

    n = seed_starter_catalog()
    if n == 0:
        click.echo("Service catalog already has items, skipping.")
    else:
        db.session.commit()
        click.echo(f"Seeded {n} service catalog items.")


def _ensure_demo_inventory():
    if InventoryItem.query.first():
        click.echo("Inventory already has items, skipping.")
        return

    for name, sku, category, description, unit, price, vat_rate, qty, threshold in INVENTORY_SEED:
        db.session.add(
            InventoryItem(
                name=name,
                sku=sku,
                category=category,
                description=description,
                unit=unit,
                default_price=Decimal(price),
                default_vat_rate=Decimal(vat_rate),
                quantity_on_hand=Decimal(qty),
                low_stock_threshold=Decimal(threshold),
                active=True,
            )
        )
    db.session.commit()
    click.echo(f"Seeded {len(INVENTORY_SEED)} inventory items.")


def _ensure_demo_clients():
    if Client.query.first():
        click.echo("Clients already exist, skipping.")
        return

    for name, phone, email, language, notes, consent in DEMO_CLIENTS:
        db.session.add(
            Client(
                name=name,
                phone=phone,
                email=email,
                preferred_language=language,
                notes=notes,
                consent_notifications=consent,
            )
        )
    db.session.commit()
    click.echo(f"Seeded {len(DEMO_CLIENTS)} demo clients.")


def _ensure_demo_orders():
    if Order.query.first():
        click.echo("Orders already exist, skipping.")
        return

    clients_by_name = {c.name: c for c in Client.query.all()}
    catalog_by_name = {i.name: i for i in ServiceCatalogItem.query.all()}
    inventory_by_name = {i.name: i for i in InventoryItem.query.all()}
    admin = User.query.filter_by(role="admin").first()

    for spec in DEMO_ORDERS:
        client = clients_by_name.get(spec["client"])
        if client is None:
            continue

        order = Order(
            client_id=client.id,
            promised_date=date.today() + timedelta(days=spec["promised_offset_days"]),
            status=spec["status"],
            payment_status=spec["payment_status"],
            express=spec["express"],
        )
        db.session.add(order)
        db.session.flush()
        db.session.add(
            OrderStatusLog(order_id=order.id, user_id=admin.id if admin else None, from_status=None, to_status=order.status)
        )

        for garment_spec in spec["garments"]:
            garment = Garment(
                order_id=order.id,
                garment_type=garment_spec["type"],
                color=garment_spec["color"],
                brand=garment_spec["brand"],
            )
            db.session.add(garment)
            db.session.flush()

            for line_spec in garment_spec["lines"]:
                if isinstance(line_spec, tuple) and line_spec[0] == "inventory":
                    inventory_item = inventory_by_name.get(line_spec[1])
                    if inventory_item is None:
                        continue
                    # A one-shot bootstrap script, not a request through
                    # orders.create_line — intentionally skips the
                    # quantity_on_hand/StockMovement side effect that route
                    # applies.
                    db.session.add(
                        OrderLine(
                            garment_id=garment.id,
                            inventory_item_id=inventory_item.id,
                            description=inventory_item.name,
                            quantity=1,
                            unit_price=inventory_item.default_price,
                            vat_rate=inventory_item.default_vat_rate,
                        )
                    )
                    continue

                catalog_item = catalog_by_name.get(line_spec)
                if catalog_item is None:
                    continue
                db.session.add(
                    OrderLine(
                        garment_id=garment.id,
                        catalog_item_id=catalog_item.id,
                        description=catalog_item.name,
                        quantity=1,
                        unit_price=catalog_item.default_price,
                        vat_rate=catalog_item.default_vat_rate,
                    )
                )

    db.session.commit()
    click.echo(f"Seeded {len(DEMO_ORDERS)} demo orders.")


def _ensure_demo_invoice():
    if Invoice.query.first():
        click.echo("Invoices already exist, skipping.")
        return

    order = Order.query.filter_by(status="picked_up", payment_status="paid", invoice_id=None).first()
    if order is None:
        click.echo("No picked-up/paid order available to invoice, skipping.")
        return

    year = date.today().year
    invoice_number, seq = Invoice.generate_number(year)
    invoice = Invoice(
        invoice_number=invoice_number,
        year=year,
        sequence_number=seq,
        client_id=order.client_id,
        due_date=date.today() + timedelta(days=30),
        status="paid",
    )
    db.session.add(invoice)
    db.session.flush()
    order.invoice_id = invoice.id
    for garment in order.garments:
        for line in garment.lines:
            db.session.add(
                InvoiceLine(
                    invoice_id=invoice.id,
                    description=f"{order.code} — {line.description}",
                    quantity=line.quantity,
                    unit_price=line.unit_price,
                    vat_rate=line.vat_rate,
                )
            )
    db.session.commit()
    click.echo(f"Seeded demo invoice {invoice.invoice_number}.")
