from datetime import date, timedelta

from flask import (
    Blueprint,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    session,
)
from flask_babel import gettext as _
from flask_babel import lazy_gettext as _l
from flask_wtf import FlaskForm
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from wtforms import BooleanField, PasswordField, RadioField, SelectField, StringField
from wtforms.validators import DataRequired, Email, EqualTo, Length, Regexp, ValidationError

from app.extensions import csrf, db, limiter
from app.saas.plans import (
    PLAN_LABELS,
    PLAN_PRICES_MONTHLY_EUR,
    PLAN_PRICES_YEARLY_EUR,
    PLAN_STORAGE_BYTES,
    PLAN_USER_LIMITS,
    PLANS,
)
from app.saas.provider import support_hint
from app.saas.provisioning import SLUG_MAX_LENGTH, schema_name_for_slug, validate_slug
from app.saas.stripe_billing import create_checkout_session

bp = Blueprint("marketing", __name__)

_STATUS_TOKEN_MAX_AGE = 60 * 60 * 2  # 2 hours


def _plan_context():
    return dict(
        plans=PLANS,
        labels=PLAN_LABELS,
        monthly=PLAN_PRICES_MONTHLY_EUR,
        yearly=PLAN_PRICES_YEARLY_EUR,
        users=PLAN_USER_LIMITS,
        storage=PLAN_STORAGE_BYTES,
    )


def _landing_example():
    """Fixed example figures, placed in the current week so dates read naturally."""
    today = date.today()
    monday = today - timedelta(days=today.weekday())
    capacity = 240
    week = [
        {
            "date": monday + timedelta(days=offset),
            "minutes": minutes,
            "capacity": capacity,
            "load_pct": min(100, round(minutes * 100 / capacity)),
        }
        for offset, minutes in enumerate((95, 210, 180, 265, 65))
    ]
    return {"week": week, "ticket_day": monday + timedelta(days=4)}


def _status_serializer():
    return URLSafeTimedSerializer(
        current_app.config["SECRET_KEY"],
        salt="saas-signup-status",
    )


def issue_signup_status_token(checkout_session_id: str) -> str:
    return _status_serializer().dumps({"sid": checkout_session_id})


def verify_signup_status_token(token: str) -> str | None:
    if not token:
        return None
    try:
        data = _status_serializer().loads(token, max_age=_STATUS_TOKEN_MAX_AGE)
    except (BadSignature, SignatureExpired):
        return None
    sid = data.get("sid") if isinstance(data, dict) else None
    return sid if isinstance(sid, str) and sid else None


class SignupForm(FlaskForm):
    shop_name = StringField(_l("Shop name"), validators=[DataRequired(), Length(max=128)])
    slug = StringField(
        _l("Store URL"),
        validators=[
            DataRequired(),
            Length(min=2, max=SLUG_MAX_LENGTH),
            Regexp(
                r"^[a-z0-9]+(?:-[a-z0-9]+)*$",
                message=_l("Use lowercase letters, numbers, and hyphens."),
            ),
        ],
    )
    owner_email = StringField(_l("Your email"), validators=[DataRequired(), Email(), Length(max=255)])
    password = PasswordField(_l("Password"), validators=[DataRequired(), Length(min=8, max=128)])
    password_confirm = PasswordField(
        _l("Confirm password"),
        validators=[DataRequired(), EqualTo("password")],
    )
    language = SelectField(
        _l("Language"),
        choices=[("nl", "Nederlands"), ("fr", "Français"), ("en", "English")],
        default="nl",
    )
    plan = RadioField(
        _l("Plan"),
        choices=[(p, PLAN_LABELS[p]) for p in PLANS],
        default="solo",
        validators=[DataRequired()],
    )
    interval = RadioField(
        _l("Billing"),
        choices=[("month", _l("Monthly")), ("year", _l("Yearly"))],
        default="month",
        validators=[DataRequired()],
    )
    seed_starter_catalog = BooleanField(
        _l("Start with an example price list (Belgian alterations)"),
        default=True,
    )
    accept_terms = BooleanField(
        _l("I agree to the Terms of Service and Privacy Policy"),
        validators=[DataRequired(message=_l("You must accept the terms to continue."))],
    )

    def validate_slug(self, field):
        from app.saas.models import Tenant

        if not validate_slug(field.data):
            raise ValidationError(_("This store URL is not available."))
        existing = Tenant.query.filter_by(slug=field.data).first()
        if existing is None:
            return
        # Abandoned pending signups with the same owner email are resumed in
        # signup() — treat that as available. Any other collision is taken.
        owner = (self.owner_email.data or "").strip().lower()
        if existing.status == "pending" and existing.owner_email == owner:
            return
        raise ValidationError(_("This store URL is already taken."))


