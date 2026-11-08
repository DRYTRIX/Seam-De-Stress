from datetime import date
from decimal import Decimal

from app.extensions import db
from app.models.invoice import Invoice, InvoiceLine
from app.models.order import Garment, Order, OrderLine


def _make_invoiceable_order_with_inventory_line(client_id, inventory_item, status="picked_up"):
    order = Order(client_id=client_id, status=status, payment_status="paid")
    db.session.add(order)
    db.session.flush()
    garment = Garment(order_id=order.id, garment_type="dress")
    db.session.add(garment)
    db.session.flush()
    db.session.add(
        OrderLine(
            garment_id=garment.id,
            inventory_item_id=inventory_item.id,
            description=inventory_item.name,
            quantity=2,
            unit_price=inventory_item.default_price,
            vat_rate=inventory_item.default_vat_rate,
        )
    )
    db.session.commit()
    return order


def _make_invoiceable_order(client_id, status="picked_up"):
    order = Order(client_id=client_id, status=status, payment_status="paid")
    db.session.add(order)
    db.session.flush()
    garment = Garment(order_id=order.id, garment_type="trousers")
    db.session.add(garment)
    db.session.flush()
    db.session.add(
        OrderLine(
            garment_id=garment.id,
            description="Trouser hem",
            quantity=1,
            unit_price=Decimal("12.00"),
            vat_rate=Decimal("21.00"),
        )
    )
    db.session.commit()
    return order


def test_generate_number_is_sequential_per_year(app, demo_client):
    number, seq = Invoice.generate_number(2026)
    first = Invoice(invoice_number=number, year=2026, sequence_number=seq, client_id=demo_client.id)
    db.session.add(first)
    db.session.commit()
    assert first.invoice_number == "2026-0001"

    number, seq = Invoice.generate_number(2026)
    second = Invoice(invoice_number=number, year=2026, sequence_number=seq, client_id=demo_client.id)
    db.session.add(second)
    db.session.commit()
    assert second.invoice_number == "2026-0002"

    # different year restarts the sequence
    assert Invoice.generate_number(2027) == ("2027-0001", 1)


def test_generate_number_respects_custom_format(app, demo_client):
    number, seq = Invoice.generate_number(2026, "INV{year}-{seq:03d}")
    assert number == "INV2026-001"
    assert seq == 1


def test_generate_number_falls_back_on_malformed_format(app, demo_client):
    number, seq = Invoice.generate_number(2026, "not a valid {format")
    assert number == "2026-0001"
    assert seq == 1


def test_invoice_totals_and_vat_breakdown(app, demo_client):
    invoice = Invoice(invoice_number="2026-0099", year=2026, sequence_number=99, client_id=demo_client.id)
    db.session.add(invoice)
    db.session.flush()
    db.session.add_all(
        [
            InvoiceLine(invoice_id=invoice.id, description="A", quantity=1, unit_price=Decimal("12.00"), vat_rate=Decimal("21.00")),
            InvoiceLine(invoice_id=invoice.id, description="B", quantity=2, unit_price=Decimal("5.00"), vat_rate=Decimal("6.00")),
        ]
    )
    db.session.commit()

    assert invoice.subtotal == Decimal("22.00")
    assert invoice.vat_total == Decimal("2.52") + Decimal("0.60")
    assert invoice.total == invoice.subtotal + invoice.vat_total

    breakdown = invoice.vat_breakdown
    assert breakdown[Decimal("21.00")]["subtotal"] == Decimal("12.00")
    assert breakdown[Decimal("6.00")]["subtotal"] == Decimal("10.00")


def test_invoices_require_admin(client, staff_user, login):
    resp = client.get("/invoices/", follow_redirects=False)
    assert resp.status_code == 302  # anonymous -> login

    login(staff_user)
    resp = client.get("/invoices/")
    assert resp.status_code == 403


