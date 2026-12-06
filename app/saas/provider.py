"""Who operates the SaaS: legal identity for Terms/Privacy/DPA and the footer."""

from flask import current_app

_REQUIRED = ("PROVIDER_NAME", "PROVIDER_ADDRESS", "PROVIDER_EMAIL")


def missing_identity_fields():
    return [key for key in _REQUIRED if not current_app.config.get(key)]


def legal_identity_complete():
    return not missing_identity_fields()


def support_hint():
    """Second sentence for error flashes: where to get help."""
    from flask_babel import gettext as _

    email = current_app.config.get("PROVIDER_EMAIL") or ""
    if email:
        return _("Please try again or contact %(email)s.", email=email)
    return _("Please try again later.")


def provider_context():
    from datetime import date

    from app.saas.lifecycle import DATA_RETENTION_AFTER_END_DAYS

    cfg = current_app.config
    return {
        "provider": {
            "name": cfg.get("PROVIDER_NAME") or "",
            "trade_name": cfg.get("PROVIDER_TRADE_NAME") or "",
            "address": cfg.get("PROVIDER_ADDRESS") or "",
            "email": cfg.get("PROVIDER_EMAIL") or "",
            "enterprise_number": cfg.get("PROVIDER_ENTERPRISE_NUMBER") or "",
            "vat_number": cfg.get("PROVIDER_VAT_NUMBER") or "",
            "complete": legal_identity_complete(),
        },
        "prices_include_vat": cfg.get("BILLING_VAT_MODE") == "standard",
        "data_retention_after_end_days": DATA_RETENTION_AFTER_END_DAYS,
        "google_login_configured": bool(cfg.get("GOOGLE_CLIENT_ID")),
        "error_monitoring_configured": bool(cfg.get("SENTRY_DSN")),
        "current_year": date.today().year,
    }
