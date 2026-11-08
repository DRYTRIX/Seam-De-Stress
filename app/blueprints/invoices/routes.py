import csv
import io
from datetime import date
from decimal import Decimal

from flask import (
    Blueprint,
    Response,
    abort,
    flash,
    g,
    redirect,
    render_template,
    request,
    url_for,
)
from flask_babel import gettext as _
from flask_login import current_user
from sqlalchemy.exc import IntegrityError

from app.blueprints.invoices.forms import InvoiceCreateForm, InvoiceLineForm
from app.constants import INVOICE_STATUSES, ROLE_ADMIN
from app.extensions import db
from app.models.client import Client
from app.models.invoice import Invoice, InvoiceLine
from app.models.order import Order
from app.models.settings import Settings
from app.services.pdf import file_data_uri, render_pdf
from app.services.revenue import monthly_revenue
from app.utils.decorators import roles_required
from app.utils.security_text import csv_safe

bp = Blueprint("invoices", __name__, url_prefix="/invoices")


def _parse_date(value):
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _filtered_invoices(status, q, start, end):
    query = Invoice.query.join(Client)
    if status:
        query = query.filter(Invoice.status == status)
    if q:
        like = f"%{q}%"
        query = query.filter(db.or_(Invoice.invoice_number.ilike(like), Client.name.ilike(like)))
    if start:
        query = query.filter(Invoice.issue_date >= start)
    if end:
        query = query.filter(Invoice.issue_date <= end)
    return query


def _eligible_orders(client_id):
    return (
        Order.query.filter(
            Order.client_id == client_id,
            Order.invoice_id.is_(None),
            Order.status != "cancelled",
            Order.deleted_at.is_(None),
        )
        .order_by(Order.intake_date)
        .all()
    )


@bp.route("/")
@roles_required(ROLE_ADMIN)
def list_invoices():
    status = request.args.get("status", "")
    q = request.args.get("q", "").strip()
    start = _parse_date(request.args.get("start", ""))
    end = _parse_date(request.args.get("end", ""))
    invoices = _filtered_invoices(status, q, start, end).order_by(Invoice.issue_date.desc(), Invoice.id.desc()).all()
    return render_template(
        "invoices/list.html",
        invoices=invoices,
        status=status,
        q=q,
        start=start,
        end=end,
        statuses=INVOICE_STATUSES,
        revenue=monthly_revenue(),
    )


@bp.route("/new", methods=["GET", "POST"])
@roles_required(ROLE_ADMIN)
def create():
    client_id = request.values.get("client_id", type=int)
    clients = Client.query.order_by(Client.name).all()
    selected_client = db.session.get(Client, client_id) if client_id else None
    eligible_orders = _eligible_orders(selected_client.id) if selected_client else []

    form = InvoiceCreateForm()
    if request.method == "POST" and form.validate_on_submit():
        order_ids = {int(value) for value in request.form.getlist("order_ids")}
        orders = [o for o in eligible_orders if o.id in order_ids]
        if not selected_client or not orders:
            flash(_("Select at least one order to invoice."), "warning")
        else:
            settings = Settings.get_solo()
            year = date.today().year
            invoice = None
            # generate_number is a plain read-then-format, not locked — retry
            # on a unique-constraint collision instead of erroring out, since
            # a genuine concurrent create can race between the two.
            for _attempt in range(5):
                invoice_number, seq = Invoice.generate_number(year, settings.invoice_number_format)
                candidate = Invoice(
                    invoice_number=invoice_number,
                    year=year,
                    sequence_number=seq,
                    client_id=selected_client.id,
                    due_date=form.due_date.data,
                    notes=form.notes.data,
                    status="draft",
                )
                db.session.add(candidate)
                try:
                    db.session.flush()
                except IntegrityError:
                    db.session.rollback()
                    continue
                invoice = candidate
                break

            if invoice is None:
                flash(_("Could not generate a unique invoice number, please try again."), "danger")
                return redirect(url_for("invoices.create", client_id=selected_client.id))

            for order in orders:
                order.invoice_id = invoice.id
                for snap in order.iter_invoice_line_snapshots():
                    db.session.add(
                        InvoiceLine(
                            invoice_id=invoice.id,
                            description=f"{order.code} — {snap['description']}",
                            quantity=snap["quantity"],
                            unit_price=snap["unit_price"],
                            vat_rate=snap["vat_rate"],
                        )
                    )
            db.session.commit()
            flash(_("Invoice %(number)s created.", number=invoice.invoice_number), "success")
            return redirect(url_for("invoices.view", invoice_id=invoice.id))

    return render_template(
        "invoices/form.html",
        clients=clients,
        selected_client=selected_client,
        eligible_orders=eligible_orders,
        form=form,
    )


