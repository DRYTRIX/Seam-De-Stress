from datetime import date, timedelta
from decimal import Decimal

from app.extensions import db
from app.models.closed_date import ClosedDate
from app.models.order import Garment, Order, OrderLine
from app.models.settings import Settings
from app.services.planning import get_daily_loads, load_level, suggest_work_day


def _order_with_estimated_minutes(
    client_id, promised_date, minutes, express=False, status="received", scheduled_date=None
):
    order = Order(
        client_id=client_id,
        promised_date=promised_date,
        scheduled_date=scheduled_date,
        express=express,
        status=status,
    )
    db.session.add(order)
    db.session.flush()
    garment = Garment(order_id=order.id, garment_type="other")
    db.session.add(garment)
    db.session.flush()
    # OrderLine.line_total isn't what drives minutes — total_estimated_minutes comes
    # from each line's catalog_item.estimated_minutes, so we need a real catalog item.
    from app.models.catalog import ServiceCatalogItem

    item = ServiceCatalogItem(
        name=f"Task {minutes}",
        category="other",
        default_price=Decimal("10.00"),
        default_vat_rate=Decimal("21.00"),
        estimated_minutes=minutes,
        active=True,
    )
    db.session.add(item)
    db.session.flush()
    db.session.add(
        OrderLine(
            garment_id=garment.id,
            catalog_item_id=item.id,
            description=item.name,
            quantity=1,
            unit_price=item.default_price,
            vat_rate=item.default_vat_rate,
        )
    )
    db.session.commit()
    return order


def test_load_level_thresholds():
    assert load_level(minutes=50, capacity_minutes=240) == "success"
    assert load_level(minutes=200, capacity_minutes=240) == "warning"
    assert load_level(minutes=300, capacity_minutes=240) == "danger"
    assert load_level(minutes=0, capacity_minutes=0) == "danger"


def test_get_daily_loads_sums_minutes_per_day(app, demo_client):
    today = date.today()
    _order_with_estimated_minutes(demo_client.id, today, 100)
    _order_with_estimated_minutes(demo_client.id, today, 50)
    _order_with_estimated_minutes(demo_client.id, today + timedelta(days=1), 30)

    settings = Settings.get_solo()
    settings.daily_capacity_minutes = 240
    db.session.commit()

    days = get_daily_loads(today, 3, settings)
    assert days[0]["minutes"] == 150
    assert days[0]["level"] == "success"
    assert days[1]["minutes"] == 30
    assert days[2]["minutes"] == 0
    assert days[2]["orders"] == []


def test_get_daily_loads_excludes_cancelled_orders(app, demo_client):
    today = date.today()
    _order_with_estimated_minutes(demo_client.id, today, 100, status="cancelled")

    settings = Settings.get_solo()
    settings.daily_capacity_minutes = 240
    db.session.commit()

    days = get_daily_loads(today, 1, settings)
    assert days[0]["minutes"] == 0


def test_get_daily_loads_buckets_by_scheduled_date_when_set(app, demo_client):
    today = date.today()
    later = today + timedelta(days=5)
    # promised for 5 days out, but scheduled to actually be worked today.
    _order_with_estimated_minutes(demo_client.id, later, 60, scheduled_date=today)

    settings = Settings.get_solo()
    settings.daily_capacity_minutes = 240
    db.session.commit()

    days = get_daily_loads(today, 1, settings)
    assert days[0]["minutes"] == 60

    days = get_daily_loads(later, 1, settings)
    assert days[0]["minutes"] == 0


def test_get_daily_loads_applies_weekday_capacity_override(app, demo_client):
    # Find the next Sunday so we can assert against a known weekday.
    today = date.today()
    sunday = today + timedelta(days=(6 - today.weekday()))

    settings = Settings.get_solo()
    settings.daily_capacity_minutes = 240
    settings.capacity_sunday = 0
    db.session.commit()

    days = get_daily_loads(sunday, 1, settings)
    assert days[0]["capacity"] == 0
    assert days[0]["level"] == "danger"


def test_get_daily_loads_closed_date_overrides_weekday_pattern(app, demo_client):
    today = date.today()
    settings = Settings.get_solo()
    settings.daily_capacity_minutes = 240
    settings.capacity_monday = 300
    db.session.commit()

    # Pick a Monday so the weekday override would normally apply...
    monday = today + timedelta(days=(0 - today.weekday()) % 7)
    db.session.add(ClosedDate(date=monday, reason="Holiday"))
    db.session.commit()

    # ...but the one-off closed date takes precedence.
    days = get_daily_loads(monday, 1, settings)
    assert days[0]["capacity"] == 0
    assert days[0]["level"] == "danger"


