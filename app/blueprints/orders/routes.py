from datetime import date, datetime, timezone

from flask import (
    Blueprint,
    abort,
    flash,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    url_for,
)
from flask_babel import gettext as _
from flask_login import current_user, login_required
from sqlalchemy import func
from sqlalchemy.orm import selectinload

from app.blueprints.orders.forms import (
    GarmentForm,
    OrderEditForm,
    OrderForm,
    OrderLineForm,
    StaffPortalMessageForm,
)
from app.constants import (
    ACTIVE_ORDER_STATUSES,
    ORDER_STATUS_CANCELLED,
    ORDER_STATUS_PICKED_UP,
    ORDER_STATUSES,
    PAYMENT_STATUSES,
    ROLE_ADMIN,
    next_order_status,
)
from app.extensions import db
from app.models.catalog import ServiceCatalogItem
from app.models.client import Client
from app.models.inventory import InventoryItem
from app.models.order import (
    Garment,
    GarmentPhoto,
    Order,
    OrderLine,
    OrderStatusLog,
    generate_portal_token,
)
from app.models.portal_message import (
    PORTAL_MSG_CLIENT_TO_SHOP,
    PORTAL_MSG_SHOP_TO_CLIENT,
    PortalMessage,
)
from app.models.settings import Settings
from app.models.user import User
from app.services.inventory import (
    InsufficientStockError,
    clear_order_line_stock,
    release_reservation,
    reserve_order_line,
)
from app.services.notifications import CHANNELS, notify_order_ready, resend_notification
from app.services.orders import change_order_status
from app.services.planning import get_daily_loads, suggest_work_day
from app.utils.decorators import roles_required
from app.utils.qr import qr_data_uri
from app.utils.uploads import (
    allowed_file,
    delete_garment_photo_files,
    save_garment_photo,
    upload_size_hint,
)

bp = Blueprint("orders", __name__, url_prefix="/orders")


def _populate_staff_choices(form):
    staff = User.query.filter(User.is_active_flag.is_(True)).order_by(User.full_name).all()
    form.assigned_staff_id.choices = [("", "— Unassigned —")] + [
        (u.id, u.full_name) for u in staff
    ]


def _populate_client_choices(form, preselected_id=None):
    clients = Client.query.filter_by(is_active=True).order_by(Client.name).all()
    form.client_id.choices = [(c.id, f"{c.name} — {c.phone}" if c.phone else c.name) for c in clients]
    if preselected_id is not None and request.method == "GET":
        form.client_id.data = preselected_id


def _populate_catalog_choices(form):
    """Active catalog items, grouped by category and ordered most-used first within it."""
    usage_counts = dict(
        db.session.query(OrderLine.catalog_item_id, func.count(OrderLine.id))
        .group_by(OrderLine.catalog_item_id)
        .all()
    )
    items = ServiceCatalogItem.query.filter_by(active=True).all()
    items.sort(key=lambda i: (i.category, -usage_counts.get(i.id, 0), i.name))
    form.catalog_item_id.choices = [("", "— Custom line —")] + [(item.id, item.name) for item in items]
    return items


def _populate_inventory_choices(form):
    """Active inventory items, grouped by category and ordered most-used first within it."""
    from app.services.inventory import available_quantity

    usage_counts = dict(
        db.session.query(OrderLine.inventory_item_id, func.count(OrderLine.id))
        .group_by(OrderLine.inventory_item_id)
        .all()
    )
    items = InventoryItem.query.filter_by(active=True).all()
    items.sort(key=lambda i: (i.category, -usage_counts.get(i.id, 0), i.name))
    # Annotate for templates that show available stock next to the name.
    for item in items:
        item._available_qty = available_quantity(item)
    form.inventory_item_id.choices = [("", "— Custom line —")] + [
        (item.id, f"{item.name} ({item._available_qty} avail)") for item in items
    ]
    return items


def _parse_order_code(q):
    cleaned = q.strip().upper().replace("SDS-", "").replace("SDS", "")
    try:
        return int(cleaned)
    except ValueError:
        return None


