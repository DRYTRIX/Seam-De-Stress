import os

from flask import Flask, g, render_template, request
from flask_login import current_user

from app.config import DEFAULT_SECRET_KEY, get_config
from app.extensions import babel, csrf, db, limiter, login_manager, migrate


def create_app(config_name=None):
    app = Flask(__name__, instance_relative_config=True)
    config_obj = config_name if isinstance(config_name, type) else get_config(config_name)
    app.config.from_object(config_obj)

    # A production deployment that never set SECRET_KEY would otherwise sign
    # sessions/CSRF tokens with a value that's public in this repo's source.
    if not app.debug and not app.testing and app.config["SECRET_KEY"] == DEFAULT_SECRET_KEY:
        raise RuntimeError(
            "SECRET_KEY is not set (or is still the insecure default). Set the SECRET_KEY "
            "environment variable to a long random string before running in production."
        )

    # Refuse the compose demo Postgres password outside explicit opt-in.
    if (
        not app.debug
        and not app.testing
        and not os.environ.get("DATABASE_URL")
        and os.environ.get("POSTGRES_PASSWORD", "seamdestress") == "seamdestress"
        and os.environ.get("ALLOW_DEFAULT_DB_PASSWORD", "").lower() not in ("1", "true", "yes")
    ):
        raise RuntimeError(
            "POSTGRES_PASSWORD is still the insecure default. Set a strong password "
            "(or ALLOW_DEFAULT_DB_PASSWORD=1 for local compose only)."
        )

    os.makedirs(app.instance_path, exist_ok=True)
    try:
        os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)
    except OSError:
        # SaaS / read-only filesystems: uploads live in Postgres now.
        pass

    if app.config.get("DEPLOYMENT_MODE") == "saas":
        uri = app.config.get("SQLALCHEMY_DATABASE_URI", "")
        # Production SaaS must be Postgres; TESTING may use SQLite for marketing
        # route unit tests (no multi-schema isolation coverage there).
        if uri.startswith("sqlite") and not app.config.get("TESTING"):
            raise RuntimeError("DEPLOYMENT_MODE=saas requires Postgres (SQLite is not supported).")
        # SMS / Mollie stay self-hosted-only for now.
        app.config["TWILIO_ACCOUNT_SID"] = ""
        app.config["MOLLIE_API_KEY"] = ""
        if not app.config.get("EMAIL_BACKEND") or app.config["EMAIL_BACKEND"] == "smtp":
            app.config["EMAIL_BACKEND"] = "resend"

    # Multi-worker production needs shared rate-limit storage; memory:// is
    # per-process and effectively multiplies the configured budget.
    if (
        not app.debug
        and not app.testing
        and app.config.get("RATELIMIT_STORAGE_URI", "memory://").startswith("memory://")
        and app.config.get("DEPLOYMENT_MODE") == "saas"
        and os.environ.get("ALLOW_MEMORY_RATELIMIT", "").lower() not in ("1", "true", "yes")
    ):
        raise RuntimeError(
            "RATELIMIT_STORAGE_URI must be a shared backend (e.g. redis://…) in "
            "SaaS/production. memory:// is per-process and defeats login rate limits "
            "when running multiple gunicorn workers. Set ALLOW_MEMORY_RATELIMIT=1 only "
            "for single-worker smoke tests."
        )

    from app.logging_setup import configure_logging

    configure_logging(app)

    _register_extensions(app)
    _register_security_headers(app)
    if app.config.get("DEPLOYMENT_MODE") == "saas":
        # Marketing `/` must register before main.dashboard so the dispatcher
        # in marketing.landing can hand tenant requests to the shop UI.
        _register_saas(app)
    _register_blueprints(app)
    _register_error_handlers(app)
    _register_context(app)

    from app.cli import register_cli

    register_cli(app)
    if app.config.get("DEPLOYMENT_MODE") == "saas":
        from app.saas.cli import register_saas_cli

        register_saas_cli(app)

    return app


