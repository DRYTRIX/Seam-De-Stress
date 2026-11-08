"""Settings admin hardening: capability gating, backup deny, API revoke, quotas."""

from io import BytesIO

import pytest
from flask import g

from app import create_app
from app.config import TestingConfig
from app.extensions import db as _db
from app.models.platform import ApiKey
from app.models.user import User
from app.utils.capabilities import (
    postgres_backup_allowed,
    sms_configured,
    whatsapp_configured,
)


@pytest.fixture()
def app():
    application = create_app("testing")
    with application.app_context():
        tables = [
            table
            for table in _db.metadata.sorted_tables
            if table.schema in (None, "public")
        ]
        _db.metadata.create_all(bind=_db.engine, tables=tables)
        yield application
        _db.metadata.drop_all(bind=_db.engine, tables=tables)


@pytest.fixture()
def client(app):
    return app.test_client()


@pytest.fixture()
def admin_user(app):
    user = User(
        username="admin",
        email="admin@example.com",
        full_name="Shop Owner",
        role="admin",
        preferred_language="en",
    )
    user.set_password("supersecret123")
    _db.session.add(user)
    _db.session.commit()
    return user


@pytest.fixture()
def login(client):
    def _login(user):
        return client.post(
            "/auth/login",
            data={"username": user.username, "password": "supersecret123"},
            follow_redirects=True,
        )

    return _login


def test_capabilities_default_off(app):
    with app.app_context():
        app.config["TWILIO_ACCOUNT_SID"] = ""
        app.config["TWILIO_FROM_NUMBER"] = ""
        app.config["TWILIO_WHATSAPP_FROM"] = ""
        app.config["DEPLOYMENT_MODE"] = "selfhosted"
        assert sms_configured() is False
        assert whatsapp_configured() is False
        assert postgres_backup_allowed() is True
        app.config["DEPLOYMENT_MODE"] = "saas"
        assert postgres_backup_allowed() is False


def test_capabilities_sms_when_twilio_set(app):
    with app.app_context():
        app.config["TWILIO_ACCOUNT_SID"] = "ACxxx"
        app.config["TWILIO_FROM_NUMBER"] = "+321234"
        app.config["TWILIO_WHATSAPP_FROM"] = ""
        assert sms_configured() is True
        assert whatsapp_configured() is False
        app.config["TWILIO_WHATSAPP_FROM"] = "whatsapp:+321234"
        assert whatsapp_configured() is True


def test_settings_hides_sms_and_backup_when_unconfigured(client, admin_user, login, app):
    login(admin_user)
    with app.app_context():
        app.config["TWILIO_ACCOUNT_SID"] = ""
        app.config["DEPLOYMENT_MODE"] = "selfhosted"
    resp = client.get("/settings/")
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert "notify_sms_body_en" not in html or 'name="notify_sms_body_en"' not in html
    assert "Download Postgres backup" in html  # selfhosted still allowed
    # Auto-notify should not offer SMS option value in select when unconfigured
    assert 'value="sms"' not in html


def test_settings_hides_backup_link_in_saas_mode(client, admin_user, login, app):
    login(admin_user)
    app.config["DEPLOYMENT_MODE"] = "saas"
    resp = client.get("/settings/")
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert "Download Postgres backup" not in html
    assert "Export shop data" in html


def test_backup_route_404_in_saas(client, admin_user, login, app):
    login(admin_user)
    app.config["DEPLOYMENT_MODE"] = "saas"
    resp = client.get("/settings/backup")
    assert resp.status_code == 404


def test_purge_form_not_nested_in_settings_form(client, admin_user, login, app):
    from app.models.settings import Settings

    with app.app_context():
        settings = Settings.get_solo()
        settings.data_retention_days = 90
        _db.session.commit()
    login(admin_user)
    html = client.get("/settings/").get_data(as_text=True)
    assert 'id="retention-purge"' in html
    # Purge action lives in its own form after the main settings form closes.
    main_form_end = html.find("</form>")
    purge_pos = html.find('action="/settings/purge-retention"')
    assert main_form_end != -1 and purge_pos != -1
    assert purge_pos > main_form_end


def test_api_key_revoke(client, admin_user, login, app):
    login(admin_user)
    resp = client.post(
        "/settings/api-keys",
        data={"description": "test key", "scopes": ["read"]},
        follow_redirects=True,
    )
    assert resp.status_code == 200
    with app.app_context():
        key = ApiKey.query.order_by(ApiKey.id.desc()).first()
        assert key is not None
        assert key.is_active is True
        key_id = key.id
    resp = client.post(f"/settings/api-keys/{key_id}/revoke", follow_redirects=True)
    assert resp.status_code == 200
    with app.app_context():
        key = _db.session.get(ApiKey, key_id)
        assert key.is_active is False
    html = resp.get_data(as_text=True)
    assert "Revoked" in html


def test_assert_storage_available_respects_extra_bytes(app):
    from app.saas.limits import LimitExceeded, assert_storage_available
    from app.saas.plans import PLAN_STORAGE_BYTES

    class FakeTenant:
        plan = "solo"
        storage_bytes = PLAN_STORAGE_BYTES["solo"] - 100

    with app.app_context():
        app.config["DEPLOYMENT_MODE"] = "saas"
        with app.test_request_context("/"):
            g.tenant = FakeTenant()
            assert_storage_available(extra_bytes=50)  # still under
            with pytest.raises(LimitExceeded):
                assert_storage_available(extra_bytes=200)


def test_upload_size_hint():
    from app.utils.uploads import upload_size_hint

    class FakeFile:
        content_length = 1234
        stream = BytesIO(b"abc")

    assert upload_size_hint(FakeFile()) == 1234


def test_staff_sidebar_hides_settings_link(client, admin_user, login, app):
    staff = User(
        username="staff",
        email="staff@example.com",
        full_name="Staff",
        role="staff",
        preferred_language="en",
    )
    staff.set_password("supersecret123")
    with app.app_context():
        _db.session.add(staff)
        _db.session.commit()
    client.post(
        "/auth/login",
        data={"username": "staff", "password": "supersecret123"},
        follow_redirects=True,
    )
    html = client.get("/").get_data(as_text=True)
    assert "/settings/" not in html
    assert "/users/" not in html
