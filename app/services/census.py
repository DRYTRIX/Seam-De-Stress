"""
Consent-aware install census client (Home Assistant–style).

Opt-in only: nothing is sent unless the admin enabled anonymous usage
statistics (or ENABLE_TELEMETRY is set). Fixed JSON schema posted to the
first-party census receiver. Self-hosted only — SaaS skips entirely.
"""

from __future__ import annotations

import json
import logging
import os
import platform
import sys
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from urllib import error as urlerror
from urllib import request
from urllib.parse import urlparse

logger = logging.getLogger(__name__)

CENSUS_SCHEMA_VERSION = 3
CENSUS_APP = "seamdestress"

CENSUS_EVENTS = frozenset({"first_seen", "heartbeat", "upgraded", "goodbye"})

CENSUS_FEATURES = (
    "invoices",
    "inventory",
    "portal",
    "api",
    "webhooks",
    "sms",
    "mollie",
    "peppol",
)
CENSUS_FEATURES_SET = frozenset(CENSUS_FEATURES)

CENSUS_DIMS_KEYS = frozenset(
    {
        "user_count_bucket",
        "client_count_bucket",
        "db_backend",
        "deploy_target",
        "runtime",
        "features",
    }
)

CENSUS_TOP_LEVEL_KEYS = frozenset(
    {
        "schema_version",
        "app",
        "install_id",
        "event",
        "app_version",
        "install_method",
        "platform",
        "architecture",
        "release_channel",
        "locale",
        "previous_version",
        "dims",
    }
)


def _census_debug_logging_enabled() -> bool:
    try:
        from flask import current_app, has_app_context

        if has_app_context() and current_app.config.get("CENSUS_DEBUG_LOGGING"):
            return True
    except Exception:
        pass
    return (os.getenv("CENSUS_DEBUG_LOGGING", "") or "").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


def is_selfhosted() -> bool:
    try:
        from flask import current_app, has_app_context

        if has_app_context():
            return (current_app.config.get("DEPLOYMENT_MODE") or "selfhosted") == "selfhosted"
    except Exception:
        pass
    return (os.environ.get("DEPLOYMENT_MODE", "selfhosted") or "selfhosted").strip().lower() == "selfhosted"


def is_census_enabled() -> bool:
    """True when self-hosted and admin/ops opted in to share anonymous stats."""
    if not is_selfhosted():
        return False

    env = os.environ.get("ENABLE_TELEMETRY")
    if env is not None and str(env).strip() != "":
        return str(env).strip().lower() in ("1", "true", "yes", "on")

    try:
        from app.models.settings import Settings

        return bool(Settings.get_solo().telemetry_enabled)
    except Exception:
        return False


def _normalize_locale() -> str:
    """The app's language. The container's LANG is always C.UTF-8 and says nothing."""
    raw = ""
    try:
        from flask import current_app, has_app_context

        if has_app_context():
            raw = str(current_app.config.get("BABEL_DEFAULT_LOCALE") or "").strip()
    except Exception:
        pass
    raw = raw or (os.getenv("LANG") or os.getenv("LC_ALL") or "unknown").strip()
    if not raw or raw == "unknown":
        return "unknown"
    base = raw.split(".", 1)[0].replace("-", "_")
    return (base or "unknown")[:16]


def _bucket_user_count(n: int) -> str:
    if n <= 0:
        return "0"
    if n == 1:
        return "1"
    if n <= 5:
        return "2-5"
    if n <= 20:
        return "6-20"
    if n <= 50:
        return "21-50"
    if n <= 100:
        return "51-100"
    return "101+"


def _bucket_client_count(n: int) -> str:
    if n <= 0:
        return "0"
    if n <= 10:
        return "1-10"
    if n <= 50:
        return "11-50"
    if n <= 200:
        return "51-200"
    return "201+"


def _user_count_bucket() -> str:
    try:
        from app.models.user import User

        n = User.query.filter_by(is_active=True).count()
        return _bucket_user_count(int(n))
    except Exception:
        return "unknown"


