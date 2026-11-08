"""Milestone 12: payment ledger, pickup & pay, onboarding, approvals."""

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import MagicMock, patch

import pytest

from app.constants import (
    APPROVAL_STATUS_APPROVED,
    APPROVAL_STATUS_PENDING,
    ORDER_STATUS_READY,
    PAYMENT_METHOD_CASH,
    PAYMENT_METHOD_ONLINE,
)
from app.extensions import db
from app.models.client import Client
from app.models.order import Garment, Order, OrderLine, OrderPayment
from app.models.settings import Settings
from app.services.onboarding import seed_starter_catalog, setup_steps
from app.services.payments import record_order_payment


@pytest.fixture()
def ready_order(app, demo_client, admin_user):
    order = Order(
        client_id=demo_client.id,
        status=ORDER_STATUS_READY,
        promised_date=date.today(),
    )
    db.session.add(order)
    db.session.flush()
    garment = Garment(order_id=order.id, garment_type="trousers")
    db.session.add(garment)
    db.session.flush()
    db.session.add(
        OrderLine(
            garment_id=garment.id,
            description="Hem",
            quantity=1,
            unit_price=Decimal("20.00"),
            vat_rate=Decimal("21"),
        )
    )
    db.session.commit()
    return order


def test_record_order_payment_updates_ledger_and_balance(app, ready_order, admin_user):
    payment = record_order_payment(
        ready_order, Decimal("10.00"), method=PAYMENT_METHOD_CASH, user=admin_user
    )
    db.session.commit()
    assert payment.id is not None
    assert ready_order.amount_paid == Decimal("10.00")
    assert ready_order.payment_status == "partially_paid"
    assert OrderPayment.query.filter_by(order_id=ready_order.id).count() == 1


