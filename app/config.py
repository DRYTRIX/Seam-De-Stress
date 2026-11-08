import os

from sqlalchemy.pool import StaticPool

DEFAULT_SECRET_KEY = "dev-secret-key-change-me"


def _bool(value, default=False):
    if value is None:
        return default
    return str(value).strip().lower() in ("1", "true", "yes", "on")


def _database_uri():
    explicit = os.environ.get("DATABASE_URL")
    if explicit:
        # Normalize the legacy "postgres://" scheme some providers still emit.
        if explicit.startswith("postgres://"):
            explicit = explicit.replace("postgres://", "postgresql://", 1)
        return explicit

    driver = os.environ.get("DB_DRIVER", "postgresql")
    if driver == "sqlite":
        db_path = os.environ.get("SQLITE_PATH", "instance/seamdestress.db")
        return f"sqlite:///{db_path}"

    user = os.environ.get("POSTGRES_USER", "seamdestress")
    password = os.environ.get("POSTGRES_PASSWORD", "seamdestress")
    host = os.environ.get("POSTGRES_HOST", "db")
    port = os.environ.get("POSTGRES_PORT", "5432")
    name = os.environ.get("POSTGRES_DB", "seamdestress")
    return f"postgresql+psycopg2://{user}:{password}@{host}:{port}/{name}"


class Config:
    SECRET_KEY = os.environ.get("SECRET_KEY", DEFAULT_SECRET_KEY)

    SQLALCHEMY_DATABASE_URI = _database_uri()
    SQLALCHEMY_ENGINE_OPTIONS = {"pool_pre_ping": True}
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    APP_NAME = "Seam(De)Stress"

    # Sessions & cookies
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = _bool(os.environ.get("SESSION_COOKIE_SECURE"), default=True)
    REMEMBER_COOKIE_HTTPONLY = True
    REMEMBER_COOKIE_SECURE = _bool(os.environ.get("SESSION_COOKIE_SECURE"), default=True)

    # CSRF
    WTF_CSRF_ENABLED = True
    WTF_CSRF_TIME_LIMIT = None

    # Uploads
    UPLOAD_FOLDER = os.environ.get("UPLOAD_FOLDER", "/data/uploads")
    MAX_CONTENT_LENGTH = int(os.environ.get("MAX_CONTENT_LENGTH_MB", "15")) * 1024 * 1024

    # i18n
    LANGUAGES = ["nl", "fr", "en"]
    BABEL_DEFAULT_LOCALE = os.environ.get("DEFAULT_LOCALE", "nl")
    BABEL_DEFAULT_TIMEZONE = os.environ.get("DEFAULT_TIMEZONE", "Europe/Brussels")
    BABEL_TRANSLATION_DIRECTORIES = "translations"

    # Currency / locale defaults (Belgian context)
    DEFAULT_CURRENCY = "EUR"
    DEFAULT_VAT_RATE = os.environ.get("DEFAULT_VAT_RATE", "21")
    WEEK_START = "monday"

    # Rate limiting
    RATELIMIT_STORAGE_URI = os.environ.get("RATELIMIT_STORAGE_URI", "memory://")
    RATELIMIT_DEFAULT = "200 per hour"
    LOGIN_RATE_LIMIT = os.environ.get("LOGIN_RATE_LIMIT", "10 per minute")

    # Trusted reverse-proxy hops for X-Forwarded-* (0 = ignore forwarded headers).
    PROXY_TRUSTED_HOPS = int(os.environ.get("PROXY_TRUSTED_HOPS", "0"))

    # Session fixation protection (Flask-Login).
    SESSION_PROTECTION = "strong"
    REMEMBER_COOKIE_SAMESITE = "Lax"

    PREFERRED_URL_SCHEME = os.environ.get("PREFERRED_URL_SCHEME", "https")

    # selfhosted (default) | saas. SaaS loads the control-plane package and
    # requires Postgres; self-hosted keeps the single-tenant Docker path.
    DEPLOYMENT_MODE = os.environ.get("DEPLOYMENT_MODE", "selfhosted").strip().lower()

    # Notifications (SMTP) — SMTP_HOST empty means "not configured"; the
    # notification service logs a skipped attempt rather than raising.
    SMTP_HOST = os.environ.get("SMTP_HOST", "")
    SMTP_PORT = int(os.environ.get("SMTP_PORT", "587"))
    SMTP_USERNAME = os.environ.get("SMTP_USERNAME", "")
    SMTP_PASSWORD = os.environ.get("SMTP_PASSWORD", "")
    SMTP_USE_TLS = _bool(os.environ.get("SMTP_USE_TLS"), default=True)
    SMTP_FROM_ADDRESS = os.environ.get("SMTP_FROM_ADDRESS", "")

    # Email backend: smtp (default) or resend. SaaS deployments should set
    # EMAIL_BACKEND=resend; self-hosters can pick either.
    EMAIL_BACKEND = os.environ.get("EMAIL_BACKEND", "smtp").strip().lower()
    RESEND_API_KEY = os.environ.get("RESEND_API_KEY", "")
    RESEND_FROM_ADDRESS = os.environ.get("RESEND_FROM_ADDRESS", "")

    # Notifications (SMS / WhatsApp via Twilio) — empty TWILIO_ACCOUNT_SID
    # means "not configured", same signal convention as SMTP_HOST above.
    # Disabled in SaaS mode (see create_app).
    TWILIO_ACCOUNT_SID = os.environ.get("TWILIO_ACCOUNT_SID", "")
    TWILIO_AUTH_TOKEN = os.environ.get("TWILIO_AUTH_TOKEN", "")
    TWILIO_FROM_NUMBER = os.environ.get("TWILIO_FROM_NUMBER", "")
    TWILIO_WHATSAPP_FROM = os.environ.get("TWILIO_WHATSAPP_FROM", "")
    SHOP_SLUG = os.environ.get("SHOP_SLUG", "default")

    # Background worker (compose sidecar). Empty Mollie key = payments disabled.
    # Mollie is disabled in SaaS mode.
    WORKER_WEBHOOK_INTERVAL_SECONDS = int(os.environ.get("WORKER_WEBHOOK_INTERVAL_SECONDS", "60"))
    WORKER_REMINDER_HOUR = int(os.environ.get("WORKER_REMINDER_HOUR", "9"))
    MOLLIE_API_KEY = os.environ.get("MOLLIE_API_KEY", "")
    LOG_FORMAT = os.environ.get("LOG_FORMAT", "text")  # text | json
    SENTRY_DSN = os.environ.get("SENTRY_DSN", "")

    # SaaS / Stripe (ignored when DEPLOYMENT_MODE=selfhosted)
    SAAS_BASE_URL = os.environ.get("SAAS_BASE_URL", "").rstrip("/")
    STRIPE_SECRET_KEY = os.environ.get("STRIPE_SECRET_KEY", "")
    STRIPE_PUBLISHABLE_KEY = os.environ.get("STRIPE_PUBLISHABLE_KEY", "")
    STRIPE_WEBHOOK_SECRET = os.environ.get("STRIPE_WEBHOOK_SECRET", "")
    STRIPE_PRICE_SOLO_MONTHLY = os.environ.get("STRIPE_PRICE_SOLO_MONTHLY", "")
    STRIPE_PRICE_SOLO_YEARLY = os.environ.get("STRIPE_PRICE_SOLO_YEARLY", "")
    STRIPE_PRICE_TEAM_MONTHLY = os.environ.get("STRIPE_PRICE_TEAM_MONTHLY", "")
    STRIPE_PRICE_TEAM_YEARLY = os.environ.get("STRIPE_PRICE_TEAM_YEARLY", "")
    STRIPE_PRICE_STUDIO_MONTHLY = os.environ.get("STRIPE_PRICE_STUDIO_MONTHLY", "")
    STRIPE_PRICE_STUDIO_YEARLY = os.environ.get("STRIPE_PRICE_STUDIO_YEARLY", "")


