from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_babel import gettext as _
from flask_login import current_user, login_required

from app.blueprints.inventory.forms import InventoryItemForm, StockAdjustForm, StockReceiveForm
from app.constants import INVENTORY_CATEGORIES, ROLE_ADMIN, STOCK_MOVEMENT_REASON_RECEIVED
from app.extensions import db
from app.models.inventory import InventoryItem
from app.models.supplier import Supplier
from app.services.inventory import available_quantity, record_movement
from app.utils.decorators import roles_required

bp = Blueprint("inventory", __name__, url_prefix="/inventory")


def _populate_supplier_choices(form):
    suppliers = Supplier.query.filter_by(is_active=True).order_by(Supplier.name).all()
    form.supplier_id.choices = [("", "— None —")] + [(s.id, s.name) for s in suppliers]



@bp.route("/")
@login_required
def list_items():
    category = request.args.get("category", "")
    low_only = request.args.get("low_stock") == "1"
    sku = request.args.get("sku", "").strip()
    query = InventoryItem.query
    if category:
        query = query.filter_by(category=category)
    if sku:
        query = query.filter(InventoryItem.sku.ilike(sku))
        items = query.order_by(InventoryItem.name).all()
        if len(items) == 1:
            return redirect(url_for("inventory.view", item_id=items[0].id))
    else:
        items = query.order_by(InventoryItem.category, InventoryItem.name).all()
    if low_only:
        items = [i for i in items if i.is_low_stock]
    return render_template(
        "inventory/list.html",
        items=items,
        categories=INVENTORY_CATEGORIES,
        selected_category=category,
        low_only=low_only,
        sku=sku,
    )


@bp.route("/new", methods=["GET", "POST"])
@roles_required(ROLE_ADMIN)
def create():
    form = InventoryItemForm()
    _populate_supplier_choices(form)
    if form.validate_on_submit():
        item = InventoryItem()
        form.populate_obj(item)
        db.session.add(item)
        db.session.commit()
        flash(_("Material “%(name)s” created.", name=item.name), "success")
        return redirect(url_for("inventory.list_items"))
    return render_template("inventory/form.html", form=form, item=None)


@bp.route("/<int:item_id>/edit", methods=["GET", "POST"])
@roles_required(ROLE_ADMIN)
def edit(item_id):
    item = db.get_or_404(InventoryItem, item_id)
    form = InventoryItemForm(obj=item)
    _populate_supplier_choices(form)
    if request.method == "GET":
        form.supplier_id.data = item.supplier_id
    if form.validate_on_submit():
        form.populate_obj(item)  # quantity_on_hand untouched: not a form field
        db.session.commit()
        flash(_("Material “%(name)s” updated.", name=item.name), "success")
        return redirect(url_for("inventory.list_items"))
    return render_template("inventory/form.html", form=form, item=item)


@bp.route("/<int:item_id>/toggle-active", methods=["POST"])
@roles_required(ROLE_ADMIN)
def toggle_active(item_id):
    item = db.get_or_404(InventoryItem, item_id)
    item.active = not item.active
    db.session.commit()
    flash(
        _("“%(name)s” is now active.", name=item.name)
        if item.active
        else _("“%(name)s” is now inactive.", name=item.name),
        "info",
    )
    return redirect(url_for("inventory.list_items", category=request.form.get("category", "")))


@bp.route("/<int:item_id>")
@login_required
def view(item_id):
    item = db.get_or_404(InventoryItem, item_id)
    return render_template(
        "inventory/view.html",
        item=item,
        movements=item.movements,
        receive_form=StockReceiveForm(),
        adjust_form=StockAdjustForm(),
        available=available_quantity(item),
    )


@bp.route("/<int:item_id>/receive", methods=["POST"])
@roles_required(ROLE_ADMIN)
def receive(item_id):
    item = db.get_or_404(InventoryItem, item_id)
    form = StockReceiveForm()
    if form.validate_on_submit():
        record_movement(
            item, form.quantity.data, STOCK_MOVEMENT_REASON_RECEIVED, current_user, note=form.note.data
        )
        db.session.commit()
        flash(
            _("Received %(quantity)s %(unit)s of “%(name)s”.", quantity=form.quantity.data, unit=item.unit, name=item.name),
            "success",
        )
    else:
        for _field_name, errors in form.errors.items():
            for error in errors:
                flash(error, "danger")
    return redirect(url_for("inventory.view", item_id=item.id))


@bp.route("/<int:item_id>/adjust", methods=["POST"])
@roles_required(ROLE_ADMIN)
def adjust(item_id):
    item = db.get_or_404(InventoryItem, item_id)
    form = StockAdjustForm()
    if form.validate_on_submit():
        record_movement(item, form.quantity_delta.data, form.reason.data, current_user, note=form.note.data)
        db.session.commit()
        if item.quantity_on_hand < 0:
            flash(
                _(
                    "Warning: “%(name)s” stock is now negative (%(quantity)s %(unit)s).",
                    name=item.name,
                    quantity=item.quantity_on_hand,
                    unit=item.unit,
                ),
                "warning",
            )
        flash(_("Stock adjusted for “%(name)s”.", name=item.name), "info")
    else:
        for _field_name, errors in form.errors.items():
            for error in errors:
                flash(error, "danger")
    return redirect(url_for("inventory.view", item_id=item.id))
