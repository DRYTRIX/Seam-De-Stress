"""Regression tests for the security remediation batch."""

from unittest.mock import patch

import pytest

from app.models.user import User
from app.utils.security_text import assert_safe_format_template, csv_safe, strip_header_newlines
from app.utils.ssrf import UnsafeWebhookUrl, validate_webhook_url


def test_strip_header_newlines_blocks_crlf():
    assert "\n" not in strip_header_newlines("Alice\r\nBcc: evil@example.com")
    assert "\r" not in strip_header_newlines("Shop\nName")


def test_csv_safe_prefixes_formulas():
    assert csv_safe("=cmd|'/C calc'!A0").startswith("'")
    assert csv_safe("normal") == "normal"
    assert csv_safe(None) == ""


def test_assert_safe_format_template_rejects_attribute_access():
    with pytest.raises(ValueError):
        assert_safe_format_template("{client_name.__class__}", {"client_name"})
    assert_safe_format_template("Hi {client_name}", {"client_name"})


def test_validate_webhook_url_rejects_http_and_loopback():
    with pytest.raises(UnsafeWebhookUrl):
        validate_webhook_url("http://example.com/hook", resolve=False)
    with pytest.raises(UnsafeWebhookUrl):
        validate_webhook_url("https://127.0.0.1/hook", resolve=False)
    with pytest.raises(UnsafeWebhookUrl):
        validate_webhook_url("https://169.254.169.254/latest/meta-data/", resolve=False)
    assert validate_webhook_url("https://example.com/hooks", resolve=False).startswith("https://")


def test_security_headers_present(client, admin_user, login):
    login(admin_user)
    resp = client.get("/")
    assert resp.headers.get("X-Frame-Options") == "SAMEORIGIN"
    assert resp.headers.get("X-Content-Type-Options") == "nosniff"
    assert "strict-origin-when-cross-origin" in (resp.headers.get("Referrer-Policy") or "")


def test_reset_token_stored_hashed(app, admin_user):
    with app.app_context():
        user = User.query.filter_by(id=admin_user.id).first()
        raw = user.issue_reset_token()
        assert user.reset_token != raw
        assert user.reset_token == User.hash_reset_token(raw)
        assert User.find_by_reset_token(raw).id == user.id


def test_password_change_clears_reset_token(app, admin_user):
    with app.app_context():
        user = User.query.filter_by(id=admin_user.id).first()
        user.issue_reset_token()
        from app.extensions import db

        db.session.commit()
        user.set_password("new-password-123")
        assert user.reset_token is None


def test_api_docs_requires_key(client):
    resp = client.get("/api/v1/docs")
    assert resp.status_code == 401


def test_settings_rejects_private_webhook_url(client, admin_user, login):
    login(admin_user)
    with patch("app.utils.ssrf.socket.getaddrinfo") as mock_gai:
        mock_gai.return_value = [
            (2, 1, 6, "", ("127.0.0.1", 443)),
        ]
        resp = client.post(
            "/settings/webhooks",
            data={"url": "https://evil.example/hook", "events": ["order.status_changed"]},
            follow_redirects=True,
        )
    assert resp.status_code == 200
    assert b"rejected" in resp.data.lower() or b"Webhook URL" in resp.data
