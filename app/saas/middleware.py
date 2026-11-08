"""Path-based tenant routing and per-request search_path binding."""

import re
from datetime import datetime, timedelta, timezone

from flask import g, render_template, request
from flask_login import current_user
from sqlalchemy import event, text

from app.extensions import db

_SLUG_RE = re.compile(r"^[a-z0-9]([a-z0-9-]{0,62}[a-z0-9])?$")
_SEARCH_PATH_LISTENER = None
_ACTIVITY_THROTTLE = timedelta(minutes=15)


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
            return ("Store not found.", 404)
        g.tenant = tenant
        g.tenant_schema = tenant.schema_name
        # Switch the already-open transaction onto the tenant schema so
        # subsequent User/Order/… queries do not hit empty public.
        if db.session.bind and db.session.bind.dialect.name == "postgresql":
            db.session.execute(text(f'SET LOCAL search_path TO "{tenant.schema_name}", public'))

        # Pending/provisioning without a usable store: never send staff into
        # auth against a missing schema. Past-due/locked shops may still sign
        # in so admins can open Billing.
        if tenant.status in ("pending", "provisioning"):
            endpoint = request.endpoint or ""
            if not endpoint.startswith(("static", "main.healthz")):
                return render_template("saas/billing_wall.html", tenant=tenant), 402
        elif tenant.is_locked:
            endpoint = request.endpoint or ""
            allowed_prefixes = (
                "billing.",
                "auth.",
                "static",
                "main.healthz",
                "main.stored_file",
                "main.web_manifest",
                "main.service_worker",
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
        except Exception:
            db.session.rollback()
        return None

    global _SEARCH_PATH_LISTENER
    if _SEARCH_PATH_LISTENER is None:

        @event.listens_for(db.session, "after_begin")
        def _set_search_path(session, transaction, connection):
            # Postgres only — SQLite has no search_path (and SaaS never uses it
            # outside TESTING marketing smoke tests).
            if connection.dialect.name != "postgresql":
                return
            schema = getattr(g, "tenant_schema", None)
            if schema:
                connection.execute(text(f'SET LOCAL search_path TO "{schema}", public'))
            else:
                connection.execute(text("SET LOCAL search_path TO public"))

        _SEARCH_PATH_LISTENER = _set_search_path