def _get_order_garment(order_id, garment_id):
    order = db.get_or_404(Order, order_id)
    garment = db.get_or_404(Garment, garment_id)
    if garment.order_id != order.id:
        abort(404)
    return order, garment


@bp.route("/")
@login_required
def list_orders():
    status = request.args.get("status", "")
    q = request.args.get("q", "").strip()
    query = Order.query.join(Client).filter(Order.deleted_at.is_(None))
    if status:
        query = query.filter(Order.status == status)
    if q:
        order_id = _parse_order_code(q)
        if order_id is not None:
            query = query.filter(Order.id == order_id)
        else:
            query = query.filter(Client.name.ilike(f"%{q}%"))
    orders = query.order_by(Order.intake_date.desc(), Order.id.desc()).all()
    return render_template("orders/list.html", orders=orders, status=status, q=q, statuses=ORDER_STATUSES)


@bp.route("/new", methods=["GET", "POST"])
@login_required
def create():
    form = OrderForm()
    _populate_client_choices(form, preselected_id=request.args.get("client_id", type=int))

    settings = Settings.get_solo()
    if form.validate_on_submit():
        order = Order(
            client_id=form.client_id.data,
            promised_date=form.promised_date.data,
            scheduled_date=form.scheduled_date.data,
            express=form.express.data,
            internal_notes=form.internal_notes.data,
        )
        if order.promised_date is None and order.scheduled_date is None:
            suggested = suggest_work_day(order, settings)
            if suggested is not None:
                order.promised_date = suggested
        db.session.add(order)
        db.session.flush()
        db.session.add(
            OrderStatusLog(order_id=order.id, user_id=current_user.id, from_status=None, to_status=order.status)
        )
        db.session.commit()
        flash(_("Order %(code)s created — add garments below.", code=order.code), "success")
        return redirect(url_for("orders.view", order_id=order.id))

    if not form.promised_date.data:
        stub = Order(client_id=form.client_id.data or 0)
        suggested = suggest_work_day(stub, settings)
        if suggested is not None:
            form.promised_date.data = suggested

    upcoming_loads = get_daily_loads(date.today(), 14, settings)
    recent_ids = [
        row[0]
        for row in (
            db.session.query(Order.client_id, func.max(Order.created_at).label("latest"))
            .group_by(Order.client_id)
            .order_by(func.max(Order.created_at).desc())
            .limit(8)
            .all()
        )
    ]
    recent_clients = []
    if recent_ids:
        by_id = {
            c.id: c
            for c in Client.query.filter(
                Client.id.in_(recent_ids),
                Client.anonymized_at.is_(None),
                Client.is_active.is_(True),
            )
        }
        recent_clients = [by_id[i] for i in recent_ids if i in by_id]
    return render_template(
        "orders/form.html",
        form=form,
        upcoming_loads=upcoming_loads,
        recent_clients=recent_clients,
    )


@bp.route("/<int:order_id>")
@login_required
def view(order_id):
    order = (
        Order.query.options(
            selectinload(Order.client),
            selectinload(Order.garments).selectinload(Garment.lines).selectinload(OrderLine.catalog_item),
            selectinload(Order.garments).selectinload(Garment.lines).selectinload(OrderLine.inventory_item),
            selectinload(Order.garments).selectinload(Garment.photos),
            selectinload(Order.notifications),
            selectinload(Order.online_payments),
        )
        .filter_by(id=order_id)
        .first_or_404()
    )
    if order.deleted_at is not None:
        abort(404)
    garment_form = GarmentForm()
    line_form = OrderLineForm()
    catalog_items = _populate_catalog_choices(line_form)
    inventory_items = _populate_inventory_choices(line_form)
    suggested_date = None
    if order.status in ACTIVE_ORDER_STATUSES:
        suggested_date = suggest_work_day(order, Settings.get_solo())
    unread_client_messages = sum(
        1
        for m in order.portal_messages
        if m.direction == PORTAL_MSG_CLIENT_TO_SHOP and m.read_at is None
    )
    return render_template(
        "orders/view.html",
        order=order,
        garment_form=garment_form,
        line_form=line_form,
        catalog_items=catalog_items,
        inventory_items=inventory_items,
        next_status=next_order_status(order.status),
        suggested_date=suggested_date,
        unread_client_messages=unread_client_messages,
    )


