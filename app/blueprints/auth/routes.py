from datetime import timedelta
from urllib.parse import urlsplit

import pyotp
from flask import (
    Blueprint,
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
from flask_babel import refresh as refresh_babel
from flask_login import current_user, login_required, login_user, logout_user
from flask_wtf import FlaskForm
from wtforms import StringField
from wtforms.validators import DataRequired, Length

from app.blueprints.auth.forms import AccountForm, ForgotPasswordForm, LoginForm, ResetPasswordForm
from app.extensions import db, limiter
from app.models.mixins import utcnow
from app.models.user import User
from app.services.notifications import CHANNELS, NotificationError
from app.utils.qr import qr_data_uri

bp = Blueprint("auth", __name__, url_prefix="/auth")

RESET_TOKEN_VALID_FOR = timedelta(hours=1)


class TotpForm(FlaskForm):
    token = StringField(_l("Authentication code"), validators=[DataRequired(), Length(min=6, max=8)])


def _shop_branding():
    tenant = getattr(g, "tenant", None)
    shop_name = None
    shop_logo_url = None
    tenant_slug = tenant.slug if tenant else None
    if tenant is not None:
        try:
            from app.models.settings import Settings

            settings = Settings.get_solo()
            shop_name = settings.company_name or tenant.name
            if settings.logo_file_id:
                shop_logo_url = url_for("main.stored_file", file_id=settings.logo_file_id)
        except Exception:
            db.session.rollback()
            shop_name = tenant.name
    return dict(shop_name=shop_name, shop_logo_url=shop_logo_url, tenant_slug=tenant_slug)


@bp.route("/login", methods=["GET", "POST"])
@limiter.limit(lambda: current_app.config["LOGIN_RATE_LIMIT"], methods=["POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("main.dashboard"))

    form = LoginForm()
    branding = _shop_branding()
    if form.validate_on_submit():
        identifier = form.username.data.strip()
        user = User.query.filter_by(username=identifier).first()
        if user is None and "@" in identifier:
            user = User.query.filter_by(email=identifier.lower()).first()
        if user is None or not user.is_active or not user.check_password(form.password.data):
            flash(_("Invalid username or password."), "danger")
            return render_template("auth/login.html", form=form, **branding)

        if user.totp_enabled:
            remember = form.remember_me.data
            session.clear()
            session["pending_2fa_user_id"] = user.id
            session["pending_2fa_remember"] = remember
            return redirect(url_for("auth.verify_2fa"))

        remember = form.remember_me.data
        next_page = request.args.get("next")
        tenant = getattr(g, "tenant", None)
        session.clear()
        login_user(user, remember=remember)
        session["2fa_verified"] = True
        if tenant is not None:
            session["tenant_slug"] = tenant.slug
        user.last_login_at = utcnow()
        db.session.commit()

        # Same-origin relative paths only; reject cross-tenant /s/<other>/… bounce.
        if (
            not next_page
            or urlsplit(next_page).netloc != ""
            or not next_page.startswith("/")
            or next_page.startswith("//")
        ):
            next_page = url_for("main.dashboard")
        elif tenant is not None and next_page.startswith("/s/"):
            allowed = f"/s/{tenant.slug}"
            if next_page != allowed and not next_page.startswith(allowed + "/"):
                next_page = url_for("main.dashboard")
        return redirect(next_page)

    return render_template("auth/login.html", form=form, **branding)


@bp.route("/2fa/verify", methods=["GET", "POST"])
@limiter.limit(lambda: current_app.config["LOGIN_RATE_LIMIT"], methods=["POST"])
def verify_2fa():
    user_id = session.get("pending_2fa_user_id")
    if not user_id:
        return redirect(url_for("auth.login"))
    user = db.session.get(User, user_id)
    if user is None or not user.totp_enabled:
        session.pop("pending_2fa_user_id", None)
        return redirect(url_for("auth.login"))

    form = TotpForm()
    if form.validate_on_submit():
        totp = pyotp.TOTP(user.totp_secret)
        if totp.verify(form.token.data.strip(), valid_window=1):
            remember = session.pop("pending_2fa_remember", False)
            tenant = getattr(g, "tenant", None)
            session.clear()
            login_user(user, remember=remember)
            session["2fa_verified"] = True
            if tenant is not None:
                session["tenant_slug"] = tenant.slug
            user.last_login_at = utcnow()
            db.session.commit()
            return redirect(url_for("main.dashboard"))
        flash(_("Invalid authentication code."), "danger")
    return render_template("auth/verify_2fa.html", form=form, **_shop_branding())


@bp.route("/stop-impersonating", methods=["POST"])
@login_required
def stop_impersonating():
    """End operator impersonation (tenant-scoped session cookie)."""
    if not session.get("impersonating"):
        return redirect(url_for("main.dashboard"))
    logout_user()
    session.clear()
    return redirect("/operator/login")


@bp.route("/2fa/setup", methods=["GET", "POST"])
@login_required
def setup_2fa():
    if current_user.totp_enabled:
        flash(_("Two-factor authentication is already enabled."), "info")
        return redirect(url_for("auth.account"))

    if "totp_setup_secret" not in session:
        session["totp_setup_secret"] = pyotp.random_base32()
    secret = session["totp_setup_secret"]
    uri = pyotp.TOTP(secret).provisioning_uri(
        name=current_user.email or current_user.username,
        issuer_name=current_app.config["APP_NAME"],
    )
    qr_uri = qr_data_uri(uri)

    form = TotpForm()
    if form.validate_on_submit():
        if pyotp.TOTP(secret).verify(form.token.data.strip(), valid_window=1):
            current_user.totp_secret = secret
            current_user.totp_enabled = True
            db.session.commit()
            session.pop("totp_setup_secret", None)
            session["2fa_verified"] = True
            flash(_("Two-factor authentication enabled."), "success")
            return redirect(url_for("auth.account"))
        flash(_("Invalid authentication code. Try again."), "danger")

    return render_template("auth/setup_2fa.html", form=form, qr_uri=qr_uri, secret=secret)


@bp.route("/2fa/disable", methods=["POST"])
@login_required
def disable_2fa():
    form = TotpForm()
    if form.validate_on_submit() and current_user.totp_secret:
        if pyotp.TOTP(current_user.totp_secret).verify(form.token.data.strip(), valid_window=1):
            current_user.totp_enabled = False
            current_user.totp_secret = None
            db.session.commit()
            flash(_("Two-factor authentication disabled."), "info")
            return redirect(url_for("auth.account"))
    flash(_("Could not disable two-factor authentication."), "danger")
    return redirect(url_for("auth.account"))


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
            raw_token = user.issue_reset_token()
            user.reset_token_expires_at = utcnow() + RESET_TOKEN_VALID_FOR
            db.session.commit()

            reset_url = url_for("auth.reset_password", token=raw_token, _external=True)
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

    return render_template("auth/forgot_password.html", form=form, **_shop_branding())


@bp.route("/reset-password/<token>", methods=["GET", "POST"])
@limiter.limit(lambda: current_app.config["LOGIN_RATE_LIMIT"], methods=["POST"])
def reset_password(token):
    if current_user.is_authenticated:
        return redirect(url_for("main.dashboard"))

    user = User.find_by_reset_token(token)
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
        db.session.commit()
        flash(_("Your password has been reset. You can now sign in."), "success")
        return redirect(url_for("auth.login"))

    return render_template("auth/reset_password.html", form=form, **_shop_branding())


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
