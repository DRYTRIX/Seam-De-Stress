"""Store end-of-life: schedule data deletion when a subscription ends, purge it later.

One rule for voluntary closes and lapsed subscriptions alike: the store's data
is deleted ``DATA_RETENTION_AFTER_END_DAYS`` after the subscription ends,
unless the owner reactivates first. The privacy policy and DPA state this
same number — change them together.
"""

from datetime import datetime, timedelta, timezone

from flask import current_app
from sqlalchemy import text

from app.extensions import db

DATA_RETENTION_AFTER_END_DAYS = 60
DELETION_REMINDER_DAYS_BEFORE = 7


def _now():
    return datetime.now(timezone.utc)


def schedule_data_deletion(tenant):
    """Start the retention clock (idempotent). Returns True if newly scheduled."""
    if tenant.data_delete_after is not None or tenant.status == "closed":
        return False
    tenant.data_delete_after = _now() + timedelta(days=DATA_RETENTION_AFTER_END_DAYS)
    tenant.data_deletion_reminder_sent_at = None
    return True


def cancel_data_deletion(tenant):
    tenant.data_delete_after = None
    tenant.data_deletion_reminder_sent_at = None


def purge_tenant(tenant):
    """Irreversibly delete a store's schema and files; keep the platform row.

    The row stays (status ``closed``) so the slug can't be re-registered by
    someone else and the operator audit trail still resolves. Stripe customer
    and invoices are left alone — billing records fall under accounting
    retention, not the store's data.
    """
    from app.saas.models import OperatorAuditLog
    from app.saas.provisioning import _is_postgres
    from app.services import object_storage

    schema = tenant.schema_name
    if _is_postgres():
        db.session.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
    if object_storage.is_enabled():
        object_storage.delete_prefix(schema)

    tenant.status = "closed"
    tenant.closed_at = _now()
    tenant.owner_password_hash = None
    tenant.storage_bytes = 0
    tenant.stripe_subscription_id = None
    db.session.add(
        OperatorAuditLog(operator_id=None, tenant_id=tenant.id, action="purge_store", detail=schema)
    )
    db.session.commit()
    current_app.logger.info("Purged store %s (%s)", tenant.slug, schema)


def due_for_purge():
    from app.saas.models import Tenant

    return (
        Tenant.query.filter(
            Tenant.data_delete_after.isnot(None),
            Tenant.data_delete_after <= _now(),
            Tenant.status == "canceled",
        )
        .order_by(Tenant.id)
        .all()
    )


def due_for_reminder():
    from app.saas.models import Tenant

    horizon = _now() + timedelta(days=DELETION_REMINDER_DAYS_BEFORE)
    return (
        Tenant.query.filter(
            Tenant.data_delete_after.isnot(None),
            Tenant.data_delete_after <= horizon,
            Tenant.data_delete_after > _now(),
            Tenant.data_deletion_reminder_sent_at.is_(None),
            Tenant.status == "canceled",
        )
        .order_by(Tenant.id)
        .all()
    )