@bp.route("/")
def landing():
    if (request.script_root or "").startswith("/s/"):
        from app.blueprints.main.routes import dashboard

        return dashboard()
    return render_template("saas/landing.html", **_plan_context(), **_landing_example())


@bp.route("/features")
def features():
    return render_template("saas/features.html")


@bp.route("/use-cases")
def use_cases():
    return render_template("saas/use_cases.html")


@bp.route("/screenshots")
def screenshots():
    return render_template("saas/screenshots.html")


@bp.route("/faq")
def faq():
    faqs = [
        (
            _("How does the trial work?"),
            _(
                "You get 14 days with a card on file. Cancel before the trial ends and you will not be "
                "charged. After that, billing follows your Solo, Team, or Studio plan."
            ),
        ),
        (
            _("What is included in every plan?"),
            _(
                "Clients, orders, planning, inventory, garment tickets, client portal, notifications, "
                "and invoicing. Plans differ by active users and storage."
            ),
        ),
        (
            _("Can clients check order status without an account?"),
            _(
                "Yes. Every order gets a tokenized tracking link with a QR code. Clients open it on "
                "their phone — no login. Links are revocable anytime."
            ),
        ),
        (
            _("Does it handle invoicing and VAT?"),
            _(
                "Yes. Combine orders into a sequentially-numbered invoice, download a branded PDF with "
                "VAT breakdown, and track draft/sent/paid/overdue."
            ),
        ),
        (
            _("What languages are supported?"),
            _(
                "Dutch (default), French, and English — for staff UI, the client portal, tickets, and "
                "invoice PDFs."
            ),
        ),
        (
            _("Can I self-host instead?"),
            _(
                "Yes. Prefer to run your own servers? The open-source project is on "
                "GitHub: https://github.com/DRYTRIX/Seam-De-Stress"
            ),
        ),
        (
            _("How do I cancel or change plan?"),
            _(
                "From Billing inside your store you can open the Stripe Customer Portal or change plan. "
                "After failed payment there is a grace period before the store locks."
            ),
        ),
    ]
    return render_template("saas/faq.html", faqs=faqs)


@bp.route("/pricing")
def pricing():
    return render_template("saas/pricing.html", **_plan_context())


class SignInForm(FlaskForm):
    slug = StringField(
        _l("Store URL"),
        validators=[
            DataRequired(),
            Length(min=2, max=64),
            Regexp(
                r"^[a-z0-9]+(?:-[a-z0-9]+)*$",
                message=_l("Use lowercase letters, numbers, and hyphens."),
            ),
        ],
    )


@bp.route("/sign-in", methods=["GET", "POST"])
@limiter.limit(lambda: current_app.config["LOGIN_RATE_LIMIT"], methods=["POST"])
def sign_in():
    """Public entry: resolve /s/<slug>/auth/login without enumerating stores loudly."""
    form = SignInForm()
    if form.validate_on_submit():
        from app.saas.models import Tenant

        slug = form.slug.data.strip().lower()
        tenant = Tenant.query.filter_by(slug=slug).first()
        if tenant is None or tenant.status in ("pending", "provisioning", "closed"):
            # Same copy whether missing or not-ready — avoid store enumeration.
            form.slug.errors.append(
                _("We couldn’t find an active store with that URL. Check the spelling or start a trial.")
            )
            return render_template("saas/sign_in.html", form=form)
        return redirect(f"/s/{slug}/auth/login")
    return render_template("saas/sign_in.html", form=form)


@bp.route("/terms")
def terms():
    return render_template("saas/legal.html", page="terms")


@bp.route("/privacy")
def privacy():
    return render_template("saas/legal.html", page="privacy")


@bp.route("/dpa")
def dpa():
    return render_template("saas/legal.html", page="dpa")


