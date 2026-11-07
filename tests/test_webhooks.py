import json
from unittest.mock import MagicMock, patch

from app.extensions import db
from app.models.platform import Webhook, WebhookDelivery
from app.services.webhooks import dispatch_webhook


def test_dispatch_enqueues_and_marks_delivered(app):
    with app.app_context():
        hook = Webhook(
            url="https://example.test/hook",
            secret="sekrit",
            events=json.dumps(["order.status_changed"]),
            is_active=True,
        )
        db.session.add(hook)
        db.session.commit()

        def _immediate_thread(target=None, daemon=True):
            mock = MagicMock()
            mock.start = lambda: target()
            return mock

        with patch("app.services.webhooks.threading.Thread", side_effect=_immediate_thread):
            with patch("app.services.webhooks.requests.post") as post:
                post.return_value = MagicMock(status_code=200)
                dispatch_webhook("order.status_changed", {"order_id": 1})

        delivery = WebhookDelivery.query.one()
        assert delivery.status == "delivered"
        assert delivery.attempt_count == 1
        assert delivery.last_status_code == 200
        args, kwargs = post.call_args
        assert kwargs["headers"]["X-SeamDeStress-Signature"]


def test_failed_delivery_schedules_retry(app):
    with app.app_context():
        hook = Webhook(
            url="https://example.test/hook",
            secret="sekrit",
            events=json.dumps(["order.ready"]),
            is_active=True,
        )
        db.session.add(hook)
        db.session.commit()

        def _immediate_thread(target=None, daemon=True):
            mock = MagicMock()
            mock.start = lambda: target()
            return mock

        with patch("app.services.webhooks.threading.Thread", side_effect=_immediate_thread):
            with patch("app.services.webhooks.requests.post") as post:
                post.return_value = MagicMock(status_code=500)
                dispatch_webhook("order.ready", {"order_id": 2})

        delivery = WebhookDelivery.query.one()
        assert delivery.status == "pending"
        assert delivery.attempt_count == 1
        assert delivery.next_attempt_at is not None
