from datetime import date, datetime, time, timedelta, timezone

from app.extensions import db
from app.models.appointment import Appointment
from app.models.client import Client
from app.models.order import NotificationLog, Order
from app.models.portal_message import PORTAL_MSG_CLIENT_TO_SHOP, PortalMessage
from app.models.settings import Settings
from app.services.retention import preview_purge, purge_expired


def _setup_anonymized_with_pii(days_ago):
    client = Client(name="Temp", preferred_language="nl")
    db.session.add(client)
    db.session.flush()
    order = Order(client_id=client.id, status="picked_up")
    db.session.add(order)
    db.session.flush()
    db.session.add(
        PortalMessage(order_id=order.id, direction=PORTAL_MSG_CLIENT_TO_SHOP, body="secret")
    )
    db.session.add(
        NotificationLog(
            order_id=order.id,
            channel="email",
            template_key="order_ready",
            recipient="a@b.c",
            status="sent",
        )
    )
    db.session.add(
        Appointment(
            client_id=client.id,
            order_id=order.id,
            date=date.today(),
            start_time=time(10, 0),
            duration_minutes=30,
            appointment_type="fitting",
        )
    )
    client.name = "[Anonymized]"
    client.anonymized_at = datetime.now(timezone.utc) - timedelta(days=days_ago)
    db.session.commit()
    return client, order


def test_purge_skips_when_retention_unset(app):
    settings = Settings.get_solo()
    settings.data_retention_days = None
    db.session.commit()
    _setup_anonymized_with_pii(days_ago=400)
    result = purge_expired(settings)
    assert result["clients"] == 0
    assert PortalMessage.query.count() == 1


def test_purge_deletes_expired_operational_rows(app):
    settings = Settings.get_solo()
    settings.data_retention_days = 30
    db.session.commit()
    client, order = _setup_anonymized_with_pii(days_ago=60)
    preview = preview_purge(settings)
    assert preview["clients"] == 1
    assert preview["messages"] == 1
    result = purge_expired(settings)
    assert result["messages"] == 1
    assert result["notifications"] == 1
    assert result["appointments"] == 1
    assert PortalMessage.query.count() == 0
    assert NotificationLog.query.count() == 0
    assert Appointment.query.count() == 0
    assert db.session.get(Order, order.id) is not None
    assert db.session.get(Client, client.id) is not None


def test_purge_keeps_rows_inside_window(app):
    settings = Settings.get_solo()
    settings.data_retention_days = 90
    db.session.commit()
    _setup_anonymized_with_pii(days_ago=10)
    result = purge_expired(settings)
    assert result["clients"] == 0
    assert PortalMessage.query.count() == 1