def test_create_invoice_snapshots_line_and_order_discounts(client, admin_user, login, demo_client, app):
    login(admin_user)
    order = Order(client_id=demo_client.id, status="picked_up", payment_status="paid")
    order.discount_rate = Decimal("10.00")
    db.session.add(order)
    db.session.flush()
    garment = Garment(order_id=order.id, garment_type="trousers")
    db.session.add(garment)
    db.session.flush()
    db.session.add(
        OrderLine(
            garment_id=garment.id,
            description="Hem",
            quantity=1,
            unit_price=Decimal("100.00"),
            vat_rate=Decimal("21.00"),
            line_discount_rate=Decimal("10.00"),
        )
    )
    db.session.commit()

    client.post(
        "/invoices/new",
        data={"client_id": demo_client.id, "order_ids": str(order.id), "due_date": ""},
        follow_redirects=True,
    )
    invoice = Invoice.query.one()
    # 100 → 10% line = 90 → 10% order = 81; VAT 21% of 81 = 17.01
    assert invoice.lines[0].unit_price == Decimal("81.00")
    assert invoice.total == Decimal("98.01")
    assert invoice.total == db.session.get(Order, order.id).total


def test_create_invoice_from_order_copies_lines_and_links_order(client, admin_user, login, demo_client, app):
    login(admin_user)
    order = _make_invoiceable_order(demo_client.id)

    resp = client.get(f"/invoices/new?client_id={demo_client.id}")
    assert resp.status_code == 200
    assert order.code.encode() in resp.data

    resp = client.post(
        "/invoices/new",
        data={"client_id": demo_client.id, "order_ids": str(order.id), "due_date": ""},
        follow_redirects=True,
    )
    assert resp.status_code == 200

    updated_order = db.session.get(Order, order.id)
    assert updated_order.invoice_id is not None

    invoice = db.session.get(Invoice, updated_order.invoice_id)
    assert invoice.invoice_number == f"{date.today().year}-0001"
    assert len(invoice.lines) == 1
    assert invoice.lines[0].description.startswith(order.code)
    assert invoice.total == Decimal("14.52")


def test_create_invoice_from_order_with_inventory_line_copies_snapshot(
    client, admin_user, login, demo_client, inventory_item, app
):
    login(admin_user)
    order = _make_invoiceable_order_with_inventory_line(demo_client.id, inventory_item)

    resp = client.post(
        "/invoices/new",
        data={"client_id": demo_client.id, "order_ids": str(order.id), "due_date": ""},
        follow_redirects=True,
    )
    assert resp.status_code == 200

    updated_order = db.session.get(Order, order.id)
    invoice = db.session.get(Invoice, updated_order.invoice_id)
    assert len(invoice.lines) == 1
    line = invoice.lines[0]
    assert line.description == f"{order.code} — {inventory_item.name}"
    assert line.quantity == 2
    assert line.unit_price == inventory_item.default_price
    assert line.vat_rate == inventory_item.default_vat_rate


def test_already_invoiced_order_is_not_offered_again(client, admin_user, login, demo_client, app):
    login(admin_user)
    order = _make_invoiceable_order(demo_client.id)
    client.post(
        "/invoices/new",
        data={"client_id": demo_client.id, "order_ids": str(order.id), "due_date": ""},
        follow_redirects=True,
    )

    resp = client.get(f"/invoices/new?client_id={demo_client.id}")
    assert b"No uninvoiced orders" in resp.data


def test_cancelled_orders_are_not_eligible(client, admin_user, login, demo_client, app):
    login(admin_user)
    order = _make_invoiceable_order(demo_client.id, status="cancelled")

    resp = client.get(f"/invoices/new?client_id={demo_client.id}")
    assert order.code.encode() not in resp.data


def test_update_invoice_status(client, admin_user, login, demo_client, app):
    login(admin_user)
    invoice = Invoice(invoice_number="2026-0050", year=2026, sequence_number=50, client_id=demo_client.id)
    db.session.add(invoice)
    db.session.commit()

    resp = client.post(f"/invoices/{invoice.id}/status", data={"status": "sent"}, follow_redirects=True)
    assert resp.status_code == 200
    assert db.session.get(Invoice, invoice.id).status == "sent"

    resp = client.post(f"/invoices/{invoice.id}/status", data={"status": "not-a-status"})
    assert resp.status_code == 400


