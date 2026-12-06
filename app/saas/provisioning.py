"""Create / upgrade a tenant schema and seed its admin user."""

import re
from contextlib import contextmanager

from flask_migrate import upgrade as flask_migrate_upgrade
from sqlalchemy import text

from app.extensions import db
from app.models.settings import Settings
from app.models.user import User

# New slugs cap at 40 chars so ``t_<slug>`` stays well under Postgres's
# 63-byte identifier limit; past it Postgres silently truncates and two long
# slugs would map onto the same schema.
SLUG_MAX_LENGTH = 40
_SLUG_RE = re.compile(rf"^[a-z0-9]([a-z0-9-]{{0,{SLUG_MAX_LENGTH - 2}}}[a-z0-9])?$")
_PG_IDENTIFIER_MAX = 63
# classid for pg_advisory_lock(classid, objid) so these never collide with
# other advisory locks in the same database.
PROVISION_LOCK_CLASS = 7301
MIGRATION_LOCK_CLASS = 7302

RESERVED_SLUGS = frozenset(
    {
        "www",
        "api",
        "admin",
        "operator",
        "static",
        "assets",
        "s",
        "platform",
        "public",
        "postgres",
        "pg",
        "billing",
        "login",
        "signup",
        "auth",
        "app",
        "dashboard",
        "help",
        "support",
        "status",
        "docs",
        "blog",
        "mail",
        "stripe",
        "files",
        "seamdestress",
        "drytrix",
    }
)


def schema_name_for_slug(slug):
    name = f"t_{slug.replace('-', '_')}"
    if len(name.encode()) > _PG_IDENTIFIER_MAX:
        raise ValueError(f"Schema name too long for Postgres: {name!r}")
    return name


def validate_slug(slug):
    if not slug or not _SLUG_RE.match(slug):
        return False
    return slug not in RESERVED_SLUGS


def _is_postgres():
    try:
        return db.engine.dialect.name == "postgresql"
    except Exception:
        return False


@contextmanager
def advisory_lock(classid, objid, wait=True):
    """Session-level Postgres advisory lock held on a dedicated connection.

    Yields whether the lock was acquired (always True when ``wait``). No-op
    (yields True) on SQLite, which only backs single-process tests.
    """
    if not _is_postgres():
        yield True
        return
    conn = db.engine.connect()
    acquired = False
    params = {"c": classid, "o": objid}
    try:
        if wait:
            conn.execute(text("SELECT pg_advisory_lock(:c, :o)"), params)
            acquired = True
        else:
            acquired = bool(conn.execute(text("SELECT pg_try_advisory_lock(:c, :o)"), params).scalar())
        conn.commit()
        yield acquired
    finally:
        if acquired:
            # Session-level locks survive the connection going back to the pool.
            conn.execute(text("SELECT pg_advisory_unlock(:c, :o)"), params)
            conn.commit()
        conn.close()


def create_schema(schema_name):
    # Identifiers only — never interpolate user input that hasn't passed validate_slug.
    # IF NOT EXISTS keeps retry-after-crash idempotent; collisions between two
    # tenants are prevented by the length cap + unique Tenant.schema_name.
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


def tenant_schema_at_head(schema_name):
    """True if the tenant schema's alembic_version already matches the code's heads."""
    from alembic.runtime.migration import MigrationContext
    from alembic.script import ScriptDirectory
    from flask import current_app

    config = current_app.extensions["migrate"].migrate.get_config()
    heads = set(ScriptDirectory.from_config(config).get_heads())
    with db.engine.connect() as conn:
        ctx = MigrationContext.configure(conn, opts={"version_table_schema": schema_name})
        current = set(ctx.get_current_heads())
        conn.rollback()
    return current == heads


def provision_tenant(tenant, owner_password=None, wait=True):
    """Create schema, migrate, seed admin + settings.

    Returns True if this call provisioned the store, False if it was already
    provisioned or (with ``wait=False``) another process holds the lock. The
    Stripe webhook and the success-page poll can arrive at the same moment;
    the advisory lock makes sure only one of them runs Alembic and seeds.
    """
    from app.saas.models import Tenant

    with advisory_lock(PROVISION_LOCK_CLASS, tenant.id, wait=wait) as acquired:
        if not acquired:
            return False
        db.session.rollback()
        tenant = db.session.get(Tenant, tenant.id)
        db.session.refresh(tenant)
        if tenant.status in ("trialing", "active"):
            return False
        _provision_locked(tenant, owner_password)
        return True


def _provision_locked(tenant, owner_password):
    from flask import g

    from app.saas.models import Tenant
    from app.services.onboarding import seed_starter_catalog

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
            raise RuntimeError(f"Cannot provision tenant {tenant.slug}: no owner password hash")
        db.session.add(admin)

    settings = Settings.get_solo()
    settings.company_name = tenant.name
    settings.company_email = tenant.owner_email

    if getattr(tenant, "seed_starter_catalog", True):
        seed_starter_catalog()

    db.session.commit()

    platform_tenant = db.session.get(Tenant, tenant.id)
    platform_tenant.owner_password_hash = None
    platform_tenant.status = "trialing"
    db.session.commit()


def send_welcome_email(tenant):
    from app.saas.emails import send_welcome_email as _send

    return _send(tenant)
