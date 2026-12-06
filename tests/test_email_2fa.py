"""Email OTP 2FA + trusted-device cookie."""

from datetime import timedelta
from unittest.mock import patch

import pyotp
import pytest

from app.extensions import db
from app.models.mixins import utcnow
from app.models.user import User
from app.services.two_factor import (
    EMAIL_OTP_MAX_ATTEMPTS,
    EmailOtpCooldown,
    check_trusted_device,
    send_email_code,
    verify_email_code,
)


def _enable_smtp(app):
    app.config["EMAIL_BACKEND"] = "smtp"
    app.config["SMTP_HOST"] = "smtp.example.com"
    app.config["SMTP_FROM_ADDRESS"] = "shop@example.com"


def test_send_and_verify_email_code(app, admin_user):
    _enable_smtp(app)
    with patch("app.services.two_factor.CHANNELS") as channels:
        channels.__getitem__.return_value.send.return_value = "mid-1"
        send_email_code(admin_user, purpose="login")
        user = db.session.get(User, admin_user.id)
        assert user.email_otp_hash
        assert user.email_otp_expires_at is not None
        # Recover the plaintext by monkeypatching hmac — instead, call send
        # again is blocked; extract code from the mock call args.
        body = channels.__getitem__.return_value.send.call_args.kwargs["body"]
        code = None
        for token in body.split():
            if token.isdigit() and len(token) == 6:
                code = token
                break
        assert code
        assert verify_email_code(user, code) is True
        user = db.session.get(User, admin_user.id)
        assert user.email_otp_hash is None


def test_email_code_single_use(app, admin_user):
    _enable_smtp(app)
    with patch("app.services.two_factor.CHANNELS") as channels:
        channels.__getitem__.return_value.send.return_value = "mid"
        send_email_code(admin_user, purpose="login")
        body = channels.__getitem__.return_value.send.call_args.kwargs["body"]
        code = next(t for t in body.split() if t.isdigit() and len(t) == 6)
        assert verify_email_code(admin_user, code) is True
        assert verify_email_code(admin_user, code) is False


def test_email_code_expiry(app, admin_user):
    _enable_smtp(app)
    with patch("app.services.two_factor.CHANNELS") as channels:
        channels.__getitem__.return_value.send.return_value = "mid"
        send_email_code(admin_user, purpose="login")
        body = channels.__getitem__.return_value.send.call_args.kwargs["body"]
        code = next(t for t in body.split() if t.isdigit() and len(t) == 6)
        admin_user.email_otp_expires_at = utcnow() - timedelta(minutes=1)
        db.session.commit()
        assert verify_email_code(admin_user, code) is False


def test_email_code_attempt_cap(app, admin_user):
    _enable_smtp(app)
    with patch("app.services.two_factor.CHANNELS") as channels:
        channels.__getitem__.return_value.send.return_value = "mid"
        send_email_code(admin_user, purpose="login")
        for _ in range(EMAIL_OTP_MAX_ATTEMPTS):
            assert verify_email_code(admin_user, "000000") is False
        admin_user = db.session.get(User, admin_user.id)
        assert admin_user.email_otp_hash is None


def test_email_code_resend_cooldown(app, admin_user):
    _enable_smtp(app)
    with patch("app.services.two_factor.CHANNELS") as channels:
        channels.__getitem__.return_value.send.return_value = "mid"
        send_email_code(admin_user, purpose="login")
        with pytest.raises(EmailOtpCooldown) as excinfo:
            send_email_code(admin_user, purpose="login")
        assert excinfo.value.retry_after_seconds > 0


def test_login_email_only_2fa_flow(client, app, admin_user):
    _enable_smtp(app)
    admin_user.email_otp_enabled = True
    db.session.commit()

    with patch("app.services.two_factor.CHANNELS") as channels:
        channels.__getitem__.return_value.send.return_value = "mid"
        resp = client.post(
            "/auth/login",
            data={"username": "admin", "password": "supersecret123"},
            follow_redirects=False,
        )
        assert resp.status_code == 302
        assert "/auth/2fa/verify" in resp.headers["Location"]
        body = channels.__getitem__.return_value.send.call_args.kwargs["body"]
        code = next(t for t in body.split() if t.isdigit() and len(t) == 6)

    resp = client.post(
        "/auth/2fa/verify",
        data={"token": code},
        follow_redirects=False,
    )
    assert resp.status_code == 302
    assert resp.headers["Location"].endswith("/")


def test_totp_user_can_use_email_fallback(client, app, admin_user):
    _enable_smtp(app)
    secret = pyotp.random_base32()
    admin_user.totp_secret = secret
    admin_user.totp_enabled = True
    db.session.commit()

    resp = client.post(
        "/auth/login",
        data={"username": "admin", "password": "supersecret123"},
        follow_redirects=False,
    )
    assert "/auth/2fa/verify" in resp.headers["Location"]

    with patch("app.services.two_factor.CHANNELS") as channels:
        channels.__getitem__.return_value.send.return_value = "mid"
        client.post("/auth/2fa/email/send")
        body = channels.__getitem__.return_value.send.call_args.kwargs["body"]
        code = next(t for t in body.split() if t.isdigit() and len(t) == 6)

    resp = client.post(
        "/auth/2fa/verify",
        data={"token": code},
        follow_redirects=False,
    )
    assert resp.status_code == 302
    assert resp.headers["Location"].endswith("/")


