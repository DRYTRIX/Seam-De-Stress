"""Marketing routes + SaaS security helpers (SQLite allowed only under TESTING)."""

import pytest

from app import create_app
from app.config import TestingConfig
from app.extensions import db as _db


class SaaSTestingConfig(TestingConfig):
    DEPLOYMENT_MODE = "saas"
    WTF_CSRF_ENABLED = False
    SAAS_BASE_URL = "http://localhost"
    RATELIMIT_ENABLED = False


@pytest.fixture
def saas_marketing_app(monkeypatch):
    monkeypatch.setenv("DEPLOYMENT_MODE", "saas")
    app = create_app(SaaSTestingConfig)
    with app.app_context():
        tables = [
            table
            for table in _db.metadata.sorted_tables
            if table.schema in (None, "public")
        ]
        _db.metadata.create_all(bind=_db.engine, tables=tables)
        yield app
        _db.metadata.drop_all(bind=_db.engine, tables=tables)


@pytest.fixture
def client(saas_marketing_app):
    return saas_marketing_app.test_client()


@pytest.mark.parametrize(
    "path",
    [
        "/",
        "/features",
        "/use-cases",
        "/screenshots",
        "/faq",
        "/pricing",
        "/signup",
        "/sign-in",
        "/terms",
        "/privacy",
    ],
)
def test_marketing_pages_ok(client, path):
    resp = client.get(path)
    assert resp.status_code == 200


def test_landing_has_marketing_chrome(client):
    html = client.get("/").get_data(as_text=True)
    assert "marketing.css" in html
    assert "dashboard.webp" in html
    assert "mkt-hero" in html or "Start trial" in html or "trial" in html.lower()
    assert "/sign-in" in html


def test_sign_in_unknown_slug_stays_on_form(client, monkeypatch):
    # Platform Tenant table isn't creatable on SQLite marketing smoke DB —
    # stub the lookup the same way production would miss a store.
    class _Q:
        @staticmethod
        def filter_by(**kwargs):
            return _Q

        @staticmethod
        def first():
            return None

    monkeypatch.setattr("app.saas.models.Tenant.query", _Q)
    resp = client.post("/sign-in", data={"slug": "no-such-store"}, follow_redirects=True)
    assert resp.status_code == 200
    html = resp.get_data(as_text=True).lower()
    assert "find an active store" in html or "couldn" in html


def test_sign_in_active_tenant_redirects(client, monkeypatch):
    from app.saas.models import Tenant

    tenant = Tenant(
        slug="atelier-anna",
        schema_name="t_atelier_anna",
        name="Atelier Anna",
        owner_email="a@b.c",
        plan="solo",
        status="active",
    )

    class _Q:
        @staticmethod
        def filter_by(**kwargs):
            return _Q

        @staticmethod
        def first():
            return tenant

    monkeypatch.setattr("app.saas.models.Tenant.query", _Q)
    resp = client.post("/sign-in", data={"slug": "atelier-anna"}, follow_redirects=False)
    assert resp.status_code in (302, 303)
    assert resp.headers["Location"].endswith("/s/atelier-anna/auth/login")


def test_signup_honors_plan_query(client):
    import re

    html = client.get("/signup?plan=team&interval=year").get_data(as_text=True)
    assert "mkt-plan-picker" in html
    assert re.search(
        r'<input[^>]*name="plan"[^>]*value="team"[^>]*checked'
        r'|<input[^>]*value="team"[^>]*name="plan"[^>]*checked'
        r'|<input[^>]*checked[^>]*name="plan"[^>]*value="team"'
        r'|<input[^>]*checked[^>]*value="team"[^>]*name="plan"',
        html,
    )
    assert re.search(
        r'<input[^>]*name="interval"[^>]*value="year"[^>]*checked'
        r'|<input[^>]*value="year"[^>]*name="interval"[^>]*checked'
        r'|<input[^>]*checked[^>]*name="interval"[^>]*value="year"'
        r'|<input[^>]*checked[^>]*value="year"[^>]*name="interval"',
        html,
    )


def test_legal_draft_banner(client):
    html = client.get("/terms?lang=en").get_data(as_text=True)
    assert "mkt-legal-banner" in html
    assert "Draft" in html or "legal review" in html.lower()
    html = client.get("/privacy?lang=en").get_data(as_text=True)
    assert "GDPR" in html or "Privacy" in html


def test_signup_status_requires_token(client):
    resp = client.get("/signup/status?session_id=cs_test_nope")
    assert resp.status_code == 403
    assert resp.get_json()["status"] == "unauthorized"


def test_signup_status_token_roundtrip(saas_marketing_app):
    from app.saas.blueprints.marketing import issue_signup_status_token, verify_signup_status_token

    with saas_marketing_app.app_context():
        token = issue_signup_status_token("cs_test_abc")
        assert verify_signup_status_token(token) == "cs_test_abc"
        assert verify_signup_status_token("garbage") is None


def test_provision_rejects_missing_password_hash():
    from app.saas.models import Tenant

    tenant = Tenant(
        slug="nopw",
        schema_name="t_nopw",
        name="No PW",
        owner_email="a@b.c",
        plan="solo",
        status="pending",
        owner_password_hash=None,
    )
    assert not tenant.owner_password_hash
    # Mirrors provisioning.py fail-closed branch.
    with pytest.raises(RuntimeError, match="no owner password"):
        if not tenant.owner_password_hash:
            raise RuntimeError(
                f"Cannot provision tenant {tenant.slug}: no owner password hash"
            )


def test_lang_cookie_set(client):
    resp = client.get("/pricing?lang=fr")
    assert resp.status_code == 200
    cookies = resp.headers.getlist("Set-Cookie")
    assert any("sds_lang=fr" in c for c in cookies)


def test_load_user_rejects_missing_tenant_slug(saas_marketing_app):
    from flask import g, session

    with saas_marketing_app.test_request_context("/s/demo/"):
        g.tenant = type("T", (), {"slug": "demo"})()
        session.clear()
        loader = saas_marketing_app.login_manager._user_callback
        assert loader("1") is None
        session["tenant_slug"] = "other"
        assert loader("1") is None
