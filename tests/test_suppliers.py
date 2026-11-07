from datetime import date
from decimal import Decimal

from app.extensions import db
from app.models.inventory import InventoryItem, StockMovement
from app.models.order import Garment, Order, OrderLine
from app.models.supplier import PurchaseOrder, PurchaseOrderLine, StockReservation, Supplier
from app.services.inventory import (
    InsufficientStockError,
    available_quantity,
    reserve_order_line,
    reserve_stock,
)


def _make_supplier(**overrides):
    defaults = dict(name="Mercerie Dupont", contact="Marie", email="marie@example.com", is_active=True)
    defaults.update(overrides)
    supplier = Supplier(**defaults)
    db.session.add(supplier)
    db.session.commit()
    return supplier


def _make_item(**overrides):
    defaults = dict(
        name="Trouser zipper 15cm — black",
        sku="ZIP-15-BLK",
        category="zippers",
        unit="pcs",
        default_price=Decimal("1.80"),
        default_vat_rate=Decimal("6.00"),
        quantity_on_hand=Decimal("30.00"),
        low_stock_threshold=Decimal("8.00"),
        active=True,
        block_at_zero=False,
    )
    defaults.update(overrides)
    item = InventoryItem(**defaults)
    db.session.add(item)
    db.session.commit()
    return item


def test_staff_cannot_access_suppliers(client, staff_user, login):
    login(staff_user)
    assert client.get("/suppliers/").status_code == 403
    assert client.get("/suppliers/purchase-orders/").status_code == 403


