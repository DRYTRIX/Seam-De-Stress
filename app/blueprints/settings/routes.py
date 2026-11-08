from flask import Blueprint, current_app, flash, redirect, render_template, request, url_for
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

_NOTIFY_ATTRS = [
    "notify_email_subject_nl",
    "notify_email_subject_fr",
    "notify_email_subject_en",
    "notify_email_body_nl",
    "notify_email_body_fr",
    "notify_email_body_en",
    "notify_sms_body_nl",
    "notify_sms_body_fr",
    "notify_sms_body_en",
]
for _key in ("intake_confirmation", "promised_date_reminder", "overdue_chase"):
    for _lang in ("nl", "fr", "en"):
        _NOTIFY_ATTRS.extend(
            [
                f"notify_{_key}_email_subject_{_lang}",
                f"notify_{_key}_email_body_{_lang}",
                f"notify_{_key}_sms_body_{_lang}",
            ]
        )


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
        settings.payment_link_template = form.payment_link_template.data or None
        settings.company_vat_number = form.company_vat_number.data
        settings.company_iban = form.company_iban.data
        settings.invoice_number_format = form.invoice_number_format.data
        settings.default_currency = form.default_currency.data
        settings.data_retention_days = form.data_retention_days.data
        settings.auto_notify_on_ready = form.auto_notify_on_ready.data
        settings.auto_notify_channel = form.auto_notify_channel.data

        for attr in _NOTIFY_ATTRS:
            setattr(settings, attr, getattr(form, attr).data or None)

        logo_file = form.logo.data
        if logo_file and getattr(logo_file, "filename", None) and allowed_file(logo_file.filename):
            settings.logo_filename = save_logo(logo_file, current_app.config["UPLOAD_FOLDER"])

        db.session.commit()
        flash(_("Settings updated."), "success")
        return redirect(url_for("settings.edit"))
    from app.services.retention import preview_purge

    purge_preview = preview_purge(settings)
    return render_template(
        "settings/edit.html",
        form=form,
        settings=settings,
        purge_preview=purge_preview,
    )


@bp.route("/purge-retention", methods=["POST"])
@roles_required(ROLE_ADMIN)
def run_purge_retention():
    from app.services.retention import preview_purge, purge_expired

    settings = Settings.get_solo()
    if settings.data_retention_days is None or settings.data_retention_days <= 0:
        flash(_("Set a retention period first, or leave blank to keep data indefinitely."), "warning")
        return redirect(url_for("settings.edit"))
    preview = preview_purge(settings)
    result = purge_expired(settings)
    flash(
        _(
            "Purged %(clients)s client(s): %(messages)s message(s), "
            "%(notifications)s notification(s), %(appointments)s appointment(s).",
            clients=result["clients"],
            messages=result["messages"],
            notifications=result["notifications"],
            appointments=result["appointments"],
        ),
        "info" if result["clients"] or preview["clients"] else "secondary",
    )
    return redirect(url_for("settings.edit"))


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


@bp.route("/webhooks", methods=["GET", "POST"])
@roles_required(ROLE_ADMIN)
def webhooks():
    import json
    import secrets

    from app.models.platform import Webhook

    if request.method == "POST":
        url = request.form.get("url", "").strip()
        events = request.form.getlist("events") or ["order.status_changed"]
        if url:
            db.session.add(
                Webhook(url=url, secret=secrets.token_urlsafe(24), events=json.dumps(events))
            )
            db.session.commit()
            flash(_("Webhook added."), "success")
        return redirect(url_for("settings.webhooks"))
    from app.models.platform import WebhookDelivery

    hooks = Webhook.query.order_by(Webhook.id.desc()).all()
    deliveries = (
        WebhookDelivery.query.order_by(WebhookDelivery.created_at.desc()).limit(50).all()
    )
    return render_template("settings/webhooks.html", hooks=hooks, deliveries=deliveries)


@bp.route("/webhooks/<int:webhook_id>/delete", methods=["POST"])
@roles_required(ROLE_ADMIN)
def delete_webhook(webhook_id):
    from app.models.platform import Webhook

    hook = db.get_or_404(Webhook, webhook_id)
    db.session.delete(hook)
    db.session.commit()
    flash(_("Webhook removed."), "info")
    return redirect(url_for("settings.webhooks"))


@bp.route("/api-keys", methods=["GET", "POST"])
@roles_required(ROLE_ADMIN)
def api_keys():
    from flask_login import current_user

    from app.models.platform import ApiKey

    raw_key = None
    if request.method == "POST":
        description = request.form.get("description", "").strip()
        scopes = request.form.getlist("scopes") or ["read"]
        for required in ("read",):
            if required not in scopes and "admin" not in scopes:
                scopes.append(required)
        key, raw_key = ApiKey.generate(current_user.id, description=description, scopes=scopes)
        db.session.add(key)
        db.session.commit()
        flash(_("API key created. Copy it now — it will not be shown again."), "success")
    keys = ApiKey.query.order_by(ApiKey.id.desc()).all()
    return render_template("settings/api_keys.html", keys=keys, raw_key=raw_key)


@bp.route("/backup")
@roles_required(ROLE_ADMIN)
def backup():
    import gzip
    import io
    import subprocess
    from urllib.parse import urlparse

    from flask import Response

    uri = current_app.config["SQLALCHEMY_DATABASE_URI"]
    if uri.startswith("sqlite"):
        flash(_("Database backup download is only supported for Postgres."), "warning")
        return redirect(url_for("settings.edit"))
    try:
        parsed = urlparse(uri.replace("postgresql+psycopg2://", "postgresql://"))
        env = {**subprocess.os.environ, "PGPASSWORD": parsed.password or ""}
        result = subprocess.run(
            [
                "pg_dump",
                "-h",
                parsed.hostname or "localhost",
                "-p",
                str(parsed.port or 5432),
                "-U",
                parsed.username or "seamdestress",
                "-d",
                (parsed.path or "/seamdestress").lstrip("/"),
            ],
            capture_output=True,
            env=env,
            timeout=120,
            check=False,
        )
        if result.returncode != 0:
            flash(_("Backup failed: %(err)s", err=result.stderr.decode()[:200]), "danger")
            return redirect(url_for("settings.edit"))
        buf = io.BytesIO()
        with gzip.GzipFile(fileobj=buf, mode="wb") as gz:
            gz.write(result.stdout)
        buf.seek(0)
        return Response(
            buf.read(),
            mimetype="application/gzip",
            headers={"Content-Disposition": "attachment; filename=seamdestress-backup.sql.gz"},
        )
    except FileNotFoundError:
        flash(_("pg_dump is not available in this environment."), "warning")
        return redirect(url_for("settings.edit"))
    except Exception as exc:
        flash(_("Backup failed: %(err)s", err=str(exc)), "danger")
        return redirect(url_for("settings.edit"))
