from functools import wraps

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
from flask_login import login_user
from flask_wtf import FlaskForm
from wtforms import PasswordField, StringField
from wtforms.validators import DataRequired, Email

from app.extensions import db, limiter
from app.models.user import User
from app.saas.models import OperatorAuditLog, PlatformOperator, Tenant
from app.services.export import build_export_zip

bp = Blueprint("operator", __name__, url_prefix="/operator")


class OperatorLoginForm(FlaskForm):
    email = StringField(_("Email"), validators=[DataRequired(), Email()])
    password = PasswordField(_("Password"), validators=[DataRequired()])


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


@bp.route("/login", methods=["GET", "POST"])
@limiter.limit(lambda: current_app.config["LOGIN_RATE_LIMIT"], methods=["POST"])
def login():
    form = OperatorLoginForm()
    if form.validate_on_submit():
        operator = PlatformOperator.query.filter_by(email=form.email.data.strip().lower()).first()
        if operator and operator.is_active and operator.check_password(form.password.data):
            session.clear()
            session["operator_id"] = operator.id
            session.permanent = True
            _audit(operator, "login")
            return redirect(url_for("operator.dashboard"))
        flash(_("Invalid credentials."), "danger")
    return render_template("saas/operator_login.html", form=form)


@bp.route("/logout", methods=["POST"])
@operator_required
def logout():
    session.pop("operator_id", None)
    session.pop("impersonating", None)
    return redirect(url_for("operator.login"))


@bp.route("/")
@operator_required
def dashboard():
    tenants = Tenant.query.order_by(Tenant.created_at.desc()).all()
    return render_template("saas/operator_dashboard.html", tenants=tenants, operator=request.operator)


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
    operator_id = session.get("operator_id")
    g.tenant = tenant
    g.tenant_schema = tenant.schema_name
    db.session.rollback()
    admin = User.query.filter_by(role="admin", is_active=True).order_by(User.id).first()
    if admin is None:
        flash(_("No admin user in that store."), "warning")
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

