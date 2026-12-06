from flask import Blueprint, flash, g, redirect, render_template, request, url_for
from flask_babel import gettext as _
from flask_login import login_required

from app.constants import ROLE_ADMIN
from app.extensions import db
from app.models.user import User
from app.saas.plans import (
    PLAN_LABELS,
    PLAN_PRICES_MONTHLY_EUR,
    PLAN_PRICES_YEARLY_EUR,
    PLAN_STORAGE_BYTES,
    PLAN_USER_LIMITS,
    PLANS,
)
from app.saas.provider import support_hint
from app.saas.stripe_billing import (
    cancel_subscription_now,
    change_plan,
    create_portal_session,
    create_reactivation_checkout,
    reconcile_reactivation,
)
from app.utils.decorators import roles_required

bp = Blueprint("billing", __name__, url_prefix="/billing")


@bp.route("/")
@login_required
@roles_required(ROLE_ADMIN)
def index():
    tenant = g.tenant
    session_id = request.args.get("session_id", "")
    if session_id:
        reconcile_reactivation(tenant, session_id)
        if tenant.status != "canceled":
            flash(_("Welcome back! Your subscription is active again."), "success")
            return redirect(url_for("billing.index"))
        flash(_("Payment received. Reactivating your store — refresh in a moment."), "info")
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
        flash(_("Could not open the billing portal.") + " " + support_hint(), "danger")
        return redirect(url_for("billing.index"))
    return redirect(session.url)


@bp.route("/reactivate", methods=["POST"])
@login_required
@roles_required(ROLE_ADMIN)
def reactivate():
    if g.tenant.status != "canceled":
        return redirect(url_for("billing.index"))
    try:
        checkout = create_reactivation_checkout(g.tenant)
    except Exception:
        flash(_("Could not start checkout.") + " " + support_hint(), "danger")
        return redirect(url_for("billing.index"))
    return redirect(checkout.url)


@bp.route("/close", methods=["POST"])
@login_required
@roles_required(ROLE_ADMIN)
def close_store():
    from app.saas.emails import send_subscription_ended_email
    from app.saas.lifecycle import schedule_data_deletion

    tenant = g.tenant
    if tenant.status in ("suspended", "canceled"):
        # Suspension is an operator decision; closing (and later
        # reactivating) must not be a way around it.
        return redirect(url_for("billing.index"))
    if (request.form.get("confirm_slug") or "").strip().lower() != tenant.slug:
        flash(_("Type your store URL exactly to confirm closing the store."), "warning")
        return redirect(url_for("billing.index"))
    try:
        cancel_subscription_now(tenant)
    except Exception:
        flash(_("Could not cancel the subscription.") + " " + support_hint(), "danger")
        return redirect(url_for("billing.index"))
    tenant.status = "canceled"
    newly_scheduled = schedule_data_deletion(tenant)
    db.session.commit()
    if newly_scheduled:
        send_subscription_ended_email(tenant)
    flash(
        _(
            "Your store is closed. Its data will be permanently deleted on %(date)s; "
            "you can export it or reactivate until then.",
            date=tenant.data_delete_after.strftime("%d/%m/%Y"),
        ),
        "info",
    )
    return redirect(url_for("billing.index"))


@bp.route("/change-plan", methods=["POST"])
@login_required
@roles_required(ROLE_ADMIN)
def change_plan_route():
    if g.tenant.status == "canceled":
        flash(_("Reactivate your subscription first."), "warning")
        return redirect(url_for("billing.index"))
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
        flash(_("Could not change plan.") + " " + support_hint(), "danger")
        return redirect(url_for("billing.index"))

    flash(_("Plan updated."), "success")
    return redirect(url_for("billing.index"))
