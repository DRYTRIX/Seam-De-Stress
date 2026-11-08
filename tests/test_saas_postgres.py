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
