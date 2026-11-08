from flask import Blueprint, current_app, flash, g, redirect, render_template, url_for
from flask_babel import gettext as _
from flask_login import current_user

from app.blueprints.users.forms import SetPasswordForm, UserCreateForm, UserEditForm
from app.constants import ROLE_ADMIN
from app.extensions import db
from app.models.user import User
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
    return render_template("users/list.html", users=users, seat_usage=seat_usage)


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
