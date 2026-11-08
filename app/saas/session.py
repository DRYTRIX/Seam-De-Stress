"""Tenant-scoped session cookies so user id 1 in store A can't become user 1 in B."""

from flask import g, request
from flask.sessions import SecureCookieSessionInterface


class TenantSessionInterface(SecureCookieSessionInterface):
    def get_cookie_path(self, app):
        # Scope the session cookie to /s/<slug> when on a tenant path.
        script = request.script_root or ""
        if script.startswith("/s/"):
            return script
        return super().get_cookie_path(app)

    def save_session(self, app, session, response):
        tenant = getattr(g, "tenant", None)
        if tenant is not None:
            session["tenant_slug"] = tenant.slug
            # Scope Flask-Login remember cookie to this store path so a
            # remember token from store A cannot authenticate on store B.
            path = f"/s/{tenant.slug}"
            app.config["REMEMBER_COOKIE_PATH"] = path
            app.config["REMEMBER_COOKIE_NAME"] = f"remember_token_{tenant.slug}"
        else:
            app.config.pop("REMEMBER_COOKIE_PATH", None)
            app.config["REMEMBER_COOKIE_NAME"] = "remember_token"
        return super().save_session(app, session, response)
