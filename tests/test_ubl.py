from datetime import date
from decimal import Decimal
from xml.etree import ElementTree as ET

from app.extensions import db
from app.models.client import Client
from app.models.invoice import Invoice, InvoiceLine
from app.models.settings import Settings
from app.services.ubl import build_invoice_xml, can_export_ubl

CBC = "{urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2}"


def _business_invoice(app):
    client = Client(
        name="Atelier BV",
        is_business=True,
        vat_number="BE0123456789",
        preferred_language="nl",
    )
    db.session.add(client)
    db.session.flush()
    invoice = Invoice(
        invoice_number="2026-9001",
        year=2026,
        sequence_number=9001,
        client_id=client.id,
        issue_date=date.today(),
        status="sent",
    )
    db.session.add(invoice)
    db.session.flush()
    db.session.add_all(
        [
            InvoiceLine(
                invoice_id=invoice.id,
                description="Hem",
                quantity=1,
                unit_price=Decimal("10.00"),
                vat_rate=Decimal("21.00"),
            ),
            InvoiceLine(
                invoice_id=invoice.id,
                description="Zipper",
                quantity=1,
                unit_price=Decimal("20.00"),
                vat_rate=Decimal("6.00"),
            ),
        ]
    )
    db.session.commit()
    return invoice


def test_can_export_ubl_requires_business_vat(app):
    invoice = _business_invoice(app)
    assert can_export_ubl(invoice) is True
    invoice.client.is_business = False
    assert can_export_ubl(invoice) is False


def test_ubl_amounts_reconcile(app):
    invoice = _business_invoice(app)
    settings = Settings.get_solo()
    settings.company_name = "Shop"
    settings.company_vat_number = "BE0999999999"
    settings.company_iban = "BE68539007547034"
    db.session.commit()

    xml_bytes = build_invoice_xml(invoice, settings)
    root = ET.fromstring(xml_bytes)
    tax_exclusive = Decimal(root.find(f".//{CBC}TaxExclusiveAmount").text)
    tax_amount = Decimal(root.find(f".//{CBC}TaxAmount").text)
    assert tax_exclusive == invoice.subtotal
    assert tax_amount == invoice.vat_total
    assert root.find(f".//{CBC}InvoiceTypeCode").text == "380"
    lines = root.findall(".//{urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2}InvoiceLine")
    assert len(lines) == 2


def test_ubl_route_admin_only(client, admin_user, staff_user, login, app):
    invoice = _business_invoice(app)
    login(staff_user)
    assert client.get(f"/invoices/{invoice.id}/ubl.xml").status_code == 403
    client.post("/auth/logout")
    login(admin_user)
    Settings.get_solo()
    resp = client.get(f"/invoices/{invoice.id}/ubl.xml")
    assert resp.status_code == 200
    assert b"CustomizationID" in resp.data
