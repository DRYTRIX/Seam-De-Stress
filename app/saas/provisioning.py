"""Create / upgrade a tenant schema and seed its admin user."""

import re

from flask_migrate import upgrade as flask_migrate_upgrade
from sqlalchemy import text

from app.extensions import db
from app.models.settings import Settings
from app.models.user import User

_SLUG_RE = re.compile(r"^[a-z0-9]([a-z0-9-]{0,62}[a-z0-9])?$")


def schema_name_for_slug(slug):
    return f"t_{slug.replace('-', '_')}"


def validate_slug(slug):
    if not slug or not _SLUG_RE.match(slug):
        return False
    if slug in ("www", "api", "admin", "operator", "static", "assets", "s"):
        return False
    return True


def create_schema(schema_name):
    # Identifiers only — never interpolate user input that hasn't passed validate_slug.
    db.session.execute(text(f'CREATE SCHEMA IF NOT EXISTS "{schema_name}"'))
    db.session.commit()


def upgrade_tenant_schema(schema_name):
    """Run Alembic upgrade head against a tenant schema."""
    import os

    previous = os.environ.get("ALEMBIC_SCHEMA")
    os.environ["ALEMBIC_SCHEMA"] = schema_name
    try:
        flask_migrate_upgrade(x_arg=f"schema={schema_name}")
    finally:
        if previous is None:
            os.environ.pop("ALEMBIC_SCHEMA", None)
        else:
            os.environ["ALEMBIC_SCHEMA"] = previous


def provision_tenant(tenant, owner_password=None):
    """Create schema, migrate, seed admin + settings. Idempotent if already active."""
    from flask import g

    from app.saas.models import Tenant

    if tenant.status in ("trialing", "active"):
        return tenant

    tenant.status = "provisioning"
    db.session.commit()

    create_schema(tenant.schema_name)
    upgrade_tenant_schema(tenant.schema_name)

    # Bind search_path for the seed inserts (also for any nested transactions).
    g.tenant_schema = tenant.schema_name
    db.session.execute(text(f'SET LOCAL search_path TO "{tenant.schema_name}", public'))

    existing = User.query.filter_by(username="admin").first()
    if existing is None:
        admin = User(
            username="admin",
            email=tenant.owner_email,
            full_name=tenant.name,
            role="admin",
            preferred_language=tenant.owner_language or "nl",
        )
        if owner_password:
            admin.set_password(owner_password)
        elif tenant.owner_password_hash:
            # Same Argon2 hasher as Tenant — copy the hash so we never need
            # the plaintext after signup.
            admin.password_hash = tenant.owner_password_hash
        else:
            raise RuntimeError(
                f"Cannot provision tenant {tenant.slug}: no owner password hash"
            )
        db.session.add(admin)

    Settings.get_solo()
    settings = Settings.get_solo()
    settings.company_name = tenant.name
    settings.company_email = tenant.owner_email
    db.session.commit()

    platform_tenant = db.session.get(Tenant, tenant.id)
    platform_tenant.owner_password_hash = None
    platform_tenant.status = "trialing"
    db.session.commit()
    return platform_tenant


def send_welcome_email(tenant):
    from flask import current_app

    from app.services.notifications import NotificationError, get_email_channel

    base = current_app.config.get("SAAS_BASE_URL") or ""
    login_url = f"{base}/s/{tenant.slug}/auth/login"
    subject = f"Welcome to {current_app.config.get('APP_NAME', 'Seam(De)Stress')}"
    body = (
        f"Your store “{tenant.name}” is ready.\n\n"
        f"Sign in at: {login_url}\n\n"
        f"If you did not start a trial, ignore this email."
    )
    try:
        get_email_channel().send(to=tenant.owner_email, subject=subject, body=body)
    except NotificationError as exc:
        current_app.logger.warning("Welcome email failed for %s: %s", tenant.slug, exc)
