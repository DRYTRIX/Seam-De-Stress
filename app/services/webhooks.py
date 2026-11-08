import hashlib
import hmac
import json
import threading
from datetime import datetime, timedelta, timezone

import requests
from flask import current_app

from app.extensions import db
from app.models.platform import Webhook, WebhookDelivery
from app.utils.ssrf import UnsafeWebhookUrl, validate_webhook_url

MAX_ATTEMPTS = 8
BACKOFF_SECONDS = (30, 60, 120, 300, 900, 1800, 3600, 7200)


def dispatch_webhook(event, payload):
    """Enqueue outbox rows for matching hooks and kick a delivery pass."""
    app = current_app._get_current_object()
    body = json.dumps({"event": event, "payload": payload}, default=str)
    hooks = Webhook.query.filter_by(is_active=True).all()
    created = []
    for hook in hooks:
        if event not in hook.events_list():
            continue
        delivery = WebhookDelivery(
            webhook_id=hook.id,
            event=event,
            payload=body,
            status="pending",
            attempt_count=0,
            next_attempt_at=datetime.now(timezone.utc),
        )
        db.session.add(delivery)
        created.append(delivery)
    if created:
        db.session.commit()
        _spawn_delivery_worker(app)


def process_pending_webhook_deliveries(limit=20):
    """Deliver due outbox rows. Safe to call from a thread or CLI."""
    now = datetime.now(timezone.utc)
    due = (
        WebhookDelivery.query.filter(
            WebhookDelivery.status == "pending",
            WebhookDelivery.next_attempt_at <= now,
        )
        .order_by(WebhookDelivery.id)
        .limit(limit)
        .all()
    )
    for delivery in due:
        _attempt_delivery(delivery)
    return len(due)


def _spawn_delivery_worker(app):
    def _run():
        with app.app_context():
            try:
                process_pending_webhook_deliveries()
            except Exception:
                app.logger.exception("Webhook delivery worker failed")

    threading.Thread(target=_run, daemon=True).start()


def _attempt_delivery(delivery):
    hook = db.session.get(Webhook, delivery.webhook_id)
    if hook is None or not hook.is_active:
        delivery.status = "cancelled"
        db.session.commit()
        return

    signature = hmac.new(
        hook.secret.encode("utf-8"),
        delivery.payload.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    delivery.attempt_count += 1
    try:
        safe_url = validate_webhook_url(hook.url, resolve=True)
    except UnsafeWebhookUrl as exc:
        delivery.last_status_code = 0
        hook.last_status_code = 0
        delivery.last_error = f"Unsafe webhook URL: {exc}"[:500]
        delivery.status = "failed"
        delivery.next_attempt_at = None
        db.session.commit()
        return

    try:
        resp = requests.post(
            safe_url,
            data=delivery.payload,
            headers={
                "Content-Type": "application/json",
                "X-SeamDeStress-Signature": signature,
                "X-SeamDeStress-Event": delivery.event,
            },
            timeout=8,
            allow_redirects=False,
        )
        delivery.last_status_code = resp.status_code
        hook.last_status_code = resp.status_code
        hook.last_delivered_at = datetime.now(timezone.utc)
        if 200 <= resp.status_code < 300:
            delivery.status = "delivered"
            delivery.delivered_at = datetime.now(timezone.utc)
            delivery.last_error = None
        else:
            delivery.last_error = f"HTTP {resp.status_code}"
            _schedule_retry_or_fail(delivery)
    except requests.RequestException as exc:
        delivery.last_status_code = 0
        hook.last_status_code = 0
        delivery.last_error = str(exc)[:500]
        _schedule_retry_or_fail(delivery)
    db.session.commit()


def _schedule_retry_or_fail(delivery):
    if delivery.attempt_count >= MAX_ATTEMPTS:
        delivery.status = "failed"
        delivery.next_attempt_at = None
        return
    delay = BACKOFF_SECONDS[min(delivery.attempt_count - 1, len(BACKOFF_SECONDS) - 1)]
    delivery.status = "pending"
    delivery.next_attempt_at = datetime.now(timezone.utc) + timedelta(seconds=delay)
