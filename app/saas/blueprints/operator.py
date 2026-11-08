from datetime import datetime, timedelta, timezone
from functools import wraps

import pyotp
from flask import (
    Blueprint,
    Response,
    current_app,
    flash,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from flask_babel import gettext as _
from flask_babel import lazy_gettext as _l
from flask_login import login_user
from flask_wtf import FlaskForm
from wtforms import PasswordField, StringField
from wtforms.validators import DataRequired, Email, Length

from app.extensions import db, limiter
from app.models.user import User
from app.saas.models import OperatorAuditLog, PlatformOperator, Tenant
from app.saas.plans import PLAN_PRICES_MONTHLY_EUR, PLAN_PRICES_YEARLY_EUR
from app.services.export import build_export_zip
from app.utils.qr import qr_data_uri

bp = Blueprint("operator", __name__, url_prefix="/operator")


class OperatorLoginForm(FlaskForm):
    email = StringField(_("Email"), validators=[DataRequired(), Email()])
    password = PasswordField(_("Password"), validators=[DataRequired()])


class OperatorTotpForm(FlaskForm):
    token = StringField(_l("Authentication code"), validators=[DataRequired(), Length(min=6, max=8)])


def operator_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        op_id = session.get("operator_id")
        if not op_id:
            return redirect(url_for("operator.login"))
        operator = db.session.get(PlatformOperator, op_id)
        if operator is None or not operator.is_active:
            session.pop("operator_id", None)
            return redirect(url_for("operator.login"))
        if operator.totp_enabled and not session.get("operator_2fa_verified"):
            return redirect(url_for("operator.verify_2fa"))
        request.operator = operator
        return view(*args, **kwargs)

    return wrapped


def _audit(operator, action, tenant=None, detail=None):
    db.session.add(
        OperatorAuditLog(
            operator_id=operator.id if operator else None,
            tenant_id=tenant.id if tenant else None,
            action=action,
            detail=detail,
        )
    )
    db.session.commit()


def _operator_metrics(tenants):
    by_status = {}
    for t in tenants:
        by_status[t.status] = by_status.get(t.status, 0) + 1
    cutoff = datetime.now(timezone.utc) - timedelta(days=30)
    signups_30d = sum(1 for t in tenants if t.created_at and t.created_at >= cutoff)
    mrr = 0.0
    for t in tenants:
        if t.status not in ("trialing", "active", "past_due"):
            continue
        if t.billing_interval == "year":
            mrr += PLAN_PRICES_YEARLY_EUR.get(t.plan, 0) / 12.0
        else:
            mrr += PLAN_PRICES_MONTHLY_EUR.get(t.plan, 0)
    return {
        "by_status": by_status,
        "signups_30d": signups_30d,
        "mrr": round(mrr, 2),
        "total": len(tenants),
    }


def _complete_operator_login(operator):
    session.clear()
    session["operator_id"] = operator.id
    session["operator_2fa_verified"] = True
    session.permanent = True
    _audit(operator, "login")
    return redirect(url_for("operator.dashboard"))


@bp.route("/login", methods=["GET", "POST"])
@limiter.limit(lambda: current_app.config["LOGIN_RATE_LIMIT"], methods=["POST"])
def login():
    form = OperatorLoginForm()
    if form.validate_on_submit():
        operator = PlatformOperator.query.filter_by(email=form.email.data.strip().lower()).first()
        if operator and operator.is_active and operator.check_password(form.password.data):
            if operator.totp_enabled:
                session.clear()
                session["pending_operator_id"] = operator.id
                return redirect(url_for("operator.verify_2fa"))
            return _complete_operator_login(operator)
        flash(_("Invalid credentials."), "danger")
    return render_template("saas/operator_login.html", form=form)


@bp.route("/2fa/verify", methods=["GET", "POST"])
@limiter.limit(lambda: current_app.config["LOGIN_RATE_LIMIT"], methods=["POST"])
def verify_2fa():
    op_id = session.get("pending_operator_id") or session.get("operator_id")
    if not op_id:
        return redirect(url_for("operator.login"))
    operator = db.session.get(PlatformOperator, op_id)
    if operator is None or not operator.is_active or not operator.totp_enabled:
        session.pop("pending_operator_id", None)
        session.pop("operator_id", None)
        return redirect(url_for("operator.login"))

    form = OperatorTotpForm()
    if form.validate_on_submit():
        if pyotp.TOTP(operator.totp_secret).verify(form.token.data.strip(), valid_window=1):
            session.pop("pending_operator_id", None)
            return _complete_operator_login(operator)
        flash(_("Invalid authentication code."), "danger")
    return render_template("saas/operator_verify_2fa.html", form=form)


@bp.route("/2fa/setup", methods=["GET", "POST"])
@operator_required
def setup_2fa():
    operator = request.operator
    if operator.totp_enabled:
        flash(_("Two-factor authentication is already enabled."), "info")
        return redirect(url_for("operator.dashboard"))

    if "operator_totp_setup_secret" not in session:
        session["operator_totp_setup_secret"] = pyotp.random_base32()
    secret = session["operator_totp_setup_secret"]
    uri = pyotp.TOTP(secret).provisioning_uri(
        name=operator.email,
        issuer_name=f"{current_app.config['APP_NAME']} Operator",
    )
    qr_uri = qr_data_uri(uri)

    form = OperatorTotpForm()
    if form.validate_on_submit():
        if pyotp.TOTP(secret).verify(form.token.data.strip(), valid_window=1):
            operator.totp_secret = secret
            operator.totp_enabled = True
            db.session.commit()
            session.pop("operator_totp_setup_secret", None)
            session["operator_2fa_verified"] = True
            _audit(operator, "enable_2fa")
            flash(_("Two-factor authentication enabled."), "success")
            return redirect(url_for("operator.dashboard"))
        flash(_("Invalid authentication code. Try again."), "danger")

    return render_template(
        "saas/operator_setup_2fa.html",
        form=form,
        qr_uri=qr_uri,
        secret=secret,
        operator=operator,
    )


@bp.route("/logout", methods=["POST"])
@operator_required
def logout():
    session.pop("operator_id", None)
    session.pop("operator_2fa_verified", None)
    session.pop("impersonating", None)
    session.pop("pending_operator_id", None)
    return redirect(url_for("operator.login"))


@bp.route("/")
@operator_required
def dashboard():
    q = (request.args.get("q") or "").strip().lower()
    status = (request.args.get("status") or "").strip()
    query = Tenant.query
    if status:
        query = query.filter_by(status=status)
    tenants = query.order_by(Tenant.created_at.desc()).all()
    if q:
        tenants = [
            t
            for t in tenants
            if q in (t.slug or "").lower()
            or q in (t.name or "").lower()
            or q in (t.owner_email or "").lower()
        ]
    metrics = _operator_metrics(Tenant.query.all())
    return render_template(
        "saas/operator_dashboard.html",
        tenants=tenants,
        operator=request.operator,
        metrics=metrics,
        q=q,
        status_filter=status,
    )


@bp.route("/tenants/<int:tenant_id>/suspend", methods=["POST"])
@operator_required
def suspend(tenant_id):
    tenant = db.get_or_404(Tenant, tenant_id)
    tenant.status = "suspended"
    db.session.commit()
    _audit(request.operator, "suspend", tenant)
    flash(_("Tenant suspended."), "info")
    return redirect(url_for("operator.dashboard"))


@bp.route("/tenants/<int:tenant_id>/unsuspend", methods=["POST"])
@operator_required
def unsuspend(tenant_id):
    tenant = db.get_or_404(Tenant, tenant_id)
    tenant.status = "active" if tenant.stripe_subscription_id else "trialing"
    db.session.commit()
    _audit(request.operator, "unsuspend", tenant)
    flash(_("Tenant unsuspended."), "success")
    return redirect(url_for("operator.dashboard"))


@bp.route("/tenants/<int:tenant_id>/export", methods=["POST"])
@operator_required
def export_tenant(tenant_id):
    tenant = db.get_or_404(Tenant, tenant_id)
    g.tenant = tenant
    g.tenant_schema = tenant.schema_name
    db.session.rollback()
    payload, filename = build_export_zip()
    _audit(request.operator, "export", tenant)
    return Response(
        payload,
        mimetype="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{tenant.slug}-{filename}"'},
    )


@bp.route("/tenants/<int:tenant_id>/impersonate", methods=["POST"])
@operator_required
def impersonate(tenant_id):
    tenant = db.get_or_404(Tenant, tenant_id)
    operator = request.operator
    operator_id = operator.id
    g.tenant = tenant
    g.tenant_schema = tenant.schema_name
    db.session.rollback()
    admin = User.query.filter_by(role="admin", is_active=True).order_by(User.id).first()
    if admin is None:
        flash(_("No admin user in that store."), "warning")
        return redirect(url_for("operator.dashboard"))

    # Never bypass a shop admin's TOTP via impersonation.
    if admin.totp_enabled:
        flash(
            _(
                "Cannot impersonate an admin with two-factor authentication enabled. "
                "Ask them to disable 2FA temporarily, or use export/support tools instead."
            ),
            "warning",
        )
        _audit(operator, "impersonate_denied", tenant, detail=f"target user {admin.id} has 2fa")
        return redirect(url_for("operator.dashboard"))

    # Drop the root-path operator session before entering the tenant cookie path.
    session.clear()
    session["impersonating"] = True
    session["operator_id_ref"] = operator_id
    session["tenant_slug"] = tenant.slug
    login_user(admin)
    _audit(
        db.session.get(PlatformOperator, operator_id),
        "impersonate",
        tenant,
        detail=f"as user {admin.id}",
    )
    return redirect(f"/s/{tenant.slug}/")


@bp.route("/tenants/<int:tenant_id>/resend-welcome", methods=["POST"])
@operator_required
def resend_welcome(tenant_id):
    from app.saas.emails import send_welcome_email

    tenant = db.get_or_404(Tenant, tenant_id)
    if tenant.status in ("pending", "provisioning"):
        flash(_("Store is not ready yet."), "warning")
        return redirect(url_for("operator.dashboard"))
    ok = send_welcome_email(tenant)
    _audit(request.operator, "resend_welcome", tenant)
    flash(_("Welcome email resent.") if ok else _("Welcome email failed."), "success" if ok else "danger")
    return redirect(url_for("operator.dashboard"))


@bp.route("/tenants/<int:tenant_id>/retry-provision", methods=["POST"])
@operator_required
def retry_provision(tenant_id):
    from app.saas.provisioning import provision_tenant, send_welcome_email

    tenant = db.get_or_404(Tenant, tenant_id)
    if tenant.status not in ("pending", "provisioning"):
        flash(_("Only pending/provisioning tenants can be retried."), "warning")
        return redirect(url_for("operator.dashboard"))
    try:
        provision_tenant(tenant)
        send_welcome_email(tenant)
        _audit(request.operator, "retry_provision", tenant, detail="ok")
        flash(_("Provisioning completed."), "success")
    except Exception as exc:
        current_app.logger.exception("Retry provision failed for %s", tenant.slug)
        _audit(request.operator, "retry_provision", tenant, detail=str(exc)[:200])
        flash(_("Provisioning failed: %(error)s", error=str(exc)), "danger")
    return redirect(url_for("operator.dashboard"))