@bp.route("/<int:order_id>/totals")
@login_required
def totals_partial(order_id):
    order = db.get_or_404(Order, order_id)
    if order.deleted_at is not None:
        abort(404)
    return render_template("orders/_totals.html", order=order)


@bp.route("/<int:order_id>/edit", methods=["GET", "POST"])
@login_required
def edit(order_id):
    order = db.get_or_404(Order, order_id)
    form = OrderEditForm(obj=order)
    _populate_staff_choices(form)
    if form.validate_on_submit():
        order.promised_date = form.promised_date.data
        order.scheduled_date = form.scheduled_date.data
        order.assigned_staff_id = form.assigned_staff_id.data
        order.discount_rate = form.discount_rate.data
        order.discount_fixed = form.discount_fixed.data
        order.express = form.express.data
        order.internal_notes = form.internal_notes.data
        order.sync_payment_status()
        db.session.commit()
        flash(_("Order %(code)s updated.", code=order.code), "success")
        return redirect(url_for("orders.view", order_id=order.id))

    suggested_date = None
    if order.status in ACTIVE_ORDER_STATUSES:
        suggested_date = suggest_work_day(order, Settings.get_solo())
    return render_template("orders/edit_form.html", form=form, order=order, suggested_date=suggested_date)


@bp.route("/<int:order_id>/status", methods=["POST"])
@login_required
def update_status(order_id):
    order = db.get_or_404(Order, order_id)
    if order.deleted_at is not None:
        abort(404)
    new_status = request.form.get("status")
    if new_status not in dict(ORDER_STATUSES):
        abort(400)
    previous = order.status
    ok, detail = change_order_status(order, new_status, current_user)
    if not ok:
        flash(_("That status change is not allowed."), "warning")
        return redirect(url_for("orders.view", order_id=order.id))
    if new_status != previous:
        flash(
            _("Order %(code)s marked as %(status)s.", code=order.code, status=dict(ORDER_STATUSES)[new_status]),
            "success",
        )
        if detail == ("sent", None):
            flash(_("Client notified automatically."), "info")
        elif isinstance(detail, tuple) and detail[0] == "failed":
            flash(_("Auto-notify failed: %(error)s", error=detail[1]), "warning")
    return redirect(url_for("orders.view", order_id=order.id))


@bp.route("/<int:order_id>/delete", methods=["POST"])
@roles_required(ROLE_ADMIN)
def delete_order(order_id):
    order = db.get_or_404(Order, order_id)
    if order.deleted_at is not None:
        abort(404)
    if order.status != ORDER_STATUS_CANCELLED or order.invoice_id is not None:
        flash(_("Only cancelled, uninvoiced orders can be deleted."), "warning")
        return redirect(url_for("orders.view", order_id=order.id))
    order.deleted_at = datetime.now(timezone.utc)
    order.portal_revoked = True
    db.session.commit()
    flash(_("Order %(code)s deleted.", code=order.code), "info")
    return redirect(url_for("orders.list_orders"))


@bp.route("/<int:order_id>/reschedule", methods=["POST"])
@login_required
def reschedule(order_id):
    """Drag-and-drop target from the Planning calendar — a JSON endpoint,
    unlike every other mutating route in this app, since the calendar reloads
    the page itself on success rather than following a redirect."""
    order = db.get_or_404(Order, order_id)
    if order.status in (ORDER_STATUS_CANCELLED, ORDER_STATUS_PICKED_UP):
        return jsonify(error=_("This order can no longer be rescheduled.")), 400

    payload = request.get_json(silent=True) or {}
    try:
        new_date = date.fromisoformat(payload.get("scheduled_date", ""))
    except ValueError:
        return jsonify(error=_("Invalid date.")), 400

    order.scheduled_date = new_date
    db.session.commit()
    return jsonify(ok=True)


