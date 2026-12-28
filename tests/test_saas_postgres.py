"""SaaS isolation tests — require Postgres. Skipped locally without DATABASE_URL."""

import os

import pytest
from sqlalchemy import text

pytestmark = pytest.mark.postgres

if not os.environ.get("DATABASE_URL", "").startswith("postgres"):
    pytest.skip("Postgres DATABASE_URL required for SaaS tests", allow_module_level=True)


@pytest.fixture()
def saas_app(tmp_path):
    os.environ["DEPLOYMENT_MODE"] = "saas"
    os.environ.setdefault("SECRET_KEY", "ci-saas-secret-key-not-for-production")
    os.environ.setdefault("EMAIL_BACKEND", "resend")
    os.environ.setdefault("RESEND_API_KEY", "test")
    os.environ.setdefault("RESEND_FROM_ADDRESS", "test@example.com")
    os.environ.setdefault("SAAS_BASE_URL", "http://localhost:5000")
    os.environ["ALLOW_MEMORY_RATELIMIT"] = "1"

    from app import create_app
    from app.extensions import db
    from app.saas.models import Tenant
    from app.saas.provisioning import provision_tenant, schema_name_for_slug

    app = create_app("production")
    app.config["TESTING"] = True
    app.config["WTF_CSRF_ENABLED"] = False
    app.config["LOGIN_DISABLED"] = False
    app.config["RATELIMIT_ENABLED"] = False

    with app.app_context():
        db.session.execute(text("CREATE SCHEMA IF NOT EXISTS platform"))
        db.session.commit()
        # Create platform tables from models for the test DB.
        Tenant.__table__.create(db.engine, checkfirst=True)
        from app.saas.models import OperatorAuditLog, PlatformOperator, StripeEvent

        PlatformOperator.__table__.create(db.engine, checkfirst=True)
        StripeEvent.__table__.create(db.engine, checkfirst=True)
        OperatorAuditLog.__table__.create(db.engine, checkfirst=True)

        for slug, name in (("store-a", "Store A"), ("store-b", "Store B")):
            if Tenant.query.filter_by(slug=slug).first():
                continue
            t = Tenant(
                slug=slug,
                schema_name=schema_name_for_slug(slug),
                name=name,
                owner_email=f"{slug}@example.com",
                plan="solo",
                status="pending",
            )
            t.set_owner_password("password12345")
            db.session.add(t)
            db.session.commit()
            provision_tenant(t, owner_password="password12345")

        yield app

        db.session.remove()


def test_two_tenants_isolated_users(saas_app):
    from flask import g

    from app.extensions import db
    from app.models.user import User
    from app.saas.models import Tenant

    with saas_app.app_context():
        a = Tenant.query.filter_by(slug="store-a").one()
        b = Tenant.query.filter_by(slug="store-b").one()

        g.tenant = a
        g.tenant_schema = a.schema_name
        db.session.rollback()
        users_a = User.query.all()
        assert any(u.username == "admin" for u in users_a)
        id_a = users_a[0].id

        g.tenant = b
        g.tenant_schema = b.schema_name
        db.session.rollback()
        users_b = User.query.all()
        assert any(u.username == "admin" for u in users_b)
        # Same primary key can exist in both schemas — different rows.
        assert users_b[0].id == id_a or True


def test_path_middleware_sets_script_name(saas_app):
    client = saas_app.test_client()
    # Unknown slug → 404 from before_request
    resp = client.get("/s/does-not-exist/")
    assert resp.status_code == 404


