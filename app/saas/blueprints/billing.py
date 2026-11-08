from flask import Blueprint, flash, g, redirect, render_template, request, url_for
from flask_babel import gettext as _
from flask_login import login_required

from app.constants import ROLE_ADMIN
from app.models.user import User
from app.saas.plans import (
    PLAN_LABELS,
    PLAN_PRICES_MONTHLY_EUR,
    PLAN_PRICES_YEARLY_EUR,
    PLAN_STORAGE_BYTES,
    PLAN_USER_LIMITS,
    PLANS,
)
from app.saas.stripe_billing import change_plan, create_portal_session
from app.utils.decorators import roles_required

bp = Blueprint("billing", __name__, url_prefix="/billing")


@bp.route("/")
@login_required
@roles_required(ROLE_ADMIN)
def index():
    tenant = g.tenant
    active_users = User.query.filter_by(is_active_flag=True).count()
    return render_template(
        "saas/billing.html",
        tenant=tenant,
        active_users=active_users,
        plans=PLANS,
        labels=PLAN_LABELS,
        monthly=PLAN_PRICES_MONTHLY_EUR,
        yearly=PLAN_PRICES_YEARLY_EUR,
        user_limits=PLAN_USER_LIMITS,
        storage_limits=PLAN_STORAGE_BYTES,
    )


@bp.route("/portal", methods=["POST"])
@login_required
@roles_required(ROLE_ADMIN)
def portal():
    try:
        session = create_portal_session(g.tenant)
    except Exception:
        flash(_("Could not open the billing portal. Please try again or contact support."), "danger")
        return redirect(url_for("billing.index"))
    return redirect(session.url)


@bp.route("/change-plan", methods=["POST"])
@login_required
@roles_required(ROLE_ADMIN)
def change_plan_route():
    new_plan = request.form.get("plan", "")
    new_interval = request.form.get("interval", g.tenant.billing_interval)
    if new_plan not in PLANS:
        flash(_("Unknown plan."), "warning")
        return redirect(url_for("billing.index"))
    if new_interval not in ("month", "year"):
        flash(_("Invalid billing interval."), "warning")
        return redirect(url_for("billing.index"))

    active_users = User.query.filter_by(is_active_flag=True).count()
    limit = PLAN_USER_LIMITS[new_plan]
    if active_users > limit:
        flash(
            _(
                "Deactivate users until you have at most %(limit)s active before downgrading.",
                limit=limit,
            ),
            "warning",
        )
        return redirect(url_for("billing.index"))

    used = g.tenant.storage_bytes or 0
    if used > PLAN_STORAGE_BYTES[new_plan]:
        flash(_("Free up storage before downgrading to this plan."), "warning")
        return redirect(url_for("billing.index"))

    try:
        change_plan(g.tenant, new_plan, new_interval)
    except Exception:
        flash(_("Could not change plan. Please try again or contact support."), "danger")
        return redirect(url_for("billing.index"))

    flash(_("Plan updated."), "success")
    return redirect(url_for("billing.index"))
