from flask import Blueprint, current_app, flash, redirect, render_template, url_for
from flask_babel import gettext as _
from sqlalchemy.exc import IntegrityError

from app.blueprints.settings.forms import ClosedDateForm, SettingsForm
from app.constants import ROLE_ADMIN
from app.extensions import db
from app.models.closed_date import ClosedDate
from app.models.settings import Settings
from app.utils.decorators import roles_required
from app.utils.uploads import allowed_file, save_logo

bp = Blueprint("settings", __name__, url_prefix="/settings")


@bp.route("/", methods=["GET", "POST"])
@roles_required(ROLE_ADMIN)
def edit():
    settings = Settings.get_solo()
    form = SettingsForm(obj=settings)
    if form.validate_on_submit():
        settings.daily_capacity_minutes = form.daily_capacity_minutes.data
        settings.capacity_monday = form.capacity_monday.data
        settings.capacity_tuesday = form.capacity_tuesday.data
        settings.capacity_wednesday = form.capacity_wednesday.data
        settings.capacity_thursday = form.capacity_thursday.data
        settings.capacity_friday = form.capacity_friday.data
        settings.capacity_saturday = form.capacity_saturday.data
        settings.capacity_sunday = form.capacity_sunday.data
        settings.default_low_stock_threshold = form.default_low_stock_threshold.data
        settings.company_name = form.company_name.data
        settings.company_address = form.company_address.data
        settings.company_phone = form.company_phone.data
        settings.opening_hours = form.opening_hours.data
        settings.portal_show_prices = form.portal_show_prices.data
        settings.company_vat_number = form.company_vat_number.data
        settings.company_iban = form.company_iban.data
        settings.invoice_number_format = form.invoice_number_format.data
        settings.notify_email_subject_nl = form.notify_email_subject_nl.data or None
        settings.notify_email_subject_fr = form.notify_email_subject_fr.data or None
        settings.notify_email_subject_en = form.notify_email_subject_en.data or None
        settings.notify_email_body_nl = form.notify_email_body_nl.data or None
        settings.notify_email_body_fr = form.notify_email_body_fr.data or None
        settings.notify_email_body_en = form.notify_email_body_en.data or None
        settings.notify_sms_body_nl = form.notify_sms_body_nl.data or None
        settings.notify_sms_body_fr = form.notify_sms_body_fr.data or None
        settings.notify_sms_body_en = form.notify_sms_body_en.data or None

        logo_file = form.logo.data
        if logo_file and getattr(logo_file, "filename", None) and allowed_file(logo_file.filename):
            settings.logo_filename = save_logo(logo_file, current_app.config["UPLOAD_FOLDER"])

        db.session.commit()
        flash(_("Settings updated."), "success")
        return redirect(url_for("settings.edit"))
    return render_template("settings/edit.html", form=form, settings=settings)


@bp.route("/closed-dates", methods=["GET", "POST"])
@roles_required(ROLE_ADMIN)
def closed_dates():
    form = ClosedDateForm()
    if form.validate_on_submit():
        db.session.add(
            ClosedDate(
                date=form.date.data,
                reason=form.reason.data,
                capacity_minutes=form.capacity_minutes.data,
            )
        )
        try:
            db.session.commit()
            flash(_("Closed date added."), "success")
        except IntegrityError:
            db.session.rollback()
            flash(_("That date is already marked closed."), "warning")
        return redirect(url_for("settings.closed_dates"))
    dates = ClosedDate.query.order_by(ClosedDate.date).all()
    return render_template("settings/closed_dates.html", form=form, dates=dates)


@bp.route("/closed-dates/<int:closed_date_id>/delete", methods=["POST"])
@roles_required(ROLE_ADMIN)
def delete_closed_date(closed_date_id):
    closed_date = db.get_or_404(ClosedDate, closed_date_id)
    db.session.delete(closed_date)
    db.session.commit()
    flash(_("Closed date removed."), "info")
    return redirect(url_for("settings.closed_dates"))
