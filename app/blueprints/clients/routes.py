import json
from datetime import datetime, timezone

from flask import (
    Blueprint,
    Response,
    flash,
    redirect,
    render_template,
    request,
    url_for,
)
from flask_babel import gettext as _
from flask_babel import lazy_gettext as _l
from flask_login import login_required
from flask_wtf import FlaskForm
from wtforms import SelectField
from wtforms.validators import DataRequired

from app.blueprints.clients.forms import ClientForm
from app.constants import ROLE_ADMIN
from app.extensions import db
from app.models.appointment import Appointment
from app.models.client import Client
from app.models.invoice import Invoice
from app.models.order import NotificationLog, Order
from app.models.portal_message import PortalMessage
from app.utils.decorators import roles_required
from app.utils.uploads import delete_garment_photo_files

bp = Blueprint("clients", __name__, url_prefix="/clients")

ANONYMIZED_LABEL = "[Anonymized]"


class ClientMergeForm(FlaskForm):
    primary_id = SelectField(_l("Keep this client"), coerce=int, validators=[DataRequired()])
    duplicate_id = SelectField(_l("Merge this duplicate into it"), coerce=int, validators=[DataRequired()])


@bp.route("/")
@login_required
def list_clients():
    q = request.args.get("q", "").strip()
    show_inactive = request.args.get("inactive") == "1"
    query = Client.query
    if not show_inactive:
        query = query.filter(Client.is_active.is_(True))
    if q:
        like = f"%{q}%"
        query = query.filter(
            db.or_(Client.name.ilike(like), Client.phone.ilike(like), Client.email.ilike(like))
        )
    clients = query.order_by(Client.name).all()
    return render_template(
        "clients/list.html", clients=clients, q=q, show_inactive=show_inactive
    )


@bp.route("/lookup")
@login_required
def lookup():
    """HTMX/search partial for the new-order client picker."""
    q = request.args.get("q", "").strip()
    query = Client.query.filter(
        Client.is_active.is_(True), Client.anonymized_at.is_(None)
    )
    if q:
        like = f"%{q}%"
        query = query.filter(
            db.or_(Client.name.ilike(like), Client.phone.ilike(like), Client.email.ilike(like))
        )
    clients = query.order_by(Client.name).limit(20).all()
    return render_template("clients/_lookup_results.html", clients=clients, q=q)


@bp.route("/new", methods=["GET", "POST"])
@login_required
def create():
    form = ClientForm()
    if form.validate_on_submit():
        duplicates = _find_duplicates(form.phone.data, form.email.data)
        client = Client()
        form.populate_obj(client)
        db.session.add(client)
        db.session.commit()
        if duplicates:
            names = ", ".join(d.name for d in duplicates)
            flash(
                _(
                    "Client created. Possible duplicates already on file: %(names)s",
                    names=names,
                ),
                "warning",
            )
        else:
            flash(_("Client “%(name)s” created.", name=client.name), "success")
        return redirect(url_for("clients.view", client_id=client.id))
    return render_template("clients/form.html", form=form, client=None)


@bp.route("/merge", methods=["GET", "POST"])
@roles_required(ROLE_ADMIN)
def merge():
    form = ClientMergeForm()
    clients = Client.query.filter(Client.anonymized_at.is_(None)).order_by(Client.name).all()
    choices = [(c.id, c.name) for c in clients]
    form.primary_id.choices = choices
    form.duplicate_id.choices = choices

    if form.validate_on_submit():
        if form.primary_id.data == form.duplicate_id.data:
            flash(_("Pick two different clients to merge."), "warning")
            return redirect(url_for("clients.merge"))

        primary = db.get_or_404(Client, form.primary_id.data)
        duplicate = db.get_or_404(Client, form.duplicate_id.data)
        if primary.is_anonymized or duplicate.is_anonymized:
            flash(_("Cannot merge an anonymized client."), "warning")
            return redirect(url_for("clients.merge"))

        primary_name = primary.name
        duplicate_name = duplicate.name
        Order.query.filter_by(client_id=duplicate.id).update({"client_id": primary.id})
        Invoice.query.filter_by(client_id=duplicate.id).update({"client_id": primary.id})
        db.session.delete(duplicate)
        db.session.commit()
        flash(
            _("Merged “%(dup)s” into “%(primary)s”.", dup=duplicate_name, primary=primary_name),
            "success",
        )
        return redirect(url_for("clients.view", client_id=primary.id))

    return render_template("clients/merge.html", form=form)


@bp.route("/<int:client_id>")
@login_required
def view(client_id):
    from sqlalchemy.orm import selectinload

    from app.models.order import Order

    client = (
        Client.query.options(selectinload(Client.orders).selectinload(Order.garments))
        .filter_by(id=client_id)
        .first_or_404()
    )
    return render_template("clients/view.html", client=client)


