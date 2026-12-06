import base64

from flask import render_template
from weasyprint import HTML


def render_pdf(template_name, **context):
    html_string = render_template(template_name, **context)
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