@bp.route("/<int:order_id>/payment-status", methods=["POST"])
@login_required
def update_payment_status(order_id):
    """Record a payment amount (preferred) or set absolute amount_paid."""
    order = db.get_or_404(Order, order_id)
    if order.deleted_at is not None:
        abort(404)
    from decimal import Decimal, InvalidOperation

    raw_amount = request.form.get("amount_paid", "").strip()
    raw_add = request.form.get("payment_amount", "").strip()
    try:
        if raw_add:
            order.record_payment(Decimal(raw_add))
        elif raw_amount:
            order.amount_paid = Decimal(raw_amount)
            order.sync_payment_status()
        else:
            # Legacy select still accepted for older templates/tests.
            new_status = request.form.get("payment_status")
            if new_status not in dict(PAYMENT_STATUSES):
                abort(400)
            if new_status == "paid":
                order.amount_paid = order.total
            elif new_status == "unpaid":
                order.amount_paid = Decimal("0.00")
            order.payment_status = new_status
            if new_status == "partially_paid" and order.amount_paid <= 0 and order.total > 0:
                order.amount_paid = (order.total / 2).quantize(Decimal("0.01"))
            order.sync_payment_status()
    except (InvalidOperation, ValueError):
        flash(_("Invalid payment amount."), "danger")
        return redirect(url_for("orders.view", order_id=order.id))

    db.session.commit()
    flash(
        _("Payment updated — %(status)s (balance %(balance)s).", status=dict(PAYMENT_STATUSES)[order.payment_status], balance=str(order.balance_due)),
        "info",
    )
    return redirect(url_for("orders.view", order_id=order.id))


@bp.route("/<int:order_id>/garments/new", methods=["GET", "POST"])
@login_required
def create_garment(order_id):
    order = db.get_or_404(Order, order_id)
    form = GarmentForm()
    if form.validate_on_submit():
        garment = Garment(
            order_id=order.id,
            garment_type=form.garment_type.data,
            color=form.color.data,
            brand=form.brand.data,
            description=form.description.data,
            measurements_notes=form.measurements_notes.data,
            measurement_bust=form.measurement_bust.data,
            measurement_waist=form.measurement_waist.data,
            measurement_hips=form.measurement_hips.data,
            measurement_length=form.measurement_length.data,
            measurement_inseam=form.measurement_inseam.data,
            measurement_sleeve=form.measurement_sleeve.data,
        )
        db.session.add(garment)
        db.session.flush()
        _attach_photo_if_present(form, garment)
        db.session.commit()
        flash(_("Garment added."), "success")
        return redirect(url_for("orders.view", order_id=order.id))
    return render_template("orders/garment_form.html", form=form, order=order, garment=None)


@bp.route("/<int:order_id>/garments/<int:garment_id>/edit", methods=["GET", "POST"])
@login_required
def edit_garment(order_id, garment_id):
    order, garment = _get_order_garment(order_id, garment_id)
    form = GarmentForm(obj=garment)
    if form.validate_on_submit():
        garment.garment_type = form.garment_type.data
        garment.color = form.color.data
        garment.brand = form.brand.data
        garment.description = form.description.data
        garment.measurements_notes = form.measurements_notes.data
        garment.measurement_bust = form.measurement_bust.data
        garment.measurement_waist = form.measurement_waist.data
        garment.measurement_hips = form.measurement_hips.data
        garment.measurement_length = form.measurement_length.data
        garment.measurement_inseam = form.measurement_inseam.data
        garment.measurement_sleeve = form.measurement_sleeve.data
        _attach_photo_if_present(form, garment)
        db.session.commit()
        flash(_("Garment updated."), "success")
        return redirect(url_for("orders.view", order_id=order.id))
    return render_template("orders/garment_form.html", form=form, order=order, garment=garment)


