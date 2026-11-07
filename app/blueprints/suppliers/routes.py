from decimal import Decimal, InvalidOperation

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_babel import gettext as _
from flask_login import current_user

from app.blueprints.suppliers.forms import PurchaseOrderForm, SupplierForm
from app.constants import (
    PO_STATUS_CANCELLED,
    PO_STATUS_ORDERED,
    PO_STATUS_RECEIVED,
    PO_STATUSES,
    ROLE_ADMIN,
    STOCK_MOVEMENT_REASON_RECEIVED,
)
from app.extensions import db
from app.models.inventory import InventoryItem
from app.models.supplier import PurchaseOrder, PurchaseOrderLine, Supplier
from app.services.inventory import record_movement
from app.utils.decorators import roles_required

bp = Blueprint("suppliers", __name__, url_prefix="/suppliers")


def _inventory_choices(include_inactive=False):
    query = InventoryItem.query
    if not include_inactive:
        query = query.filter_by(active=True)
    items = query.order_by(InventoryItem.category, InventoryItem.name).all()
    return [(i.id, f"{i.name} ({i.sku})" if i.sku else i.name) for i in items]


def _populate_line_choices(form):
    choices = _inventory_choices()
    for line_form in form.lines:
        line_form.inventory_item_id.choices = choices


@bp.route("/")
@roles_required(ROLE_ADMIN)
def list_suppliers():
    show_inactive = request.args.get("inactive") == "1"
    query = Supplier.query
    if not show_inactive:
        query = query.filter(Supplier.is_active.is_(True))
    suppliers = query.order_by(Supplier.name).all()
    return render_template(
        "suppliers/list.html", suppliers=suppliers, show_inactive=show_inactive
    )


@bp.route("/new", methods=["GET", "POST"])
@roles_required(ROLE_ADMIN)
def create():
    form = SupplierForm()
    if form.validate_on_submit():
        supplier = Supplier()
        form.populate_obj(supplier)
        db.session.add(supplier)
        db.session.commit()
        flash(_("Supplier “%(name)s” created.", name=supplier.name), "success")
        return redirect(url_for("suppliers.view", supplier_id=supplier.id))
    return render_template("suppliers/form.html", form=form, supplier=None)


@bp.route("/<int:supplier_id>")
@roles_required(ROLE_ADMIN)
def view(supplier_id):
    supplier = db.get_or_404(Supplier, supplier_id)
    return render_template("suppliers/view.html", supplier=supplier)


@bp.route("/<int:supplier_id>/edit", methods=["GET", "POST"])
@roles_required(ROLE_ADMIN)
def edit(supplier_id):
    supplier = db.get_or_404(Supplier, supplier_id)
    form = SupplierForm(obj=supplier)
    if form.validate_on_submit():
        form.populate_obj(supplier)
        db.session.commit()
        flash(_("Supplier “%(name)s” updated.", name=supplier.name), "success")
        return redirect(url_for("suppliers.view", supplier_id=supplier.id))
    return render_template("suppliers/form.html", form=form, supplier=supplier)


@bp.route("/<int:supplier_id>/toggle-active", methods=["POST"])
@roles_required(ROLE_ADMIN)
def toggle_active(supplier_id):
    supplier = db.get_or_404(Supplier, supplier_id)
    supplier.is_active = not supplier.is_active
    db.session.commit()
    flash(
        _("“%(name)s” is now active.", name=supplier.name)
        if supplier.is_active
        else _("“%(name)s” is now inactive.", name=supplier.name),
        "info",
    )
    return redirect(url_for("suppliers.list_suppliers"))


@bp.route("/purchase-orders/")
@roles_required(ROLE_ADMIN)
def list_purchase_orders():
    status = request.args.get("status", "")
    query = PurchaseOrder.query
    if status:
        query = query.filter_by(status=status)
    orders = query.order_by(PurchaseOrder.order_date.desc(), PurchaseOrder.id.desc()).all()
    return render_template(
        "suppliers/po_list.html",
        purchase_orders=orders,
        statuses=PO_STATUSES,
        selected_status=status,
    )


@bp.route("/<int:supplier_id>/purchase-orders/new", methods=["GET", "POST"])
@roles_required(ROLE_ADMIN)
def create_purchase_order(supplier_id):
    supplier = db.get_or_404(Supplier, supplier_id)
    form = PurchaseOrderForm()
    _populate_line_choices(form)
    if form.validate_on_submit():
        po = PurchaseOrder(
            supplier_id=supplier.id,
            order_date=form.order_date.data,
            expected_date=form.expected_date.data,
            status=form.status.data,
            notes=form.notes.data,
        )
        db.session.add(po)
        db.session.flush()
        for line_form in form.lines:
            if not line_form.inventory_item_id.data:
                continue
            db.session.add(
                PurchaseOrderLine(
                    purchase_order_id=po.id,
                    inventory_item_id=line_form.inventory_item_id.data,
                    quantity=line_form.quantity.data,
                    unit_cost=line_form.unit_cost.data,
                    vat_rate=line_form.vat_rate.data,
                )
            )
        db.session.commit()
        flash(_("Purchase order %(code)s created.", code=po.code), "success")
        return redirect(url_for("suppliers.view_purchase_order", po_id=po.id))
    return render_template(
        "suppliers/po_form.html", form=form, supplier=supplier, purchase_order=None
    )


@bp.route("/purchase-orders/<int:po_id>")
@roles_required(ROLE_ADMIN)
def view_purchase_order(po_id):
    po = db.get_or_404(PurchaseOrder, po_id)
    return render_template("suppliers/po_view.html", purchase_order=po)