@bp.route("/<int:client_id>/edit", methods=["GET", "POST"])
@login_required
def edit(client_id):
    client = db.get_or_404(Client, client_id)
    if client.is_anonymized:
        flash(_("This client has been anonymized and can no longer be edited."), "warning")
        return redirect(url_for("clients.view", client_id=client.id))
    form = ClientForm(obj=client)
    if form.validate_on_submit():
        form.populate_obj(client)
        db.session.commit()
        flash(_("Client “%(name)s” updated.", name=client.name), "success")
        return redirect(url_for("clients.view", client_id=client.id))
    return render_template("clients/form.html", form=form, client=client)


@bp.route("/<int:client_id>/deactivate", methods=["POST"])
@login_required
def deactivate(client_id):
    client = db.get_or_404(Client, client_id)
    if client.is_anonymized:
        flash(_("Anonymized clients cannot be reactivated or deactivated."), "warning")
        return redirect(url_for("clients.view", client_id=client.id))
    client.is_active = False
    db.session.commit()
    flash(_("Client “%(name)s” deactivated.", name=client.name), "info")
    return redirect(url_for("clients.view", client_id=client.id))


@bp.route("/<int:client_id>/reactivate", methods=["POST"])
@login_required
def reactivate(client_id):
    client = db.get_or_404(Client, client_id)
    if client.is_anonymized:
        flash(_("Anonymized clients cannot be reactivated."), "warning")
        return redirect(url_for("clients.view", client_id=client.id))
    client.is_active = True
    db.session.commit()
    flash(_("Client “%(name)s” reactivated.", name=client.name), "success")
    return redirect(url_for("clients.view", client_id=client.id))


@bp.route("/<int:client_id>/anonymize", methods=["POST"])
@roles_required(ROLE_ADMIN)
def anonymize(client_id):
    client = db.get_or_404(Client, client_id)
    if client.is_anonymized:
        flash(_("This client is already anonymized."), "info")
        return redirect(url_for("clients.view", client_id=client.id))

    client.name = ANONYMIZED_LABEL
    client.phone = None
    client.email = None
    client.address = None
    client.notes = None
    client.consent_notifications = False
    client.is_active = False
    client.is_business = False
    client.vat_number = None
    client.peppol_id = None
    client.anonymized_at = datetime.now(timezone.utc)

    for order in client.orders:
        if order.portal_token and not order.portal_revoked:
            order.portal_revoked = True
        for message in PortalMessage.query.filter_by(order_id=order.id).all():
            message.body = "[Anonymized]"
        for log in NotificationLog.query.filter_by(order_id=order.id).all():
            log.recipient = None
            if log.error_message:
                log.error_message = "[Anonymized]"
        for garment in order.garments:
            for photo in list(garment.photos):
                delete_garment_photo_files(photo)

    for appt in Appointment.query.filter_by(client_id=client.id).all():
        appt.notes = None

    db.session.commit()
    flash(_("Client record anonymized. Portal links on their orders have been revoked."), "info")
    return redirect(url_for("clients.view", client_id=client.id))


@bp.route("/<int:client_id>/export.json")
@roles_required(ROLE_ADMIN)
def export_json(client_id):
    client = db.get_or_404(Client, client_id)
    payload = {
        "client": {
            "id": client.id,
            "name": client.name,
            "phone": client.phone,
            "email": client.email,
            "address": client.address,
            "preferred_language": client.preferred_language,
            "notes": client.notes,
            "consent_notifications": client.consent_notifications,
            "is_business": client.is_business,
            "vat_number": client.vat_number,
            "peppol_id": client.peppol_id,
            "created_at": client.created_at.isoformat() if client.created_at else None,
        },
        "orders": [
            {
                "id": o.id,
                "code": o.code,
                "status": o.status,
                "intake_date": o.intake_date.isoformat() if o.intake_date else None,
                "total": str(o.total),
                "garments": [
                    {
                        "type": g.garment_type,
                        "description": g.description,
                        "lines": [
                            {
                                "description": line.description,
                                "quantity": line.quantity,
                                "unit_price": str(line.unit_price),
                            }
                            for line in g.lines
                        ],
                    }
                    for g in o.garments
                ],
                "notifications": [
                    {
                        "channel": n.channel,
                        "template_key": n.template_key,
                        "status": n.status,
                        "created_at": n.created_at.isoformat() if n.created_at else None,
                    }
                    for n in o.notifications
                ],
            }
            for o in client.orders
            if o.deleted_at is None
        ],
        "invoices": [
            {
                "id": inv.id,
                "invoice_number": inv.invoice_number,
                "status": inv.status,
                "total": str(inv.total),
                "issue_date": inv.issue_date.isoformat() if inv.issue_date else None,
            }
            for inv in client.invoices
        ],
    }
    return Response(
        json.dumps(payload, indent=2),
        mimetype="application/json",
        headers={"Content-Disposition": f'attachment; filename="client-{client.id}.json"'},
    )


def _find_duplicates(phone, email, exclude_id=None):
    """Return active non-anonymized clients matching phone or email."""
    clauses = []
    if phone:
        clauses.append(Client.phone == phone)
    if email:
        clauses.append(Client.email == email)
    if not clauses:
        return []
    query = Client.query.filter(
        Client.anonymized_at.is_(None),
        db.or_(*clauses),
    )
    if exclude_id is not None:
        query = query.filter(Client.id != exclude_id)
    return query.all()
