from datetime import date, timedelta

from app.extensions import db
from app.models.order import Garment, Order, OrderLine, OrderStatusLog
from app.models.settings import Settings


def test_dashboard_requires_login(client):
    resp = client.get("/", follow_redirects=False)
    assert resp.status_code == 302


def test_dashboard_shows_counts_and_quick_action(client, staff_user, login, demo_client, app):
    login(staff_user)

    order = Order(client_id=demo_client.id, promised_date=date.today(), status="in_progress")
    db.session.add(order)
    db.session.flush()
    db.session.add(OrderStatusLog(order_id=order.id, user_id=staff_user.id, from_status="received", to_status="in_progress"))
    db.session.commit()

    resp = client.get("/")
    assert resp.status_code == 200
    assert order.code.encode() in resp.data
    assert b"Mark ready" in resp.data


def _order(client_id, **kwargs):
    order = Order(client_id=client_id, **kwargs)
    db.session.add(order)
    db.session.commit()
    return order


def _priced_order(client_id, **kwargs):
    order = Order(client_id=client_id, **kwargs)
    garment = Garment(garment_type="trousers")
    garment.lines.append(
        OrderLine(
            description="Hem", quantity=1, unit_price=10, vat_rate=21, custom_estimated_minutes=300
        )
    )
    order.garments.append(garment)
    db.session.add(order)
    db.session.commit()
    return order


def test_dashboard_flags_late_orders(client, staff_user, login, demo_client):
    login(staff_user)
    assert b"days late" not in client.get("/").data

    order = _order(demo_client.id, promised_date=date.today() - timedelta(days=2), status="received")

    resp = client.get("/")
    assert b"2 days late" in resp.data
    assert order.code.encode() in resp.data


def test_ready_orders_are_listed_once_and_not_as_late_work(client, staff_user, login, demo_client):
    login(staff_user)
    order = _priced_order(
        demo_client.id, promised_date=date.today() - timedelta(days=2), status="ready"
    )

    html = client.get("/").get_data(as_text=True)
    assert html.count(order.code) == 1
    assert "days late" not in html
    assert "12.10 to pay" in html
    assert "0 orders to finish, 1 waiting to be collected" in html


def test_week_strip_warns_about_an_overfull_day(client, staff_user, login, demo_client):
    settings = Settings.get_solo()
    settings.daily_capacity_minutes = 240
    db.session.commit()
    login(staff_user)
    assert b"over your" not in client.get("/").data

    _priced_order(demo_client.id, promised_date=date.today(), status="received")

    html = client.get("/").get_data(as_text=True)
    assert "is 1h over your 4h" in html
    assert 'class="load-thread is-over"' in html