@bp.route("/purchase-orders/<int:po_id>/edit", methods=["GET", "POST"])
@roles_required(ROLE_ADMIN)
def edit_purchase_order(po_id):
    po = db.get_or_404(PurchaseOrder, po_id)
    if po.status == PO_STATUS_RECEIVED:
        flash(_("Received purchase orders cannot be edited."), "warning")
        return redirect(url_for("suppliers.view_purchase_order", po_id=po.id))
    if po.status == PO_STATUS_CANCELLED:
        flash(_("Cancelled purchase orders cannot be edited."), "warning")
        return redirect(url_for("suppliers.view_purchase_order", po_id=po.id))

    form = PurchaseOrderForm(obj=po)
    # Rebuild FieldList entries to match existing lines
    if request.method == "GET":
        while len(form.lines) > 0:
            form.lines.pop_entry()
        if po.lines:
            for line in po.lines:
                form.lines.append_entry(
                    {
                        "inventory_item_id": line.inventory_item_id,
                        "quantity": line.quantity,
                        "unit_cost": line.unit_cost,
                        "vat_rate": line.vat_rate,
                    }
                )
        else:
            form.lines.append_entry()
    _populate_line_choices(form)

    if form.validate_on_submit():
        po.order_date = form.order_date.data
        po.expected_date = form.expected_date.data
        po.status = form.status.data
        po.notes = form.notes.data
        # Replace lines wholesale while draft/ordered (received_qty stays 0 until receive)
        for line in list(po.lines):
            db.session.delete(line)
        db.session.flush()
        for line_form in form.lines:
            if not line_form.inventory_item_id.data:
                continue
            db.session.add(
                PurchaseOrderLine(
                    purchase_order_id=po.id,
                    inventory_item_id=line_form.inventory_item_id.data,
                    quantity=line_form.quantity.data,
                    unit_cost=line_form.unit_cost.data,
                    vat_rate=line_form.vat_rate.data,
                )
            )
        db.session.commit()
        flash(_("Purchase order %(code)s updated.", code=po.code), "success")
        return redirect(url_for("suppliers.view_purchase_order", po_id=po.id))
    return render_template(
        "suppliers/po_form.html", form=form, supplier=po.supplier, purchase_order=po
    )


@bp.route("/purchase-orders/<int:po_id>/receive", methods=["GET", "POST"])
@roles_required(ROLE_ADMIN)
def receive_purchase_order(po_id):
    po = db.get_or_404(PurchaseOrder, po_id)
    if po.status == PO_STATUS_CANCELLED:
        flash(_("Cancelled purchase orders cannot be received."), "warning")
        return redirect(url_for("suppliers.view_purchase_order", po_id=po.id))
    if po.status == PO_STATUS_RECEIVED:
        flash(_("This purchase order is already fully received."), "info")
        return redirect(url_for("suppliers.view_purchase_order", po_id=po.id))

    if request.method == "POST":
        received_any = False
        for line in po.lines:
            raw = request.form.get(f"receive_{line.id}", "0").strip() or "0"
            try:
                qty = Decimal(raw)
            except (InvalidOperation, ValueError):
                flash(_("Invalid quantity for “%(name)s”.", name=line.inventory_item.name), "danger")
                return redirect(url_for("suppliers.receive_purchase_order", po_id=po.id))
            if qty <= 0:
                continue
            outstanding = line.outstanding_quantity
            if qty > outstanding:
                flash(
                    _(
                        "Cannot receive more than outstanding for “%(name)s” (%(qty)s).",
                        name=line.inventory_item.name,
                        qty=outstanding,
                    ),
                    "danger",
                )
                return redirect(url_for("suppliers.receive_purchase_order", po_id=po.id))
            line.received_quantity = Decimal(str(line.received_quantity)) + qty
            item = line.inventory_item
            on_hand_before = Decimal(str(item.quantity_on_hand))
            record_movement(
                item,
                qty,
                STOCK_MOVEMENT_REASON_RECEIVED,
                current_user,
                note=f"{po.code}",
            )
            # Weighted average cost from this receipt.
            unit_cost = Decimal(str(line.unit_cost))
            if on_hand_before <= 0 or item.average_cost is None:
                item.average_cost = unit_cost
            else:
                total_cost = (on_hand_before * Decimal(str(item.average_cost))) + (qty * unit_cost)
                new_qty = on_hand_before + qty
                item.average_cost = (total_cost / new_qty).quantize(Decimal("0.01"))
            received_any = True

        if not received_any:
            flash(_("Enter at least one quantity to receive."), "warning")
            return redirect(url_for("suppliers.receive_purchase_order", po_id=po.id))

        if all(line.outstanding_quantity <= 0 for line in po.lines):
            po.status = PO_STATUS_RECEIVED
        elif po.status == "draft":
            po.status = PO_STATUS_ORDERED

        db.session.commit()
        flash(_("Stock received for %(code)s.", code=po.code), "success")
        return redirect(url_for("suppliers.view_purchase_order", po_id=po.id))

    return render_template("suppliers/po_receive.html", purchase_order=po)


@bp.route("/purchase-orders/<int:po_id>/status", methods=["POST"])
@roles_required(ROLE_ADMIN)
def update_po_status(po_id):
    po = db.get_or_404(PurchaseOrder, po_id)
    new_status = request.form.get("status")
    if new_status not in dict(PO_STATUSES):
        abort(400)
    if po.status == PO_STATUS_RECEIVED and new_status != PO_STATUS_RECEIVED:
        flash(_("Fully received purchase orders cannot change status."), "warning")
        return redirect(url_for("suppliers.view_purchase_order", po_id=po.id))
    po.status = new_status
    db.session.commit()
    flash(_("Purchase order marked as %(status)s.", status=dict(PO_STATUSES)[new_status]), "success")
    return redirect(url_for("suppliers.view_purchase_order", po_id=po.id))
