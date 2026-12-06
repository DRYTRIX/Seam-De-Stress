"""Email OTP 2FA and trusted-device cookies."""

from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import timedelta

from flask import current_app, request
from flask_babel import force_locale
from flask_babel import gettext as _
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from app.extensions import db
from app.models.mixins import utcnow
from app.services.notifications import CHANNELS, NotificationError

EMAIL_OTP_LENGTH = 6
EMAIL_OTP_VALID_FOR = timedelta(minutes=10)
EMAIL_OTP_MAX_ATTEMPTS = 5
EMAIL_OTP_RESEND_COOLDOWN = timedelta(seconds=60)
TRUSTED_DEVICE_MAX_AGE = 30 * 24 * 60 * 60  # 30 days in seconds
TRUSTED_DEVICE_COOKIE = "sds_trusted_device"


class EmailOtpError(Exception):
    """Raised when an email OTP cannot be sent or verified."""


class EmailOtpCooldown(EmailOtpError):
    def __init__(self, retry_after_seconds: int):
        self.retry_after_seconds = retry_after_seconds
        super().__init__(f"Resend cooldown: {retry_after_seconds}s")


def email_2fa_available() -> bool:
    """True when an email backend is configured enough to send a code."""
    cfg = current_app.config
    backend = (cfg.get("EMAIL_BACKEND") or "smtp").strip().lower()
    if backend == "resend":
        return bool(cfg.get("RESEND_API_KEY"))
    return bool(cfg.get("SMTP_HOST"))


def _hash_code(code: str) -> str:
    secret = current_app.config["SECRET_KEY"].encode("utf-8")
    return hmac.new(secret, code.encode("utf-8"), hashlib.sha256).hexdigest()


def _clear_email_otp(user) -> None:
    user.email_otp_hash = None
    user.email_otp_expires_at = None
    user.email_otp_attempts = 0


def send_email_code(user, purpose: str = "login") -> None:
    """Generate a 6-digit code, store its hash, and email it to the user.

    ``purpose`` is ``login``, ``setup``, or ``disable`` — only affects the
    email copy, not storage.
    """
    if not email_2fa_available():
        raise EmailOtpError("Email is not configured.")
    if not user.email:
        raise EmailOtpError("User has no email address.")

    now = utcnow()
    if user.email_otp_sent_at is not None:
        sent_at = user.email_otp_sent_at
        if sent_at.tzinfo is not None:
            sent_at = sent_at.replace(tzinfo=None)
        now_naive = now.replace(tzinfo=None)
        elapsed = (now_naive - sent_at).total_seconds()
        remaining = EMAIL_OTP_RESEND_COOLDOWN.total_seconds() - elapsed
        if remaining > 0:
            raise EmailOtpCooldown(int(remaining) + 1)

    code = f"{secrets.randbelow(10**EMAIL_OTP_LENGTH):0{EMAIL_OTP_LENGTH}d}"
    user.email_otp_hash = _hash_code(code)
    user.email_otp_expires_at = now + EMAIL_OTP_VALID_FOR
    user.email_otp_attempts = 0
    user.email_otp_sent_at = now
    db.session.commit()

    app_name = current_app.config["APP_NAME"]
    lang = user.preferred_language or current_app.config.get("BABEL_DEFAULT_LOCALE", "en")
    with force_locale(lang):
        if purpose == "setup":
            subject = _("Confirm email two-factor authentication — %(app)s", app=app_name)
            body = _(
                "Hi %(name)s,\n\n"
                "Your confirmation code is: %(code)s\n\n"
                "It expires in 10 minutes. If you did not request this, you can ignore this email.",
                name=user.full_name,
                code=code,
            )
        elif purpose == "disable":
            subject = _("Disable email two-factor authentication — %(app)s", app=app_name)
            body = _(
                "Hi %(name)s,\n\n"
                "Your code to disable email two-factor authentication is: %(code)s\n\n"
                "It expires in 10 minutes. If you did not request this, keep email 2FA enabled.",
                name=user.full_name,
                code=code,
            )
        else:
            subject = _("Your sign-in code — %(app)s", app=app_name)
            body = _(
                "Hi %(name)s,\n\n"
                "Your sign-in code is: %(code)s\n\n"
                "It expires in 10 minutes. If you did not try to sign in, change your password.",
                name=user.full_name,
                code=code,
            )

    try:
        CHANNELS["email"].send(to=user.email, subject=subject, body=body)
    except NotificationError as exc:
        raise EmailOtpError(str(exc)) from exc


def verify_email_code(user, code: str) -> bool:
    """Return True and clear the stored code when ``code`` is valid."""
    if not user.email_otp_hash or not user.email_otp_expires_at:
        return False

    expires_at = user.email_otp_expires_at
    if expires_at.tzinfo is not None:
        expires_at = expires_at.replace(tzinfo=None)
    now = utcnow().replace(tzinfo=None)
    if expires_at < now:
        _clear_email_otp(user)
        db.session.commit()
        return False

    if (user.email_otp_attempts or 0) >= EMAIL_OTP_MAX_ATTEMPTS:
        _clear_email_otp(user)
        db.session.commit()
        return False

    candidate = (code or "").strip()
    expected = user.email_otp_hash
    actual = _hash_code(candidate)
    if not hmac.compare_digest(expected, actual):
        user.email_otp_attempts = (user.email_otp_attempts or 0) + 1
        if user.email_otp_attempts >= EMAIL_OTP_MAX_ATTEMPTS:
            _clear_email_otp(user)
        db.session.commit()
        return False

    _clear_email_otp(user)
    db.session.commit()
    return True


def _trusted_serializer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(
        current_app.config["SECRET_KEY"],
        salt="sds-trusted-device",
    )


def trusted_device_cookie_path() -> str:
    root = (request.script_root or "").rstrip("/")
    return root + "/" if root else "/"


def issue_trusted_device_cookie(response, user) -> None:
    token = _trusted_serializer().dumps(
        {"uid": user.id, "v": user.trusted_device_version or 0}
    )
    response.set_cookie(
        TRUSTED_DEVICE_COOKIE,
        token,
        max_age=TRUSTED_DEVICE_MAX_AGE,
        httponly=True,
        secure=bool(current_app.config.get("SESSION_COOKIE_SECURE")),
        samesite="Lax",
        path=trusted_device_cookie_path(),
    )


def clear_trusted_device_cookie(response) -> None:
    response.delete_cookie(TRUSTED_DEVICE_COOKIE, path=trusted_device_cookie_path())


def check_trusted_device(user) -> bool:
    token = request.cookies.get(TRUSTED_DEVICE_COOKIE)
    if not token:
        return False
    try:
        data = _trusted_serializer().loads(token, max_age=TRUSTED_DEVICE_MAX_AGE)
    except (BadSignature, SignatureExpired):
        return False
    if not isinstance(data, dict):
        return False
    if data.get("uid") != user.id:
        return False
    if data.get("v") != (user.trusted_device_version or 0):
        return False
    return True
