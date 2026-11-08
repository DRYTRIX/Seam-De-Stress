"""Stripe Checkout, Customer Portal, and webhook handling."""

from datetime import datetime, timedelta, timezone

import stripe
from flask import current_app

from app.extensions import db
from app.saas.models import StripeEvent, Tenant
from app.saas.plans import PLANS
from app.saas.provisioning import provision_tenant, schema_name_for_slug, send_welcome_email


def _stripe():
    stripe.api_key = current_app.config["STRIPE_SECRET_KEY"]
    return stripe


def price_id_for(plan, interval):
    key = f"STRIPE_PRICE_{plan.upper()}_{'YEARLY' if interval == 'year' else 'MONTHLY'}"
    return current_app.config.get(key) or ""


def create_checkout_session(tenant):
    s = _stripe()
    price = price_id_for(tenant.plan, tenant.billing_interval)
    if not price:
        raise RuntimeError(f"Missing Stripe price id for {tenant.plan}/{tenant.billing_interval}")

    base = current_app.config.get("SAAS_BASE_URL") or ""
    session = s.checkout.Session.create(
        mode="subscription",
        customer_email=tenant.owner_email,
        line_items=[{"price": price, "quantity": 1}],
        subscription_data={"trial_period_days": 14},
        success_url=f"{base}/signup/success?session_id={{CHECKOUT_SESSION_ID}}",
        cancel_url=f"{base}/signup?canceled=1",
        metadata={"tenant_id": str(tenant.id), "tenant_slug": tenant.slug},
        allow_promotion_codes=True,
    )
    tenant.stripe_checkout_session_id = session.id
    db.session.commit()
    return session


def create_portal_session(tenant):
    s = _stripe()
    if not tenant.stripe_customer_id:
        raise RuntimeError("Tenant has no Stripe customer")
    base = current_app.config.get("SAAS_BASE_URL") or ""
    return s.billing_portal.Session.create(
        customer=tenant.stripe_customer_id,
        return_url=f"{base}/s/{tenant.slug}/billing/",
    )


def change_plan(tenant, new_plan, new_interval):
    """Update the Stripe subscription to a new price. Caller enforces user limits."""
    if new_plan not in PLANS:
        raise ValueError("Unknown plan")
    if new_interval not in ("month", "year"):
        raise ValueError("Invalid interval")
    s = _stripe()
    if not tenant.stripe_subscription_id:
        raise RuntimeError("No subscription")
    price = price_id_for(new_plan, new_interval)
    sub = s.Subscription.retrieve(tenant.stripe_subscription_id)
    item_id = sub["items"]["data"][0]["id"]
    s.Subscription.modify(
        tenant.stripe_subscription_id,
        items=[{"id": item_id, "price": price}],
        proration_behavior="create_prorations",
    )
    tenant.plan = new_plan
    tenant.billing_interval = new_interval
    db.session.commit()


def _already_processed(event_id):
    return StripeEvent.query.filter_by(event_id=event_id).first() is not None


def _mark_processed(event_id, event_type):
    db.session.add(StripeEvent(event_id=event_id, event_type=event_type))
    db.session.commit()


def handle_webhook(payload, sig_header):
    s = _stripe()
    secret = current_app.config["STRIPE_WEBHOOK_SECRET"]
    try:
        event = s.Webhook.construct_event(payload, sig_header, secret)
    except Exception as exc:
        current_app.logger.warning("Stripe webhook signature failed: %s", exc)
        return False, "invalid signature"

    if _already_processed(event["id"]):
        return True, "duplicate"

    etype = event["type"]
    data = event["data"]["object"]

    if etype == "checkout.session.completed":
        _on_checkout_completed(data)
    elif etype in ("customer.subscription.created", "customer.subscription.updated"):
        _on_subscription_updated(data)
    elif etype == "customer.subscription.deleted":
        _on_subscription_deleted(data)
    elif etype == "invoice.paid":
        _on_invoice_paid(data)
    elif etype == "invoice.payment_failed":
        _on_invoice_payment_failed(data)

    _mark_processed(event["id"], etype)
    return True, "ok"