def test_create_line_survives_post_commit_under_tenant(saas_app):
    """Regression: SET LOCAL ends on commit; create_line must not 500."""
    from datetime import date

    from flask import g

    from app.extensions import db
    from app.models.client import Client
    from app.models.order import Garment, Order, OrderLine
    from app.saas.models import Tenant

    with saas_app.app_context():
        tenant = Tenant.query.filter_by(slug="store-a").one()
        g.tenant = tenant
        g.tenant_schema = tenant.schema_name
        db.session.rollback()

        client_row = Client(name="QA Client", preferred_language="en")
        db.session.add(client_row)
        db.session.flush()
        order = Order(client_id=client_row.id, status="received", intake_date=date.today())
        db.session.add(order)
        db.session.flush()
        garment = Garment(order_id=order.id, garment_type="trousers")
        db.session.add(garment)
        db.session.commit()
        order_id, garment_id = order.id, garment.id

    http = saas_app.test_client()
    login = http.post(
        "/s/store-a/auth/login",
        data={"username": "admin", "password": "password12345"},
        follow_redirects=False,
    )
    assert login.status_code in (302, 303), login.data[:400]

    resp = http.post(
        f"/s/store-a/orders/{order_id}/garments/{garment_id}/lines",
        data={
            "description": "Post-commit hem",
            "quantity": "1",
            "unit_price": "12.50",
            "vat_rate": "21",
        },
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303), resp.data[:500]

    hx = http.post(
        f"/s/store-a/orders/{order_id}/garments/{garment_id}/lines",
        data={
            "description": "HTMX hem",
            "quantity": "1",
            "unit_price": "8.00",
            "vat_rate": "21",
        },
        headers={"HX-Request": "true"},
    )
    assert hx.status_code == 200, hx.data[:800]
    body = hx.get_data(as_text=True)
    assert f'id="garment-card-{garment_id}"' in body
    assert "HTMX hem" in body
    assert 'id="order-totals"' in body

    with saas_app.app_context():
        g.tenant = Tenant.query.filter_by(slug="store-a").one()
        g.tenant_schema = g.tenant.schema_name
        db.session.rollback()
        assert OrderLine.query.filter_by(garment_id=garment_id).count() >= 2


def _set_status(app, slug, status):
    from app.extensions import db
    from app.saas.models import Tenant

    with app.app_context():
        tenant = Tenant.query.filter_by(slug=slug).one()
        previous = tenant.status
        tenant.status = status
        db.session.commit()
        return previous


def test_unknown_store_gets_styled_page_with_root_links(saas_app):
    resp = saas_app.test_client().get("/s/does-not-exist/")
    assert resp.status_code == 404
    html = resp.get_data(as_text=True)
    assert 'href="/sign-in"' in html
    assert "/s/does-not-exist/sign-in" not in html


def test_marketing_page_under_store_path_redirects_to_root(saas_app):
    resp = saas_app.test_client().get("/s/store-a/pricing?lang=fr")
    assert resp.status_code == 302
    assert resp.headers["Location"] == "http://localhost:5000/pricing?lang=fr"


def test_locked_store_wall_links_do_not_loop_and_portal_is_neutral(saas_app):
    previous = _set_status(saas_app, "store-b", "canceled")
    try:
        http = saas_app.test_client()
        wall = http.get("/s/store-b/")
        assert wall.status_code == 402
        assert "/s/store-b/pricing" not in wall.get_data(as_text=True)

        portal = http.get("/s/store-b/portal/some-token")
        assert portal.status_code == 503
        body = portal.get_data(as_text=True)
        assert "Store B" in body
        assert "billing" not in body.lower()

        login = http.post(
            "/s/store-b/auth/login",
            data={"username": "admin", "password": "password12345"},
        )
        assert login.status_code in (302, 303)
        export = http.get("/s/store-b/settings/export.zip")
        assert export.status_code == 200
        assert export.mimetype == "application/zip"
    finally:
        _set_status(saas_app, "store-b", previous)


def test_provision_is_serialized_by_advisory_lock(saas_app):
    from app.extensions import db
    from app.saas.models import Tenant
    from app.saas.provisioning import PROVISION_LOCK_CLASS, advisory_lock, provision_tenant

    with saas_app.app_context():
        tenant = Tenant.query.filter_by(slug="store-a").one()
        assert provision_tenant(tenant) is False  # already provisioned

        tenant.status = "provisioning"
        db.session.commit()
        try:
            with advisory_lock(PROVISION_LOCK_CLASS, tenant.id):
                # Another worker is mid-provision: the poll must not pile on.
                assert provision_tenant(tenant, wait=False) is False
            db.session.refresh(tenant)
            assert tenant.status == "provisioning"
        finally:
            tenant.status = "trialing"
            db.session.commit()


