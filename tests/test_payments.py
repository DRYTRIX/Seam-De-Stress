from decimal import Decimal

from app.extensions import db
from app.models.invoice import Invoice, InvoiceLine
from app.models.order import Order


def _make_order(client_id, **kwargs):
    order = Order(client_id=client_id, status="picked_up", payment_status="unpaid", **kwargs)
    db.session.add(order)
    db.session.flush()
    return order


def test_record_order_payment_updates_status(client, staff_user, login, demo_client, app, catalog_item):
    from app.models.order import Garment, OrderLine

    with app.app_context():
        order = _make_order(demo_client.id)
        garment = Garment(order_id=order.id, garment_type="trousers")
        db.session.add(garment)
        db.session.flush()
        db.session.add(
            OrderLine(
                garment_id=garment.id,
                catalog_item_id=catalog_item.id,
                description=catalog_item.name,
                quantity=1,
                unit_price=Decimal("12.00"),
                vat_rate=Decimal("21.00"),
            )
        )
        db.session.commit()
        order_id = order.id
        total = order.total

    login(staff_user)
    resp = client.post(
        f"/orders/{order_id}/payment-status",
        data={"payment_amount": "5.00"},
        follow_redirects=True,
    )
    assert resp.status_code == 200
    order = db.session.get(Order, order_id)
    assert order.amount_paid == Decimal("5.00")
    assert order.payment_status == "partially_paid"
    assert order.balance_due == total - Decimal("5.00")


def test_mark_invoice_paid_syncs_orders(client, admin_user, login, demo_client, app, catalog_item):
    from app.models.order import Garment, OrderLine

    with app.app_context():
        order = _make_order(demo_client.id)
        garment = Garment(order_id=order.id, garment_type="trousers")
        db.session.add(garment)
        db.session.flush()
        db.session.add(
            OrderLine(
                garment_id=garment.id,
                catalog_item_id=catalog_item.id,
                description=catalog_item.name,
                quantity=1,
                unit_price=Decimal("10.00"),
                vat_rate=Decimal("21.00"),
            )
        )
        invoice = Invoice(
            invoice_number="2026-0099",
            year=2026,
            sequence_number=99,
            client_id=demo_client.id,
            status="sent",
        )
        db.session.add(invoice)
        db.session.flush()
        db.session.add(
            InvoiceLine(
                invoice_id=invoice.id,
                description="Line",
                quantity=1,
                unit_price=Decimal("10.00"),
                vat_rate=Decimal("21.00"),
            )
        )
        order.invoice_id = invoice.id
        db.session.commit()
        invoice_id, order_id = invoice.id, order.id

    login(admin_user)
    resp = client.post(
        f"/invoices/{invoice_id}/status",
        data={"status": "paid"},
        follow_redirects=True,
    )
    assert resp.status_code == 200
    order = db.session.get(Order, order_id)
    invoice = db.session.get(Invoice, invoice_id)
    assert invoice.amount_paid == invoice.total
    assert order.payment_status == "paid"
    assert order.amount_paid == order.total


def test_credit_note_negates_lines(client, admin_user, login, demo_client, app):
    with app.app_context():
        invoice = Invoice(
            invoice_number="2026-0100",
            year=2026,
            sequence_number=100,
            client_id=demo_client.id,
            status="sent",
        )
        db.session.add(invoice)
        db.session.flush()
        db.session.add(
            InvoiceLine(
                invoice_id=invoice.id,
                description="Hem",
                quantity=1,
                unit_price=Decimal("20.00"),
                vat_rate=Decimal("21.00"),
            )
        )
        db.session.commit()
        invoice_id = invoice.id

    login(admin_user)
    resp = client.post(f"/invoices/{invoice_id}/credit-note", follow_redirects=True)
    assert resp.status_code == 200
    original = db.session.get(Invoice, invoice_id)
    assert original.status == "void"
    credit = Invoice.query.filter_by(credited_invoice_id=invoice_id).first()
    assert credit is not None
    assert credit.is_credit_note
    assert credit.lines[0].unit_price < 0