def _register_saas(app):
    from app.saas.blueprints.billing import bp as billing_bp
    from app.saas.blueprints.marketing import bp as marketing_bp
    from app.saas.blueprints.operator import bp as operator_bp
    from app.saas.middleware import TenantPathMiddleware, register_tenant_hooks
    from app.saas.session import TenantSessionInterface

    app.wsgi_app = TenantPathMiddleware(app.wsgi_app)
    app.session_interface = TenantSessionInterface()
    register_tenant_hooks(app)
    app.register_blueprint(marketing_bp)
    app.register_blueprint(operator_bp)
    app.register_blueprint(billing_bp)

    from app.blueprints.google_auth.routes import callback_bp as google_callback_bp

    app.register_blueprint(google_callback_bp)

    _template_url_for = app.jinja_env.globals["url_for"]

    def _url_for(endpoint, **values):
        # Marketing/operator live on the root site. Inside /s/<slug>/ Flask's
        # SCRIPT_NAME would prefix them, and those paths hit the store's own
        # billing wall again (e.g. "Back to signup" looping on the wall).
        from flask import has_request_context

        rv = _template_url_for(endpoint, **values)
        if endpoint.startswith(("marketing.", "operator.")) and has_request_context():
            root = request.script_root or ""
            if root.startswith("/s/"):
                rv = rv.replace(root, "", 1)
        return rv

    app.jinja_env.globals["url_for"] = _url_for

    from app.saas.provider import provider_context

    app.context_processor(provider_context)

    @app.after_request
    def _persist_marketing_lang(response):
        # Public marketing locale switcher (?lang=) → cookie for subsequent pages.
        from flask import g, request

        if getattr(g, "tenant", None) is not None:
            return response
        lang = (request.args.get("lang") or "").strip().lower()
        if lang in app.config["LANGUAGES"]:
            response.set_cookie(
                "sds_lang",
                lang,
                max_age=60 * 60 * 24 * 365,
                samesite="Lax",
                secure=app.config.get("SESSION_COOKIE_SECURE", True),
                httponly=False,
            )
        return response


def _register_extensions(app):
    db.init_app(app)
    migrate.init_app(app, db)
    csrf.init_app(app)
    limiter.init_app(app)

    from flask_babel import lazy_gettext as _l

    login_manager.init_app(app)
    login_manager.login_view = "auth.login"
    login_manager.login_message = _l("Please sign in to continue.")
    login_manager.login_message_category = "info"
    login_manager.session_protection = app.config.get("SESSION_PROTECTION", "strong")

    @login_manager.user_loader
    def load_user(user_id):
        from flask import session

        from app.models.user import User

        tenant = getattr(g, "tenant", None)
        # In SaaS mode shop tables live in t_<slug>, not public. Root-domain
        # requests (marketing/operator) have no tenant — never query User there.
        if app.config.get("DEPLOYMENT_MODE") == "saas" and tenant is None:
            return None
        if tenant is not None:
            # Require an explicit tenant stamp — never allow a bare remember
            # cookie (path /) to authenticate as user N in whichever schema
            # search_path happens to point at.
            if session.get("tenant_slug") != tenant.slug:
                return None
        try:
            return db.session.get(User, int(user_id))
        except Exception:
            db.session.rollback()
            return None

    def select_locale():
        # Portal views set this to the order's client's language, since a portal
        # visitor isn't logged in and browser Accept-Language is unreliable for
        # someone reading a shared link on someone else's phone.
        portal_locale = getattr(g, "portal_locale", None)
        if portal_locale in app.config["LANGUAGES"]:
            return portal_locale
        # Marketing / public root: ?lang= + cookie (staff preference does not apply).
        if getattr(g, "tenant", None) is None and app.config.get("DEPLOYMENT_MODE") == "saas":
            lang = (request.args.get("lang") or request.cookies.get("sds_lang") or "").strip().lower()
            if lang in app.config["LANGUAGES"]:
                return lang
        if current_user.is_authenticated and getattr(current_user, "preferred_language", None):
            return current_user.preferred_language
        return request.accept_languages.best_match(app.config["LANGUAGES"])

    babel.init_app(app, locale_selector=select_locale)


