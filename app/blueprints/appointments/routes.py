from collections import defaultdict
from datetime import date, timedelta
from urllib.parse import urlsplit

from flask import Blueprint, flash, g, redirect, render_template, request, url_for
from flask_babel import gettext as _
from flask_login import login_required

from app.blueprints.appointments.forms import AppointmentForm
from app.extensions import db
from app.models.appointment import Appointment
from app.models.client import Client
from app.models.order import Order
from app.models.settings import Settings
from app.models.user import User
from app.services.planning import validate_appointment_slot

bp = Blueprint("appointments", __name__, url_prefix="/appointments")


def _monday_of(day):
    return day - timedelta(days=day.weekday())


def _safe_redirect(fallback):
    """Same-origin relative redirects only (never trust Referer blindly)."""
    target = request.referrer
    if not target:
        return redirect(fallback)
    parts = urlsplit(target)
    if parts.netloc and parts.netloc != urlsplit(request.host_url).netloc:
        return redirect(fallback)
    path = parts.path or "/"
    if not path.startswith("/") or path.startswith("//"):
        return redirect(fallback)
    tenant = getattr(g, "tenant", None)
    if tenant is not None and path.startswith("/s/"):
        allowed = f"/s/{tenant.slug}"
        if path != allowed and not path.startswith(allowed + "/"):
            return redirect(fallback)
    return redirect(target)


def _populate_form_choices(form, preselected_client_id=None, preselected_order_id=None):
    clients = Client.query.filter_by(is_active=True).order_by(Client.name).all()
    form.client_id.choices = [
        (c.id, f"{c.name} — {c.phone}" if c.phone else c.name) for c in clients
    ]
    if preselected_client_id is not None and request.method == "GET":
        form.client_id.data = preselected_client_id

    orders = (
        Order.query.filter(Order.deleted_at.is_(None))
        .order_by(Order.id.desc())
        .limit(200)
        .all()
    )
    form.order_id.choices = [("", "— None —")] + [
        (o.id, f"{o.code} · {o.client.name}") for o in orders
    ]
    if preselected_order_id is not None and request.method == "GET":
        form.order_id.data = preselected_order_id

    staff = User.query.filter(User.is_active_flag.is_(True)).order_by(User.full_name).all()
    form.staff_user_id.choices = [("", "— Unassigned —")] + [
        (u.id, u.full_name) for u in staff
    ]


@bp.route("/")
@login_required
def week_view():
    try:
        anchor = date.fromisoformat(request.args.get("week", ""))
    except ValueError:
        anchor = date.today()
    monday = _monday_of(anchor)
    sunday = monday + timedelta(days=6)

    appointments = (
        Appointment.query.filter(Appointment.date >= monday, Appointment.date <= sunday)
        .order_by(Appointment.date, Appointment.start_time)
        .all()
    )
    by_day = defaultdict(list)
    for appt in appointments:
        by_day[appt.date].append(appt)

    days = []
    for offset in range(7):
        day = monday + timedelta(days=offset)
        days.append({"date": day, "appointments": by_day.get(day, [])})

    today = date.today()
    return render_template(
        "appointments/week.html",
        days=days,
        week_start=monday,
        prev_week=(monday - timedelta(days=7)).isoformat(),
        next_week=(monday + timedelta(days=7)).isoformat(),
        this_week=_monday_of(today).isoformat(),
        today=today,
    )


@bp.route("/new", methods=["GET", "POST"])
@login_required
def create():
    form = AppointmentForm()
    client_id = request.args.get("client_id", type=int)
    order_id = request.args.get("order_id", type=int)
    _populate_form_choices(form, preselected_client_id=client_id, preselected_order_id=order_id)

    if order_id and request.method == "GET" and not client_id:
        order = db.session.get(Order, order_id)
        if order is not None:
            form.client_id.data = order.client_id

    if form.validate_on_submit():
        conflict = validate_appointment_slot(
            form.date.data,
            form.start_time.data,
            form.duration_minutes.data,
            Settings.get_solo(),
            staff_user_id=form.staff_user_id.data,
        )
        if conflict:
            flash(_(conflict), "danger")
        else:
            appt = Appointment(
                client_id=form.client_id.data,
                order_id=form.order_id.data,
                staff_user_id=form.staff_user_id.data,
                date=form.date.data,
                start_time=form.start_time.data,
                duration_minutes=form.duration_minutes.data,
                appointment_type=form.appointment_type.data,
                notes=form.notes.data,
            )
            db.session.add(appt)
            db.session.commit()
            flash(_("Appointment scheduled."), "success")
            return redirect(url_for("appointments.week_view", week=appt.date.isoformat()))

    return render_template("appointments/form.html", form=form, appointment=None)


@bp.route("/<int:appointment_id>/edit", methods=["GET", "POST"])
@login_required
def edit(appointment_id):
    appt = db.get_or_404(Appointment, appointment_id)
    form = AppointmentForm(obj=appt)
    _populate_form_choices(form)

    if form.validate_on_submit():
        conflict = validate_appointment_slot(
            form.date.data,
            form.start_time.data,
            form.duration_minutes.data,
            Settings.get_solo(),
            staff_user_id=form.staff_user_id.data,
            exclude_id=appt.id,
        )
        if conflict:
            flash(_(conflict), "danger")
        else:
            appt.client_id = form.client_id.data
            appt.order_id = form.order_id.data
            appt.staff_user_id = form.staff_user_id.data
            appt.date = form.date.data
            appt.start_time = form.start_time.data
            appt.duration_minutes = form.duration_minutes.data
            appt.appointment_type = form.appointment_type.data
            appt.notes = form.notes.data
            db.session.commit()
            flash(_("Appointment updated."), "success")
            return redirect(url_for("appointments.week_view", week=appt.date.isoformat()))

    return render_template("appointments/form.html", form=form, appointment=appt)


@bp.route("/<int:appointment_id>/confirm", methods=["POST"])
@login_required
def confirm(appointment_id):
    appt = db.get_or_404(Appointment, appointment_id)
    appt.confirmed = True
    db.session.commit()
    flash(_("Appointment confirmed."), "success")
    return _safe_redirect(url_for("appointments.week_view", week=appt.date.isoformat()))


@bp.route("/<int:appointment_id>/cancel", methods=["POST"])
@login_required
def cancel(appointment_id):
    appt = db.get_or_404(Appointment, appointment_id)
    week = appt.date.isoformat()
    db.session.delete(appt)
    db.session.commit()
    flash(_("Appointment cancelled."), "info")
    return _safe_redirect(url_for("appointments.week_view", week=week))