def _attach_photo_if_present(form, garment):
    photo_file = form.photo.data
    if photo_file and getattr(photo_file, "filename", None) and allowed_file(photo_file.filename):
        from app.saas.limits import LimitExceeded, assert_storage_available, flash_limit_error

        try:
            assert_storage_available(extra_bytes=upload_size_hint(photo_file))
        except LimitExceeded as exc:
            flash_limit_error(exc)
            return
        full_file, thumb_file = save_garment_photo(photo_file, garment_id=garment.id)
        db.session.add(
            GarmentPhoto(
                garment_id=garment.id,
                file_id=full_file.id,
                thumbnail_file_id=thumb_file.id,
            )
        )


@bp.route("/<int:order_id>/garments/<int:garment_id>/delete", methods=["POST"])
@login_required
def delete_garment(order_id, garment_id):
    order, garment = _get_order_garment(order_id, garment_id)
    for photo in list(garment.photos):
        delete_garment_photo_files(photo)
    db.session.expire(garment, ["photos"])
    db.session.delete(garment)
    db.session.commit()
    flash(_("Garment removed."), "info")
    return redirect(url_for("orders.view", order_id=order.id))


@bp.route("/<int:order_id>/garments/<int:garment_id>/photos/<int:photo_id>/delete", methods=["POST"])
@login_required
def delete_photo(order_id, garment_id, photo_id):
    order, garment = _get_order_garment(order_id, garment_id)
    photo = db.get_or_404(GarmentPhoto, photo_id)
    if photo.garment_id != garment.id:
        abort(404)
    delete_garment_photo_files(photo)
    db.session.commit()
    flash(_("Photo removed."), "info")
    return redirect(url_for("orders.edit_garment", order_id=order.id, garment_id=garment.id))


@bp.route("/<int:order_id>/garments/<int:garment_id>/lines", methods=["POST"])
@login_required
def create_line(order_id, garment_id):
    order, garment = _get_order_garment(order_id, garment_id)
    form = OrderLineForm()
    _populate_catalog_choices(form)
    _populate_inventory_choices(form)
    if form.validate_on_submit():
        line = OrderLine(
            garment_id=garment.id,
            catalog_item_id=form.catalog_item_id.data,
            inventory_item_id=form.inventory_item_id.data,
            description=form.description.data,
            quantity=form.quantity.data,
            unit_price=form.unit_price.data,
            vat_rate=form.vat_rate.data,
            line_discount_rate=form.line_discount_rate.data,
            custom_estimated_minutes=form.custom_estimated_minutes.data,
            notes=form.notes.data,
        )
        db.session.add(line)
        db.session.flush()
        if line.inventory_item_id:
            try:
                reserve_order_line(line, current_user)
            except InsufficientStockError as exc:
                db.session.rollback()
                flash(
                    _(
                        "Not enough stock of “%(name)s” (available %(available)s).",
                        name=exc.item.name,
                        available=exc.available,
                    ),
                    "danger",
                )
                return redirect(url_for("orders.view", order_id=order.id))
        db.session.commit()
        flash(_("Alteration added."), "success")
        if request.headers.get("HX-Request"):
            return render_template("orders/_totals.html", order=order), 200, {"HX-Redirect": url_for("orders.view", order_id=order.id)}
    else:
        for field_name, errors in form.errors.items():
            label = getattr(form, field_name).label.text
            for error in errors:
                flash(f"{label}: {error}", "danger")
    return redirect(url_for("orders.view", order_id=order.id))


