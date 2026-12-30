import re
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import url2pathname

from app.extensions import db
from app.models.stored_file import StoredFile
from app.services.pdf import file_data_uri


def test_file_data_uri_returns_none_for_empty(app):
    assert file_data_uri(None) is None


def test_file_data_uri_encodes_stored_file(app):
    stored = StoredFile.from_bytes(b"\x89PNG\r\n\x1a\nfake-png-bytes", "image/png", "logo.png")
    db.session.add(stored)
    db.session.commit()

    uri = file_data_uri(stored)
    assert uri.startswith("data:image/png;base64,")


def test_file_data_uri_falls_back_to_octet_stream(app):
    stored = StoredFile.from_bytes(b"data", "application/octet-stream", "file.xyz")
    db.session.add(stored)
    db.session.commit()

    uri = file_data_uri(stored)
    assert uri.startswith("data:application/octet-stream;base64,")


def test_invoice_prints_addresses_and_client_vat_number(client, app, demo_client, monkeypatch):
    from app.models.invoice import Invoice
    from app.models.settings import Settings
    from app.services import pdf

    settings = Settings.get_solo()
    settings.company_address = "Meir 1\n2000 Antwerpen"
    demo_client.address = "Kerkstraat 2\n9000 Gent"
    demo_client.vat_number = "BE 0123.456.789"
    invoice = Invoice(invoice_number="2026-0099", year=2026, sequence_number=99, client=demo_client, notes="One\nTwo")
    db.session.add(invoice)
    db.session.commit()

    rendered = {}

    class FakeHTML:
        def __init__(self, string):
            rendered["html"] = string

        def write_pdf(self):
            return b"%PDF"

    monkeypatch.setattr(pdf, "HTML", FakeHTML)
    with app.test_request_context():
        pdf.render_pdf("invoices/pdf.html", invoice=invoice, settings=settings, logo_data_uri=None)

    fonts = re.findall(r'url\("(file://[^"]+)"\)', rendered["html"])
    assert fonts and all(Path(url2pathname(urlparse(f).path)).is_file() for f in fonts)
    assert "&lt;br" not in rendered["html"]
    assert "Kerkstraat 2\n9000 Gent" in rendered["html"]
    assert "BE 0123.456.789" in rendered["html"]