def _client_count_bucket() -> str:
    try:
        from app.models.client import Client

        n = Client.query.count()
        return _bucket_client_count(int(n))
    except Exception:
        return "unknown"


def _db_backend() -> str:
    try:
        from app.extensions import db

        name = (db.session.get_bind().dialect.name or "").strip().lower()
        if name in ("sqlite",):
            return "sqlite"
        if name in ("postgresql", "postgres"):
            return "postgres"
        if name:
            return "other"
        return "unknown"
    except Exception:
        return "unknown"


def _deploy_target() -> str:
    try:
        if os.environ.get("KUBERNETES_SERVICE_HOST"):
            return "k8s"
        in_docker = os.path.exists("/.dockerenv")
        if in_docker and (os.environ.get("COMPOSE_PROJECT_NAME") or os.environ.get("COMPOSE_FILE")):
            return "compose"
        if in_docker:
            return "docker"
        return "native"
    except Exception:
        return "unknown"


def _runtime() -> str:
    try:
        return f"{sys.version_info.major}.{sys.version_info.minor}"
    except Exception:
        return "unknown"


def _features() -> List[str]:
    found: List[str] = []

    try:
        from app.models.invoice import Invoice

        if Invoice.query.first() is not None:
            found.append("invoices")
    except Exception:
        pass

    try:
        from app.models.inventory import InventoryItem

        if InventoryItem.query.filter_by(active=True).first() is not None:
            found.append("inventory")
    except Exception:
        pass

    try:
        from app.models.order import Order

        if (
            Order.query.filter(
                Order.portal_token.isnot(None),
                Order.portal_revoked.is_(False),
            ).first()
            is not None
        ):
            found.append("portal")
    except Exception:
        pass

    try:
        from app.models.platform import ApiKey

        if ApiKey.query.filter_by(is_active=True).first() is not None:
            found.append("api")
    except Exception:
        pass

    try:
        from app.models.platform import Webhook

        if Webhook.query.filter_by(is_active=True).first() is not None:
            found.append("webhooks")
    except Exception:
        pass

    try:
        from flask import current_app, has_app_context

        if has_app_context() and current_app.config.get("TWILIO_ACCOUNT_SID"):
            found.append("sms")
    except Exception:
        pass

    try:
        from flask import current_app, has_app_context

        if has_app_context() and current_app.config.get("MOLLIE_API_KEY"):
            found.append("mollie")
    except Exception:
        pass

    try:
        from app.models.client import Client

        if Client.query.filter(Client.peppol_id.isnot(None), Client.peppol_id != "").first() is not None:
            found.append("peppol")
    except Exception:
        pass

    return [f for f in CENSUS_FEATURES if f in found]


def _uuid_from_legacy_id(token: str) -> str:
    """
    UUID for an id stored by 1.3.0 and older (``secrets.token_urlsafe``).

    The receiver only takes UUIDs. It maps the old tokens with this same formula, so
    an install that upgrades is not counted twice. Do not change it.
    """
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"census:{CENSUS_APP}:{token}"))


def ensure_install_id(settings=None) -> str:
    from app.extensions import db
    from app.models.settings import Settings

    if settings is None:
        settings = Settings.get_solo()
    current = settings.census_install_id
    if current:
        try:
            return str(uuid.UUID(current))
        except ValueError:
            settings.census_install_id = _uuid_from_legacy_id(current)
    else:
        settings.census_install_id = str(uuid.uuid4())
    db.session.commit()
    return settings.census_install_id