@bp.route("/<int:order_id>/garments/<int:garment_id>/lines/<int:line_id>/edit", methods=["GET", "POST"])
@login_required
def edit_line(order_id, garment_id, line_id):
    order, garment = _get_order_garment(order_id, garment_id)
    line = db.get_or_404(OrderLine, line_id)
    if line.garment_id != garment.id:
        abort(404)

    form = OrderLineForm(obj=line)
    catalog_items = _populate_catalog_choices(form)
    inventory_items = _populate_inventory_choices(form)
    if request.method == "GET":
        form.catalog_item_id.data = line.catalog_item_id
        form.inventory_item_id.data = line.inventory_item_id

    if form.validate_on_submit():
        old_inventory_item_id = line.inventory_item_id
        old_quantity = line.quantity

        if old_inventory_item_id and (
            old_inventory_item_id != form.inventory_item_id.data or old_quantity != form.quantity.data
        ):
            # Drop prior reservation / any legacy consumption before re-binding.
            clear_order_line_stock(line, current_user)

        line.catalog_item_id = form.catalog_item_id.data
        line.inventory_item_id = form.inventory_item_id.data
        line.description = form.description.data
        line.quantity = form.quantity.data
        line.unit_price = form.unit_price.data
        line.vat_rate = form.vat_rate.data
        line.line_discount_rate = form.line_discount_rate.data
        line.custom_estimated_minutes = form.custom_estimated_minutes.data
        line.notes = form.notes.data

        try:
            if line.inventory_item_id:
                reserve_order_line(line, current_user)
            else:
                release_reservation(line)
        except InsufficientStockError as exc:
            db.session.rollback()
            flash(
                _(
                    "Not enough stock of “%(name)s” (available %(available)s).",
                    name=exc.item.name,
                    available=exc.available,
                ),
                "danger",
            )
            return redirect(url_for("orders.view", order_id=order.id))

        db.session.commit()
        flash(_("Alteration updated."), "success")
        return redirect(url_for("orders.view", order_id=order.id))
    return render_template(
        "orders/line_form.html",
        form=form,
        order=order,
        garment=garment,
        line=line,
        catalog_items=catalog_items,
        inventory_items=inventory_items,
    )


@bp.route("/<int:order_id>/garments/<int:garment_id>/lines/<int:line_id>/delete", methods=["POST"])
@login_required
def delete_line(order_id, garment_id, line_id):
    order, garment = _get_order_garment(order_id, garment_id)
    line = db.get_or_404(OrderLine, line_id)
    if line.garment_id != garment.id:
        abort(404)
    if line.inventory_item_id:
        clear_order_line_stock(line, current_user)
    db.session.delete(line)
    db.session.commit()
    flash(_("Alteration removed."), "info")
    return redirect(url_for("orders.view", order_id=order.id))


@bp.route("/<int:order_id>/garments/<int:garment_id>/ticket")
@login_required
def garment_ticket(order_id, garment_id):
    order, garment = _get_order_garment(order_id, garment_id)
    qr = qr_data_uri(url_for("orders.view", order_id=order.id, _external=True))
    return render_template("orders/ticket.html", order=order, garment=garment, qr_data_uri=qr)


@bp.route("/<int:order_id>/tickets")
@login_required
def order_tickets(order_id):
    order = db.get_or_404(Order, order_id)
    qr = qr_data_uri(url_for("orders.view", order_id=order.id, _external=True))
    return render_template("orders/tickets_a4.html", order=order, qr_data_uri=qr)


@bp.route("/<int:order_id>/receipt")
@login_required
def receipt(order_id):
    order = db.get_or_404(Order, order_id)
    portal_qr = None
    if order.portal_active:
        portal_qr = qr_data_uri(url_for("portal.view", token=order.portal_token, _external=True))
    settings = Settings.get_solo()
    # This document goes home with the client, so it's in their language —
    # not whichever staff member happened to print it.
    g.portal_locale = order.client.preferred_language
    return render_template("orders/receipt.html", order=order, portal_qr_data_uri=portal_qr, settings=settings)


@bp.route("/<int:order_id>/portal/revoke", methods=["POST"])
@login_required
def revoke_portal(order_id):
    order = db.get_or_404(Order, order_id)
    order.portal_revoked = True
    db.session.commit()
    flash(_("Client portal link revoked."), "info")
    return redirect(url_for("orders.view", order_id=order.id))


@bp.route("/<int:order_id>/portal/regenerate", methods=["POST"])
@login_required
def regenerate_portal(order_id):
    order = db.get_or_404(Order, order_id)
    order.portal_token = generate_portal_token()
    order.portal_revoked = False
    db.session.commit()
    flash(_("New client portal link generated — the old one no longer works."), "success")
    return redirect(url_for("orders.view", order_id=order.id))