class DevelopmentConfig(Config):
    DEBUG = True
    SESSION_COOKIE_SECURE = _bool(os.environ.get("SESSION_COOKIE_SECURE"), default=False)
    REMEMBER_COOKIE_SECURE = _bool(os.environ.get("SESSION_COOKIE_SECURE"), default=False)
    TEMPLATES_AUTO_RELOAD = True


class TestingConfig(Config):
    TESTING = True
    WTF_CSRF_ENABLED = False
    UPLOAD_FOLDER = os.environ.get("UPLOAD_FOLDER_TEST", "/tmp/seamdestress-test-uploads")
    SQLALCHEMY_DATABASE_URI = "sqlite://"
    SQLALCHEMY_ENGINE_OPTIONS = {
        "poolclass": StaticPool,
        "connect_args": {"check_same_thread": False},
    }
    SESSION_COOKIE_SECURE = False
    REMEMBER_COOKIE_SECURE = False
    RATELIMIT_ENABLED = False


class ProductionConfig(Config):
    DEBUG = False


CONFIG_BY_NAME = {
    "development": DevelopmentConfig,
    "testing": TestingConfig,
    "production": ProductionConfig,
}


def get_config(name=None):
    name = name or os.environ.get("FLASK_ENV", "production")
    return CONFIG_BY_NAME.get(name, ProductionConfig)