def _sanitize_census_payload(data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    if not isinstance(data, dict):
        return None

    event = data.get("event")
    if event not in CENSUS_EVENTS:
        return None

    clean: Dict[str, Any] = {}
    for key in CENSUS_TOP_LEVEL_KEYS:
        if key in ("previous_version", "dims"):
            continue
        if key in data:
            clean[key] = data[key]

    clean["event"] = event
    clean["schema_version"] = CENSUS_SCHEMA_VERSION
    clean["app"] = CENSUS_APP

    if event == "upgraded":
        prev = data.get("previous_version")
        if prev is not None and str(prev).strip():
            clean["previous_version"] = str(prev)[:64]

    raw_dims = data.get("dims")
    dims_in = raw_dims if isinstance(raw_dims, dict) else {}
    dims: Dict[str, Any] = {}
    for key in CENSUS_DIMS_KEYS:
        if key == "features":
            continue
        if key in dims_in:
            dims[key] = dims_in[key]

    raw_features = dims_in.get("features", [])
    if not isinstance(raw_features, (list, tuple)):
        raw_features = []
    seen = set()
    for f in raw_features:
        if f in CENSUS_FEATURES_SET and f not in seen:
            seen.add(f)
    dims["features"] = [f for f in CENSUS_FEATURES if f in seen]

    clean["dims"] = dims
    return {k: clean[k] for k in sorted(clean.keys())}


def _build_census_payload(event_kind: str, previous_version: Optional[str] = None) -> Dict[str, Any]:
    from app.config.analytics_defaults import get_analytics_config

    if event_kind not in CENSUS_EVENTS:
        raise ValueError(f"invalid census event: {event_kind}")

    config = get_analytics_config()
    locale = _normalize_locale()
    if len(locale) >= 5 and locale[2:3] in ("_", "-"):
        locale = locale[:5].replace("-", "_")

    install_method = _deploy_target()
    payload: Dict[str, Any] = {
        "schema_version": CENSUS_SCHEMA_VERSION,
        "app": CENSUS_APP,
        "install_id": ensure_install_id(),
        "event": event_kind,
        "app_version": str(config.get("app_version") or "unknown")[:64],
        "install_method": install_method,
        "platform": (platform.system() or "unknown")[:64],
        "architecture": (platform.machine() or "unknown")[:64],
        "release_channel": (os.getenv("RELEASE_CHANNEL") or "default")[:32],
        "locale": locale,
        "dims": {
            "user_count_bucket": _user_count_bucket(),
            "client_count_bucket": _client_count_bucket(),
            "db_backend": _db_backend(),
            "deploy_target": install_method,
            "runtime": _runtime(),
            "features": _features(),
        },
    }
    if event_kind == "upgraded" and previous_version:
        payload["previous_version"] = str(previous_version)[:64]

    sanitized = _sanitize_census_payload(payload)
    if sanitized is None:
        raise ValueError(f"invalid census event: {event_kind}")
    return sanitized


def _census_ping_url() -> Optional[str]:
    from app.config.analytics_defaults import get_analytics_config

    base = (get_analytics_config().get("census_url") or "").strip().rstrip("/")
    if not base:
        return None
    return f"{base}/v1/ping"


def _record_reported_version(app_version: str) -> None:
    try:
        from app.extensions import db
        from app.models.settings import Settings

        settings = Settings.get_solo()
        settings.census_last_reported_version = str(app_version)[:64]
        db.session.commit()
    except Exception:
        pass


def _mark_first_seen_sent() -> None:
    try:
        from app.extensions import db
        from app.models.settings import Settings

        settings = Settings.get_solo()
        if settings.census_first_seen_sent_at:
            return
        settings.census_first_seen_sent_at = datetime.now(timezone.utc)
        db.session.commit()
    except Exception:
        pass


def _post_census_payload(payload: Dict[str, Any]) -> bool:
    """POST fixed census JSON. Fail-open: never raise to callers."""
    clean = _sanitize_census_payload(payload)
    if not clean:
        if _census_debug_logging_enabled():
            logger.info("census.skip reason=invalid_payload event=%s", (payload or {}).get("event"))
        return False

    url = _census_ping_url()
    if not url:
        if _census_debug_logging_enabled():
            logger.info("census.skip reason=missing_census_url event=%s", clean.get("event"))
        return False

    body = json.dumps(clean, separators=(",", ":"), sort_keys=True).encode("utf-8")
    logger.info(
        "census.send url=%s payload=%s",
        urlparse(url)._replace(query="", fragment="").geturl(),
        clean,
    )

    req = request.Request(
        url,
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": f"SeamDeStress-Census/{clean.get('app_version', 'unknown')}",
        },
    )
    try:
        with request.urlopen(req, timeout=5) as response:
            status = getattr(response, "status", None) or response.getcode()
            ok = int(status) in (200, 204)
            if _census_debug_logging_enabled() or ok:
                logger.info("census.ok event=%s status=%s", clean.get("event"), status)
            if ok:
                _record_reported_version(str(clean.get("app_version") or "unknown"))
                if clean.get("event") == "first_seen":
                    _mark_first_seen_sent()
            return ok
    except urlerror.HTTPError as exc:
        logger.warning("census.fail event=%s status=%s", clean.get("event"), exc.code)
        return False
    except Exception as exc:
        logger.warning("census.fail event=%s error=%s", clean.get("event"), exc)
        return False


