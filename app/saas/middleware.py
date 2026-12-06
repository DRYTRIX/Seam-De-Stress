"""Path-based tenant routing and per-request search_path binding."""

import re
from datetime import datetime, timedelta, timezone

from flask import current_app, g, has_app_context, redirect, render_template, request
from flask_login import current_user
from sqlalchemy import event, text
from sqlalchemy.orm import Session

from app.extensions import db

_SLUG_RE = re.compile(r"^[a-z0-9]([a-z0-9-]{0,62}[a-z0-9])?$")
_SEARCH_PATH_LISTENER = None
_ACTIVITY_THROTTLE = timedelta(minutes=15)


def ensure_tenant_search_path(connection=None):
    """Re-apply ``SET LOCAL search_path`` for the current tenant schema.

    ``SET LOCAL`` ends on COMMIT/ROLLBACK. Call this after a mid-request
    commit when the next statement must still hit tenant tables, or rely on
    the Session ``after_begin`` listener for new transactions.
    """
    if not has_app_context():
        return
    schema = getattr(g, "tenant_schema", None)
    stmt = (
        text(f'SET LOCAL search_path TO "{schema}", public')
        if schema
        else text("SET LOCAL search_path TO public")
    )
    if connection is not None:
        if connection.dialect.name != "postgresql":
            return
        connection.execute(stmt)
        return
    # db.session.bind is often None under Flask-SQLAlchemy 3; use the engine.
    try:
        dialect_name = db.engine.dialect.name
    except Exception:
        return
    if dialect_name != "postgresql":
        return
    db.session.execute(stmt)


class TenantPathMiddleware:
    """WSGI middleware: rewrite ``/s/<slug>/…`` into SCRIPT_NAME + PATH_INFO."""

    def __init__(self, app):
        self.app = app

    def __call__(self, environ, start_response):
        path = environ.get("PATH_INFO") or "/"
        if path.startswith("/s/"):
            rest = path[3:]
            if "/" in rest:
                slug, remainder = rest.split("/", 1)
                remainder = "/" + remainder
            else:
                slug, remainder = rest, "/"
            if slug and _SLUG_RE.match(slug):
                script = environ.get("SCRIPT_NAME") or ""
                environ["SCRIPT_NAME"] = f"{script}/s/{slug}"
                environ["PATH_INFO"] = remainder or "/"
                environ["sds.tenant_slug"] = slug
        return self.app(environ, start_response)


def register_tenant_hooks(app):
    """before_request: resolve g.tenant; after_begin: SET LOCAL search_path."""

    @app.before_request
    def _resolve_tenant():
        g.tenant = None
        g.tenant_schema = None
        slug = request.environ.get("sds.tenant_slug")
        if not slug:
            return None
        from app.saas.models import Tenant

        # Tenant lives in platform.*; this query opens a transaction and
        # after_begin still sees g.tenant_schema=None → search_path=public.
        tenant = Tenant.query.filter_by(slug=slug).first()
        if tenant is None:
            return render_template("saas/store_not_found.html"), 404

        endpoint = request.endpoint or ""
        # Marketing pages also match under /s/<slug>/… (blueprint is app-wide);
        # send them to the root site so links and canonicals stay single-copy.
        # marketing.landing is "/" and doubles as the store dashboard.
        if (
            endpoint.startswith("marketing.")
            and endpoint != "marketing.landing"
            and request.method == "GET"
        ):
            base = current_app.config.get("SAAS_BASE_URL") or ""
            query = request.query_string.decode()
            return redirect(f"{base}{request.path}" + (f"?{query}" if query else ""))

        if tenant.status == "closed":
            # Schema is gone: leave g.tenant unset so nothing (user loader,
            # Settings context processor) queries the dropped tables.
            if endpoint.startswith("static"):
                return None
            return render_template("saas/store_closed.html"), 410

        g.tenant = tenant
        g.tenant_schema = tenant.schema_name
        # Switch the already-open transaction onto the tenant schema so
        # subsequent User/Order/… queries do not hit empty public.
        # Do not gate on db.session.bind — it is often None with
        # Flask-SQLAlchemy 3 until a connection is checked out; execute()
        # still runs on the session's connection/engine.
        ensure_tenant_search_path()

        # Pending/provisioning without a usable store: never send staff into
        # auth against a missing schema. Past-due/locked shops may still sign
        # in so admins can open Billing.
        if tenant.status in ("pending", "provisioning"):
            if not endpoint.startswith(("static", "main.healthz")):
                return render_template("saas/billing_wall.html", tenant=tenant), 402
        elif tenant.is_locked:
            if endpoint.startswith("portal."):
                # End customers of the shop must never see the vendor's
                # billing wall; give them a neutral, shop-branded page.
                return (
                    render_template("portal/unavailable.html", shop_name=tenant.name),
                    503,
                )
            allowed_prefixes = (
                "billing.",
                "auth.",
                "static",
                "main.healthz",
                "main.stored_file",
                "main.web_manifest",
                "main.service_worker",
                # Owners keep data portability while locked/canceled (GDPR,
                # and the privacy policy promises it). Route is admin-gated.
                "settings.export_zip",
            )
            if not any(endpoint.startswith(p) for p in allowed_prefixes):
                return render_template("saas/billing_wall.html", tenant=tenant), 402

        # Throttled last_activity_at for operator dashboards.
        try:
            if current_user.is_authenticated:
                now = datetime.now(timezone.utc)
                last = tenant.last_activity_at
                if last is None or (now - last) >= _ACTIVITY_THROTTLE:
                    tenant.last_activity_at = now
                    db.session.commit()
                    # COMMIT cleared SET LOCAL; rebind before the view runs.
                    ensure_tenant_search_path()
        except Exception:
            db.session.rollback()
            ensure_tenant_search_path()
        return None

    global _SEARCH_PATH_LISTENER
    if _SEARCH_PATH_LISTENER is None:
        # Listen on Session (not the scoped_session proxy) so every new
        # transaction — including post-commit expire reloads — rebinds.
        @event.listens_for(Session, "after_begin")
        def _set_search_path(session, transaction, connection):
            # Postgres only — SQLite has no search_path (and SaaS never uses it
            # outside TESTING marketing smoke tests).
            if connection.dialect.name != "postgresql":
                return
            ensure_tenant_search_path(connection)

        _SEARCH_PATH_LISTENER = _set_search_path
