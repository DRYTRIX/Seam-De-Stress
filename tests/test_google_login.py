"""Google sign-in: state/handoff tokens, user resolution, route glue."""

from unittest.mock import patch

import pytest
from flask import g, session

from app import create_app
from app.config import TestingConfig
from app.extensions import db as _db
from app.models.settings import Settings
from app.models.user import User, UserInvite
from app.services.google_auth import (
    issue_handoff_token,
    issue_oauth_state,
    resolve_google_user,
    verify_handoff_token,
    verify_oauth_state,
)


class GoogleSaaSTestingConfig(TestingConfig):
    DEPLOYMENT_MODE = "saas"
    WTF_CSRF_ENABLED = False
    SAAS_BASE_URL = "http://localhost"
    RATELIMIT_ENABLED = False
    GOOGLE_CLIENT_ID = "test-google-client-id"
    GOOGLE_CLIENT_SECRET = "test-google-client-secret"
    EMAIL_BACKEND = "resend"
    RESEND_API_KEY = "re_test"
    RESEND_FROM_ADDRESS = "test@example.com"


@pytest.fixture()
def google_app(monkeypatch):
    monkeypatch.setenv("DEPLOYMENT_MODE", "saas")
    monkeypatch.setenv("ALLOW_MEMORY_RATELIMIT", "1")
    app = create_app(GoogleSaaSTestingConfig)
    with app.app_context():
        tables = [
            table
            for table in _db.metadata.sorted_tables
            if table.schema in (None, "public")
        ]
        _db.metadata.create_all(bind=_db.engine, tables=tables)
        yield app
        _db.metadata.drop_all(bind=_db.engine, tables=tables)


@pytest.fixture()
def google_client(google_app):
    return google_app.test_client()


@pytest.fixture()
def shop_admin(google_app):
    user = User(
        username="admin",
        email="admin@shop.example",
        full_name="Shop Owner",
        role="admin",
        preferred_language="en",
    )
    user.set_password("supersecret123")
    _db.session.add(user)
    settings = Settings.get_solo()
    settings.google_login_enabled = True
    _db.session.commit()
    return user


def test_oauth_state_roundtrip(google_app):
    state = issue_oauth_state(slug="atelier", nonce="abc123")
    data = verify_oauth_state(state)
    assert data == {"slug": "atelier", "nonce": "abc123"}
    assert verify_oauth_state("tampered") is None


def test_handoff_token_roundtrip_and_tamper(google_app):
    token = issue_handoff_token(
        slug="atelier",
        nonce="n1",
        profile={
            "sub": "google-sub-1",
            "email": "person@example.com",
            "email_verified": True,
            "name": "Person",
        },
    )
    data = verify_handoff_token(token)
    assert data["slug"] == "atelier"
    assert data["sub"] == "google-sub-1"
    assert data["email"] == "person@example.com"
    assert data["email_verified"] is True
    assert verify_handoff_token("not-a-token") is None
    assert verify_handoff_token(token + "x") is None


def test_resolve_links_existing_user_by_email(google_app, shop_admin):
    user, created = resolve_google_user(
        sub="g-sub-admin",
        email="admin@shop.example",
        name="Shop Owner",
    )
    assert created is False
    assert user.id == shop_admin.id
    assert user.google_sub == "g-sub-admin"


def test_resolve_creates_from_invite(google_app, shop_admin):
    invite = UserInvite(email="newhire@shop.example", invited_by_id=shop_admin.id)
    _db.session.add(invite)
    _db.session.commit()

    user, created = resolve_google_user(
        sub="g-sub-new",
        email="newhire@shop.example",
        name="New Hire",
    )
    assert created is True
    assert user.email == "newhire@shop.example"
    assert user.role == "staff"
    assert user.google_sub == "g-sub-new"
    invite = UserInvite.query.filter_by(email="newhire@shop.example").one()
    assert invite.accepted_at is not None
    assert invite.accepted_user_id == user.id


def test_resolve_refuses_without_invite(google_app, shop_admin):
    with pytest.raises(PermissionError) as exc:
        resolve_google_user(
            sub="g-sub-x",
            email="stranger@example.com",
            name="Stranger",
        )
    assert str(exc.value) == "no_invite"


def test_resolve_refuses_when_google_disabled(google_app, shop_admin):
    settings = Settings.get_solo()
    settings.google_login_enabled = False
    _db.session.commit()
    with pytest.raises(PermissionError) as exc:
        resolve_google_user(
            sub="g-sub-admin",
            email="admin@shop.example",
            name="Shop Owner",
        )
    assert str(exc.value) == "google_disabled"


