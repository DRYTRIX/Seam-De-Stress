from datetime import timedelta

from app.extensions import db
from app.models.mixins import utcnow
from app.models.user import User


def test_password_hash_roundtrip():
    user = User(username="jane", full_name="Jane Doe", role="staff")
    user.set_password("correct-horse-battery-staple")
    assert user.password_hash != "correct-horse-battery-staple"
    assert user.check_password("correct-horse-battery-staple") is True
    assert user.check_password("wrong-password") is False


def test_login_page_loads(client):
    resp = client.get("/auth/login")
    assert resp.status_code == 200


def test_login_success_redirects_to_dashboard(client, admin_user):
    resp = client.post(
        "/auth/login",
        data={"username": "admin", "password": "supersecret123"},
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert resp.request.path == "/"


def test_login_failure_shows_error(client, admin_user):
    resp = client.post(
        "/auth/login",
        data={"username": "admin", "password": "wrong-password"},
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert resp.request.path == "/auth/login"


def test_dashboard_requires_login(client):
    resp = client.get("/", follow_redirects=False)
    assert resp.status_code == 302
    assert "/auth/login" in resp.headers["Location"]


def test_logout_clears_session(client, admin_user):
    client.post(
        "/auth/login",
        data={"username": "admin", "password": "supersecret123"},
    )
    resp = client.post("/auth/logout", follow_redirects=False)
    assert resp.status_code == 302
    resp = client.get("/", follow_redirects=False)
    assert resp.status_code == 302


def test_healthz_ok(client):
    resp = client.get("/healthz")
    assert resp.status_code == 200
    assert resp.get_json()["status"] == "ok"


def test_forgot_password_unknown_email_still_shows_generic_success(client):
    # No Accept-Language header -> BABEL_DEFAULT_LOCALE ("nl"), so ask for
    # English explicitly to assert on stable text (see tests/test_i18n.py).
    resp = client.post(
        "/auth/forgot-password",
        data={"email": "nobody@example.com"},
        headers={"Accept-Language": "en"},
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert b"has an account, a reset link has been sent" in resp.data


def test_forgot_password_known_email_sets_reset_token(client, admin_user):
    resp = client.post("/auth/forgot-password", data={"email": admin_user.email}, follow_redirects=True)
    assert resp.status_code == 200
    refreshed = db.session.get(User, admin_user.id)
    assert refreshed.reset_token is not None
    assert refreshed.reset_token_expires_at is not None


def test_reset_password_with_valid_token_succeeds(client, admin_user):
    admin_user.reset_token = "valid-token-123"
    admin_user.reset_token_expires_at = utcnow() + timedelta(hours=1)
    db.session.commit()

    resp = client.post(
        "/auth/reset-password/valid-token-123",
        data={"password": "brandnewpass1", "confirm_password": "brandnewpass1"},
        follow_redirects=True,
    )
    assert resp.status_code == 200
    refreshed = db.session.get(User, admin_user.id)
    assert refreshed.check_password("brandnewpass1")
    assert refreshed.reset_token is None


def test_reset_password_with_expired_token_is_rejected(client, admin_user):
    admin_user.reset_token = "expired-token-123"
    admin_user.reset_token_expires_at = utcnow() - timedelta(hours=1)
    db.session.commit()

    resp = client.get("/auth/reset-password/expired-token-123", follow_redirects=True)
    assert resp.status_code == 200
    assert resp.request.path == "/auth/forgot-password"


def test_reset_password_with_unknown_token_is_rejected(client):
    resp = client.get("/auth/reset-password/does-not-exist", follow_redirects=True)
    assert resp.status_code == 200
    assert resp.request.path == "/auth/forgot-password"