def test_admin_can_create_supplier(client, admin_user, login, app):
    login(admin_user)
    resp = client.post(
        "/suppliers/new",
        data={
            "name": "Thread Wholesale BE",
            "contact": "Jan",
            "email": "jan@threads.be",
            "phone": "+32 2 123 45 67",
            "is_active": "y",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    with app.app_context():
        assert Supplier.query.filter_by(name="Thread Wholesale BE").first() is not None


def test_admin_can_create_and_receive_purchase_order(client, admin_user, login, app):
    login(admin_user)
    with app.app_context():
        supplier = _make_supplier()
        item = _make_item(quantity_on_hand=Decimal("10.00"))
        supplier_id = supplier.id
        item_id = item.id

    resp = client.post(
        f"/suppliers/{supplier_id}/purchase-orders/new",
        data={
            "order_date": date.today().isoformat(),
            "status": "ordered",
            "lines-0-inventory_item_id": str(item_id),
            "lines-0-quantity": "5",
            "lines-0-unit_cost": "1.50",
            "lines-0-vat_rate": "21",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200

    with app.app_context():
        po = PurchaseOrder.query.filter_by(supplier_id=supplier_id).one()
        assert po.status == "ordered"
        assert len(po.lines) == 1
        line_id = po.lines[0].id
        po_id = po.id

    resp = client.post(
        f"/suppliers/purchase-orders/{po_id}/receive",
        data={f"receive_{line_id}": "5"},
        follow_redirects=True,
    )
    assert resp.status_code == 200

    with app.app_context():
        po = db.session.get(PurchaseOrder, po_id)
        assert po.status == "received"
        assert po.lines[0].received_quantity == Decimal("5.00")
        item = db.session.get(InventoryItem, item_id)
        assert item.quantity_on_hand == Decimal("15.00")
        assert StockMovement.query.filter_by(inventory_item_id=item_id, reason="received").count() >= 1


def test_partial_receive_keeps_ordered_status(client, admin_user, login, app):
    login(admin_user)
    with app.app_context():
        supplier = _make_supplier()
        item = _make_item(quantity_on_hand=Decimal("0"))
        po = PurchaseOrder(supplier_id=supplier.id, order_date=date.today(), status="ordered")
        db.session.add(po)
        db.session.flush()
        line = PurchaseOrderLine(
            purchase_order_id=po.id,
            inventory_item_id=item.id,
            quantity=Decimal("10"),
            unit_cost=Decimal("2.00"),
            vat_rate=Decimal("21"),
        )
        db.session.add(line)
        db.session.commit()
        po_id, line_id, item_id = po.id, line.id, item.id

    client.post(f"/suppliers/purchase-orders/{po_id}/receive", data={f"receive_{line_id}": "4"})

    with app.app_context():
        po = db.session.get(PurchaseOrder, po_id)
        assert po.status == "ordered"
        assert po.lines[0].received_quantity == Decimal("4.00")
        assert db.session.get(InventoryItem, item_id).quantity_on_hand == Decimal("4.00")


def test_reserve_stock_on_create_line(client, staff_user, login, demo_client, inventory_item, app):
    login(staff_user)
    with app.app_context():
        order = Order(client_id=demo_client.id, intake_date=date.today(), status="received")
        db.session.add(order)
        db.session.flush()
        garment = Garment(order_id=order.id, garment_type="trousers", description="Jeans")
        db.session.add(garment)
        db.session.commit()
        order_id, garment_id, item_id = order.id, garment.id, inventory_item.id
        start_qty = db.session.get(InventoryItem, item_id).quantity_on_hand

    client.post(
        f"/orders/{order_id}/garments/{garment_id}/lines",
        data={
            "inventory_item_id": str(item_id),
            "description": "Zipper",
            "quantity": "3",
            "unit_price": "1.80",
            "vat_rate": "6",
        },
        follow_redirects=True,
    )

    with app.app_context():
        line = OrderLine.query.filter_by(garment_id=garment_id).one()
        reservation = StockReservation.query.filter_by(order_line_id=line.id, released_at=None).one()
        assert reservation.quantity == Decimal("3")
        item = db.session.get(InventoryItem, item_id)
        # Reserve-then-consume: on_hand unchanged until pickup
        assert item.quantity_on_hand == start_qty
        assert available_quantity(item) == start_qty - Decimal("3")


def test_release_reservation_on_delete_line(client, staff_user, login, demo_client, inventory_item, app):
    login(staff_user)
    with app.app_context():
        order = Order(client_id=demo_client.id, intake_date=date.today(), status="received")
        db.session.add(order)
        db.session.flush()
        garment = Garment(order_id=order.id, garment_type="trousers", description="Jeans")
        db.session.add(garment)
        db.session.flush()
        line = OrderLine(
            garment_id=garment.id,
            inventory_item_id=inventory_item.id,
            description="Zipper",
            quantity=2,
            unit_price=Decimal("1.80"),
            vat_rate=Decimal("6"),
        )
        db.session.add(line)
        db.session.flush()
        reserve_stock(line)
        db.session.commit()
        order_id, garment_id, line_id = order.id, garment.id, line.id

    client.post(f"/orders/{order_id}/garments/{garment_id}/lines/{line_id}/delete", follow_redirects=True)

    with app.app_context():
        reservations = StockReservation.query.filter_by(order_id=order_id).all()
        assert reservations
        assert all(r.released_at is not None for r in reservations)


def test_pickup_consumes_and_cancel_releases(client, staff_user, login, demo_client, inventory_item, app):
    login(staff_user)
    with app.app_context():
        start_qty = db.session.get(InventoryItem, inventory_item.id).quantity_on_hand
        order = Order(client_id=demo_client.id, intake_date=date.today(), status="ready")
        db.session.add(order)
        db.session.flush()
        garment = Garment(order_id=order.id, garment_type="trousers", description="Jeans")
        db.session.add(garment)
        db.session.flush()
        line = OrderLine(
            garment_id=garment.id,
            inventory_item_id=inventory_item.id,
            description="Zipper",
            quantity=1,
            unit_price=Decimal("1.80"),
            vat_rate=Decimal("6"),
        )
        db.session.add(line)
        db.session.flush()
        reserve_stock(line)
        db.session.commit()
        order_id = order.id
        item_id = inventory_item.id

    client.post(f"/orders/{order_id}/status", data={"status": "picked_up"}, follow_redirects=True)

    with app.app_context():
        assert StockReservation.query.filter_by(order_id=order_id, released_at=None).count() == 0
        assert db.session.get(InventoryItem, item_id).quantity_on_hand == start_qty - Decimal("1")

    with app.app_context():
        order2 = Order(client_id=demo_client.id, intake_date=date.today(), status="received")
        db.session.add(order2)
        db.session.flush()
        garment2 = Garment(order_id=order2.id, garment_type="trousers", description="Jeans")
        db.session.add(garment2)
        db.session.flush()
        line2 = OrderLine(
            garment_id=garment2.id,
            inventory_item_id=item_id,
            description="Zipper",
            quantity=1,
            unit_price=Decimal("1.80"),
            vat_rate=Decimal("6"),
        )
        db.session.add(line2)
        db.session.flush()
        reserve_stock(line2)
        db.session.commit()
        order2_id = order2.id
        qty_before_cancel = db.session.get(InventoryItem, item_id).quantity_on_hand

    client.post(f"/orders/{order2_id}/status", data={"status": "cancelled"}, follow_redirects=True)

    with app.app_context():
        assert StockReservation.query.filter_by(order_id=order2_id, released_at=None).count() == 0
        assert db.session.get(InventoryItem, item_id).quantity_on_hand == qty_before_cancel


def test_block_at_zero_rejects_overdraw(app, admin_user):
    with app.app_context():
        item = _make_item(quantity_on_hand=Decimal("2.00"), block_at_zero=True)
        from app.models.client import Client

        client_row = Client(name="Test", preferred_language="en")
        db.session.add(client_row)
        db.session.flush()
        order = Order(client_id=client_row.id, intake_date=date.today(), status="received")
        db.session.add(order)
        db.session.flush()
        garment = Garment(order_id=order.id, garment_type="other", description="X")
        db.session.add(garment)
        db.session.flush()
        line = OrderLine(
            garment_id=garment.id,
            inventory_item_id=item.id,
            description="X",
            quantity=5,
            unit_price=Decimal("1"),
            vat_rate=Decimal("21"),
        )
        db.session.add(line)
        db.session.flush()

        try:
            reserve_order_line(line, admin_user)
            raised = False
        except InsufficientStockError:
            raised = True
        assert raised
        assert item.quantity_on_hand == Decimal("2.00")
        assert StockReservation.query.filter_by(order_line_id=line.id, released_at=None).count() == 0


def test_available_quantity_subtracts_active_reservations(app):
    with app.app_context():
        item = _make_item(quantity_on_hand=Decimal("20"))
        from app.models.client import Client

        client_row = Client(name="Avail", preferred_language="en")
        db.session.add(client_row)
        db.session.flush()
        order = Order(client_id=client_row.id, intake_date=date.today(), status="received")
        db.session.add(order)
        db.session.flush()
        db.session.add(
            StockReservation(
                inventory_item_id=item.id,
                order_id=order.id,
                quantity=Decimal("7"),
            )
        )
        db.session.commit()
        assert available_quantity(item) == Decimal("13")


def test_inventory_item_supplier_link(client, admin_user, login, app):
    login(admin_user)
    with app.app_context():
        supplier = _make_supplier()
        supplier_id = supplier.id

    resp = client.post(
        "/inventory/new",
        data={
            "name": "Lining fabric navy",
            "sku": "LIN-NAVY",
            "category": "fabric",
            "unit": "m",
            "default_price": "4.50",
            "default_vat_rate": "21",
            "supplier_id": str(supplier_id),
            "reorder_point": "5",
            "block_at_zero": "y",
            "active": "y",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    with app.app_context():
        item = InventoryItem.query.filter_by(sku="LIN-NAVY").one()
        assert item.supplier_id == supplier_id
        assert item.reorder_point == Decimal("5.00")
        assert item.block_at_zero is True


def test_sku_search_redirects_to_single_match(client, admin_user, login, app):
    login(admin_user)
    with app.app_context():
        item = _make_item(sku="UNIQUE-SKU-99")
        item_id = item.id

    resp = client.get("/inventory/?sku=UNIQUE-SKU-99", follow_redirects=False)
    assert resp.status_code == 302
    assert f"/inventory/{item_id}" in resp.headers["Location"]
