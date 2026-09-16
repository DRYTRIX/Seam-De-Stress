from decimal import Decimal
from unittest.mock import patch

from app.extensions import db
from app.models.order import Garment, NotificationLog, Order, OrderLine
from app.models.portal_message import PORTAL_MSG_CLIENT_TO_SHOP, PortalMessage
from app.models.settings import Settings
from app.services.notifications import CHANNELS, WhatsAppChannel


def test_auto_notify_on_ready_sends_when_enabled(client, staff_user, login, demo_client, app):
    demo_client.consent_notifications = True
    demo_client.email = "sofie@example.com"
    db.session.commit()

    settings = Settings.get_solo()
    settings.auto_notify_on_ready = True
    settings.auto_notify_channel = "email"
    db.session.commit()

    order = Order(client_id=demo_client.id, status="in_progress")
    db.session.add(order)
    db.session.commit()

    login(staff_user)
    with patch("app.services.notifications.EmailChannel.send") as mock_send:
        resp = client.post(
            f"/orders/{order.id}/status",
            data={"status": "ready"},
            follow_redirects=True,
        )
    assert resp.status_code == 200
    mock_send.assert_called_once()
    log = NotificationLog.query.filter_by(order_id=order.id, template_key="order_ready").first()
    assert log is not None
    assert log.status == "sent"


def test_auto_notify_skipped_when_disabled(client, staff_user, login, demo_client, app):
    demo_client.consent_notifications = True
    demo_client.email = "sofie@example.com"
    db.session.commit()

    settings = Settings.get_solo()
    settings.auto_notify_on_ready = False
    db.session.commit()

    order = Order(client_id=demo_client.id, status="in_progress")
    db.session.add(order)
    db.session.commit()

    login(staff_user)
    with patch("app.services.notifications.EmailChannel.send") as mock_send:
        client.post(f"/orders/{order.id}/status", data={"status": "ready"}, follow_redirects=True)
    mock_send.assert_not_called()
    assert NotificationLog.query.filter_by(order_id=order.id).count() == 0


def test_whatsapp_channel_registered(app):
    assert "whatsapp" in CHANNELS
    assert isinstance(CHANNELS["whatsapp"], WhatsAppChannel)


def test_portal_message_create(client, demo_client, app):
    order = Order(client_id=demo_client.id)
    db.session.add(order)
    db.session.commit()

    resp = client.post(
        f"/portal/{order.portal_token}/messages",
        data={"body": "When will my dress be ready?"},
        follow_redirects=True,
    )
    assert resp.status_code == 200
    msg = PortalMessage.query.filter_by(order_id=order.id).first()
    assert msg is not None
    assert msg.direction == PORTAL_MSG_CLIENT_TO_SHOP
    assert "dress" in msg.body


def test_payment_link_on_portal(client, demo_client, catalog_item, app):
    settings = Settings.get_solo()
    settings.payment_link_template = "https://pay.example.com/?amount={amount}&ref={reference}"
    settings.portal_show_prices = True
    db.session.commit()

    order = Order(client_id=demo_client.id, amount_paid=Decimal("0.00"))
    db.session.add(order)
    db.session.flush()
    garment = Garment(order_id=order.id, garment_type="dress")
    db.session.add(garment)
    db.session.flush()
    db.session.add(
        OrderLine(
            garment_id=garment.id,
            catalog_item_id=catalog_item.id,
            description=catalog_item.name,
            quantity=1,
            unit_price=catalog_item.default_price,
            vat_rate=catalog_item.default_vat_rate,
        )
    )
    db.session.commit()

    assert order.balance_due > 0
    resp = client.get(f"/portal/{order.portal_token}")
    assert resp.status_code == 200
    html = resp.data.decode()
    assert "pay.example.com" in html
    assert f"amount={order.balance_due:.2f}" in html
    assert f"ref={order.code}" in html
