"""Small helpers for sanitising user-controlled strings used in headers/CSV."""

from __future__ import annotations


def strip_header_newlines(value: str | None) -> str:
    """Remove CR/LF so SMTP/email headers cannot be smuggled."""
    if value is None:
        return ""
    return str(value).replace("\r", " ").replace("\n", " ").strip()


def csv_safe(value) -> str:
    """Neutralise spreadsheet formula injection for CSV export cells."""
    if value is None:
        return ""
    text = str(value)
    if text and text[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + text
    return text


def assert_safe_format_template(template: str, allowed_keys: set[str]) -> None:
    """Reject str.format field names that are not plain identifiers in allowed_keys."""
    from string import Formatter

    for _, field_name, _, _ in Formatter().parse(template or ""):
        if field_name is None or field_name == "":
            continue
        # Disallow attribute / index access: only bare names like {client_name}.
        if "." in field_name or "[" in field_name or "]" in field_name:
            raise ValueError(f"Unsafe format field: {field_name}")
        if field_name not in allowed_keys:
            raise ValueError(f"Unknown format field: {field_name}")