def test_invoice_pdf_returns_a_real_pdf(client, admin_user, login, demo_client, app):
    login(admin_user)
    invoice = Invoice(invoice_number="2026-0051", year=2026, sequence_number=51, client_id=demo_client.id)
    db.session.add(invoice)
    db.session.flush()
    db.session.add(
        InvoiceLine(invoice_id=invoice.id, description="Test line", quantity=1, unit_price=Decimal("10.00"), vat_rate=Decimal("21.00"))
    )
    db.session.commit()

    resp = client.get(f"/invoices/{invoice.id}/pdf")
    assert resp.status_code == 200
    assert resp.content_type == "application/pdf"
    assert resp.data[:4] == b"%PDF"


def test_invoice_csv_export(client, admin_user, login, demo_client, app):
    login(admin_user)
    invoice = Invoice(invoice_number="2026-0052", year=2026, sequence_number=52, client_id=demo_client.id)
    db.session.add(invoice)
    db.session.commit()

    resp = client.get("/invoices/export.csv")
    assert resp.status_code == 200
    assert resp.content_type.startswith("text/csv")
    assert b"2026-0052" in resp.data


def test_invoice_csv_export_splits_rows_by_vat_rate(client, admin_user, login, demo_client, app):
    """Bookkeeping export needs turnover broken out per VAT rate (e.g. for a
    Belgian VAT return), not lumped into one blended total — see the export
    docstring in invoices/routes.py."""
    login(admin_user)
    invoice = Invoice(invoice_number="2026-0060", year=2026, sequence_number=60, client_id=demo_client.id)
    db.session.add(invoice)
    db.session.flush()
    db.session.add_all(
        [
            InvoiceLine(invoice_id=invoice.id, description="Repair", quantity=1, unit_price=Decimal("10.00"), vat_rate=Decimal("6.00")),
            InvoiceLine(invoice_id=invoice.id, description="Alteration", quantity=1, unit_price=Decimal("20.00"), vat_rate=Decimal("21.00")),
        ]
    )
    db.session.commit()

    resp = client.get("/invoices/export.csv")
    assert resp.status_code == 200
    rows = resp.data.decode("utf-8").splitlines()
    matching = [row for row in rows if row.startswith("2026-0060,")]
    assert len(matching) == 2
    assert any(",6.00,10.00,0.60,10.60," in row for row in matching)
    assert any(",21.00,20.00,4.20,24.20," in row for row in matching)


def test_invoice_csv_export_filters_by_date_range(client, admin_user, login, demo_client, app):
    login(admin_user)
    old = Invoice(
        invoice_number="2026-0070", year=2026, sequence_number=70, client_id=demo_client.id, issue_date=date(2026, 1, 5)
    )
    recent = Invoice(
        invoice_number="2026-0071", year=2026, sequence_number=71, client_id=demo_client.id, issue_date=date(2026, 6, 15)
    )
    db.session.add_all([old, recent])
    db.session.commit()

    resp = client.get("/invoices/export.csv?start=2026-06-01&end=2026-06-30")
    assert resp.status_code == 200
    assert b"2026-0071" in resp.data
    assert b"2026-0070" not in resp.data


def test_invoice_list_filters_by_date_range(client, admin_user, login, demo_client, app):
    login(admin_user)
    old = Invoice(
        invoice_number="2026-0080", year=2026, sequence_number=80, client_id=demo_client.id, issue_date=date(2026, 1, 5)
    )
    recent = Invoice(
        invoice_number="2026-0081", year=2026, sequence_number=81, client_id=demo_client.id, issue_date=date(2026, 6, 15)
    )
    db.session.add_all([old, recent])
    db.session.commit()

    resp = client.get("/invoices/?start=2026-06-01&end=2026-06-30")
    assert resp.status_code == 200
    assert b"2026-0081" in resp.data
    assert b"2026-0080" not in resp.data


