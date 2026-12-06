"""SaaS helpers that do not need a Postgres multi-schema database."""

from datetime import datetime, timedelta, timezone

import pytest

from app.saas.plans import PLAN_STORAGE_BYTES, PLAN_USER_LIMITS, PLANS
from app.saas.provisioning import schema_name_for_slug, validate_slug


def test_plan_catalogue():
    assert PLANS == ("solo", "team", "studio")
    assert PLAN_USER_LIMITS["solo"] == 1
    assert PLAN_USER_LIMITS["team"] == 3
    assert PLAN_USER_LIMITS["studio"] == 5
    assert PLAN_STORAGE_BYTES["solo"] == 1 * 1024**3


def test_slug_validation():
    assert validate_slug("atelier-anna")
    assert validate_slug("a1")
    assert not validate_slug("Admin")
    assert not validate_slug("-bad")
    assert not validate_slug("www")
    assert schema_name_for_slug("atelier-anna") == "t_atelier_anna"


def test_tenant_access_states():
    from app.saas.models import Tenant

    t = Tenant(
        slug="x",
        schema_name="t_x",
        name="X",
        owner_email="x@y.z",
        plan="solo",
        status="active",
    )
    assert t.is_accessible
    t.status = "past_due"
    t.grace_until = datetime.now(timezone.utc) + timedelta(days=3)
    assert t.is_accessible
    t.grace_until = datetime.now(timezone.utc) - timedelta(days=1)
    assert t.is_locked
    t.status = "suspended"
    assert t.is_locked


def test_resend_channel_requires_key(app):
    from app.services.notifications import NotificationError, ResendEmailChannel

    app.config["EMAIL_BACKEND"] = "resend"
    app.config["RESEND_API_KEY"] = ""
    with app.app_context(), app.test_request_context("/"):
        with pytest.raises(NotificationError):
            ResendEmailChannel().send(to="a@b.c", subject="s", body="b")


def test_slug_cap_keeps_schema_name_under_postgres_limit():
    longest = "a" * 40
    assert validate_slug(longest)
    assert not validate_slug("a" * 41)
    assert len(schema_name_for_slug(longest)) <= 63
    for reserved in ("support", "help", "status", "auth", "dashboard"):
        assert not validate_slug(reserved)


def test_schema_name_refuses_names_postgres_would_truncate():
    # Postgres silently cuts identifiers at 63 bytes; two long slugs sharing a
    # prefix would otherwise land in the same schema.
    with pytest.raises(ValueError):
        schema_name_for_slug("a" * 62)
