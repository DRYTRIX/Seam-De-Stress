from flask import Blueprint, current_app, flash, g, redirect, render_template, url_for
from flask_babel import gettext as _
from flask_login import current_user

from app.blueprints.users.forms import InviteForm, SetPasswordForm, UserCreateForm, UserEditForm
from app.constants import ROLE_ADMIN
from app.extensions import db
from app.models.user import User, UserInvite
from app.utils.capabilities import google_login_configured
from app.utils.decorators import roles_required

bp = Blueprint("users", __name__, url_prefix="/users")


def _self_edit_guard(user):
    """Admins manage their own profile via My account, not this screen —
    editing role/active-status/password for yourself here would let an admin
    accidentally lock themselves out."""
    if user.id == current_user.id:
        flash(_("Use My account to edit your own profile."), "info")
        return redirect(url_for("auth.account"))
    return None


@bp.route("/")
@roles_required(ROLE_ADMIN)
def list_users():
    users = User.query.order_by(User.username).all()
    seat_usage = None
    if current_app.config.get("DEPLOYMENT_MODE") == "saas" and getattr(g, "tenant", None):
        from app.saas.plans import PLAN_USER_LIMITS

        active = sum(1 for u in users if u.is_active_flag)
        seat_usage = {
            "active": active,
            "limit": PLAN_USER_LIMITS.get(g.tenant.plan),
        }
    pending_invites = (
        UserInvite.query.filter(UserInvite.accepted_at.is_(None))
        .order_by(UserInvite.created_at.desc())
        .all()
    )
    if seat_usage is not None:
        seat_usage["pending"] = len(pending_invites)
    return render_template(
        "users/list.html",
        users=users,
        seat_usage=seat_usage,
        pending_invites=pending_invites,
        invite_form=InviteForm(),
        google_invites=google_login_configured(),
    )


def _shop_name():
    from app.models.settings import Settings

    tenant = getattr(g, "tenant", None)
    return (
        Settings.get_solo().company_name
        or (tenant.name if tenant else None)
        or current_app.config["APP_NAME"]
    )


def _send_invite(invite):
    from app.services.invites import send_invite_email

    raw = invite.issue_token()
    db.session.commit()
    sent, accept_url = send_invite_email(invite, raw, _shop_name())
    if sent:
        flash(_("Invite emailed to %(email)s.", email=invite.email), "success")
    else:
        # Email not configured or failed: let the admin pass the link on.
        flash(
            _(
                "The invite email could not be sent. Share this link with %(email)s "
                "yourself (valid for 7 days): %(url)s",
                email=invite.email,
                url=accept_url,
            ),
            "warning",
        )


@bp.route("/invites", methods=["POST"])
@roles_required(ROLE_ADMIN)
def create_invite():
    form = InviteForm()
    if not form.validate_on_submit():
        flash(_("Enter a valid email address."), "danger")
        return redirect(url_for("users.list_users"))

    email = form.email.data.strip().lower()
    if User.query.filter_by(email=email).first():
        flash(_("That email already belongs to a user."), "info")
        return redirect(url_for("users.list_users"))

    existing = UserInvite.query.filter_by(email=email).first()
    if existing is not None and existing.is_pending:
        flash(_("That email is already invited."), "info")
        return redirect(url_for("users.list_users"))
    if existing is not None and not existing.is_pending:
        flash(_("That invite was already accepted."), "info")
        return redirect(url_for("users.list_users"))

    from app.saas.limits import LimitExceeded, assert_user_slot_available, flash_limit_error

    try:
        assert_user_slot_available(count_pending_invites=True)
    except LimitExceeded as exc:
        flash_limit_error(exc)
        return redirect(url_for("users.list_users"))

    invite = UserInvite(email=email, invited_by_id=current_user.id)
    db.session.add(invite)
    _send_invite(invite)
    return redirect(url_for("users.list_users"))


@bp.route("/invites/<int:invite_id>/resend", methods=["POST"])
@roles_required(ROLE_ADMIN)
def resend_invite(invite_id):
    invite = db.get_or_404(UserInvite, invite_id)
    if not invite.is_pending:
        flash(_("That invite was already accepted."), "info")
        return redirect(url_for("users.list_users"))
    # A fresh token invalidates the previously emailed link.
    _send_invite(invite)
    return redirect(url_for("users.list_users"))