def test_create_invoice_retries_on_number_collision(client, admin_user, login, demo_client, app):
    """Simulates a race — generate_number hands out an already-taken number
    on the first attempt (as two concurrent requests could) — create() should
    retry with a fresh number instead of 500ing on the unique constraint."""
    from unittest.mock import patch

    login(admin_user)
    order = _make_invoiceable_order(demo_client.id)

    year = date.today().year
    collider = Invoice(invoice_number=f"{year}-0001", year=year, sequence_number=1, client_id=demo_client.id)
    db.session.add(collider)
    db.session.commit()

    with patch(
        "app.blueprints.invoices.routes.Invoice.generate_number",
        side_effect=[(f"{year}-0001", 1), (f"{year}-0002", 2)],
    ):
        resp = client.post(
            "/invoices/new",
            data={"client_id": demo_client.id, "order_ids": str(order.id), "due_date": ""},
            follow_redirects=True,
        )
    assert resp.status_code == 200

    updated_order = db.session.get(Order, order.id)
    assert updated_order.invoice_id is not None
    invoice = db.session.get(Invoice, updated_order.invoice_id)
    assert invoice.invoice_number == f"{year}-0002"


def test_invoice_list_filters_by_status_and_search(client, admin_user, login, demo_client, app):
    login(admin_user)
    from app.models.client import Client

    other_client = Client(name="Marie Lefebvre", preferred_language="fr")
    db.session.add(other_client)
    db.session.flush()

    draft = Invoice(invoice_number="2026-0060", year=2026, sequence_number=60, client_id=demo_client.id, status="draft")
    paid = Invoice(invoice_number="2026-0061", year=2026, sequence_number=61, client_id=other_client.id, status="paid")
    db.session.add_all([draft, paid])
    db.session.commit()

    resp = client.get("/invoices/?status=paid")
    assert b"2026-0061" in resp.data
    assert b"2026-0060" not in resp.data

    resp = client.get("/invoices/?q=Marie")
    assert b"2026-0061" in resp.data
    assert b"2026-0060" not in resp.data

    resp = client.get("/invoices/?q=2026-0060")
    assert b"2026-0060" in resp.data
    assert b"2026-0061" not in resp.data


def test_view_renders_for_draft_and_locked_invoices(client, admin_user, login, demo_client, app):
    login(admin_user)
    draft = Invoice(invoice_number="2026-0098", year=2026, sequence_number=98, client_id=demo_client.id, status="draft")
    sent = Invoice(invoice_number="2026-0099", year=2026, sequence_number=99, client_id=demo_client.id, status="sent")
    db.session.add_all([draft, sent])
    db.session.flush()
    for invoice in (draft, sent):
        db.session.add(
            InvoiceLine(invoice_id=invoice.id, description="Line", quantity=Decimal("1.5"), unit_price=Decimal("10.00"), vat_rate=Decimal("21.00"))
        )
    db.session.commit()

    resp = client.get(f"/invoices/{draft.id}")
    assert resp.status_code == 200
    assert b"Add line" in resp.data

    resp = client.get(f"/invoices/{sent.id}")
    assert resp.status_code == 200
    assert b"Add line" not in resp.data


def test_create_custom_line_on_draft_invoice(client, admin_user, login, demo_client, app):
    login(admin_user)
    invoice = Invoice(invoice_number="2026-0100", year=2026, sequence_number=100, client_id=demo_client.id, status="draft")
    db.session.add(invoice)
    db.session.commit()

    resp = client.post(
        f"/invoices/{invoice.id}/lines",
        data={"description": "Consulting hours", "quantity": "1.5", "unit_price": "45.00", "vat_rate": "21"},
        follow_redirects=True,
    )
    assert resp.status_code == 200

    invoice = db.session.get(Invoice, invoice.id)
    assert len(invoice.lines) == 1
    line = invoice.lines[0]
    assert line.description == "Consulting hours"
    assert line.quantity == Decimal("1.50")
    assert line.line_total == Decimal("67.50")


