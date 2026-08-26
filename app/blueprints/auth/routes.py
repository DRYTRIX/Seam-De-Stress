import secrets
from datetime import timedelta
from urllib.parse import urlsplit

from flask import Blueprint, current_app, flash, redirect, render_template, request, url_for
from flask_babel import gettext as _
from flask_babel import refresh as refresh_babel
from flask_login import current_user, login_required, login_user, logout_user

from app.blueprints.auth.forms import AccountForm, ForgotPasswordForm, LoginForm, ResetPasswordForm
from app.extensions import db, limiter
from app.models.mixins import utcnow
from app.models.user import User
from app.services.notifications import CHANNELS, NotificationError

bp = Blueprint("auth", __name__, url_prefix="/auth")

RESET_TOKEN_VALID_FOR = timedelta(hours=1)


@bp.route("/login", methods=["GET", "POST"])
@limiter.limit(lambda: current_app.config["LOGIN_RATE_LIMIT"], methods=["POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("main.dashboard"))

    form = LoginForm()
    if form.validate_on_submit():
        user = User.query.filter_by(username=form.username.data.strip()).first()
        if user is None or not user.is_active or not user.check_password(form.password.data):
            flash(_("Invalid username or password."), "danger")
            return render_template("auth/login.html", form=form)

        login_user(user, remember=form.remember_me.data)
        user.last_login_at = utcnow()
        db.session.commit()

        next_page = request.args.get("next")
        if not next_page or urlsplit(next_page).netloc != "":
            next_page = url_for("main.dashboard")
        return redirect(next_page)

    return render_template("auth/login.html", form=form)


@bp.route("/logout", methods=["POST"])
@login_required
def logout():
    logout_user()
    flash(_("You have been logged out."), "info")
    return redirect(url_for("auth.login"))


@bp.route("/forgot-password", methods=["GET", "POST"])
@limiter.limit(lambda: current_app.config["LOGIN_RATE_LIMIT"], methods=["POST"])
def forgot_password():
    if current_user.is_authenticated:
        return redirect(url_for("main.dashboard"))

    form = ForgotPasswordForm()
    if form.validate_on_submit():
        user = User.query.filter_by(email=form.email.data.strip()).first()
        if user is not None and user.is_active:
            user.reset_token = secrets.token_urlsafe(32)
            user.reset_token_expires_at = utcnow() + RESET_TOKEN_VALID_FOR
            db.session.commit()

            reset_url = url_for("auth.reset_password", token=user.reset_token, _external=True)
            subject = _("Reset your %(app_name)s password", app_name=current_app.config["APP_NAME"])
            body = _(
                "Hi %(name)s,\n\n"
                "Use the link below to set a new password. It expires in one hour "
                "and can only be used once.\n\n%(reset_url)s\n\n"
                "If you didn't request this, you can ignore this email.",
                name=user.full_name,
                reset_url=reset_url,
            )
            try:
                CHANNELS["email"].send(to=user.email, subject=subject, body=body)
            except NotificationError:
                current_app.logger.warning("Password reset email could not be sent to %s", user.email)

        # Same message regardless of whether the account exists, to avoid
        # leaking which emails are registered.
        flash(_("If that email address has an account, a reset link has been sent."), "info")
        return redirect(url_for("auth.login"))

    return render_template("auth/forgot_password.html", form=form)


@bp.route("/reset-password/<token>", methods=["GET", "POST"])
def reset_password(token):
    if current_user.is_authenticated:
        return redirect(url_for("main.dashboard"))

    user = User.query.filter_by(reset_token=token).first()
    # SQLite drops tzinfo on round-trip for DateTime(timezone=True) columns
    # (Postgres preserves it) — compare naive-UTC on both sides so this works
    # identically on both supported backends.
    expires_at = user.reset_token_expires_at if user else None
    if expires_at is not None and expires_at.tzinfo is not None:
        expires_at = expires_at.replace(tzinfo=None)
    now = utcnow().replace(tzinfo=None)
    if user is None or expires_at is None or expires_at < now:
        flash(_("That reset link is invalid or has expired."), "danger")
        return redirect(url_for("auth.forgot_password"))

    form = ResetPasswordForm()
    if form.validate_on_submit():
        user.set_password(form.password.data)
        user.reset_token = None
        user.reset_token_expires_at = None
        db.session.commit()
        flash(_("Your password has been reset. You can now sign in."), "success")
        return redirect(url_for("auth.login"))

    return render_template("auth/reset_password.html", form=form)


@bp.route("/account", methods=["GET", "POST"])
@login_required
def account():
    form = AccountForm(obj=current_user)
    if form.validate_on_submit():
        current_user.full_name = form.full_name.data
        current_user.preferred_language = form.preferred_language.data
        if form.new_password.data:
            current_user.set_password(form.new_password.data)
        db.session.commit()
        # Locale is cached per-request by Flask-Babel; without this, a
        # language change wouldn't take effect until the *next* request.
        refresh_babel()
        flash(_("Account updated."), "success")
        return redirect(url_for("auth.account"))
    return render_template("auth/account.html", form=form)
