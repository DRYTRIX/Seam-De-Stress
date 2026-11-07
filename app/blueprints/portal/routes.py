from datetime import date
from decimal import Decimal

from flask import Blueprint, flash, g, redirect, render_template, url_for
from flask_babel import gettext as _

from app.blueprints.portal.forms import PortalMessageForm
from app.extensions import db, limiter
from app.models.appointment import Appointment
from app.models.order import Order
from app.models.portal_message import PORTAL_MSG_CLIENT_TO_SHOP, PortalMessage
from app.models.settings import Settings

bp = Blueprint("portal", __name__, url_prefix="/portal")


def _payment_url(settings, order):
    template = (settings.payment_link_template or "").strip()
    if not template or order.balance_due <= Decimal("0.00"):
        return None
    try:
        return template.format(amount=f"{order.balance_due:.2f}", reference=order.code)
    except (KeyError, ValueError):
        return None


@bp.route("/<token>", methods=["GET"])
@limiter.limit("60 per hour")
def view(token):
    order = Order.query.filter_by(portal_token=token, portal_revoked=False).first()
    if order is None or order.deleted_at is not None:
        return render_template("portal/invalid.html"), 404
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
        settings=settings,
        next_appointment=next_appointment,
        payment_url=_payment_url(settings, order),
        messages=messages,
        form=form,
    )


@bp.route("/<token>/messages", methods=["POST"])
@limiter.limit("30 per hour")
def post_message(token):
    order = Order.query.filter_by(portal_token=token, portal_revoked=False).first()
    if order is None or order.deleted_at is not None:
        return render_template("portal/invalid.html"), 404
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
