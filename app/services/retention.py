from datetime import datetime, timedelta, timezone

from app.extensions import db
from app.models.appointment import Appointment
from app.models.client import Client
from app.models.order import NotificationLog, Order
from app.models.portal_message import PortalMessage


def retention_cutoff(settings, now=None):
    """Return the UTC datetime before which anonymized-client PII is eligible
    for purge, or None when retention is disabled (NULL days)."""
    days = settings.data_retention_days
    if days is None or days <= 0:
        return None
    now = now or datetime.now(timezone.utc)
    return now - timedelta(days=int(days))


def preview_purge(settings, now=None):
    """Count rows that would be deleted by purge_expired. Does not mutate."""
    cutoff = retention_cutoff(settings, now=now)
    if cutoff is None:
        return {"clients": 0, "messages": 0, "notifications": 0, "appointments": 0}

    clients = Client.query.filter(
        Client.anonymized_at.isnot(None),
        Client.anonymized_at <= cutoff,
    ).all()
    client_ids = [c.id for c in clients]
    if not client_ids:
        return {"clients": 0, "messages": 0, "notifications": 0, "appointments": 0}

    order_ids = [
        o.id
        for o in Order.query.filter(Order.client_id.in_(client_ids)).with_entities(Order.id).all()
    ]
    messages = (
        PortalMessage.query.filter(PortalMessage.order_id.in_(order_ids)).count() if order_ids else 0
    )
    notifications = (
        NotificationLog.query.filter(NotificationLog.order_id.in_(order_ids)).count()
        if order_ids
        else 0
    )
    appointments = Appointment.query.filter(Appointment.client_id.in_(client_ids)).count()
    return {
        "clients": len(client_ids),
        "messages": messages,
        "notifications": notifications,
        "appointments": appointments,
    }


def purge_expired(settings, now=None):
    """Delete operational PII tied to anonymized clients past the retention
    window. Never deletes orders or invoices. Returns the same counts dict as
    preview_purge for the rows actually removed."""
    cutoff = retention_cutoff(settings, now=now)
    if cutoff is None:
        return {"clients": 0, "messages": 0, "notifications": 0, "appointments": 0}

    clients = Client.query.filter(
        Client.anonymized_at.isnot(None),
        Client.anonymized_at <= cutoff,
    ).all()
    if not clients:
        return {"clients": 0, "messages": 0, "notifications": 0, "appointments": 0}

    client_ids = [c.id for c in clients]
    orders = Order.query.filter(Order.client_id.in_(client_ids)).all()
    order_ids = [o.id for o in orders]

    messages = 0
    notifications = 0
    if order_ids:
        messages = PortalMessage.query.filter(PortalMessage.order_id.in_(order_ids)).delete(
            synchronize_session=False
        )
        notifications = NotificationLog.query.filter(
            NotificationLog.order_id.in_(order_ids)
        ).delete(synchronize_session=False)

    appointments = Appointment.query.filter(Appointment.client_id.in_(client_ids)).delete(
        synchronize_session=False
    )
    db.session.commit()
    return {
        "clients": len(client_ids),
        "messages": messages or 0,
        "notifications": notifications or 0,
        "appointments": appointments or 0,
    }