@bp.route("/invites/<int:invite_id>/revoke", methods=["POST"])
@roles_required(ROLE_ADMIN)
def revoke_invite(invite_id):
    invite = db.get_or_404(UserInvite, invite_id)
    if invite.accepted_at is not None:
        flash(_("That invite was already accepted."), "info")
        return redirect(url_for("users.list_users"))
    db.session.delete(invite)
    db.session.commit()
    flash(_("Invite for %(email)s revoked.", email=invite.email), "info")
    return redirect(url_for("users.list_users"))


@bp.route("/new", methods=["GET", "POST"])
@roles_required(ROLE_ADMIN)
def create():
    form = UserCreateForm()
    if form.validate_on_submit():
        from app.saas.limits import LimitExceeded, assert_user_slot_available, flash_limit_error

        try:
            assert_user_slot_available()
        except LimitExceeded as exc:
            flash_limit_error(exc)
            return render_template("users/form.html", form=form, user=None)

        username = form.username.data.strip()
        email = form.email.data.strip() if form.email.data else None
        if User.query.filter_by(username=username).first():
            flash(_("That username is already taken."), "danger")
        elif email and User.query.filter_by(email=email).first():
            flash(_("That email address is already in use."), "danger")
        else:
            user = User(
                username=username,
                full_name=form.full_name.data,
                email=email,
                role=form.role.data,
                preferred_language=form.preferred_language.data,
            )
            user.set_password(form.password.data)
            db.session.add(user)
            db.session.commit()
            flash(_("User “%(name)s” created.", name=user.full_name), "success")
            return redirect(url_for("users.list_users"))
    return render_template("users/form.html", form=form, user=None)


@bp.route("/<int:user_id>/edit", methods=["GET", "POST"])
@roles_required(ROLE_ADMIN)
def edit(user_id):
    user = db.get_or_404(User, user_id)
    guard = _self_edit_guard(user)
    if guard:
        return guard

    form = UserEditForm(obj=user)
    if form.validate_on_submit():
        email = form.email.data.strip() if form.email.data else None
        if email and User.query.filter(User.email == email, User.id != user.id).first():
            flash(_("That email address is already in use."), "danger")
        else:
            if form.is_active_flag.data and not user.is_active_flag:
                from app.saas.limits import (
                    LimitExceeded,
                    assert_user_slot_available,
                    flash_limit_error,
                )

                try:
                    assert_user_slot_available()
                except LimitExceeded as exc:
                    flash_limit_error(exc)
                    return render_template("users/form.html", form=form, user=user)
            user.full_name = form.full_name.data
            user.email = email
            user.role = form.role.data
            user.preferred_language = form.preferred_language.data
            user.is_active_flag = form.is_active_flag.data
            db.session.commit()
            flash(_("User “%(name)s” updated.", name=user.full_name), "success")
            return redirect(url_for("users.list_users"))
    return render_template("users/form.html", form=form, user=user)


@bp.route("/<int:user_id>/reset-password", methods=["GET", "POST"])
@roles_required(ROLE_ADMIN)
def reset_password(user_id):
    user = db.get_or_404(User, user_id)
    guard = _self_edit_guard(user)
    if guard:
        return guard

    form = SetPasswordForm()
    if form.validate_on_submit():
        user.set_password(form.password.data)
        db.session.commit()
        flash(_("Password set for “%(name)s”.", name=user.full_name), "success")
        return redirect(url_for("users.list_users"))
    return render_template("users/reset_password.html", form=form, user=user)


@bp.route("/<int:user_id>/toggle-active", methods=["POST"])
@roles_required(ROLE_ADMIN)
def toggle_active(user_id):
    user = db.get_or_404(User, user_id)
    guard = _self_edit_guard(user)
    if guard:
        return guard

    if not user.is_active_flag:
        from app.saas.limits import LimitExceeded, assert_user_slot_available, flash_limit_error

        try:
            assert_user_slot_available()
        except LimitExceeded as exc:
            flash_limit_error(exc)
            return redirect(url_for("users.list_users"))
    user.is_active_flag = not user.is_active_flag
    db.session.commit()
    flash(
        _("“%(name)s” is now active.", name=user.full_name)
        if user.is_active_flag
        else _("“%(name)s” is now deactivated.", name=user.full_name),
        "info",
    )
    return redirect(url_for("users.list_users"))
