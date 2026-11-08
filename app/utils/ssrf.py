"""Validate outbound URLs so webhooks cannot target internal networks."""

from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlparse


class UnsafeWebhookUrl(ValueError):
    """Raised when a webhook URL fails SSRF checks."""


def _is_blocked_ip(addr: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return any(
        (
            addr.is_private,
            addr.is_loopback,
            addr.is_link_local,
            addr.is_multicast,
            addr.is_reserved,
            addr.is_unspecified,
        )
    )


def validate_webhook_url(url: str, *, resolve: bool = True) -> str:
    """Return a normalised URL or raise UnsafeWebhookUrl.

    Requires https, a hostname (no IP literals that resolve to private space),
    and — when ``resolve`` is True — DNS that only yields public addresses.
    """
    raw = (url or "").strip()
    if not raw:
        raise UnsafeWebhookUrl("URL is required.")

    parsed = urlparse(raw)
    if parsed.scheme != "https":
        raise UnsafeWebhookUrl("Webhook URL must use https.")
    if not parsed.hostname:
        raise UnsafeWebhookUrl("Webhook URL must include a hostname.")
    if parsed.username or parsed.password:
        raise UnsafeWebhookUrl("Webhook URL must not include credentials.")
    if parsed.fragment:
        raise UnsafeWebhookUrl("Webhook URL must not include a fragment.")

    host = parsed.hostname
    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        literal = None
    if literal is not None and _is_blocked_ip(literal):
        raise UnsafeWebhookUrl("Webhook URL must not target a private or loopback address.")

    if resolve:
        try:
            infos = socket.getaddrinfo(host, parsed.port or 443, type=socket.SOCK_STREAM)
        except socket.gaierror as exc:
            raise UnsafeWebhookUrl(f"Could not resolve hostname: {host}") from exc
        if not infos:
            raise UnsafeWebhookUrl(f"Could not resolve hostname: {host}")
        for info in infos:
            ip = ipaddress.ip_address(info[4][0])
            if _is_blocked_ip(ip):
                raise UnsafeWebhookUrl(
                    "Webhook hostname resolves to a private or loopback address."
                )

    # Rebuild without credentials / fragment; keep path/query.
    netloc = host
    if parsed.port:
        netloc = f"{host}:{parsed.port}"
    path = parsed.path or "/"
    query = f"?{parsed.query}" if parsed.query else ""
    return f"https://{netloc}{path}{query}"
