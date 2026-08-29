from datetime import date, timedelta

from app.extensions import db
from app.models.closed_date import ClosedDate
from app.models.settings import DEFAULT_DAILY_CAPACITY_MINUTES, Settings


def test_get_solo_creates_defaults_on_first_access(app):
    settings = Settings.get_solo()
    assert settings.id == 1
    assert settings.daily_capacity_minutes == DEFAULT_DAILY_CAPACITY_MINUTES


def test_get_solo_is_idempotent(app):
    first = Settings.get_solo()
    second = Settings.get_solo()
    assert first.id == second.id
    assert Settings.query.count() == 1


def test_settings_requires_login(client):
    resp = client.get("/settings/", follow_redirects=False)
    assert resp.status_code == 302


def test_staff_cannot_access_settings(client, staff_user, login):
    login(staff_user)
    resp = client.get("/settings/")
    assert resp.status_code == 403


def test_admin_can_update_daily_capacity(client, admin_user, login, app):
    login(admin_user)
    resp = client.post(
        "/settings/",
        data={
            "daily_capacity_minutes": "300",
            "default_low_stock_threshold": "5",
            "invoice_number_format": "{year}-{seq:04d}",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert Settings.get_solo().daily_capacity_minutes == 300


def test_admin_can_set_custom_invoice_number_format(client, admin_user, login, app):
    login(admin_user)
    resp = client.post(
        "/settings/",
        data={
            "daily_capacity_minutes": "240",
            "default_low_stock_threshold": "5",
            "invoice_number_format": "INV-{year}-{seq:03d}",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert Settings.get_solo().invoice_number_format == "INV-{year}-{seq:03d}"


def test_invoice_number_format_requires_seq_placeholder(client, admin_user, login, app):
    login(admin_user)
    resp = client.post(
        "/settings/",
        data={
            "daily_capacity_minutes": "240",
            "default_low_stock_threshold": "5",
            "invoice_number_format": "{year}-only",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert Settings.get_solo().invoice_number_format != "{year}-only"


def test_invoice_number_format_rejects_malformed_string(client, admin_user, login, app):
    login(admin_user)
    resp = client.post(
        "/settings/",
        data={
            "daily_capacity_minutes": "240",
            "default_low_stock_threshold": "5",
            "invoice_number_format": "{seq bad",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert Settings.get_solo().invoice_number_format != "{seq bad"


def test_admin_can_set_notification_template_overrides(client, admin_user, login, app):
    login(admin_user)
    resp = client.post(
        "/settings/",
        data={
            "daily_capacity_minutes": "240",
            "default_low_stock_threshold": "5",
            "invoice_number_format": "{year}-{seq:04d}",
            "notify_email_subject_en": "Custom subject {order_code}",
            "notify_email_body_en": "Custom body {client_name}",
            "notify_sms_body_en": "Custom sms {order_code}",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    settings = Settings.get_solo()
    assert settings.notify_email_subject_en == "Custom subject {order_code}"
    assert settings.notify_email_body_en == "Custom body {client_name}"
    assert settings.notify_sms_body_en == "Custom sms {order_code}"


def test_admin_can_view_settings_page(client, admin_user, login, app):
    login(admin_user)
    resp = client.get("/settings/")
    assert resp.status_code == 200
    assert b"Manage closed dates" in resp.data


def test_admin_can_set_per_weekday_capacity(client, admin_user, login, app):
    login(admin_user)
    resp = client.post(
        "/settings/",
        data={
            "daily_capacity_minutes": "240",
            "default_low_stock_threshold": "5",
            "invoice_number_format": "{year}-{seq:04d}",
            "capacity_sunday": "0",
            "capacity_saturday": "120",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    settings = Settings.get_solo()
    assert settings.capacity_sunday == 0
    assert settings.capacity_saturday == 120
    assert settings.capacity_monday is None


def test_capacity_for_weekday_falls_back_to_default(app):
    settings = Settings.get_solo()
    settings.daily_capacity_minutes = 240
    settings.capacity_sunday = 0
    db.session.commit()

    assert settings.capacity_for_weekday(6) == 0  # Sunday, overridden
    assert settings.capacity_for_weekday(0) == 240  # Monday, no override


def test_closed_dates_requires_admin(client, staff_user, login):
    resp = client.get("/settings/closed-dates", follow_redirects=False)
    assert resp.status_code == 302  # anonymous -> login

    login(staff_user)
    resp = client.get("/settings/closed-dates")
    assert resp.status_code == 403


def test_admin_can_add_and_remove_closed_date(client, admin_user, login, app):
    login(admin_user)
    target = date.today() + timedelta(days=10)
    resp = client.post(
        "/settings/closed-dates",
        data={"date": target.isoformat(), "reason": "Public holiday"},
        follow_redirects=True,
    )
    assert resp.status_code == 200
    closed = ClosedDate.query.filter_by(date=target).first()
    assert closed is not None
    assert closed.reason == "Public holiday"
    assert closed.capacity_minutes is None

    resp = client.post(f"/settings/closed-dates/{closed.id}/delete", follow_redirects=True)
    assert resp.status_code == 200
    assert db.session.get(ClosedDate, closed.id) is None


def test_duplicate_closed_date_is_rejected(client, admin_user, login, app):
    login(admin_user)
    target = date.today() + timedelta(days=20)
    db.session.add(ClosedDate(date=target))
    db.session.commit()

    resp = client.post(
        "/settings/closed-dates",
        data={"date": target.isoformat(), "reason": "Second attempt"},
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert ClosedDate.query.filter_by(date=target).count() == 1
