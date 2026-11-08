from datetime import date, timedelta
from decimal import Decimal

from app.extensions import db
from app.models.order import Garment, Order, OrderLine, OrderStatusLog


def test_reports_hub_admin_only(client, staff_user, admin_user, login):
    login(staff_user)
    assert client.get("/reports/").status_code == 403
    client.post("/auth/logout")
    login(admin_user)
    resp = client.get("/reports/")
    assert resp.status_code == 200
    assert b"Turnaround" in resp.data or b"turnaround" in resp.data.lower()


def test_unpaid_aging_page(client, admin_user, login):
    login(admin_user)
    resp = client.get("/reports/unpaid-aging")
    assert resp.status_code == 200


def test_catalog_usage_page(client, admin_user, login):
    login(admin_user)
    resp = client.get("/reports/catalog-usage")
    assert resp.status_code == 200


def test_catalog_usage_fixture_and_csv(client, admin_user, login, demo_client, catalog_item, app):
    order = Order(client_id=demo_client.id, status="received", intake_date=date.today())
    db.session.add(order)
    db.session.flush()
    garment = Garment(order_id=order.id, garment_type="trousers")
    db.session.add(garment)
    db.session.flush()
    db.session.add(
        OrderLine(
            garment_id=garment.id,
            catalog_item_id=catalog_item.id,
            description=catalog_item.name,
            quantity=2,
            unit_price=catalog_item.default_price,
            vat_rate=catalog_item.default_vat_rate,
        )
    )
    db.session.commit()

    login(admin_user)
    resp = client.get("/reports/catalog-usage")
    assert resp.status_code == 200
    assert catalog_item.name.encode() in resp.data

    csv_resp = client.get("/reports/catalog-usage?format=csv")
    assert csv_resp.status_code == 200
    assert csv_resp.mimetype == "text/csv"
    body = csv_resp.data.decode()
    assert "revenue" in body
    assert catalog_item.name in body
    expected = (catalog_item.default_price * 2).quantize(Decimal("0.01"))
    assert str(expected) in body


def test_turnaround_csv_with_fixture(client, admin_user, login, demo_client, app):
    intake = date.today() - timedelta(days=5)
    order = Order(client_id=demo_client.id, status="picked_up", intake_date=intake)
    db.session.add(order)
    db.session.flush()
    db.session.add(
        OrderStatusLog(
            order_id=order.id,
            user_id=admin_user.id,
            from_status="ready",
            to_status="picked_up",
        )
    )
    db.session.commit()
    login(admin_user)
    resp = client.get("/reports/turnaround?format=csv")
    assert resp.status_code == 200
    assert b"avg_days" in resp.data
    assert b"5.0" in resp.data or b"5" in resp.data


def test_unpaid_aging_csv(client, admin_user, login, demo_client, app):
    order = Order(
        client_id=demo_client.id,
        status="ready",
        promised_date=date.today() - timedelta(days=10),
        payment_status="unpaid",
    )
    db.session.add(order)
    db.session.commit()
    login(admin_user)
    resp = client.get("/reports/unpaid-aging?format=csv")
    assert resp.status_code == 200
    assert order.code.encode() in resp.data