def send_census(event_kind: str, previous_version: Optional[str] = None) -> bool:
    """Send a census event when opted in. Fail-open."""
    if not is_census_enabled():
        return False
    try:
        payload = _build_census_payload(event_kind, previous_version=previous_version)
        return _post_census_payload(payload)
    except Exception as exc:
        logger.warning("census.fail event=%s error=%s", event_kind, exc)
        return False


def send_first_seen() -> bool:
    """Send first_seen once per install. Returns True if this call sent it."""
    if not is_census_enabled():
        return False
    try:
        from app.models.settings import Settings

        settings = Settings.get_solo()
        if settings.census_first_seen_sent_at:
            return False
        return send_census("first_seen")
    except Exception as exc:
        logger.warning("census.fail event=first_seen error=%s", exc)
        return False


def send_heartbeat() -> bool:
    return send_census("heartbeat")


def send_goodbye() -> bool:
    """Send goodbye regardless of current opt-in (caller just disabled sharing)."""
    if not is_selfhosted():
        return False
    try:
        # Temporarily bypass Settings opt-in: goodbye is the opt-out signal.
        payload = _build_census_payload("goodbye")
        return _post_census_payload(payload)
    except Exception as exc:
        logger.warning("census.fail event=goodbye error=%s", exc)
        return False


def send_upgraded_if_needed() -> bool:
    if not is_census_enabled():
        return False
    try:
        from app.config.analytics_defaults import get_analytics_config
        from app.models.settings import Settings

        settings = Settings.get_solo()
        current = str(get_analytics_config().get("app_version") or "unknown")
        previous = settings.census_last_reported_version
        if not previous or previous == current:
            return False
        return send_census("upgraded", previous_version=previous)
    except Exception as exc:
        logger.warning("census.fail event=upgraded error=%s", exc)
        return False


def send_on_opt_in() -> bool:
    """Called when admin enables sharing: first_seen or heartbeat."""
    if not is_census_enabled():
        return False
    first = send_first_seen()
    if first:
        return True
    return send_heartbeat()


def run_scheduled_census() -> dict:
    """Daily worker entry: first_seen (idempotent), upgraded, then heartbeat."""
    result = {"first_seen": False, "upgraded": False, "heartbeat": False, "skipped": False}
    if not is_census_enabled():
        result["skipped"] = True
        return result
    if not _census_ping_url():
        result["skipped"] = True
        return result

    result["first_seen"] = send_first_seen()
    result["upgraded"] = send_upgraded_if_needed()
    # Heartbeat when first_seen was already recorded (including earlier runs).
    if not result["first_seen"]:
        try:
            from app.models.settings import Settings

            if Settings.get_solo().census_first_seen_sent_at:
                result["heartbeat"] = send_heartbeat()
        except Exception:
            result["heartbeat"] = send_heartbeat()
    return result