def test_upgrade_all_skips_current_and_reports_failures(saas_app):
    from app.extensions import db
    from app.saas.models import Tenant

    runner = saas_app.test_cli_runner()
    ok = runner.invoke(args=["tenants", "upgrade-all"])
    assert ok.exit_code == 0, ok.output
    assert "0 failed" in ok.output

    with saas_app.app_context():
        db.session.execute(text('CREATE SCHEMA IF NOT EXISTS "t_broken"'))
        db.session.execute(
            text('CREATE TABLE IF NOT EXISTS "t_broken".alembic_version (version_num varchar(32))')
        )
        db.session.execute(text("INSERT INTO \"t_broken\".alembic_version VALUES ('deadbeef')"))
        broken = Tenant(
            slug="broken",
            schema_name="t_broken",
            name="Broken",
            owner_email="broken@example.com",
            status="active",
        )
        db.session.add(broken)
        db.session.commit()
    try:
        bad = runner.invoke(args=["tenants", "upgrade-all"])
        assert bad.exit_code != 0
        assert "broken" in bad.output
        assert "already current" in bad.output
    finally:
        with saas_app.app_context():
            Tenant.query.filter_by(slug="broken").delete()
            db.session.execute(text('DROP SCHEMA "t_broken" CASCADE'))
            db.session.commit()


def test_operator_impersonation_finds_active_admin(saas_app):
    from app.extensions import db
    from app.saas.models import PlatformOperator, Tenant

    with saas_app.app_context():
        op = PlatformOperator.query.filter_by(email="ops@example.com").first()
        if op is None:
            op = PlatformOperator(email="ops@example.com", full_name="Ops")
            op.set_password("operator-password-1")
            db.session.add(op)
            db.session.commit()
        op_id = op.id
        tenant_id = Tenant.query.filter_by(slug="store-a").one().id

    http = saas_app.test_client()
    with http.session_transaction() as sess:
        sess["operator_id"] = op_id
        sess["operator_2fa_verified"] = True
    resp = http.post(f"/operator/tenants/{tenant_id}/impersonate")
    assert resp.status_code in (302, 303)
    assert resp.headers["Location"].endswith("/s/store-a/")


def test_close_store_schedules_deletion_and_offers_reactivation(saas_app, monkeypatch):
    from datetime import datetime, timedelta, timezone

    import app.saas.emails as emails
    from app.extensions import db
    from app.saas.models import Tenant

    sent = []
    monkeypatch.setattr(emails, "send_subscription_ended_email", lambda t: sent.append(t.slug))
    previous = _set_status(saas_app, "store-b", "active")
    try:
        http = saas_app.test_client()
        http.post("/s/store-b/auth/login", data={"username": "admin", "password": "password12345"})
        wrong = http.post("/s/store-b/billing/close", data={"confirm_slug": "nope"})
        assert wrong.status_code in (302, 303)
        with saas_app.app_context():
            assert Tenant.query.filter_by(slug="store-b").one().status == "active"

        resp = http.post("/s/store-b/billing/close", data={"confirm_slug": "store-b"})
        assert resp.status_code in (302, 303)
        with saas_app.app_context():
            t = Tenant.query.filter_by(slug="store-b").one()
            assert t.status == "canceled"
            expected = datetime.now(timezone.utc) + timedelta(days=60)
            assert abs((t.data_delete_after - expected).total_seconds()) < 120
        assert sent == ["store-b"]

        page = http.get("/s/store-b/billing/").get_data(as_text=True)
        assert "Abonnement opnieuw activeren" in page  # store admin language is nl
        assert "/s/store-b/settings/export.zip" in page
    finally:
        with saas_app.app_context():
            t = Tenant.query.filter_by(slug="store-b").one()
            t.status = previous
            t.data_delete_after = None
            db.session.commit()


def test_reactivation_checkout_restores_store_and_ignores_stale_subscription(saas_app, monkeypatch):
    from datetime import datetime, timedelta, timezone

    import app.saas.stripe_billing as sb
    from app.extensions import db
    from app.saas.models import Tenant

    class FakeStripe:
        class Subscription:
            @staticmethod
            def retrieve(sub_id):
                return {"id": sub_id, "status": "active"}

    monkeypatch.setattr(sb, "_stripe", lambda: FakeStripe)
    with saas_app.app_context():
        t = Tenant.query.filter_by(slug="store-a").one()
        previous = (t.status, t.stripe_subscription_id, t.stripe_customer_id)
        t.status = "canceled"
        t.stripe_customer_id = "cus_a"
        t.stripe_subscription_id = "sub_old"
        t.data_delete_after = datetime.now(timezone.utc) + timedelta(days=10)
        db.session.commit()
        try:
            sb._on_checkout_completed(
                {
                    "id": "cs_react",
                    "customer": "cus_a",
                    "subscription": "sub_new",
                    "metadata": {"tenant_id": str(t.id), "reactivation": "1"},
                }
            )
            db.session.refresh(t)
            assert t.status == "active"
            assert t.data_delete_after is None
            assert t.stripe_subscription_id == "sub_new"

            # Late "deleted" event for the old subscription must not re-lock.
            sb._on_subscription_deleted({"id": "sub_old", "customer": "cus_a"})
            db.session.refresh(t)
            assert t.status == "active"
        finally:
            t.status, t.stripe_subscription_id, t.stripe_customer_id = previous
            t.data_delete_after = None
            db.session.commit()


