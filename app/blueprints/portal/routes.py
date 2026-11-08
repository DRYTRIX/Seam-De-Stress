from datetime import date
from decimal import Decimal

from flask import Blueprint, flash, g, redirect, render_template, url_for
from flask_babel import gettext as _

from app.blueprints.portal.forms import PortalMessageForm
from app.extensions import db, limiter
from app.models.appointment import Appointment
from app.models.order import Order
from app.models.payment import OnlinePayment
from app.models.portal_message import PORTAL_MSG_CLIENT_TO_SHOP, PortalMessage
from app.models.settings import Settings
from app.services import mollie

bp = Blueprint("portal", __name__, url_prefix="/portal")


def _payment_url(settings, order):
    template = (settings.payment_link_template or "").strip()
    if not template or order.balance_due <= Decimal("0.00"):
        return None
    try:
        return template.format(amount=f"{order.balance_due:.2f}", reference=order.code)
    except (KeyError, ValueError):
        return None


def _load_portal_order(token):
    order = Order.query.filter_by(portal_token=token, portal_revoked=False).first()
    if order is None or order.deleted_at is not None:
        return None
    return order


def _portal_branding(settings=None):
    settings = settings or Settings.get_solo()
    shop_name = settings.company_name
    tenant = getattr(g, "tenant", None)
    if not shop_name and tenant is not None:
        shop_name = tenant.name
    shop_logo_url = None
    if settings.logo_file_id:
        shop_logo_url = url_for("main.stored_file", file_id=settings.logo_file_id)
    return dict(settings=settings, shop_name=shop_name, shop_logo_url=shop_logo_url)


@bp.route("/<token>", methods=["GET"])
@limiter.limit("60 per hour")
def view(token):
    order = _load_portal_order(token)
    if order is None:
        try:
            branding = _portal_branding()
        except Exception:
            db.session.rollback()
            branding = dict(settings=None, shop_name=None, shop_logo_url=None)
        return render_template("portal/invalid.html", **branding), 404
    g.portal_locale = order.client.preferred_language
    settings = Settings.get_solo()
    next_appointment = (
        Appointment.query.filter(
            Appointment.order_id == order.id,
            Appointment.confirmed.is_(True),
            Appointment.date >= date.today(),
        )
        .order_by(Appointment.date, Appointment.start_time)
        .first()
    )
    messages = (
        PortalMessage.query.filter_by(order_id=order.id)
        .order_by(PortalMessage.created_at)
        .all()
    )
    form = PortalMessageForm()
    return render_template(
        "portal/order.html",
        order=order,
        next_appointment=next_appointment,
        payment_url=_payment_url(settings, order),
        mollie_enabled=mollie.is_configured(),
        messages=messages,
        form=form,
        **_portal_branding(settings),
    )


@bp.route("/<token>/pay", methods=["POST"])
@limiter.limit("20 per hour")
def pay(token):
    order = _load_portal_order(token)
    if order is None:
        return render_template("portal/invalid.html", **_portal_branding()), 404
    g.portal_locale = order.client.preferred_language
    if order.balance_due <= Decimal("0.00"):
        flash(_("This order is already paid."), "info")
        return redirect(url_for("portal.view", token=token))
    if not mollie.is_configured():
        flash(_("Online payment is not available right now."), "warning")
        return redirect(url_for("portal.view", token=token))
    try:
        payment = mollie.create_payment(order, order.balance_due)
    except Exception as exc:
        flash(_("Could not start payment: %(error)s", error=str(exc)), "danger")
        return redirect(url_for("portal.view", token=token))

    checkout_url = getattr(payment, "checkout_url", None) or (
        payment.get("checkout_url") if isinstance(payment, dict) else None
    )
    if hasattr(payment, "_links"):
        links = payment._links
        checkout_url = checkout_url or getattr(getattr(links, "checkout", None), "href", None)
    provider_id = getattr(payment, "id", None) or payment.get("id")
    amount = order.balance_due
    db.session.add(
        OnlinePayment(
            order_id=order.id,
            provider="mollie",
            provider_payment_id=provider_id,
            amount=amount,
            status=getattr(payment, "status", None) or payment.get("status") or "open",
            checkout_url=checkout_url,
        )
    )
    db.session.commit()
    if not checkout_url:
        flash(_("Payment created but no checkout URL was returned."), "danger")
        return redirect(url_for("portal.view", token=token))
    return redirect(checkout_url)


@bp.route("/<token>/messages", methods=["POST"])
@limiter.limit("30 per hour")
def post_message(token):
    order = _load_portal_order(token)
    if order is None:
        return render_template("portal/invalid.html", **_portal_branding()), 404
    g.portal_locale = order.client.preferred_language
    form = PortalMessageForm()
    if form.validate_on_submit():
        db.session.add(
            PortalMessage(
                order_id=order.id,
                direction=PORTAL_MSG_CLIENT_TO_SHOP,
                body=form.body.data.strip(),
            )
        )
        db.session.commit()
        flash(_("Message sent."), "success")
    else:
        for errors in form.errors.values():
            for error in errors:
                flash(error, "danger")
    return redirect(url_for("portal.view", token=token))