def _tenant_from_subscription(sub):
    sub_id = sub.get("id")
    customer = sub.get("customer")
    tenant = None
    if sub_id:
        tenant = Tenant.query.filter_by(stripe_subscription_id=sub_id).first()
    if tenant is None and customer:
        tenant = Tenant.query.filter_by(stripe_customer_id=customer).first()
    return tenant


def _on_checkout_completed(session):
    tenant_id = (session.get("metadata") or {}).get("tenant_id")
    tenant = db.session.get(Tenant, int(tenant_id)) if tenant_id else None
    if tenant is None:
        tenant = Tenant.query.filter_by(stripe_checkout_session_id=session.get("id")).first()
    if tenant is None:
        current_app.logger.error("Checkout completed for unknown tenant: %s", session.get("id"))
        return

    tenant.stripe_customer_id = session.get("customer")
    tenant.stripe_subscription_id = session.get("subscription")
    tenant.schema_name = tenant.schema_name or schema_name_for_slug(tenant.slug)
    db.session.commit()

    provision_tenant(tenant)
    send_welcome_email(tenant)


def reconcile_checkout_session(session_id):
    """If Stripe says the Checkout Session is complete but our webhook never
    arrived (common on localhost), provision the tenant from the success-page
    poll. Idempotent when the tenant is already trialing/active."""
    if not session_id:
        return None

    tenant = Tenant.query.filter_by(stripe_checkout_session_id=session_id).first()
    if tenant is None:
        return None
    if tenant.status in ("trialing", "active"):
        return tenant
    if tenant.status == "provisioning":
        return tenant

    s = _stripe()
    try:
        session = s.checkout.Session.retrieve(session_id)
    except Exception as exc:
        current_app.logger.warning("Could not retrieve Checkout Session %s: %s", session_id, exc)
        return tenant

    # stripe-python may return a dict-like StripeObject
    status = session.get("status") if hasattr(session, "get") else session["status"]
    if status != "complete":
        return tenant

    _on_checkout_completed(session)
    return db.session.get(Tenant, tenant.id)


def _map_status(stripe_status):
    return {
        "trialing": "trialing",
        "active": "active",
        "past_due": "past_due",
        "unpaid": "locked",
        "canceled": "canceled",
        "incomplete": "pending",
        "incomplete_expired": "canceled",
        "paused": "locked",
    }.get(stripe_status, "locked")


def _on_subscription_updated(sub):
    tenant = _tenant_from_subscription(sub)
    if tenant is None:
        return
    tenant.stripe_subscription_id = sub.get("id")
    tenant.stripe_customer_id = tenant.stripe_customer_id or sub.get("customer")
    new_status = _map_status(sub.get("status"))
    if tenant.status == "suspended":
        # Operator suspension wins until manually cleared.
        pass
    else:
        tenant.status = new_status
        if new_status == "past_due" and tenant.grace_until is None:
            tenant.grace_until = datetime.now(timezone.utc) + timedelta(days=7)
        if new_status in ("trialing", "active"):
            tenant.grace_until = None
    # Sync plan from price metadata if present.
    items = (sub.get("items") or {}).get("data") or []
    if items:
        price = items[0].get("price") or {}
        meta = price.get("metadata") or {}
        if meta.get("plan") in PLANS:
            tenant.plan = meta["plan"]
        if meta.get("interval") in ("month", "year"):
            tenant.billing_interval = meta["interval"]
    db.session.commit()


def _on_subscription_deleted(sub):
    tenant = _tenant_from_subscription(sub)
    if tenant is None:
        return
    if tenant.status != "suspended":
        tenant.status = "canceled"
    db.session.commit()


def _on_invoice_paid(invoice):
    customer = invoice.get("customer")
    tenant = Tenant.query.filter_by(stripe_customer_id=customer).first()
    if tenant is None:
        return
    if tenant.status in ("past_due", "locked"):
        tenant.status = "active"
        tenant.grace_until = None
        db.session.commit()


def _on_invoice_payment_failed(invoice):
    customer = invoice.get("customer")
    tenant = Tenant.query.filter_by(stripe_customer_id=customer).first()
    if tenant is None:
        return
    if tenant.status != "suspended":
        tenant.status = "past_due"
        if tenant.grace_until is None:
            tenant.grace_until = datetime.now(timezone.utc) + timedelta(days=7)
        db.session.commit()
