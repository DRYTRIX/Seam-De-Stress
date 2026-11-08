import base64

from flask import render_template
from weasyprint import HTML


def render_pdf(template_name, **context):
    html_string = render_template(template_name, **context)
    return HTML(string=html_string).write_pdf()


def file_data_uri(stored_file):
    """Build a data URI from a StoredFile row (or None)."""
    if stored_file is None or not stored_file.data:
        return None
    mime_type = stored_file.content_type or "application/octet-stream"
    encoded = base64.b64encode(bytes(stored_file.data)).decode("ascii")
    return f"data:{mime_type};base64,{encoded}"
