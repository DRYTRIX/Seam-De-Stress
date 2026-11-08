from datetime import date, timedelta
from unittest.mock import patch

from app.extensions import db
from app.models.order import NotificationLog, Order


def test_notify_reminders_dedupes_promised_date(runner, demo_client, app):
    tomorrow = date.today() + timedelta(days=1)
    demo_client.email = "client@example.com"
    demo_client.consent_notifications = True
    db.session.commit()
    order = Order(
        client_id=demo_client.id,
        status="in_progress",
        promised_date=tomorrow,
    )
    db.session.add(order)
    db.session.commit()

    with patch(
        "app.services.notifications.EmailChannel.send", return_value="<msg@test>"
    ):
        result1 = runner.invoke(args=["notify-reminders"])
        result2 = runner.invoke(args=["notify-reminders"])

    assert result1.exit_code == 0, result1.output
    assert result2.exit_code == 0, result2.output
    logs = NotificationLog.query.filter_by(
        order_id=order.id, template_key="promised_date_reminder"
    ).all()
    assert len(logs) == 1