def test_pickup_and_pay_marks_picked_up(client, login, admin_user, ready_order):
    login(admin_user)
    resp = client.post(
        f"/orders/{ready_order.id}/pickup",
        data={
            "payment_amount": "24.20",
            "payment_method": "cash",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    db.session.refresh(ready_order)
    assert ready_order.status == "picked_up"
    assert ready_order.payment_status == "paid"
    assert OrderPayment.query.filter_by(order_id=ready_order.id).count() == 1


def test_deposit_at_intake(client, login, admin_user, demo_client):
    login(admin_user)
    resp = client.post(
        "/orders/new",
        data={
            "client_id": demo_client.id,
            "promised_date": date.today().isoformat(),
            "deposit_amount": "5.00",
            "deposit_method": "cash",
            "csrf_token": "skip",
        },
        follow_redirects=True,
    )
    # CSRF disabled in testing
    assert resp.status_code == 200
    order = Order.query.order_by(Order.id.desc()).first()
    assert order is not None
    assert order.deposit == Decimal("5.00")
    assert order.amount_paid == Decimal("5.00")
    assert any(p.is_deposit for p in order.payments)


def test_inline_new_client_on_order_create(client, login, admin_user):
    login(admin_user)
    resp = client.post(
        "/orders/new",
        data={
            "new_client_name": "Walk-in Marie",
            "new_client_phone": "+32470000000",
            "new_client_language": "nl",
            "new_client_consent": "y",
            "promised_date": date.today().isoformat(),
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    created = Client.query.filter_by(name="Walk-in Marie").first()
    assert created is not None
    assert Order.query.filter_by(client_id=created.id).first() is not None


def test_email_login(client, admin_user):
    resp = client.post(
        "/auth/login",
        data={"username": "admin@example.com", "password": "supersecret123"},
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert b"Welcome" in resp.data or b"Dashboard" in resp.data or b"dashboard" in resp.data.lower()


def test_seed_starter_catalog_idempotent(app):
    n1 = seed_starter_catalog()
    db.session.commit()
    assert n1 > 0
    n2 = seed_starter_catalog()
    assert n2 == 0


def test_setup_steps_and_dismiss(client, login, admin_user):
    login(admin_user)
    steps = setup_steps()
    assert any(not s["done"] for s in steps)
    resp = client.get("/")
    assert resp.status_code == 200
    assert b"Complete your shop" in resp.data or b"setup" in resp.data.lower()
    client.post("/onboarding/dismiss", follow_redirects=True)
    settings = Settings.get_solo()
    assert settings.onboarding_dismissed is True


def test_portal_quote_approval(client, app, ready_order):
    ready_order.approval_required = True
    ready_order.approval_status = APPROVAL_STATUS_PENDING
    ready_order.portal_token = "test-portal-token-m12"
    ready_order.portal_revoked = False
    db.session.commit()

    resp = client.get(f"/portal/{ready_order.portal_token}")
    assert resp.status_code == 200

    resp = client.post(
        f"/portal/{ready_order.portal_token}/approve",
        data={"decision": "approved", "note": "OK"},
        follow_redirects=True,
    )
    assert resp.status_code == 200
    db.session.refresh(ready_order)
    assert ready_order.approval_status == APPROVAL_STATUS_APPROVED
    assert ready_order.approval_note == "OK"


def test_catalog_print(client, login, admin_user):
    login(admin_user)
    seed_starter_catalog()
    db.session.commit()
    resp = client.get("/catalog/print")
    assert resp.status_code == 200
    assert b"price" in resp.data.lower() or "€".encode() in resp.data


def test_dashboard_ready_and_unpaid_panels(client, login, admin_user, ready_order):
    login(admin_user)
    resp = client.get("/")
    assert resp.status_code == 200
    assert ready_order.code.encode() in resp.data


def test_mollie_payment_uses_online_method(app, ready_order):

    record_order_payment(ready_order, Decimal("5.00"), method=PAYMENT_METHOD_ONLINE)
    db.session.commit()
    payment = OrderPayment.query.filter_by(order_id=ready_order.id).first()
    assert payment.method == PAYMENT_METHOD_ONLINE


def test_stripe_webhook_sets_trial_end(app):
    from app.saas import stripe_billing
    from app.saas.models import Tenant

    # Platform tables may not exist on SQLite — skip if Tenant can't be created.
    try:
        tenant = Tenant(
            slug="demo-shop",
            schema_name="t_demo_shop",
            name="Demo",
            owner_email="owner@example.com",
            status="trialing",
            plan="solo",
            billing_interval="month",
        )
        db.session.add(tenant)
        db.session.commit()
    except Exception:
        pytest.skip("platform schema unavailable in SQLite tests")

    trial_end = int((datetime.now(timezone.utc) + timedelta(days=14)).timestamp())
    stripe_billing._apply_trial_end(tenant, {"trial_end": trial_end})
    assert tenant.trial_ends_at is not None


def test_staff_productivity_report(client, login, admin_user, ready_order):
    ready_order.assigned_staff_id = admin_user.id
    db.session.commit()
    login(admin_user)
    resp = client.get("/reports/staff-productivity")
    assert resp.status_code == 200
    resp_csv = client.get("/reports/staff-productivity?format=csv")
    assert resp_csv.status_code == 200
    assert b"staff" in resp_csv.data.lower() or b"Staff" in resp_csv.data


@patch("app.saas.stripe_billing._stripe")
def test_handle_webhook_payment_failed_mocked(mock_stripe, app):
    from app.saas import stripe_billing
    from app.saas.models import Tenant

    try:
        tenant = Tenant(
            slug="fail-shop",
            schema_name="t_fail_shop",
            name="Fail",
            owner_email="fail@example.com",
            status="active",
            plan="solo",
            billing_interval="month",
            stripe_customer_id="cus_test",
        )
        db.session.add(tenant)
        db.session.commit()
    except Exception:
        pytest.skip("platform schema unavailable in SQLite tests")

    event = {
        "id": "evt_test_fail",
        "type": "invoice.payment_failed",
        "data": {"object": {"customer": "cus_test"}},
    }
    mock_api = MagicMock()
    mock_api.Webhook.construct_event.return_value = event
    mock_stripe.return_value = mock_api

    with patch("app.saas.emails.send_payment_failed_email", return_value=True):
        ok, msg = stripe_billing.handle_webhook(b"{}", "sig")
    assert ok
    db.session.refresh(tenant)
    assert tenant.status == "past_due"
    assert tenant.grace_until is not None