@bp.route("/signup", methods=["GET", "POST"])
@limiter.limit(lambda: current_app.config["LOGIN_RATE_LIMIT"], methods=["POST"])
def signup():
    from app.saas.provider import missing_identity_fields

    missing = missing_identity_fields()
    if missing:
        # No contracts without a legally identified provider (Terms/DPA).
        current_app.logger.warning("Signup closed; missing config: %s", ", ".join(missing))
        return render_template("saas/signup_closed.html"), (200 if request.method == "GET" else 403)

    form = SignupForm()
    if request.method == "GET":
        plan = request.args.get("plan", "").strip().lower()
        if plan in PLANS:
            form.plan.data = plan
        interval = request.args.get("interval", "").strip().lower()
        if interval in ("month", "year"):
            form.interval.data = interval

    if form.validate_on_submit():
        from app.saas.models import Tenant

        if form.interval.data not in ("month", "year"):
            flash(_("Invalid billing interval."), "danger")
            return render_template("saas/signup.html", form=form, **_plan_context())

        slug = form.slug.data.strip().lower()
        owner_email = form.owner_email.data.strip().lower()
        existing = Tenant.query.filter_by(slug=slug).first()
        if existing is not None and existing.status == "pending" and existing.owner_email == owner_email:
            tenant = existing
            tenant.name = form.shop_name.data.strip()
            tenant.owner_language = form.language.data
            tenant.plan = form.plan.data
            tenant.billing_interval = form.interval.data
            tenant.seed_starter_catalog = bool(form.seed_starter_catalog.data)
            tenant.set_owner_password(form.password.data)
        else:
            tenant = Tenant(
                slug=slug,
                schema_name=schema_name_for_slug(slug),
                name=form.shop_name.data.strip(),
                owner_email=owner_email,
                owner_language=form.language.data,
                plan=form.plan.data,
                billing_interval=form.interval.data,
                status="pending",
                seed_starter_catalog=bool(form.seed_starter_catalog.data),
            )
            tenant.set_owner_password(form.password.data)
            db.session.add(tenant)
        db.session.commit()

        try:
            checkout = create_checkout_session(tenant)
        except Exception:
            current_app.logger.exception("Stripe Checkout failed")
            flash(_("Could not start checkout.") + " " + support_hint(), "danger")
            return render_template("saas/signup.html", form=form, **_plan_context())

        token = issue_signup_status_token(checkout.id)
        session["signup_status_token"] = token
        session["signup_checkout_session_id"] = checkout.id
        return redirect(checkout.url)

    if request.args.get("canceled"):
        flash(_("Checkout was canceled. You can try again when ready."), "info")
    return render_template("saas/signup.html", form=form, **_plan_context())


@bp.route("/signup/success")
def signup_success():
    session_id = request.args.get("session_id", "")
    token = session.get("signup_status_token") or ""
    # Prefer session-bound token; fall back to re-issuing only when the browser
    # still has the matching checkout id from this signup flow.
    if not token and session_id and session.get("signup_checkout_session_id") == session_id:
        token = issue_signup_status_token(session_id)
        session["signup_status_token"] = token
    return render_template(
        "saas/signup_success.html",
        session_id=session_id,
        status_token=token,
    )


@bp.route("/signup/status")
@limiter.limit("30 per minute")
def signup_status():
    """JSON poll endpoint used by the success page.

    Requires a short-lived signed token bound to the Checkout session id so
    random session ids cannot trigger provisioning.
    """
    from app.saas.models import Tenant
    from app.saas.stripe_billing import reconcile_checkout_session

    session_id = request.args.get("session_id", "")
    token = request.args.get("token") or session.get("signup_status_token") or ""
    verified = verify_signup_status_token(token)
    if not verified or verified != session_id:
        return {"ready": False, "status": "unauthorized"}, 403

    tenant = Tenant.query.filter_by(stripe_checkout_session_id=session_id).first()
    if tenant is None:
        return {"ready": False, "status": "unknown"}

    if tenant.status in ("pending", "provisioning"):
        try:
            tenant = reconcile_checkout_session(session_id) or tenant
        except Exception:
            current_app.logger.exception("Checkout reconcile failed for %s", session_id)
            db.session.rollback()
            return {
                "ready": False,
                "status": "error",
                "login_url": None,
            }

    ready = tenant.status in ("trialing", "active")
    status_labels = {
        "pending": _("Waiting for payment…"),
        "provisioning": _("Creating your store…"),
        "trialing": _("Ready"),
        "active": _("Ready"),
        "error": _("Something went wrong"),
    }
    return {
        "ready": ready,
        "status": tenant.status,
        "status_label": status_labels.get(tenant.status, _("Working…")),
        "login_url": f"/s/{tenant.slug}/auth/login" if ready else None,
    }


@bp.route("/stripe/webhook", methods=["POST"])
@csrf.exempt
# Stripe sends every store's events from a shared IP pool; signature-verified.
@limiter.exempt
def stripe_webhook():
    from app.saas.stripe_billing import handle_webhook

    payload = request.get_data()
    sig = request.headers.get("Stripe-Signature", "")
    ok, msg = handle_webhook(payload, sig)
    return {"ok": ok, "message": msg}, (200 if ok else 400)
