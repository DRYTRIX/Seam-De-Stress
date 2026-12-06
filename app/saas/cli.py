"""CLI: flask tenants … and flask operator create."""

import click
from flask import g
from sqlalchemy import text

from app.extensions import db


def register_saas_cli(app):
    @app.cli.group("tenants")
    def tenants_group():
        """Manage SaaS tenants."""

    @tenants_group.command("list")
    def tenants_list():
        from app.saas.models import Tenant

        for t in Tenant.query.order_by(Tenant.id):
            click.echo(f"{t.id}\t{t.slug}\t{t.status}\t{t.plan}\t{t.schema_name}")

    @tenants_group.command("create")
    @click.option("--slug", required=True)
    @click.option("--name", required=True)
    @click.option("--email", required=True)
    @click.option("--password", required=True)
    @click.option("--plan", default="solo")
    def tenants_create(slug, name, email, password, plan):
        from app.saas.models import Tenant
        from app.saas.provisioning import provision_tenant, schema_name_for_slug, validate_slug

        if not validate_slug(slug):
            raise click.ClickException("Invalid slug")
        if Tenant.query.filter_by(slug=slug).first():
            raise click.ClickException("Slug already exists")
        tenant = Tenant(
            slug=slug,
            schema_name=schema_name_for_slug(slug),
            name=name,
            owner_email=email.lower(),
            plan=plan,
            status="pending",
        )
        tenant.set_owner_password(password)
        db.session.add(tenant)
        db.session.commit()
        provision_tenant(tenant, owner_password=password)
        click.echo(f"Created tenant {slug} ({tenant.schema_name})")

    @tenants_group.command("upgrade-all")
    def tenants_upgrade_all():
        """Migrate every tenant schema; one failing store doesn't stop the rest.

        Exits non-zero if any store failed so a pre-deploy step aborts the
        release (old code keeps serving). Migrations must therefore stay
        backward-compatible: stores already upgraded are served by the old
        code until the deploy is retried.
        """
        from app.saas.models import Tenant
        from app.saas.provisioning import (
            MIGRATION_LOCK_CLASS,
            advisory_lock,
            tenant_schema_at_head,
            upgrade_tenant_schema,
        )

        failed = []
        upgraded = skipped = 0
        # Two instances booting at once must not migrate the same schemas.
        with advisory_lock(MIGRATION_LOCK_CLASS, 0):
            tenants = [
                (t.slug, t.schema_name)
                for t in Tenant.query.filter(Tenant.status != "pending").order_by(Tenant.id)
            ]
            db.session.rollback()
            for slug, schema in tenants:
                try:
                    if tenant_schema_at_head(schema):
                        skipped += 1
                        continue
                    click.echo(f"Upgrading {slug} ({schema})…")
                    upgrade_tenant_schema(schema)
                    upgraded += 1
                # Flask-Migrate turns Alembic errors into sys.exit(1).
                except (Exception, SystemExit) as exc:
                    db.session.rollback()
                    failed.append(slug)
                    click.echo(f"FAILED {slug}: {exc!r}", err=True)
        click.echo(f"Done: {upgraded} upgraded, {skipped} already current, {len(failed)} failed.")
        if failed:
            raise click.ClickException("Tenant migrations failed for: " + ", ".join(failed))

    @tenants_group.command("suspend")
    @click.argument("slug")
    def tenants_suspend(slug):
        from app.saas.models import Tenant

        t = Tenant.query.filter_by(slug=slug).first()
        if not t:
            raise click.ClickException("Not found")
        t.status = "suspended"
        db.session.commit()
        click.echo(f"Suspended {slug}")

    @tenants_group.command("unsuspend")
    @click.argument("slug")
    def tenants_unsuspend(slug):
        from app.saas.models import Tenant

        t = Tenant.query.filter_by(slug=slug).first()
        if not t:
            raise click.ClickException("Not found")
        t.status = "active"
        db.session.commit()
        click.echo(f"Unsuspended {slug}")

    @tenants_group.command("export")
    @click.argument("slug")
    @click.option("-o", "--output", default=None)
    def tenants_export(slug, output):
        from app.saas.models import Tenant
        from app.services.export import EXPORT_FILENAME, write_export_zip

        t = Tenant.query.filter_by(slug=slug).first()
        if not t:
            raise click.ClickException("Not found")
        g.tenant = t
        g.tenant_schema = t.schema_name
        db.session.rollback()
        path = output or f"{slug}-{EXPORT_FILENAME}"
        with open(path, "wb") as handle:
            write_export_zip(handle)
        click.echo(f"Wrote {path}")

    @tenants_group.command("run")
    @click.argument("command")
    def tenants_run(command):
        """Run a flask CLI command inside each accessible tenant schema."""

        from app.saas.models import Tenant

        allowed = {
            "webhooks-retry",
            "notify-reminders",
            "purge-retention",
            "mark-daily-jobs",
            "storage-offload",
        }
        # Locked stores still hold photos that must leave Postgres.
        include_locked = command == "storage-offload"
        if command not in allowed:
            raise click.ClickException(f"Command not allowed: {command}")

        for t in Tenant.query.order_by(Tenant.id):
            if t.status in ("pending", "provisioning") or (t.is_locked and not include_locked):
                continue
            click.echo(f"[{t.slug}] {command}")
            g.tenant = t
            g.tenant_schema = t.schema_name
            db.session.rollback()
            # Invoke the registered command via click context.
            result = app.test_cli_runner().invoke(args=[command])
            if result.exit_code != 0:
                click.echo(result.output)
                click.echo(f"[{t.slug}] failed (continuing)")

    @tenants_group.command("run-daily")
    def tenants_run_daily():
        """Daily jobs across tenants, using each tenant's last_daily_jobs_date."""
        from datetime import date, datetime, timezone

        from app.models.settings import Settings
        from app.saas.emails import send_locked_email, send_trial_ending_email
        from app.saas.models import Tenant

        today = date.today().isoformat()
        # Drop abandoned checkouts before running per-tenant jobs.
        app.test_cli_runner().invoke(args=["tenants", "purge-pending"])

        now = datetime.now(timezone.utc)
        # Platform lifecycle emails (trial ending / locked).
        for t in Tenant.query.filter(Tenant.status == "trialing").all():
            if not t.trial_ends_at or t.trial_reminder_sent_at:
                continue
            days_left = (t.trial_ends_at - now).total_seconds() / 86400
            if 0 < days_left <= 3:
                if send_trial_ending_email(t, t.trial_ends_at.strftime("%d/%m/%Y")):
                    t.trial_reminder_sent_at = now
                    db.session.commit()
        for t in Tenant.query.filter(Tenant.status.in_(("locked", "past_due"))).all():
            if t.status == "past_due" and t.grace_until and t.grace_until > now:
                continue
            if t.locked_email_sent_at:
                continue
            # past_due past grace, or explicitly locked
            if t.status == "locked" or (
                t.status == "past_due" and (t.grace_until is None or t.grace_until <= now)
            ):
                if send_locked_email(t):
                    t.locked_email_sent_at = now
                    if t.status == "past_due":
                        t.status = "locked"
                    db.session.commit()

        _purge_ended_stores()

        for t in Tenant.query.order_by(Tenant.id):
            if t.is_locked or t.status in ("pending", "provisioning"):
                continue
            g.tenant = t
            g.tenant_schema = t.schema_name
            db.session.rollback()
            settings = Settings.get_solo()
            if settings.last_daily_jobs_date == today:
                continue
            click.echo(f"[{t.slug}] daily jobs")
            for cmd in ("notify-reminders", "purge-retention"):
                result = app.test_cli_runner().invoke(args=[cmd])
                if result.exit_code != 0:
                    click.echo(result.output)
            settings = Settings.get_solo()
            settings.last_daily_jobs_date = today
            db.session.commit()

    def _purge_ended_stores():
        from datetime import datetime, timezone

        from app.saas.emails import send_deletion_reminder_email
        from app.saas.lifecycle import due_for_purge, due_for_reminder, purge_tenant

        now = datetime.now(timezone.utc)
        for t in due_for_reminder():
            if send_deletion_reminder_email(t):
                t.data_deletion_reminder_sent_at = now
                db.session.commit()
        for t in due_for_purge():
            click.echo(f"Purging ended store {t.slug}")
            try:
                purge_tenant(t)
            except Exception as exc:
                db.session.rollback()
                click.echo(f"FAILED purge {t.slug}: {exc!r}", err=True)

    @tenants_group.command("purge-ended")
    def tenants_purge_ended():
        """Send deletion reminders and purge stores whose retention period ended."""
        _purge_ended_stores()

    @tenants_group.command("purge")
    @click.argument("slug")
    @click.option("--yes", is_flag=True, help="Confirm irreversible deletion.")
    def tenants_purge(slug, yes):
        """Delete a canceled store's data now (e.g. a GDPR erasure request)."""
        from app.saas.lifecycle import purge_tenant
        from app.saas.models import Tenant

        t = Tenant.query.filter_by(slug=slug).first()
        if not t:
            raise click.ClickException("Not found")
        if t.status != "canceled":
            raise click.ClickException(
                f"{slug} is {t.status}; cancel its subscription first (only canceled stores can be purged)."
            )
        if not yes:
            raise click.ClickException("Refusing without --yes (this permanently deletes the store).")
        purge_tenant(t)
        click.echo(f"Purged {slug}")

    @tenants_group.command("purge-pending")
    @click.option("--hours", default=48, show_default=True, help="Delete pending tenants older than this.")
    def tenants_purge_pending(hours):
        """Remove abandoned pending signup rows (no schema provisioned)."""
        from datetime import datetime, timedelta, timezone

        from app.saas.models import Tenant

        cutoff = datetime.now(timezone.utc) - timedelta(hours=hours)
        q = Tenant.query.filter(Tenant.status == "pending", Tenant.created_at < cutoff)
        rows = q.all()
        for t in rows:
            click.echo(f"Deleting pending tenant {t.slug} (id={t.id})")
            db.session.delete(t)
        db.session.commit()
        click.echo(f"Purged {len(rows)} pending tenant(s).")

    @app.cli.group("operator")
    def operator_group():
        """Manage platform operators."""

    @operator_group.command("create")
    @click.option("--email", required=True)
    @click.option("--password", required=True)
    @click.option("--name", default="Operator")
    def operator_create(email, password, name):
        from app.saas.models import PlatformOperator

        if PlatformOperator.query.filter_by(email=email.lower()).first():
            raise click.ClickException("Operator already exists")
        op = PlatformOperator(email=email.lower(), full_name=name)
        op.set_password(password)
        db.session.add(op)
        db.session.commit()
        click.echo(f"Created operator {email}")

    @app.cli.command("upgrade-platform")
    def upgrade_platform():
        """Apply platform-schema migrations."""
        import os

        from flask_migrate import upgrade

        from app.saas.provisioning import MIGRATION_LOCK_CLASS, advisory_lock

        os.environ["ALEMBIC_DIRECTORY"] = "migrations_platform"
        try:
            with advisory_lock(MIGRATION_LOCK_CLASS, 0):
                # Ensure platform schema exists.
                db.session.execute(text("CREATE SCHEMA IF NOT EXISTS platform"))
                db.session.commit()
                upgrade(directory="migrations_platform")
        finally:
            os.environ.pop("ALEMBIC_DIRECTORY", None)
        click.echo("Platform schema upgraded.")
