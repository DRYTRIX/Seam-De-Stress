from flask import current_app

from app.constants import (
    ORDER_STATUS_CANCELLED,
    ORDER_STATUS_PICKED_UP,
    ORDER_STATUSES,
    STATUS_TRANSITIONS,
)
from app.extensions import db
from app.models.order import OrderStatusLog
from app.models.settings import Settings
from app.services.inventory import consume_order_on_pickup, restock_order_on_cancel
from app.services.notifications import CHANNELS, notify_order_ready


def change_order_status(order, new_status, user):
    """Apply a status transition with side effects (audit log, stock, webhooks,
    optional auto-notify). Returns ``(ok, error_message)`` where ``error_message``
    is None on success. Does not flash or redirect — callers decide presentation.

    When ``new_status`` equals the current status, returns ``(True, None)`` with
    no side effects. Caller is responsible for ensuring the order is not soft-
    deleted before calling.
    """
    if new_status not in dict(ORDER_STATUSES):
        return False, "invalid_status"

    if new_status == order.status:
        return True, None

    allowed = STATUS_TRANSITIONS.get(order.status, set())
    if new_status not in allowed:
        return False, "transition_not_allowed"

    db.session.add(
        OrderStatusLog(
            order_id=order.id,
            user_id=user.id if user else None,
            from_status=order.status,
            to_status=new_status,
        )
    )
    order.status = new_status
    if new_status == ORDER_STATUS_CANCELLED:
        restock_order_on_cancel(order, user)
    elif new_status == ORDER_STATUS_PICKED_UP:
        consume_order_on_pickup(order, user)
    db.session.commit()

    try:
        from app.services.webhooks import dispatch_webhook

        dispatch_webhook(
            "order.status_changed",
            {"order_id": order.id, "code": order.code, "status": new_status},
        )
        if new_status == "ready":
            dispatch_webhook("order.ready", {"order_id": order.id, "code": order.code})
    except Exception:
        current_app.logger.exception("Webhook dispatch failed")

    auto_notify_result = None
    if new_status == "ready":
        auto_notify_result = _maybe_auto_notify(order)

    return True, auto_notify_result


def _maybe_auto_notify(order):
    """Return None, ('sent', None), or ('failed', error_message)."""
    settings = Settings.get_solo()
    client = order.client
    channel = settings.auto_notify_channel or "email"
    if not (
        settings.auto_notify_on_ready
        and client.consent_notifications
        and channel in CHANNELS
    ):
        return None
    recipient = client.email if channel == "email" else client.phone
    if not recipient:
        return None
    log = notify_order_ready(order, channel=channel)
    if log.status == "sent":
        return ("sent", None)
    return ("failed", log.error_message)
