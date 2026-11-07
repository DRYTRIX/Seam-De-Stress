from datetime import date, time, timedelta
from decimal import Decimal

from app.extensions import db
from app.models.appointment import Appointment
from app.models.catalog import ServiceCatalogItem
from app.models.order import Garment, Order, OrderLine
from app.models.settings import Settings
from app.models.user import User
from app.services.planning import get_daily_loads, get_time_slots


def test_create_appointment(client, staff_user, login, demo_client, app):
    login(staff_user)
    resp = client.post(
        "/appointments/new",
        data={
            "client_id": demo_client.id,
            "order_id": "",
            "staff_user_id": staff_user.id,
            "date": date.today().isoformat(),
            "start_time": "10:00",
            "duration_minutes": "30",
            "appointment_type": "fitting",
            "notes": "First fitting",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert b"Appointment scheduled" in resp.data
    appt = Appointment.query.filter_by(client_id=demo_client.id).one()
    assert appt.appointment_type == "fitting"
    assert appt.start_time == time(10, 0)
    assert appt.staff_user_id == staff_user.id
    assert appt.confirmed is False


def test_appointments_week_view(client, staff_user, login, demo_client, app):
    login(staff_user)
    today = date.today()
    monday = today - timedelta(days=today.weekday())
    db.session.add(
        Appointment(
            client_id=demo_client.id,
            date=monday,
            start_time=time(11, 0),
            duration_minutes=30,
            appointment_type="pickup",
            confirmed=True,
        )
    )
    db.session.commit()

    resp = client.get(f"/appointments/?week={monday.isoformat()}")
    assert resp.status_code == 200
    assert b"Appointments" in resp.data
    assert demo_client.name.encode() in resp.data
    assert b"11:00" in resp.data


def test_assign_staff_on_order(client, staff_user, login, demo_client, app):
    order = Order(client_id=demo_client.id, status="received")
    db.session.add(order)
    db.session.commit()

    login(staff_user)
    resp = client.post(
        f"/orders/{order.id}/edit",
        data={
            "promised_date": "",
            "scheduled_date": "",
            "assigned_staff_id": str(staff_user.id),
            "express": "y",
            "internal_notes": "",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    db.session.refresh(order)
    assert order.assigned_staff_id == staff_user.id
    assert order.express is True


def test_get_daily_loads_filters_by_staff(app, demo_client, staff_user):
    today = date.today()
    other = User(
        username="otherstaff",
        email="other@example.com",
        full_name="Other Staff",
        role="staff",
        preferred_language="en",
    )
    other.set_password("supersecret123")
    db.session.add(other)
    db.session.flush()

    item = ServiceCatalogItem(
        name="Hem",
        category="hems",
        default_price=Decimal("10.00"),
        default_vat_rate=Decimal("21.00"),
        estimated_minutes=40,
        active=True,
    )
    db.session.add(item)
    db.session.flush()

    def _order(assigned_to, minutes_name="x"):
        order = Order(
            client_id=demo_client.id,
            promised_date=today,
            status="received",
            assigned_staff_id=assigned_to,
        )
        db.session.add(order)
        db.session.flush()
        garment = Garment(order_id=order.id, garment_type="other")
        db.session.add(garment)
        db.session.flush()
        db.session.add(
            OrderLine(
                garment_id=garment.id,
                catalog_item_id=item.id,
                description=minutes_name,
                quantity=1,
                unit_price=item.default_price,
                vat_rate=item.default_vat_rate,
            )
        )
        return order

    _order(staff_user.id)
    _order(other.id)
    _order(None)
    db.session.commit()

    settings = Settings.get_solo()
    settings.daily_capacity_minutes = 240
    db.session.commit()

    shop = get_daily_loads(today, 1, settings)
    assert shop[0]["minutes"] == 120  # all three

    mine = get_daily_loads(today, 1, settings, staff_user_id=staff_user.id)
    assert mine[0]["minutes"] == 40
    assert len(mine[0]["orders"]) == 1


def test_overlapping_appointment_rejected(client, staff_user, login, demo_client, app):
    login(staff_user)
    today = date.today()
    settings = Settings.get_solo()
    settings.daily_capacity_minutes = 240
    for attr in (
        "capacity_monday",
        "capacity_tuesday",
        "capacity_wednesday",
        "capacity_thursday",
        "capacity_friday",
        "capacity_saturday",
        "capacity_sunday",
    ):
        setattr(settings, attr, None)
    db.session.commit()

    client.post(
        "/appointments/new",
        data={
            "client_id": demo_client.id,
            "order_id": "",
            "staff_user_id": staff_user.id,
            "date": today.isoformat(),
            "start_time": "10:00",
            "duration_minutes": "60",
            "appointment_type": "fitting",
            "notes": "",
        },
        follow_redirects=True,
    )
    resp = client.post(
        "/appointments/new",
        data={
            "client_id": demo_client.id,
            "order_id": "",
            "staff_user_id": staff_user.id,
            "date": today.isoformat(),
            "start_time": "10:30",
            "duration_minutes": "30",
            "appointment_type": "fitting",
            "notes": "",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert b"overlaps" in resp.data.lower()
    assert Appointment.query.filter_by(client_id=demo_client.id).count() == 1


def test_closed_day_appointment_rejected(client, staff_user, login, demo_client, app):
    from app.models.closed_date import ClosedDate

    login(staff_user)
    today = date.today()
    db.session.add(ClosedDate(date=today, capacity_minutes=0, reason="Holiday"))
    db.session.commit()

    resp = client.post(
        "/appointments/new",
        data={
            "client_id": demo_client.id,
            "order_id": "",
            "staff_user_id": "",
            "date": today.isoformat(),
            "start_time": "10:00",
            "duration_minutes": "30",
            "appointment_type": "fitting",
            "notes": "",
        },
        follow_redirects=True,
    )
    assert b"closed" in resp.data.lower() or b"capacity" in resp.data.lower()
    assert Appointment.query.count() == 0


def test_get_time_slots_marks_booked(app, demo_client):
    today = date.today()
    # Pick a weekday that isn't capacity-zero via default weekday overrides.
    settings = Settings.get_solo()
    settings.daily_capacity_minutes = 240
    for attr in (
        "capacity_monday",
        "capacity_tuesday",
        "capacity_wednesday",
        "capacity_thursday",
        "capacity_friday",
        "capacity_saturday",
        "capacity_sunday",
    ):
        setattr(settings, attr, None)
    db.session.add(
        Appointment(
            client_id=demo_client.id,
            date=today,
            start_time=time(10, 0),
            duration_minutes=30,
            appointment_type="intake",
        )
    )
    db.session.commit()

    slots = get_time_slots(today, settings, granularity_minutes=30)
    assert slots
    ten = next(s for s in slots if s["time"] == time(10, 0))
    assert ten["available"] is False
    assert ten["appointment"] is not None
    nine = next(s for s in slots if s["time"] == time(9, 0))
    assert nine["available"] is True
    assert nine["appointment"] is None