def test_suggest_work_day_picks_the_least_loaded_open_day(app, demo_client):
    today = date.today()
    settings = Settings.get_solo()
    settings.daily_capacity_minutes = 100
    db.session.commit()

    # Today is already busy; tomorrow is empty — tomorrow should win.
    _order_with_estimated_minutes(demo_client.id, today + timedelta(days=5), 90, scheduled_date=today)
    order = _order_with_estimated_minutes(demo_client.id, today + timedelta(days=5), 20)

    suggestion = suggest_work_day(order, settings)
    assert suggestion == today + timedelta(days=1)


def test_suggest_work_day_skips_closed_days(app, demo_client):
    today = date.today()
    settings = Settings.get_solo()
    settings.daily_capacity_minutes = 100
    db.session.commit()
    db.session.add(ClosedDate(date=today))
    db.session.commit()

    order = _order_with_estimated_minutes(demo_client.id, today + timedelta(days=2), 20)
    suggestion = suggest_work_day(order, settings)
    assert suggestion != today


def test_suggest_work_day_excludes_orders_own_minutes_from_its_current_day(app, demo_client):
    today = date.today()
    settings = Settings.get_solo()
    settings.daily_capacity_minutes = 50
    db.session.commit()

    # Order is already scheduled today, fully using up today's capacity.
    # Re-suggesting for the same order should still favor today, since its
    # own minutes shouldn't count as "load already there" when we ask
    # "should this order stay where it is."
    order = _order_with_estimated_minutes(demo_client.id, today + timedelta(days=3), 50, scheduled_date=today)

    suggestion = suggest_work_day(order, settings)
    assert suggestion == today


def test_suggest_work_day_respects_promised_date_as_window_end(app, demo_client):
    today = date.today()
    settings = Settings.get_solo()
    settings.daily_capacity_minutes = 100
    db.session.commit()

    # Every day before the promised date is closed except the promised date itself.
    promised = today + timedelta(days=2)
    for offset in range(2):
        db.session.add(ClosedDate(date=today + timedelta(days=offset)))
    db.session.commit()

    order = _order_with_estimated_minutes(demo_client.id, promised, 20)
    suggestion = suggest_work_day(order, settings)
    assert suggestion == promised


def test_suggest_work_day_returns_none_when_window_fully_closed(app, demo_client):
    today = date.today()
    settings = Settings.get_solo()
    settings.daily_capacity_minutes = 100
    db.session.commit()

    order = _order_with_estimated_minutes(demo_client.id, today, 20, scheduled_date=today)
    db.session.add(ClosedDate(date=today))
    db.session.commit()

    assert suggest_work_day(order, settings) is None


def test_planning_view_requires_login(client):
    resp = client.get("/planning/", follow_redirects=False)
    assert resp.status_code == 302


def test_planning_view_shows_overdue_and_express(client, staff_user, login, demo_client, app):
    login(staff_user)
    yesterday = date.today() - timedelta(days=1)
    overdue_order = _order_with_estimated_minutes(demo_client.id, yesterday, 60, status="in_progress")
    express_order = _order_with_estimated_minutes(demo_client.id, date.today() + timedelta(days=2), 40, express=True)

    resp = client.get("/planning/")
    assert resp.status_code == 200
    assert overdue_order.code.encode() in resp.data
    assert express_order.code.encode() in resp.data


def test_reschedule_requires_login(client, demo_client, app):
    order = _order_with_estimated_minutes(demo_client.id, date.today(), 30)
    resp = client.post(
        f"/orders/{order.id}/reschedule",
        json={"scheduled_date": (date.today() + timedelta(days=1)).isoformat()},
        follow_redirects=False,
    )
    assert resp.status_code == 302


def test_reschedule_updates_scheduled_date(client, staff_user, login, demo_client, app):
    login(staff_user)
    promised = date.today() + timedelta(days=10)
    order = _order_with_estimated_minutes(demo_client.id, promised, 30)
    new_date = date.today() + timedelta(days=3)

    resp = client.post(f"/orders/{order.id}/reschedule", json={"scheduled_date": new_date.isoformat()})
    assert resp.status_code == 200
    assert resp.get_json()["ok"] is True

    updated = db.session.get(Order, order.id)
    assert updated.scheduled_date == new_date
    assert updated.promised_date == promised  # untouched


def test_reschedule_rejects_malformed_date(client, staff_user, login, demo_client, app):
    login(staff_user)
    order = _order_with_estimated_minutes(demo_client.id, date.today(), 30)

    resp = client.post(f"/orders/{order.id}/reschedule", json={"scheduled_date": "not-a-date"})
    assert resp.status_code == 400


def test_reschedule_rejects_cancelled_order(client, staff_user, login, demo_client, app):
    login(staff_user)
    order = _order_with_estimated_minutes(demo_client.id, date.today(), 30, status="cancelled")
    new_date = date.today() + timedelta(days=1)

    resp = client.post(f"/orders/{order.id}/reschedule", json={"scheduled_date": new_date.isoformat()})
    assert resp.status_code == 400
    assert db.session.get(Order, order.id).scheduled_date is None