def test_create_custom_line_rejected_on_non_draft_invoice(client, admin_user, login, demo_client, app):
    login(admin_user)
    invoice = Invoice(invoice_number="2026-0101", year=2026, sequence_number=101, client_id=demo_client.id, status="sent")
    db.session.add(invoice)
    db.session.commit()

    resp = client.post(
        f"/invoices/{invoice.id}/lines",
        data={"description": "Consulting hours", "quantity": "1", "unit_price": "45.00", "vat_rate": "21"},
    )
    assert resp.status_code == 400
    assert len(db.session.get(Invoice, invoice.id).lines) == 0


def test_edit_custom_line_recomputes_total(client, admin_user, login, demo_client, app):
    login(admin_user)
    invoice = Invoice(invoice_number="2026-0102", year=2026, sequence_number=102, client_id=demo_client.id, status="draft")
    db.session.add(invoice)
    db.session.flush()
    line = InvoiceLine(invoice_id=invoice.id, description="Old", quantity=1, unit_price=Decimal("10.00"), vat_rate=Decimal("21.00"))
    db.session.add(line)
    db.session.commit()

    resp = client.post(
        f"/invoices/{invoice.id}/lines/{line.id}/edit",
        data={"description": "New", "quantity": "2", "unit_price": "20.00", "vat_rate": "6"},
        follow_redirects=True,
    )
    assert resp.status_code == 200

    updated = db.session.get(InvoiceLine, line.id)
    assert updated.description == "New"
    assert updated.line_total == Decimal("40.00")
    assert updated.vat_rate == Decimal("6")


def test_delete_custom_line(client, admin_user, login, demo_client, app):
    login(admin_user)
    invoice = Invoice(invoice_number="2026-0103", year=2026, sequence_number=103, client_id=demo_client.id, status="draft")
    db.session.add(invoice)
    db.session.flush()
    line = InvoiceLine(invoice_id=invoice.id, description="Line", quantity=1, unit_price=Decimal("10.00"), vat_rate=Decimal("21.00"))
    db.session.add(line)
    db.session.commit()

    resp = client.post(f"/invoices/{invoice.id}/lines/{line.id}/delete", follow_redirects=True)
    assert resp.status_code == 200
    assert db.session.get(InvoiceLine, line.id) is None


def test_line_ownership_check_returns_404_for_wrong_invoice(client, admin_user, login, demo_client, app):
    login(admin_user)
    invoice_a = Invoice(invoice_number="2026-0104", year=2026, sequence_number=104, client_id=demo_client.id, status="draft")
    invoice_b = Invoice(invoice_number="2026-0105", year=2026, sequence_number=105, client_id=demo_client.id, status="draft")
    db.session.add_all([invoice_a, invoice_b])
    db.session.flush()
    line = InvoiceLine(invoice_id=invoice_a.id, description="Line", quantity=1, unit_price=Decimal("10.00"), vat_rate=Decimal("21.00"))
    db.session.add(line)
    db.session.commit()

    resp = client.post(f"/invoices/{invoice_b.id}/lines/{line.id}/delete")
    assert resp.status_code == 404


def test_settings_logo_upload_and_pdf_embed(client, admin_user, login, app):
    import io

    from PIL import Image

    login(admin_user)
    buf = io.BytesIO()
    Image.new("RGBA", (200, 150), color=(10, 20, 30, 255)).save(buf, format="PNG")
    buf.seek(0)

    resp = client.post(
        "/settings/",
        data={
            "daily_capacity_minutes": "240",
            "default_low_stock_threshold": "5",
            "invoice_number_format": "{year}-{seq:04d}",
            "portal_show_prices": "y",
            "logo": (buf, "logo.png"),
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert resp.status_code == 200

    from app.models.settings import Settings

    settings = Settings.get_solo()
    assert settings.logo_file_id is not None
    assert settings.logo_file is not None
    assert settings.logo_file.content_type == "image/png"
    assert settings.logo_file.size_bytes > 0

    resp = client.post("/settings/logo/remove", follow_redirects=True)
    assert resp.status_code == 200
    settings = Settings.get_solo()
    assert settings.logo_file_id is None
    assert settings.logo_file is None
