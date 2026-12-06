"""Feature capability flags for Settings / order UI (same rules in SaaS and self-host)."""

from flask import current_app


def sms_configured() -> bool:
    """Twilio SMS is usable when account SID and a from-number are set."""
    cfg = current_app.config
    return bool(cfg.get("TWILIO_ACCOUNT_SID") and cfg.get("TWILIO_FROM_NUMBER"))


def whatsapp_configured() -> bool:
    """WhatsApp via Twilio when account SID and WhatsApp from are set."""
    cfg = current_app.config
    return bool(cfg.get("TWILIO_ACCOUNT_SID") and cfg.get("TWILIO_WHATSAPP_FROM"))


def postgres_backup_allowed() -> bool:
    """Full pg_dump is only safe on a single-tenant (self-hosted) database."""
    return current_app.config.get("DEPLOYMENT_MODE") != "saas"


def google_login_configured() -> bool:
    """Platform Google OAuth credentials are present (SaaS feature)."""
    cfg = current_app.config
    return bool(
        cfg.get("DEPLOYMENT_MODE") == "saas"
        and cfg.get("GOOGLE_CLIENT_ID")
        and cfg.get("GOOGLE_CLIENT_SECRET")
    )
