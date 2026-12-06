"""Google sign-in routes.

Tenant-scoped:
  GET /auth/google/start
  GET /auth/google/complete

Platform-scoped (SaaS only, registered separately):
  GET /auth/google/callback
"""

from __future__ import annotations

import secrets

from flask import (
    Blueprint,
    current_app,
    flash,
    g,
    redirect,
    request,
    session,
    url_for,
)
from flask_babel import gettext as _
from flask_login import current_user, login_user

from app.extensions import db, limiter
from app.models.mixins import utcnow
from app.services.google_auth import (
    build_authorize_url,
    exchange_code_for_profile,
    issue_handoff_token,
    issue_oauth_state,
    resolve_google_user,
    verify_handoff_token,
    verify_oauth_state,
)
from app.utils.capabilities import google_login_configured

bp = Blueprint("google_auth", __name__, url_prefix="/auth/google")

# Central callback lives outside the tenant SCRIPT_NAME rewrite so Google can
# use one redirect URI for every store.
callback_bp = Blueprint("google_auth_callback", __name__)


def _login_redirect():
    return redirect(url_for("auth.login"))


@bp.route("/start")
@limiter.limit(lambda: current_app.config["LOGIN_RATE_LIMIT"])
def start():
    if current_user.is_authenticated:
        return redirect(url_for("main.dashboard"))
    if not google_login_configured():
        flash(_("Google sign-in is not available."), "danger")
        return _login_redirect()

    tenant = getattr(g, "tenant", None)
    if tenant is None:
        flash(_("Google sign-in is only available inside a store."), "danger")
        return redirect("/")

    from app.models.settings import Settings

    if not Settings.get_solo().google_login_enabled:
        flash(_("Google sign-in is disabled for this store."), "danger")
        return _login_redirect()

    nonce = secrets.token_urlsafe(24)
    session["google_oauth_nonce"] = nonce
    state = issue_oauth_state(slug=tenant.slug, nonce=nonce)
    try:
        return redirect(build_authorize_url(state))
    except RuntimeError:
        flash(_("Google sign-in is not available."), "danger")
        return _login_redirect()


@callback_bp.route("/auth/google/callback")
@limiter.limit(lambda: current_app.config["LOGIN_RATE_LIMIT"])
def callback():
    """Central OAuth callback — exchanges the code, then hands off to the store."""
    if current_app.config.get("DEPLOYMENT_MODE") != "saas":
        return ("Not found", 404)
    if not google_login_configured():
        flash(_("Google sign-in is not available."), "danger")
        return redirect("/")

    error = request.args.get("error")
    if error:
        current_app.logger.info("Google OAuth error: %s", error)
        flash(_("Google sign-in was cancelled or denied."), "warning")
        return redirect("/")

    state_data = verify_oauth_state(request.args.get("state", ""))
    if state_data is None:
        flash(_("Google sign-in expired. Please try again."), "danger")
        return redirect("/")

    code = request.args.get("code", "")
    try:
        profile = exchange_code_for_profile(code)
    except ValueError as exc:
        current_app.logger.warning("Google token exchange failed: %s", exc)
        flash(_("Google sign-in failed. Please try again."), "danger")
        return redirect(f"/s/{state_data['slug']}/auth/login")

    if not profile.get("email_verified"):
        flash(_("Your Google email address must be verified to sign in."), "danger")
        return redirect(f"/s/{state_data['slug']}/auth/login")

    handoff = issue_handoff_token(
        slug=state_data["slug"],
        nonce=state_data["nonce"],
        profile=profile,
    )
    return redirect(f"/s/{state_data['slug']}/auth/google/complete?t={handoff}")


@bp.route("/complete")
@limiter.limit(lambda: current_app.config["LOGIN_RATE_LIMIT"])
def complete():
    if current_user.is_authenticated:
        return redirect(url_for("main.dashboard"))

    tenant = getattr(g, "tenant", None)
    if tenant is None:
        flash(_("Google sign-in is only available inside a store."), "danger")
        return redirect("/")

    data = verify_handoff_token(request.args.get("t", ""))
    if data is None or data["slug"] != tenant.slug:
        flash(_("Google sign-in expired. Please try again."), "danger")
        return _login_redirect()

    expected_nonce = session.pop("google_oauth_nonce", None)
    if not expected_nonce or expected_nonce != data["nonce"]:
        flash(_("Google sign-in could not be verified. Please try again."), "danger")
        return _login_redirect()

    if not data.get("email_verified"):
        flash(_("Your Google email address must be verified to sign in."), "danger")
        return _login_redirect()

    try:
        user, created = resolve_google_user(
            sub=data["sub"],
            email=data["email"],
            name=data.get("name") or "",
        )
    except PermissionError as exc:
        reason = str(exc)
        messages = {
            "google_disabled": _("Google sign-in is disabled for this store."),
            "inactive": _("This account is deactivated."),
            "google_mismatch": _("This Google account cannot be linked to that user."),
            "no_invite": _(
                "No invitation found for that Google account. Ask an admin to invite you."
            ),
            "seat_limit": _(
                "All seats on this plan are in use. Ask an admin to upgrade or free a seat."
            ),
        }
        flash(messages.get(reason, _("Google sign-in failed.")), "danger")
        return _login_redirect()

    login_user(user, remember=False)
    session["2fa_verified"] = True
    session["tenant_slug"] = tenant.slug
    user.last_login_at = utcnow()
    db.session.commit()

    if created:
        flash(_("Welcome! Your account was created via Google."), "success")
    return redirect(url_for("main.dashboard"))
