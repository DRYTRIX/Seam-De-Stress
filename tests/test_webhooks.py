import json
import socket
from unittest.mock import MagicMock, patch

from app.extensions import db
from app.models.platform import Webhook, WebhookDelivery
from app.services.webhooks import dispatch_webhook

# Public-looking A record so SSRF validation accepts test hostnames.
_PUBLIC_DNS = [
    (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443)),
]


def test_webhook_create_shows_secret_once(client, admin_user, login):
    login(admin_user)
    with patch("app.utils.ssrf.socket.getaddrinfo", return_value=_PUBLIC_DNS):
        resp = client.post(
            "/settings/webhooks",
            data={
                "url": "https://example.test/hooks/seam",
                "events": ["order.status_changed"],
            },
            follow_redirects=True,
        )
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert "Signing secret" in html or "signing secret" in html.lower()
    assert "<code>" in html

    hook = Webhook.query.one()
    assert hook.secret
    # Reload list without creating — secret must not be re-shown.
    again = client.get("/settings/webhooks").get_data(as_text=True)
    assert hook.secret not in again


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
            with patch("app.utils.ssrf.socket.getaddrinfo", return_value=_PUBLIC_DNS):
                with patch("app.services.webhooks.requests.post") as post:
                    post.return_value = MagicMock(status_code=200)
                    dispatch_webhook("order.status_changed", {"order_id": 1})

        delivery = WebhookDelivery.query.one()
        assert delivery.status == "delivered"
        assert delivery.attempt_count == 1
        assert delivery.last_status_code == 200
        args, kwargs = post.call_args
        assert kwargs["headers"]["X-SeamDeStress-Signature"]
        assert kwargs.get("allow_redirects") is False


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
            with patch("app.utils.ssrf.socket.getaddrinfo", return_value=_PUBLIC_DNS):
                with patch("app.services.webhooks.requests.post") as post:
                    post.return_value = MagicMock(status_code=500)
                    dispatch_webhook("order.ready", {"order_id": 2})

        delivery = WebhookDelivery.query.one()
        assert delivery.status == "pending"
        assert delivery.attempt_count == 1
        assert delivery.next_attempt_at is not None


def test_webhook_create_rejects_loopback(client, admin_user, login):
    login(admin_user)
    resp = client.post(
        "/settings/webhooks",
        data={
            "url": "https://127.0.0.1/hook",
            "events": ["order.status_changed"],
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert Webhook.query.count() == 0
