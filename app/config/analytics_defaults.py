"""
Analytics / census configuration for Seam(De)Stress.

Census URL is embedded at build time for official release images so opt-in
installations can phone home to the first-party install census. Values cannot
be overridden via environment for the baked-in URL (operators who want zero
egress simply leave telemetry disabled — the default).

Key privacy protections:
- Telemetry / census is OPT-IN (disabled by default)
- No personally identifiable information is ever collected
- Admins can disable anytime via Settings
- Payload schema is fixed and documented

DO NOT commit a production census URL unless intentional for official builds —
placeholders are injected at release build time only.
"""

import os

# Install census receiver base URL (no trailing slash), e.g. https://analytics.timetracker.drytrix.com
# Replaced by GitHub Actions: CENSUS_URL_PLACEHOLDER
CENSUS_URL_DEFAULT = "%%CENSUS_URL_PLACEHOLDER%%"

# Dockerfile default ARG APP_VERSION=dev; treat as unset so "dev" is shown for local images.
_DOCKER_DEFAULT_APP_VERSION_PLACEHOLDER = "dev"


def get_app_version() -> str:
    """Resolve app version from APP_VERSION env, else 'dev'."""
    app_v = (os.environ.get("APP_VERSION") or "").strip()
    if app_v and app_v != _DOCKER_DEFAULT_APP_VERSION_PLACEHOLDER:
        return app_v
    if app_v:
        return app_v
    return "dev"


def _is_placeholder(value: str) -> bool:
    return bool(value) and value.startswith("%%") and value.endswith("%%")


def get_analytics_config() -> dict:
    """
    Get analytics / census configuration.

    Census URL is embedded at build time for official images. Users control
    whether anything is sent via the opt-in toggle (disabled by default).
    """
    census_url = CENSUS_URL_DEFAULT if not _is_placeholder(CENSUS_URL_DEFAULT) else ""
    census_url = (census_url or "").rstrip("/")

    return {
        "census_url": census_url,
        "app_version": get_app_version(),
        "telemetry_enabled_default": False,
    }


def has_census_configured() -> bool:
    """True if a census base URL was embedded at build time."""
    return not _is_placeholder(CENSUS_URL_DEFAULT) and bool(CENSUS_URL_DEFAULT.strip())