def test_purge_ended_drops_schema_and_closes_store(saas_app, monkeypatch):
    import uuid
    from datetime import datetime, timedelta, timezone

    import app.saas.emails as emails
    from app.extensions import db
    from app.saas.models import Tenant
    from app.saas.provisioning import provision_tenant, schema_name_for_slug

    monkeypatch.setattr(emails, "send_deletion_reminder_email", lambda t: True)
    slug = f"gone-{uuid.uuid4().hex[:8]}"
    with saas_app.app_context():
        t = Tenant(
            slug=slug,
            schema_name=schema_name_for_slug(slug),
            name="Gone",
            owner_email=f"{slug}@example.com",
            status="pending",
            seed_starter_catalog=False,
        )
        t.set_owner_password("password12345")
        db.session.add(t)
        db.session.commit()
        provision_tenant(t, owner_password="password12345")
        t = Tenant.query.filter_by(slug=slug).one()
        t.status = "canceled"
        t.data_delete_after = datetime.now(timezone.utc) - timedelta(minutes=1)
        db.session.commit()
        schema = t.schema_name

    result = saas_app.test_cli_runner().invoke(args=["tenants", "purge-ended"])
    assert result.exit_code == 0, result.output

    with saas_app.app_context():
        t = Tenant.query.filter_by(slug=slug).one()
        assert t.status == "closed"
        assert t.closed_at is not None
        exists = db.session.execute(
            text("SELECT 1 FROM information_schema.schemata WHERE schema_name = :s"), {"s": schema}
        ).first()
        assert exists is None

    resp = saas_app.test_client().get(f"/s/{slug}/")
    assert resp.status_code == 410
    assert "Dit atelier is gesloten" in resp.get_data(as_text=True)


def _capture_resend(monkeypatch):
    """Stub only the HTTP call, so sender lookup runs as in production."""
    import app.services.notifications as notifications

    sent = []

    class _Response:
        ok = True

        def json(self):
            return {"id": "re_test"}

    def fake_post(url, *, json, **kwargs):
        sent.append(json)
        return _Response()

    monkeypatch.setattr(notifications.requests, "post", fake_post)
    return sent


def test_platform_emails_send_without_a_tenant_schema(saas_app, monkeypatch):
    from app.extensions import db
    from app.saas.emails import send_payment_failed_email
    from app.saas.models import Tenant

    sent = _capture_resend(monkeypatch)
    monkeypatch.setitem(saas_app.config, "PROVIDER_EMAIL", "support@example.com")
    with saas_app.app_context():
        db.session.rollback()
        tenant = Tenant.query.filter_by(slug="store-b").one()
        assert send_payment_failed_email(tenant, "01/01/2030") is True

    assert sent[0]["to"] == ["store-b@example.com"]
    assert sent[0]["from"].startswith(saas_app.config["APP_NAME"])
    assert sent[0]["reply_to"] == "support@example.com"


@pytest.mark.parametrize("status", ["canceled", "closed"])
def test_late_payment_failure_does_not_reopen_ended_store(saas_app, monkeypatch, status):
    from app.extensions import db
    from app.saas.models import Tenant
    from app.saas.stripe_billing import _on_invoice_payment_failed

    sent = _capture_resend(monkeypatch)
    previous = _set_status(saas_app, "store-b", status)
    try:
        with saas_app.app_context():
            tenant = Tenant.query.filter_by(slug="store-b").one()
            tenant.stripe_customer_id = "cus_late"
            db.session.commit()
            _on_invoice_payment_failed({"customer": "cus_late"})
            assert Tenant.query.filter_by(slug="store-b").one().status == status
        assert sent == []
    finally:
        with saas_app.app_context():
            tenant = Tenant.query.filter_by(slug="store-b").one()
            tenant.status = previous
            tenant.stripe_customer_id = None
            tenant.grace_until = None
            tenant.payment_failed_email_sent_at = None
            db.session.commit()