def test_totp_still_works_alongside_email(client, app, admin_user):
    secret = pyotp.random_base32()
    admin_user.totp_secret = secret
    admin_user.totp_enabled = True
    admin_user.email_otp_enabled = True
    db.session.commit()

    client.post(
        "/auth/login",
        data={"username": "admin", "password": "supersecret123"},
    )
    code = pyotp.TOTP(secret).now()
    resp = client.post("/auth/2fa/verify", data={"token": code}, follow_redirects=False)
    assert resp.status_code == 302
    assert resp.headers["Location"].endswith("/")


def test_setup_and_disable_email_2fa(client, app, admin_user, login):
    _enable_smtp(app)
    login(admin_user)

    with patch("app.services.two_factor.CHANNELS") as channels:
        channels.__getitem__.return_value.send.return_value = "mid"
        resp = client.get("/auth/2fa/email/setup", follow_redirects=True)
        assert resp.status_code == 200
        body = channels.__getitem__.return_value.send.call_args.kwargs["body"]
        code = next(t for t in body.split() if t.isdigit() and len(t) == 6)

    resp = client.post(
        "/auth/2fa/email/setup",
        data={"token": code},
        follow_redirects=True,
    )
    assert resp.status_code == 200
    user = db.session.get(User, admin_user.id)
    assert user.email_otp_enabled is True
    # Clear resend cooldown so disable can send immediately.
    user.email_otp_sent_at = None
    db.session.commit()

    with patch("app.services.two_factor.CHANNELS") as channels:
        channels.__getitem__.return_value.send.return_value = "mid"
        client.get("/auth/2fa/email/disable")
        body = channels.__getitem__.return_value.send.call_args.kwargs["body"]
        code = next(t for t in body.split() if t.isdigit() and len(t) == 6)

    resp = client.post(
        "/auth/2fa/email/disable",
        data={"token": code},
        follow_redirects=True,
    )
    assert resp.status_code == 200
    user = db.session.get(User, admin_user.id)
    assert user.email_otp_enabled is False
    assert user.trusted_device_version >= 1


def test_trusted_device_skips_2fa(client, app, admin_user):
    _enable_smtp(app)
    admin_user.email_otp_enabled = True
    db.session.commit()

    with patch("app.services.two_factor.CHANNELS") as channels:
        channels.__getitem__.return_value.send.return_value = "mid"
        client.post(
            "/auth/login",
            data={"username": "admin", "password": "supersecret123"},
        )
        body = channels.__getitem__.return_value.send.call_args.kwargs["body"]
        code = next(t for t in body.split() if t.isdigit() and len(t) == 6)

    resp = client.post(
        "/auth/2fa/verify",
        data={"token": code, "trust_device": "y"},
        follow_redirects=False,
    )
    assert resp.status_code == 302
    assert any("sds_trusted_device" in c for c in resp.headers.getlist("Set-Cookie"))

    client.post("/auth/logout")
    resp = client.post(
        "/auth/login",
        data={"username": "admin", "password": "supersecret123"},
        follow_redirects=False,
    )
    # Trusted device should skip 2FA and land on dashboard.
    assert resp.status_code == 302
    assert "/auth/2fa" not in resp.headers["Location"]


def test_trusted_device_revoked_on_password_change(client, app, admin_user, login):
    _enable_smtp(app)
    admin_user.email_otp_enabled = True
    db.session.commit()

    with patch("app.services.two_factor.CHANNELS") as channels:
        channels.__getitem__.return_value.send.return_value = "mid"
        client.post(
            "/auth/login",
            data={"username": "admin", "password": "supersecret123"},
        )
        body = channels.__getitem__.return_value.send.call_args.kwargs["body"]
        code = next(t for t in body.split() if t.isdigit() and len(t) == 6)

    client.post(
        "/auth/2fa/verify",
        data={"token": code, "trust_device": "y"},
    )

    login(admin_user)
    client.post(
        "/auth/account",
        data={
            "full_name": admin_user.full_name,
            "preferred_language": "en",
            "new_password": "brandnewpass99",
        },
    )
    user = db.session.get(User, admin_user.id)
    assert user.trusted_device_version >= 1

    client.post("/auth/logout")
    # Cookie still present but version mismatch → 2FA required again.
    resp = client.post(
        "/auth/login",
        data={"username": "admin", "password": "brandnewpass99"},
        follow_redirects=False,
    )
    assert "/auth/2fa/verify" in resp.headers["Location"]


def test_check_trusted_device_rejects_wrong_version(app, admin_user):
    from flask import make_response

    from app.services.two_factor import issue_trusted_device_cookie

    with app.test_request_context("/"):
        resp = make_response("ok")
        issue_trusted_device_cookie(resp, admin_user)
        cookie = None
        for header in resp.headers.getlist("Set-Cookie"):
            if header.startswith("sds_trusted_device="):
                cookie = header.split(";", 1)[0].split("=", 1)[1]
        assert cookie

    admin_user.bump_trusted_device_version()
    db.session.commit()

    with app.test_request_context("/", headers={"Cookie": f"sds_trusted_device={cookie}"}):
        assert check_trusted_device(admin_user) is False