@bp.route("/<int:order_id>/notify", methods=["POST"])
@login_required
def notify_client(order_id):
    order = db.get_or_404(Order, order_id)
    client = order.client
    channel = request.form.get("channel", "email")
    if channel not in CHANNELS:
        abort(400)
    recipient_on_file = client.email if channel == "email" else client.phone

    if not client.consent_notifications:
        flash(_("%(name)s has opted out of notifications.", name=client.name), "warning")
    elif not recipient_on_file:
        flash(
            _("%(name)s has no email address on file.", name=client.name)
            if channel == "email"
            else _("%(name)s has no phone number on file.", name=client.name),
            "warning",
        )
    else:
        log = notify_order_ready(order, channel=channel)
        if log.status == "sent":
            if channel == "email":
                flash(
                    _("Notification accepted by provider for %(name)s (email).", name=client.name),
                    "success",
                )
            elif channel == "sms":
                flash(
                    _("Notification accepted by provider for %(name)s (SMS).", name=client.name),
                    "success",
                )
            else:
                flash(
                    _("Notification accepted by provider for %(name)s (WhatsApp).", name=client.name),
                    "success",
                )
        else:
            flash(_("Could not send the notification: %(error)s", error=log.error_message), "danger")
    return redirect(url_for("orders.view", order_id=order.id))


@bp.route("/<int:order_id>/notifications/<int:log_id>/resend", methods=["POST"])
@login_required
def resend_notification_log(order_id, log_id):
    from app.models.order import NotificationLog

    order = db.get_or_404(Order, order_id)
    if order.deleted_at is not None:
        abort(404)
    log = db.get_or_404(NotificationLog, log_id)
    if log.order_id != order.id:
        abort(404)
    client = order.client
    if not client.consent_notifications:
        flash(_("%(name)s has opted out of notifications.", name=client.name), "warning")
        return redirect(url_for("orders.view", order_id=order.id))
    recipient = client.email if log.channel == "email" else client.phone
    if not recipient:
        flash(_("No recipient on file for that channel."), "warning")
        return redirect(url_for("orders.view", order_id=order.id))
    new_log = resend_notification(log)
    if new_log.status == "sent":
        flash(_("Notification resent — accepted by provider."), "success")
    else:
        flash(_("Resend failed: %(error)s", error=new_log.error_message), "danger")
    return redirect(url_for("orders.view", order_id=order.id))


@bp.route("/<int:order_id>/messages", methods=["GET", "POST"])
@login_required
def messages(order_id):
    order = db.get_or_404(Order, order_id)
    if order.deleted_at is not None:
        abort(404)
    form = StaffPortalMessageForm()
    if form.validate_on_submit():
        db.session.add(
            PortalMessage(
                order_id=order.id,
                direction=PORTAL_MSG_SHOP_TO_CLIENT,
                body=form.body.data.strip(),
            )
        )
        db.session.commit()
        flash(_("Reply sent."), "success")
        if form.notify_client.data and order.client.consent_notifications and order.client.email:
            subject = _("New message about order %(code)s", code=order.code)
            body = _(
                "Hi %(name)s,\n\nYou have a new message about order %(code)s:\n\n%(message)s\n\n",
                name=order.client.name,
                code=order.code,
                message=form.body.data.strip(),
            )
            if order.portal_active:
                body += url_for("portal.view", token=order.portal_token, _external=True) + "\n"
            try:
                CHANNELS["email"].send(to=order.client.email, subject=subject, body=body)
            except Exception as exc:
                flash(_("Could not email the client: %(error)s", error=str(exc)), "warning")
        return redirect(url_for("orders.messages", order_id=order.id))

    now = datetime.now(timezone.utc)
    for msg in order.portal_messages:
        if msg.direction == PORTAL_MSG_CLIENT_TO_SHOP and msg.read_at is None:
            msg.read_at = now
    db.session.commit()

    return render_template("orders/messages.html", order=order, form=form, messages=order.portal_messages)