@bp.route("/<int:invoice_id>")
@roles_required(ROLE_ADMIN)
def view(invoice_id):
    from app.services.ubl import can_export_ubl

    invoice = db.get_or_404(Invoice, invoice_id)
    return render_template(
        "invoices/view.html",
        invoice=invoice,
        line_form=InvoiceLineForm(),
        can_export_ubl=can_export_ubl(invoice),
    )


@bp.route("/<int:invoice_id>/ubl.xml")
@roles_required(ROLE_ADMIN)
def ubl_xml(invoice_id):
    from app.services.ubl import build_invoice_xml, can_export_ubl

    invoice = db.get_or_404(Invoice, invoice_id)
    if not can_export_ubl(invoice):
        flash(
            _("UBL export needs a non-draft invoice for a business client with a VAT number."),
            "warning",
        )
        return redirect(url_for("invoices.view", invoice_id=invoice.id))
    settings = Settings.get_solo()
    xml_bytes = build_invoice_xml(invoice, settings)
    filename = f"{invoice.invoice_number}.xml".replace("/", "-")
    return Response(
        xml_bytes,
        mimetype="application/xml",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@bp.route("/<int:invoice_id>/lines", methods=["POST"])
@roles_required(ROLE_ADMIN)
def create_line(invoice_id):
    invoice = db.get_or_404(Invoice, invoice_id)
    if not invoice.is_editable:
        abort(400)
    form = InvoiceLineForm()
    if form.validate_on_submit():
        db.session.add(
            InvoiceLine(
                invoice_id=invoice.id,
                description=form.description.data,
                quantity=form.quantity.data,
                unit_price=form.unit_price.data,
                vat_rate=Decimal(form.vat_rate.data),
            )
        )
        db.session.commit()
        flash(_("Line added."), "success")
    else:
        for field_name, errors in form.errors.items():
            label = getattr(form, field_name).label.text
            for error in errors:
                flash(f"{label}: {error}", "danger")
    return redirect(url_for("invoices.view", invoice_id=invoice.id))


@bp.route("/<int:invoice_id>/lines/<int:line_id>/edit", methods=["GET", "POST"])
@roles_required(ROLE_ADMIN)
def edit_line(invoice_id, line_id):
    invoice = db.get_or_404(Invoice, invoice_id)
    line = db.get_or_404(InvoiceLine, line_id)
    if line.invoice_id != invoice.id:
        abort(404)
    if not invoice.is_editable:
        flash(_("This invoice can no longer be edited."), "warning")
        return redirect(url_for("invoices.view", invoice_id=invoice.id))

    form = InvoiceLineForm(obj=line)
    if request.method == "GET":
        form.vat_rate.data = str(int(line.vat_rate))

    if form.validate_on_submit():
        line.description = form.description.data
        line.quantity = form.quantity.data
        line.unit_price = form.unit_price.data
        line.vat_rate = Decimal(form.vat_rate.data)
        db.session.commit()
        flash(_("Line updated."), "success")
        return redirect(url_for("invoices.view", invoice_id=invoice.id))
    return render_template("invoices/line_form.html", form=form, invoice=invoice, line=line)


@bp.route("/<int:invoice_id>/lines/<int:line_id>/delete", methods=["POST"])
@roles_required(ROLE_ADMIN)
def delete_line(invoice_id, line_id):
    invoice = db.get_or_404(Invoice, invoice_id)
    line = db.get_or_404(InvoiceLine, line_id)
    if line.invoice_id != invoice.id:
        abort(404)
    if not invoice.is_editable:
        abort(400)
    db.session.delete(line)
    db.session.commit()
    flash(_("Line removed."), "info")
    return redirect(url_for("invoices.view", invoice_id=invoice.id))


@bp.route("/<int:invoice_id>/status", methods=["POST"])
@roles_required(ROLE_ADMIN)
def update_status(invoice_id):
    invoice = db.get_or_404(Invoice, invoice_id)
    new_status = request.form.get("status")
    if new_status not in dict(INVOICE_STATUSES):
        abort(400)
    invoice.status = new_status
    if new_status == "paid":
        from app.constants import PAYMENT_METHOD_OTHER
        from app.services.payments import set_absolute_amount_paid

        invoice.amount_paid = invoice.total
        for order in invoice.orders:
            set_absolute_amount_paid(
                order, order.total, user=current_user, method=PAYMENT_METHOD_OTHER
            )
    db.session.commit()
    flash(
        _("Invoice %(number)s marked as %(status)s.", number=invoice.invoice_number, status=dict(INVOICE_STATUSES)[new_status]),
        "success",
    )
    return redirect(url_for("invoices.view", invoice_id=invoice.id))


@bp.route("/<int:invoice_id>/record-payment", methods=["POST"])
@roles_required(ROLE_ADMIN)
def record_payment(invoice_id):
    invoice = db.get_or_404(Invoice, invoice_id)
    raw = request.form.get("amount", "").strip()
    try:
        amount = Decimal(raw)
    except Exception:
        flash(_("Invalid payment amount."), "danger")
        return redirect(url_for("invoices.view", invoice_id=invoice.id))
    if amount <= 0:
        flash(_("Payment amount must be positive."), "warning")
        return redirect(url_for("invoices.view", invoice_id=invoice.id))
    invoice.record_payment(amount)
    db.session.commit()
    flash(_("Payment of %(amount)s recorded.", amount=str(amount)), "success")
    return redirect(url_for("invoices.view", invoice_id=invoice.id))


@bp.route("/<int:invoice_id>/credit-note", methods=["POST"])
@roles_required(ROLE_ADMIN)
def create_credit_note(invoice_id):
    """Create a credit note that reverses the given sent/paid/overdue invoice."""
    original = db.get_or_404(Invoice, invoice_id)
    if original.is_credit_note:
        flash(_("Cannot credit a credit note."), "warning")
        return redirect(url_for("invoices.view", invoice_id=original.id))
    if original.status == "draft":
        flash(_("Void the draft instead of issuing a credit note."), "warning")
        return redirect(url_for("invoices.view", invoice_id=original.id))

    settings = Settings.get_solo()
    year = date.today().year
    credit = None
    for _attempt in range(5):
        invoice_number, seq = Invoice.generate_number(year, settings.invoice_number_format)
        candidate = Invoice(
            invoice_number=invoice_number,
            year=year,
            sequence_number=seq,
            client_id=original.client_id,
            status="sent",
            invoice_type="credit_note",
            credited_invoice_id=original.id,
            notes=_("Credit note for %(number)s", number=original.invoice_number),
        )
        db.session.add(candidate)
        try:
            db.session.flush()
            credit = candidate
            break
        except IntegrityError:
            db.session.rollback()
    if credit is None:
        flash(_("Could not allocate a credit-note number. Try again."), "danger")
        return redirect(url_for("invoices.view", invoice_id=original.id))

    for line in original.lines:
        db.session.add(
            InvoiceLine(
                invoice_id=credit.id,
                description=line.description,
                quantity=line.quantity,
                unit_price=-abs(line.unit_price),
                vat_rate=line.vat_rate,
            )
        )
    original.status = "void"
    db.session.commit()
    flash(
        _("Credit note %(number)s created.", number=credit.invoice_number),
        "success",
    )
    return redirect(url_for("invoices.view", invoice_id=credit.id))


@bp.route("/<int:invoice_id>/void", methods=["POST"])
@roles_required(ROLE_ADMIN)
def void_invoice(invoice_id):
    """Alias: create a credit note for a non-draft invoice, or delete a draft."""
    invoice = db.get_or_404(Invoice, invoice_id)
    if invoice.is_credit_note:
        flash(_("Credit notes cannot be voided this way."), "warning")
        return redirect(url_for("invoices.view", invoice_id=invoice.id))
    if invoice.status == "draft":
        for order in list(invoice.orders):
            order.invoice_id = None
        db.session.delete(invoice)
        db.session.commit()
        flash(_("Draft invoice deleted."), "info")
        return redirect(url_for("invoices.list_invoices"))
    return create_credit_note(invoice_id)


@bp.route("/<int:invoice_id>/pdf")
@roles_required(ROLE_ADMIN)
def pdf(invoice_id):
    invoice = db.get_or_404(Invoice, invoice_id)
    settings = Settings.get_solo()
    logo_data_uri = file_data_uri(settings.logo_file)
    # The client receives this document, so render it in their language.
    g.portal_locale = invoice.client.preferred_language
    pdf_bytes = render_pdf("invoices/pdf.html", invoice=invoice, settings=settings, logo_data_uri=logo_data_uri)
    return Response(
        pdf_bytes,
        mimetype="application/pdf",
        headers={"Content-Disposition": f'inline; filename="{invoice.invoice_number}.pdf"'},
    )


@bp.route("/export.csv")
@roles_required(ROLE_ADMIN)
def export_csv():
    """One row per (invoice, VAT rate) — a Belgian sales-journal shape, since a
    single invoice can mix the 6% and 21% catalog VAT rates and a bookkeeping
    import/entry needs the turnover split by rate, not a single blended total.
    Accepts the same status/q/start/end filters as the invoice list, so
    "export what I'm looking at" (e.g. one VAT quarter) works from there."""
    status = request.args.get("status", "")
    q = request.args.get("q", "").strip()
    start = _parse_date(request.args.get("start", ""))
    end = _parse_date(request.args.get("end", ""))
    invoices = _filtered_invoices(status, q, start, end).order_by(Invoice.issue_date, Invoice.id).all()

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "Invoice number",
            "Issue date",
            "Due date",
            "Client",
            "Status",
            "VAT rate (%)",
            "Subtotal excl. VAT",
            "VAT amount",
            "Total incl. VAT (this rate)",
            "Invoice total incl. VAT",
        ]
    )
    for invoice in invoices:
        # An invoice with no lines yet (e.g. a bare draft) has an empty
        # vat_breakdown — still emit one row so it isn't silently dropped.
        breakdown = invoice.vat_breakdown or {None: {"subtotal": Decimal("0.00"), "vat_amount": Decimal("0.00")}}
        for vat_rate, amounts in breakdown.items():
            writer.writerow(
                [
                    csv_safe(invoice.invoice_number),
                    invoice.issue_date.isoformat(),
                    invoice.due_date.isoformat() if invoice.due_date else "",
                    csv_safe(invoice.client.name),
                    csv_safe(invoice.status),
                    vat_rate if vat_rate is not None else "",
                    amounts["subtotal"],
                    amounts["vat_amount"],
                    amounts["subtotal"] + amounts["vat_amount"],
                    invoice.total,
                ]
            )
    return Response(
        buf.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=invoices.csv"},
    )