def _register_blueprints(app):
    from app.blueprints.appointments import bp as appointments_bp
    from app.blueprints.auth import bp as auth_bp
    from app.blueprints.catalog import bp as catalog_bp
    from app.blueprints.clients import bp as clients_bp
    from app.blueprints.google_auth import bp as google_auth_bp
    from app.blueprints.inventory import bp as inventory_bp
    from app.blueprints.invoices import bp as invoices_bp
    from app.blueprints.main import bp as main_bp
    from app.blueprints.orders import bp as orders_bp
    from app.blueprints.planning import bp as planning_bp
    from app.blueprints.portal import bp as portal_bp
    from app.blueprints.settings import bp as settings_bp
    from app.blueprints.suppliers import bp as suppliers_bp
    from app.blueprints.users import bp as users_bp

    app.register_blueprint(main_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(google_auth_bp)
    app.register_blueprint(clients_bp)
    app.register_blueprint(catalog_bp)
    app.register_blueprint(inventory_bp)
    app.register_blueprint(suppliers_bp)
    app.register_blueprint(orders_bp)
    app.register_blueprint(planning_bp)
    app.register_blueprint(appointments_bp)
    app.register_blueprint(settings_bp)
    app.register_blueprint(portal_bp)
    app.register_blueprint(invoices_bp)
    app.register_blueprint(users_bp)

    from app.blueprints.api.v1 import bp as api_v1_bp
    from app.blueprints.payments import bp as payments_bp
    from app.blueprints.reports import bp as reports_bp

    app.register_blueprint(reports_bp)
    app.register_blueprint(payments_bp)
    app.register_blueprint(api_v1_bp)
    csrf.exempt(api_v1_bp)


def _register_security_headers(app):
    @app.after_request
    def _security_headers(response):
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault(
            "Permissions-Policy",
            "camera=(), microphone=(), geolocation=()",
        )
        # Report-only CSP: tighten once any violations are reviewed.
        response.headers.setdefault(
            "Content-Security-Policy-Report-Only",
            "default-src 'self'; "
            "img-src 'self' data: blob:; "
            "style-src 'self' 'unsafe-inline'; "
            "script-src 'self' 'unsafe-inline'; "
            "font-src 'self'; "
            "frame-ancestors 'self'; "
            "base-uri 'self'; "
            "form-action 'self'",
        )
        if app.config.get("SESSION_COOKIE_SECURE") and not app.debug:
            response.headers.setdefault(
                "Strict-Transport-Security",
                "max-age=31536000; includeSubDomains",
            )
        return response


def _register_error_handlers(app):
    @app.errorhandler(403)
    def forbidden(_error):
        return render_template("errors/403.html"), 403

    @app.errorhandler(404)
    def not_found(_error):
        return render_template("errors/404.html"), 404

    @app.errorhandler(500)
    def server_error(_error):
        return render_template("errors/500.html"), 500


def _register_context(app):
    @app.context_processor
    def inject_globals():
        from flask_babel import get_locale
        from flask_babel import gettext as _

        from app.constants import (
            INVOICE_STATUS_BADGE,
            ORDER_STATUS_BADGE,
            PAYMENT_STATUS_BADGE,
            PO_STATUS_BADGE,
            STOCK_MOVEMENT_REASON_BADGE,
        )

        # Literal _("...") calls (not dict lookups) so `pybabel extract` can find
        # them — see CLAUDE.md's i18n section for why this shape matters.
        def category_label(code):
            return {
                "hems": _("Hems"),
                "waist": _("Waist & Fit"),
                "zippers": _("Zippers"),
                "sleeves": _("Sleeves"),
                "repairs": _("Repairs"),
                "curtains": _("Curtains & Home Textiles"),
                "other": _("Other"),
            }.get(code, code)

        def garment_type_label(code):
            return {
                "trousers": _("Trousers"),
                "dress": _("Dress"),
                "jacket": _("Jacket"),
                "curtain": _("Curtain"),
                "other": _("Other"),
            }.get(code, code)

        def order_status_label(code):
            return {
                "received": _("Received"),
                "in_progress": _("In progress"),
                "ready": _("Ready for pickup"),
                "picked_up": _("Picked up"),
                "cancelled": _("Cancelled"),
            }.get(code, code)

        def order_action_label(code):
            """Button text for moving an order to ``code``."""
            return {
                "in_progress": _("Start work"),
                "ready": _("Mark ready"),
                "picked_up": _("Hand over"),
            }.get(code, code)

        def language_label(code):
            return {
                "nl": _("Dutch"),
                "fr": _("French"),
                "en": _("English"),
            }.get(code, code)

        def order_status_badge(code):
            return ORDER_STATUS_BADGE.get(code, "secondary")

        def payment_status_label(code):
            return {
                "unpaid": _("Unpaid"),
                "partially_paid": _("Partially paid"),
                "paid": _("Paid"),
            }.get(code, code)

        def payment_status_badge(code):
            return PAYMENT_STATUS_BADGE.get(code, "secondary")

        def invoice_status_label(code):
            return {
                "draft": _("Draft"),
                "sent": _("Sent"),
                "paid": _("Paid"),
                "overdue": _("Overdue"),
                "void": _("Void"),
            }.get(code, code)

        def invoice_status_badge(code):
            return INVOICE_STATUS_BADGE.get(code, "secondary")

        def inventory_category_label(code):
            return {
                "thread": _("Thread & Yarn"),
                "closures": _("Buttons & Closures"),
                "zippers": _("Zippers"),
                "fabric": _("Fabric & Lining"),
                "interfacing": _("Interfacing & Stabilizers"),
                "notions": _("Notions & Trim"),
                "other": _("Other"),
            }.get(code, code)

        def inventory_unit_label(code):
            return {
                "pcs": _("Pieces"),
                "m": _("Meters"),
                "spool": _("Spool"),
                "roll": _("Roll"),
                "set": _("Set"),
                "box": _("Box"),
            }.get(code, code)

        def stock_movement_reason_label(code):
            return {
                "received": _("Stock received"),
                "consumption": _("Used on order"),
                "adjustment": _("Manual adjustment"),
                "waste": _("Waste / damaged"),
            }.get(code, code)

        def stock_movement_reason_badge(code):
            return STOCK_MOVEMENT_REASON_BADGE.get(code, "secondary")

        def appointment_type_label(code):
            return {
                "fitting": _("Fitting"),
                "pickup": _("Pickup"),
                "intake": _("Intake"),
                "other": _("Other"),
            }.get(code, code)

        def po_status_label(code):
            return {
                "draft": _("Draft"),
                "ordered": _("Ordered"),
                "received": _("Received"),
                "cancelled": _("Cancelled"),
            }.get(code, code)

        def po_status_badge(code):
            return PO_STATUS_BADGE.get(code, "secondary")

        def role_label(code):
            return {
                "admin": _("Admin"),
                "staff": _("Staff"),
            }.get(code, code)

        def payment_method_label(code):
            return {
                "cash": _("Cash"),
                "card": _("Card / Bancontact"),
                "transfer": _("Bank transfer"),
                "payconiq": _("Payconiq"),
                "online": _("Online"),
                "other": _("Other"),
            }.get(code, code)

        def approval_status_label(code):
            return {
                "pending": _("Pending approval"),
                "approved": _("Approved"),
                "declined": _("Declined"),
            }.get(code, code)

        from app.models.settings import Settings

        currency_symbol = "€"
        # SaaS root-domain pages have no tenant schema — skip Settings entirely.
        if not (
            app.config.get("DEPLOYMENT_MODE") == "saas" and getattr(g, "tenant", None) is None
        ):
            try:
                shop_settings = Settings.get_solo()
                currency_symbol = shop_settings.currency_symbol
            except Exception:
                db.session.rollback()
                currency_symbol = "€"

        from app.utils.capabilities import (
            google_login_configured,
            postgres_backup_allowed,
            sms_configured,
            whatsapp_configured,
        )
        from app.utils.labels import day_label, due_label, duration_label, sentence_start

        billing_banner = None
        tenant = getattr(g, "tenant", None)
        if app.config.get("DEPLOYMENT_MODE") == "saas" and tenant is not None:
            from datetime import datetime, timezone

            if tenant.status == "trialing" and tenant.trial_ends_at:
                ends = tenant.trial_ends_at
                if ends.tzinfo is None:
                    ends = ends.replace(tzinfo=timezone.utc)
                days_left = (ends - datetime.now(timezone.utc)).total_seconds() / 86400
                if 0 < days_left <= 7:
                    billing_banner = {
                        "kind": "trialing",
                        "days_left": int(days_left) if days_left >= 1 else 0,
                        "message": _(
                            "Your trial ends in %(days)s day(s).",
                            days=max(0, int(days_left)),
                        ),
                    }
            elif tenant.status == "past_due":
                billing_banner = {
                    "kind": "past_due",
                    "message": _(
                        "Payment is past due. Update billing to keep your shop unlocked."
                    ),
                }

        sds_i18n = {
            "update_available": _("Update available."),
            "copied": _("Copied"),
            "planning_error": _("Could not reschedule this order."),
        }

        return {
            "app_name": app.config["APP_NAME"],
            "get_locale": get_locale,
            "category_label": category_label,
            "garment_type_label": garment_type_label,
            "order_status_label": order_status_label,
            "order_action_label": order_action_label,
            "language_label": language_label,
            "day_label": day_label,
            "sentence_start": sentence_start,
            "duration_label": duration_label,
            "due_label": due_label,
            "order_status_badge": order_status_badge,
            "payment_status_label": payment_status_label,
            "payment_status_badge": payment_status_badge,
            "invoice_status_label": invoice_status_label,
            "invoice_status_badge": invoice_status_badge,
            "inventory_category_label": inventory_category_label,
            "inventory_unit_label": inventory_unit_label,
            "stock_movement_reason_label": stock_movement_reason_label,
            "stock_movement_reason_badge": stock_movement_reason_badge,
            "appointment_type_label": appointment_type_label,
            "po_status_label": po_status_label,
            "po_status_badge": po_status_badge,
            "role_label": role_label,
            "payment_method_label": payment_method_label,
            "approval_status_label": approval_status_label,
            "billing_banner": billing_banner,
            "sds_i18n": sds_i18n,
            "currency_symbol": currency_symbol,
            "sms_configured": sms_configured(),
            "whatsapp_configured": whatsapp_configured(),
            "postgres_backup_allowed": postgres_backup_allowed(),
            "google_login_configured": google_login_configured(),
            "saas_billing_enabled": (
                app.config.get("DEPLOYMENT_MODE") == "saas" and "billing" in app.blueprints
            ),
        }
