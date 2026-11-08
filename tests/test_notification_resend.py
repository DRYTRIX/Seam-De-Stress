from unittest.mock import patch

from app.extensions import db
from app.models.order import NotificationLog, Order


def test_resend_creates_linked_log(client, staff_user, login, demo_client, app):
    demo_client.email = "sofie@example.com"
    demo_client.consent_notifications = True
    order = Order(client_id=demo_client.id, status="ready")
    db.session.add(order)
    db.session.flush()
    original = NotificationLog(
        order_id=order.id,
        channel="email",
        template_key="order_ready",
        recipient=demo_client.email,
        status="failed",
        error_message="SMTP is not configured (SMTP_HOST is empty).",
    )
    db.session.add(original)
    db.session.commit()

    login(staff_user)
    with patch("app.services.notifications.EmailChannel.send", return_value="<id@x>"):
        resp = client.post(
            f"/orders/{order.id}/notifications/{original.id}/resend",
            follow_redirects=True,
        )
    assert resp.status_code == 200
    resends = NotificationLog.query.filter_by(resent_from_id=original.id).all()
    assert len(resends) == 1
    assert resends[0].status == "sent"
    assert resends[0].provider_message_id == "<id@x>"


def test_failed_smtp_stays_failed(client, staff_user, login, demo_client, app):
    demo_client.email = "sofie@example.com"
    demo_client.consent_notifications = True
    order = Order(client_id=demo_client.id, status="ready")
    db.session.add(order)
    db.session.commit()
    login(staff_user)
    resp = client.post(
        f"/orders/{order.id}/notify",
        data={"channel": "email"},
        follow_redirects=True,
    )
    assert resp.status_code == 200
    log = NotificationLog.query.filter_by(order_id=order.id).one()
    assert log.status == "failed"
    assert "SMTP" in (log.error_message or "")
