from werkzeug.middleware.proxy_fix import ProxyFix

from app import create_app

app = create_app()

# Honour X-Forwarded-* from the configured number of trusted reverse-proxy hops
# so Flask-Limiter / request.remote_addr see the real client IP.
_hops = int(app.config.get("PROXY_TRUSTED_HOPS", 0) or 0)
if _hops > 0:
    app.wsgi_app = ProxyFix(
        app.wsgi_app,
        x_for=_hops,
        x_proto=_hops,
        x_host=_hops,
        x_prefix=_hops,
    )

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)
