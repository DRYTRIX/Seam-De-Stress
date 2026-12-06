"""Google OAuth helpers (SaaS only). Uses Authlib's requests client so the
central callback does not depend on a tenant-scoped Flask session."""

from __future__ import annotations

import re
import secrets

from authlib.integrations.requests_client import OAuth2Session
from authlib.jose import JsonWebKey, jwt
from flask import current_app
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from app.constants import ROLE_STAFF
from app.extensions import db
from app.models.user import User, UserInvite
from app.utils.capabilities import google_login_configured

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_JWKS_URL = "https://www.googleapis.com/oauth2/v3/certs"
GOOGLE_ISSUERS = ("https://accounts.google.com", "accounts.google.com")

STATE_MAX_AGE = 600  # 10 minutes
HANDOFF_MAX_AGE = 60  # 60 seconds


def google_callback_uri() -> str:
    base = (current_app.config.get("SAAS_BASE_URL") or "").rstrip("/")
    return f"{base}/auth/google/callback"


def _state_serializer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(
        current_app.config["SECRET_KEY"],
        salt="sds-google-oauth-state",
    )


def _handoff_serializer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(
        current_app.config["SECRET_KEY"],
        salt="sds-google-oauth-handoff",
    )


def issue_oauth_state(*, slug: str, nonce: str) -> str:
    return _state_serializer().dumps({"slug": slug, "nonce": nonce})


def verify_oauth_state(state: str) -> dict | None:
    if not state:
        return None
    try:
        data = _state_serializer().loads(state, max_age=STATE_MAX_AGE)
    except (BadSignature, SignatureExpired):
        return None
    if not isinstance(data, dict):
        return None
    slug = data.get("slug")
    nonce = data.get("nonce")
    if not isinstance(slug, str) or not slug or not isinstance(nonce, str) or not nonce:
        return None
    return {"slug": slug, "nonce": nonce}


def issue_handoff_token(*, slug: str, nonce: str, profile: dict) -> str:
    return _handoff_serializer().dumps(
        {
            "slug": slug,
            "nonce": nonce,
            "sub": profile["sub"],
            "email": profile["email"],
            "email_verified": bool(profile.get("email_verified")),
            "name": profile.get("name") or "",
        }
    )


def verify_handoff_token(token: str) -> dict | None:
    if not token:
        return None
    try:
        data = _handoff_serializer().loads(token, max_age=HANDOFF_MAX_AGE)
    except (BadSignature, SignatureExpired):
        return None
    if not isinstance(data, dict):
        return None
    for key in ("slug", "nonce", "sub", "email"):
        if not isinstance(data.get(key), str) or not data.get(key):
            return None
    return data


def build_authorize_url(state: str) -> str:
    if not google_login_configured():
        raise RuntimeError("Google login is not configured.")
    client = OAuth2Session(
        current_app.config["GOOGLE_CLIENT_ID"],
        current_app.config["GOOGLE_CLIENT_SECRET"],
        scope="openid email profile",
        redirect_uri=google_callback_uri(),
    )
    uri, _ = client.create_authorization_url(
        GOOGLE_AUTH_URL,
        state=state,
        access_type="online",
        prompt="select_account",
    )
    return uri


def _fetch_google_jwks() -> dict:
    import requests

    response = requests.get(GOOGLE_JWKS_URL, timeout=10)
    response.raise_for_status()
    return response.json()


def exchange_code_for_profile(code: str) -> dict:
    """Exchange an authorization code for a verified Google profile dict.

    Returns ``{"sub", "email", "email_verified", "name"}``.
    Raises ``ValueError`` when the token exchange or id_token check fails.
    """
    if not google_login_configured():
        raise ValueError("Google login is not configured.")
    if not code:
        raise ValueError("Missing authorization code.")

    client = OAuth2Session(
        current_app.config["GOOGLE_CLIENT_ID"],
        current_app.config["GOOGLE_CLIENT_SECRET"],
        redirect_uri=google_callback_uri(),
    )
    try:
        token = client.fetch_token(
            GOOGLE_TOKEN_URL,
            code=code,
            grant_type="authorization_code",
        )
    except Exception as exc:
        raise ValueError(f"Token exchange failed: {exc}") from exc

    id_token = token.get("id_token")
    if not id_token:
        raise ValueError("Google response did not include an id_token.")

    try:
        jwks = JsonWebKey.import_key_set(_fetch_google_jwks())
        claims = jwt.decode(
            id_token,
            jwks,
            claims_options={
                "iss": {"essential": True, "values": list(GOOGLE_ISSUERS)},
                "aud": {
                    "essential": True,
                    "value": current_app.config["GOOGLE_CLIENT_ID"],
                },
            },
        )
        claims.validate()
    except Exception as exc:
        raise ValueError(f"Invalid id_token: {exc}") from exc

    email = (claims.get("email") or "").strip().lower()
    sub = claims.get("sub")
    if not email or not sub:
        raise ValueError("Google id_token missing email or sub.")

    return {
        "sub": str(sub),
        "email": email,
        "email_verified": bool(claims.get("email_verified")),
        "name": (claims.get("name") or "").strip(),
    }


def _unique_username_from_email(email: str) -> str:
    local = email.split("@", 1)[0].lower()
    base = re.sub(r"[^a-z0-9._-]", "", local)[:50] or "user"
    username = base
    n = 2
    while User.query.filter_by(username=username).first() is not None:
        suffix = str(n)
        username = f"{base[: 64 - len(suffix)]}{suffix}"
        n += 1
    return username


def resolve_google_user(*, sub: str, email: str, name: str):
    """Return (user, created) for a verified Google identity, or raise.

    Raises ``PermissionError`` with a short English reason when the login
    should be refused (caller flashes a translated message).
    """
    from app.models.settings import Settings
    from app.saas.limits import LimitExceeded, assert_user_slot_available

    settings = Settings.get_solo()
    if not settings.google_login_enabled:
        raise PermissionError("google_disabled")

    email = email.strip().lower()
    user = User.query.filter_by(google_sub=sub).first()
    if user is None:
        user = User.query.filter_by(email=email).first()

    if user is not None:
        if not user.is_active:
            raise PermissionError("inactive")
        if user.google_sub and user.google_sub != sub:
            raise PermissionError("google_mismatch")
        if user.google_sub is None:
            user.google_sub = sub
            db.session.commit()
        return user, False

    invite = UserInvite.query.filter_by(email=email, accepted_at=None).first()
    if invite is None:
        raise PermissionError("no_invite")

    try:
        assert_user_slot_available()
    except LimitExceeded as exc:
        raise PermissionError("seat_limit") from exc

    full_name = (name or "").strip() or email.split("@", 1)[0]
    user = User(
        username=_unique_username_from_email(email),
        email=email,
        full_name=full_name[:128],
        role=ROLE_STAFF,
        preferred_language="nl",
        google_sub=sub,
    )
    user.set_password(secrets.token_urlsafe(32))
    db.session.add(user)
    db.session.flush()
    invite.mark_accepted(user)
    db.session.commit()
    return user, True
