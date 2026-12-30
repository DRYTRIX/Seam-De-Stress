import base64
from pathlib import Path

from flask import current_app, render_template
from weasyprint import HTML


def render_pdf(template_name, **context):
    # WeasyPrint has no request to resolve /static against, so fonts are read
    # straight from disk.
    font_dir = Path(current_app.static_folder, "fonts", "hanken-grotesk").as_uri()
    html_string = render_template(template_name, font_dir=font_dir, **context)
    return HTML(string=html_string).write_pdf()


def file_data_uri(stored_file):
    """Build a data URI from a StoredFile row (or None)."""
    if stored_file is None:
        return None
    payload = stored_file.read_bytes()
    if not payload:
        return None
    mime_type = stored_file.content_type or "application/octet-stream"
    encoded = base64.b64encode(payload).decode("ascii")
    return f"data:{mime_type};base64,{encoded}"
