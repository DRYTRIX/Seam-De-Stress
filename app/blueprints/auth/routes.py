from urllib.parse import urlsplit

import pyotp
from flask import (
    Blueprint,
    current_app,
    flash,
    g,
    make_response,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from flask_babel import gettext as _
from flask_babel import refresh as refresh_babel
from flask_login import current_user, login_required, login_user, logout_user

from app.blueprints.auth.forms import (
    AcceptInviteForm,
    AccountForm,
    EmailOtpForm,
    ForgotPasswordForm,
    LoginForm,
    ResetPasswordForm,
    TotpForm,
)
from app.extensions import db, limiter
from app.models.mixins import utcnow
from app.models.user import User, UserInvite
from app.services.notifications import CHANNELS, NotificationError
from app.services.two_factor import (
    EmailOtpCooldown,
    EmailOtpError,
    check_trusted_device,
    email_2fa_available,
    issue_trusted_device_cookie,
    send_email_code,
    verify_email_code,
)
from app.utils.qr import qr_data_uri

bp = Blueprint("auth", __name__, url_prefix="/auth")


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


def _safe_next_page(tenant):
    next_page = request.args.get("next")
    # Same-origin relative paths only; reject cross-tenant /s/<other>/… bounce.
    if (
        not next_page
        or urlsplit(next_page).netloc != ""
        or not next_page.startswith("/")
        or next_page.startswith("//")
    ):
        return url_for("main.dashboard")
    if tenant is not None and next_page.startswith("/s/"):
        allowed = f"/s/{tenant.slug}"
        if next_page != allowed and not next_page.startswith(allowed + "/"):
            return url_for("main.dashboard")
    return next_page


def _finish_login(user, *, remember=False, trust_device=False):
    login_user(user, remember=remember)
    session["2fa_verified"] = True
    tenant = getattr(g, "tenant", None)
    if tenant is not None:
        session["tenant_slug"] = tenant.slug
    user.last_login_at = utcnow()
    db.session.commit()

    response = make_response(redirect(_safe_next_page(tenant)))
    if trust_device:
        issue_trusted_device_cookie(response, user)
    return response


def _google_login_button_visible():
    if current_app.config.get("DEPLOYMENT_MODE") != "saas":
        return False
    if not (
        current_app.config.get("GOOGLE_CLIENT_ID")
        and current_app.config.get("GOOGLE_CLIENT_SECRET")
    ):
        return False
    if getattr(g, "tenant", None) is None:
        return False
    try:
        from app.models.settings import Settings

        return bool(Settings.get_solo().google_login_enabled)
    except Exception:
        db.session.rollback()
        return False


@bp.route("/login", methods=["GET", "POST"])
@limiter.limit(lambda: current_app.config["LOGIN_RATE_LIMIT"], methods=["POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("main.dashboard"))

    form = LoginForm()
    branding = _shop_branding()
    branding["google_login_available"] = _google_login_button_visible()
    if form.validate_on_submit():
        identifier = form.username.data.strip()
        user = User.query.filter_by(username=identifier).first()
        if user is None and "@" in identifier:
            user = User.query.filter_by(email=identifier.lower()).first()
        if user is None or not user.is_active or not user.check_password(form.password.data):
            flash(_("Invalid username or password."), "danger")
            return render_template("auth/login.html", form=form, **branding)

        if user.two_factor_enabled and not check_trusted_device(user):
            session["pending_2fa_user_id"] = user.id
            session["pending_2fa_remember"] = form.remember_me.data
            # Email-only users get a code automatically; TOTP users opt in via
            # "Send code by email" on the verify page.
            if user.email_otp_enabled and not user.totp_enabled and email_2fa_available():
                try:
                    send_email_code(user, purpose="login")
                    flash(_("A sign-in code has been sent to your email."), "info")
                except EmailOtpCooldown as exc:
                    flash(
                        _(
                            "Please wait %(seconds)s seconds before requesting another code.",
                            seconds=exc.retry_after_seconds,
                        ),
                        "warning",
                    )
                except EmailOtpError:
                    current_app.logger.warning(
                        "Could not send login email OTP to user %s", user.id
                    )
                    flash(_("Could not send the sign-in code. Try again shortly."), "danger")
            return redirect(url_for("auth.verify_2fa"))

        return _finish_login(user, remember=form.remember_me.data)

    return render_template("auth/login.html", form=form, **branding)


@bp.route("/2fa/verify", methods=["GET", "POST"])
@limiter.limit(lambda: current_app.config["LOGIN_RATE_LIMIT"], methods=["POST"])
def verify_2fa():
    user_id = session.get("pending_2fa_user_id")
    if not user_id:
        return redirect(url_for("auth.login"))
    user = db.session.get(User, user_id)
    if user is None or not user.two_factor_enabled:
        session.pop("pending_2fa_user_id", None)
        return redirect(url_for("auth.login"))

    form = TotpForm()
    can_email = bool(user.email) and email_2fa_available()
    email_sent = bool(user.email_otp_hash and user.email_otp_expires_at)
    branding = _shop_branding()

    if form.validate_on_submit():
        token = form.token.data.strip()
        ok = False
        if user.totp_enabled and user.totp_secret:
            ok = pyotp.TOTP(user.totp_secret).verify(token, valid_window=1)
        if not ok and (user.email_otp_enabled or user.totp_enabled):
            # Accept an emailed code as primary (email-only) or as TOTP fallback.
            ok = verify_email_code(user, token)
        if ok:
            remember = session.pop("pending_2fa_remember", False)
            session.pop("pending_2fa_user_id", None)
            return _finish_login(
                user,
                remember=remember,
                trust_device=bool(form.trust_device.data),
            )
        flash(_("Invalid authentication code."), "danger")

    return render_template(
        "auth/verify_2fa.html",
        form=form,
        can_email=can_email,
        email_sent=email_sent,
        totp_enabled=bool(user.totp_enabled),
        email_otp_enabled=bool(user.email_otp_enabled),
        **branding,
    )


@bp.route("/2fa/email/send", methods=["POST"])
@limiter.limit(lambda: current_app.config["LOGIN_RATE_LIMIT"], methods=["POST"])
def send_2fa_email():
    user_id = session.get("pending_2fa_user_id")
    if not user_id:
        return redirect(url_for("auth.login"))
    user = db.session.get(User, user_id)
    if user is None or not user.two_factor_enabled:
        session.pop("pending_2fa_user_id", None)
        return redirect(url_for("auth.login"))
    if not user.email or not email_2fa_available():
        flash(_("Email codes are not available."), "danger")
        return redirect(url_for("auth.verify_2fa"))

    try:
        send_email_code(user, purpose="login")
        flash(_("A sign-in code has been sent to your email."), "info")
    except EmailOtpCooldown as exc:
        flash(
            _(
                "Please wait %(seconds)s seconds before requesting another code.",
                seconds=exc.retry_after_seconds,
            ),
            "warning",
        )
    except EmailOtpError:
        current_app.logger.warning("Could not send login email OTP to user %s", user.id)
        flash(_("Could not send the sign-in code. Try again shortly."), "danger")
    return redirect(url_for("auth.verify_2fa"))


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
        flash(_("Authenticator-app two-factor authentication is already enabled."), "info")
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
            flash(_("Authenticator-app two-factor authentication enabled."), "success")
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
            current_user.bump_trusted_device_version()
            db.session.commit()
            flash(_("Authenticator-app two-factor authentication disabled."), "info")
            return redirect(url_for("auth.account"))
    flash(_("Could not disable authenticator-app two-factor authentication."), "danger")
    return redirect(url_for("auth.account"))


@bp.route("/2fa/email/setup", methods=["GET", "POST"])
@login_required
def setup_email_2fa():
    if current_user.email_otp_enabled:
        flash(_("Email two-factor authentication is already enabled."), "info")
        return redirect(url_for("auth.account"))
    if not current_user.email:
        flash(_("Add an email address before enabling email two-factor authentication."), "danger")
        return redirect(url_for("auth.account"))
    if not email_2fa_available():
        flash(_("Email is not configured on this server."), "danger")
        return redirect(url_for("auth.account"))

    form = EmailOtpForm()
    if request.method == "GET" and not current_user.email_otp_hash:
        try:
            send_email_code(current_user, purpose="setup")
            flash(_("A confirmation code has been sent to your email."), "info")
        except EmailOtpCooldown as exc:
            flash(
                _(
                    "Please wait %(seconds)s seconds before requesting another code.",
                    seconds=exc.retry_after_seconds,
                ),
                "warning",
            )
        except EmailOtpError:
            flash(_("Could not send the confirmation code. Try again shortly."), "danger")
            return redirect(url_for("auth.account"))

    if form.validate_on_submit():
        if verify_email_code(current_user, form.token.data):
            current_user.email_otp_enabled = True
            db.session.commit()
            session["2fa_verified"] = True
            flash(_("Email two-factor authentication enabled."), "success")
            return redirect(url_for("auth.account"))
        flash(_("Invalid confirmation code. Try again."), "danger")

    return render_template("auth/setup_email_2fa.html", form=form)


@bp.route("/2fa/email/setup/resend", methods=["POST"])
@login_required
def resend_email_2fa_setup():
    if current_user.email_otp_enabled or not current_user.email or not email_2fa_available():
        return redirect(url_for("auth.account"))
    try:
        send_email_code(current_user, purpose="setup")
        flash(_("A confirmation code has been sent to your email."), "info")
    except EmailOtpCooldown as exc:
        flash(
            _(
                "Please wait %(seconds)s seconds before requesting another code.",
                seconds=exc.retry_after_seconds,
            ),
            "warning",
        )
    except EmailOtpError:
        flash(_("Could not send the confirmation code. Try again shortly."), "danger")
    return redirect(url_for("auth.setup_email_2fa"))


@bp.route("/2fa/email/disable", methods=["GET", "POST"])
@login_required
def disable_email_2fa():
    if not current_user.email_otp_enabled:
        return redirect(url_for("auth.account"))
    if not current_user.email or not email_2fa_available():
        flash(_("Email is not available; contact an admin to disable email 2FA."), "danger")
        return redirect(url_for("auth.account"))

    form = EmailOtpForm()
    if request.method == "GET" and not current_user.email_otp_hash:
        try:
            send_email_code(current_user, purpose="disable")
            flash(_("A confirmation code has been sent to your email."), "info")
        except EmailOtpCooldown as exc:
            flash(
                _(
                    "Please wait %(seconds)s seconds before requesting another code.",
                    seconds=exc.retry_after_seconds,
                ),
                "warning",
            )
        except EmailOtpError:
            flash(_("Could not send the confirmation code. Try again shortly."), "danger")
            return redirect(url_for("auth.account"))

    if form.validate_on_submit():
        if verify_email_code(current_user, form.token.data):
            current_user.email_otp_enabled = False
            current_user.bump_trusted_device_version()
            db.session.commit()
            flash(_("Email two-factor authentication disabled."), "info")
            return redirect(url_for("auth.account"))
        flash(_("Invalid confirmation code. Try again."), "danger")

    return render_template("auth/disable_email_2fa.html", form=form)


@bp.route("/2fa/email/disable/resend", methods=["POST"])
@login_required
def resend_email_2fa_disable():
    if not current_user.email_otp_enabled or not current_user.email or not email_2fa_available():
        return redirect(url_for("auth.account"))
    try:
        send_email_code(current_user, purpose="disable")
        flash(_("A confirmation code has been sent to your email."), "info")
    except EmailOtpCooldown as exc:
        flash(
            _(
                "Please wait %(seconds)s seconds before requesting another code.",
                seconds=exc.retry_after_seconds,
            ),
            "warning",
        )
    except EmailOtpError:
        flash(_("Could not send the confirmation code. Try again shortly."), "danger")
    return redirect(url_for("auth.disable_email_2fa"))


@bp.route("/logout", methods=["POST"])
@login_required
def logout():
    logout_user()
    flash(_("You have been logged out."), "info")
    return redirect(url_for("auth.login"))


def _suggest_username(email):
    import re

    base = re.sub(r"[^A-Za-z0-9._-]", "", email.split("@", 1)[0])[:60] or "staff"
    candidate, n = base, 2
    while User.query.filter_by(username=candidate).first() is not None:
        candidate = f"{base}{n}"
        n += 1
    return candidate


@bp.route("/invite/<token>", methods=["GET", "POST"])
@limiter.limit(lambda: current_app.config["LOGIN_RATE_LIMIT"], methods=["POST"])
def accept_invite(token):
    from flask_babel import get_locale

    from app.saas.limits import LimitExceeded, assert_user_slot_available

    if current_user.is_authenticated:
        flash(_("You are already signed in. Sign out first to accept an invite for another account."), "info")
        return redirect(url_for("main.dashboard"))

    invite = UserInvite.find_valid(token)
    if invite is None:
        flash(_("That invite link is invalid or has expired. Ask your shop admin to send a new one."), "danger")
        return redirect(url_for("auth.login"))
    if User.query.filter_by(email=invite.email).first() is not None:
        flash(_("An account with this email already exists. Sign in instead."), "info")
        return redirect(url_for("auth.login"))

    form = AcceptInviteForm()
    if request.method == "GET":
        form.username.data = _suggest_username(invite.email)

    if form.validate_on_submit():
        username = form.username.data.strip()
        if User.query.filter_by(username=username).first() is not None:
            form.username.errors.append(_("That username is already taken."))
        else:
            try:
                assert_user_slot_available()
            except LimitExceeded:
                flash(_("This shop has no free user seats right now. Ask your shop admin."), "warning")
                return redirect(url_for("auth.login"))
            locale = str(get_locale() or "")
            user = User(
                username=username,
                full_name=form.full_name.data.strip(),
                email=invite.email,
                role="staff",
                preferred_language=locale if locale in current_app.config["LANGUAGES"] else "nl",
            )
            user.set_password(form.password.data)
            db.session.add(user)
            db.session.flush()
            invite.mark_accepted(user)
            db.session.commit()
            flash(_("Welcome, %(name)s! Your account is ready.", name=user.full_name), "success")
            return _finish_login(user)

    return render_template(
        "auth/accept_invite.html",
        form=form,
        invite=invite,
        google_login_available=_google_login_button_visible(),
        **_shop_branding(),
    )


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
        user.bump_trusted_device_version()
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
            current_user.bump_trusted_device_version()
        db.session.commit()
        # Locale is cached per-request by Flask-Babel; without this, a
        # language change wouldn't take effect until the *next* request.
        refresh_babel()
        flash(_("Account updated."), "success")
        return redirect(url_for("auth.account"))
    return render_template(
        "auth/account.html",
        form=form,
        email_2fa_available=email_2fa_available(),
    )
