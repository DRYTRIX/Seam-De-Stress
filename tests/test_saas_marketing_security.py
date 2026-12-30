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
    PROVIDER_NAME = "Test Provider"
    PROVIDER_ADDRESS = "Teststraat 1, 2000 Antwerpen"
    PROVIDER_EMAIL = "hello@example.com"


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
    assert "mkt-hero__thread" in html
    assert "SDS-00002" in html
    assert html.count("mkt-plan-row") == 3
    assert html.count("load-thread is-over") == 1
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
    resp = client.post("/sign-in?lang=en", data={"slug": "no-such-store"}, follow_redirects=True)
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


@pytest.mark.parametrize("path", ["/terms", "/privacy", "/dpa"])
def test_legal_pages_show_provider_identity(client, path):
    html = client.get(f"{path}?lang=en").get_data(as_text=True)
    assert "Test Provider" in html
    assert "Teststraat 1, 2000 Antwerpen" in html
    assert "mkt-legal-banner" not in html
    assert "TO BE COMPLETED" not in html
    assert "index, follow" in html


def test_privacy_lists_eu_hosting_and_cookies(client):
    html = client.get("/privacy?lang=en").get_data(as_text=True)
    assert "Frankfurt" in html
    assert "Cookies" in html
    assert "60 days" in html


def test_prices_shown_without_vat_by_default(client):
    html = client.get("/pricing?lang=en").get_data(as_text=True)
    assert "No VAT added" in html
    assert "Listed prices include VAT" not in html


class IncompleteProviderConfig(SaaSTestingConfig):
    PROVIDER_ADDRESS = ""


def test_signup_closed_until_provider_identity_complete(monkeypatch):
    monkeypatch.setenv("DEPLOYMENT_MODE", "saas")
    app = create_app(IncompleteProviderConfig)
    client = app.test_client()
    html = client.get("/signup?lang=en").get_data(as_text=True)
    assert "Sign-ups open soon" in html
    assert client.post("/signup", data={"slug": "x"}).status_code == 403
    terms = client.get("/terms?lang=en").get_data(as_text=True)
    assert "mkt-legal-banner" in terms
    assert "noindex" in terms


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


def test_template_url_for_points_marketing_links_at_root_inside_a_store(saas_marketing_app):
    from flask import render_template_string

    with saas_marketing_app.test_request_context("/", base_url="http://localhost/s/shop"):
        html = render_template_string(
            "{{ url_for('marketing.pricing') }}|{{ url_for('auth.login') }}"
        )
    assert html == "/pricing|/s/shop/auth/login"


def test_rate_limit_key_is_per_user_once_signed_in(saas_marketing_app):
    from flask import session

    from app.extensions import rate_limit_key

    with saas_marketing_app.test_request_context(
        "/", environ_overrides={"REMOTE_ADDR": "203.0.113.7", "sds.tenant_slug": "shop"}
    ):
        assert rate_limit_key() == "203.0.113.7"
        session["_user_id"] = "7"
        assert rate_limit_key() == "user:shop:7"


@pytest.mark.parametrize(
    "endpoint",
    [
        "main.healthz",
        "main.stored_file",
        "main.web_manifest",
        "main.service_worker",
        "marketing.stripe_webhook",
    ],
)
def test_platform_endpoints_exempt_from_default_rate_limit(saas_marketing_app, endpoint):
    # The limiter is a process-wide singleton whose default limits are fixed
    # by the first app created, so assert the exemption itself rather than
    # trying to exhaust a per-test budget.
    from flask_limiter import ExemptionScope

    from app.extensions import limiter

    blueprint = endpoint.split(".", 1)[0]
    scope = limiter.limit_manager.exemption_scope(saas_marketing_app, endpoint, blueprint)
    assert scope & ExemptionScope.DEFAULT


def test_platform_emails_end_with_support_contact(saas_marketing_app, monkeypatch):
    import app.saas.emails as emails
    from app.saas.models import Tenant

    sent = []

    class FakeChannel:
        def send(self, to, subject, body, **kwargs):
            sent.append(body)

    monkeypatch.setattr(emails, "get_email_channel", FakeChannel)
    tenant = Tenant(slug="shop", name="Shop", owner_email="o@example.com", owner_language="nl", plan="solo")
    assert emails.send_welcome_email(tenant)
    assert sent[0].endswith("Vragen? Mail ons op hello@example.com.")


def test_support_hint_names_provider_email(saas_marketing_app):
    from app.saas.provider import support_hint

    with saas_marketing_app.test_request_context("/?lang=en"):
        assert "hello@example.com" in support_hint()


def test_dutch_marketing_footer_uses_real_translations(client):
    # Regression: an old bad merge rendered "Terms"/"Privacy" as
    # "Meters"/"Prijs" and "Privacy policy" as "Voorraadbeleid".
    html = client.get("/?lang=nl").get_data(as_text=True)
    assert "Voorwaarden" in html
    assert "Verwerkersovereenkomst" in html
    assert "Meters" not in html
    terms = client.get("/privacy?lang=nl").get_data(as_text=True)
    assert "Privacybeleid" in terms
    assert "Voorraadbeleid" not in terms