def test_resolve_refuses_inactive(google_app, shop_admin):
    shop_admin.is_active_flag = False
    _db.session.commit()
    with pytest.raises(PermissionError) as exc:
        resolve_google_user(
            sub="g-sub-admin",
            email="admin@shop.example",
            name="Shop Owner",
        )
    assert str(exc.value) == "inactive"


def test_resolve_refuses_when_seat_full(google_app, shop_admin):
    invite = UserInvite(email="newhire@shop.example", invited_by_id=shop_admin.id)
    _db.session.add(invite)
    _db.session.commit()

    from app.saas.limits import LimitExceeded

    with patch(
        "app.saas.limits.assert_user_slot_available",
        side_effect=LimitExceeded("users"),
    ):
        with pytest.raises(PermissionError) as exc:
            resolve_google_user(
                sub="g-sub-new",
                email="newhire@shop.example",
                name="New Hire",
            )
    assert str(exc.value) == "seat_limit"


def test_central_callback_issues_handoff(google_client, google_app):
    state = issue_oauth_state(slug="atelier", nonce="nonce-1")
    profile = {
        "sub": "g-sub-1",
        "email": "person@example.com",
        "email_verified": True,
        "name": "Person",
    }
    with patch(
        "app.blueprints.google_auth.routes.exchange_code_for_profile",
        return_value=profile,
    ):
        resp = google_client.get(
            f"/auth/google/callback?code=abc&state={state}",
            follow_redirects=False,
        )
    assert resp.status_code == 302
    loc = resp.headers["Location"]
    assert loc.startswith("/s/atelier/auth/google/complete?t=")
    token = loc.split("t=", 1)[1]
    data = verify_handoff_token(token)
    assert data["email"] == "person@example.com"
    assert data["nonce"] == "nonce-1"


def test_central_callback_rejects_unverified_email(google_client, google_app):
    state = issue_oauth_state(slug="atelier", nonce="nonce-1")
    with patch(
        "app.blueprints.google_auth.routes.exchange_code_for_profile",
        return_value={
            "sub": "g",
            "email": "x@example.com",
            "email_verified": False,
            "name": "X",
        },
    ):
        resp = google_client.get(
            f"/auth/google/callback?code=abc&state={state}",
            follow_redirects=False,
        )
    assert resp.status_code == 302
    assert "/auth/login" in resp.headers["Location"]
    assert "complete" not in resp.headers["Location"]


def test_complete_logs_in_and_skips_2fa(google_app, shop_admin):
    shop_admin.email_otp_enabled = True
    shop_admin.totp_enabled = True
    _db.session.commit()

    class FakeTenant:
        slug = "atelier"
        name = "Atelier"
        status = "active"
        is_locked = False
        trial_ends_at = None

    handoff = issue_handoff_token(
        slug="atelier",
        nonce="n-complete",
        profile={
            "sub": "g-sub-admin",
            "email": "admin@shop.example",
            "email_verified": True,
            "name": "Shop Owner",
        },
    )

    with google_app.test_request_context(
        f"/s/atelier/auth/google/complete?t={handoff}"
    ):
        g.tenant = FakeTenant()
        session["google_oauth_nonce"] = "n-complete"
        from app.blueprints.google_auth.routes import complete

        resp = complete()
        assert resp.status_code == 302
        assert session.get("2fa_verified") is True
        assert session.get("tenant_slug") == "atelier"

    user = _db.session.get(User, shop_admin.id)
    assert user.google_sub == "g-sub-admin"
    assert user.last_login_at is not None


def test_complete_rejects_bad_nonce(google_app, shop_admin):
    class FakeTenant:
        slug = "atelier"
        name = "Atelier"
        status = "active"
        is_locked = False
        trial_ends_at = None

    handoff = issue_handoff_token(
        slug="atelier",
        nonce="expected",
        profile={
            "sub": "g-sub-admin",
            "email": "admin@shop.example",
            "email_verified": True,
            "name": "Shop Owner",
        },
    )
    with google_app.test_request_context(
        f"/s/atelier/auth/google/complete?t={handoff}"
    ):
        g.tenant = FakeTenant()
        session["google_oauth_nonce"] = "wrong-nonce"
        from app.blueprints.google_auth.routes import complete

        resp = complete()
        assert resp.status_code == 302
        assert "login" in resp.headers["Location"]


def test_login_shows_google_button_when_enabled(google_app, shop_admin):
    class FakeTenant:
        slug = "atelier"
        name = "Atelier"
        status = "active"
        is_locked = False
        trial_ends_at = None

    @google_app.before_request
    def _inject_tenant():
        g.tenant = FakeTenant()

    client = google_app.test_client()
    resp = client.get("/auth/login", headers={"Accept-Language": "en"})
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert "/auth/google/start" in html
    assert "bi-google" in html
