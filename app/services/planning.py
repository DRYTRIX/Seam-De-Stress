from collections import defaultdict
from datetime import date, datetime, time, timedelta

from sqlalchemy import func
from sqlalchemy.orm import selectinload

from app.extensions import db
from app.models.appointment import Appointment
from app.models.closed_date import ClosedDate
from app.models.order import Garment, Order, OrderLine
from app.models.user import User

_WEEKDAY_CAPACITY_ATTRS = [
    "capacity_monday",
    "capacity_tuesday",
    "capacity_wednesday",
    "capacity_thursday",
    "capacity_friday",
    "capacity_saturday",
    "capacity_sunday",
]

# Free-text opening_hours can't be parsed reliably — use a fixed shop day for slots.
_SLOT_DAY_START = time(9, 0)
_SLOT_DAY_END = time(18, 0)


def load_level(minutes, capacity_minutes):
    if capacity_minutes <= 0:
        return "danger"
    pct = minutes / capacity_minutes
    if pct < 0.7:
        return "success"
    if pct <= 1.0:
        return "warning"
    return "danger"


def effective_capacity_minutes(day, settings, closed_by_date):
    """Resolves a single day's capacity: a one-off closed-date override (if
    any) wins, then the weekday pattern, then the flat default — in that
    order of precedence."""
    closed = closed_by_date.get(day)
    if closed is not None:
        return closed.capacity_minutes or 0
    weekday_value = getattr(settings, _WEEKDAY_CAPACITY_ATTRS[day.weekday()])
    if weekday_value is not None:
        return weekday_value
    return settings.daily_capacity_minutes


def get_daily_loads(start_date, num_days, settings, staff_user_id=None):
    """List of {date, orders, minutes, capacity, load_pct, level} for each of
    ``num_days`` starting at ``start_date``. Cancelled orders don't count
    against a day's load; everything else charged to its planning_date does
    (scheduled_date if set, else promised_date), since the point is "how much
    is committed for this day," not "how much is still outstanding" — a
    picked-up order was still worked (and done) that day. Capacity is
    resolved per day via effective_capacity_minutes, so a weekday pattern or
    a one-off closed date can reduce or zero out any given day.

    When ``staff_user_id`` is set, only orders assigned to that staff count,
    and that user's ``daily_capacity_minutes`` (if set) replaces the shop
    weekday capacity on open days. Default ``None`` is the shop-total view
    (all orders, including unassigned)."""
    end_date = start_date + timedelta(days=num_days)
    planning_date_expr = func.coalesce(Order.scheduled_date, Order.promised_date)
    query = Order.query.filter(
        planning_date_expr >= start_date,
        planning_date_expr < end_date,
        Order.status != "cancelled",
        Order.deleted_at.is_(None),
    )
    if staff_user_id is not None:
        query = query.filter(Order.assigned_staff_id == staff_user_id)
    orders = (
        query.options(
            selectinload(Order.client),
            selectinload(Order.garments)
            .selectinload(Garment.lines)
            .selectinload(OrderLine.catalog_item),
            selectinload(Order.garments)
            .selectinload(Garment.lines)
            .selectinload(OrderLine.inventory_item),
        )
        .order_by(Order.express.desc(), Order.id)
        .all()
    )

    by_day = defaultdict(list)
    for order in orders:
        by_day[order.planning_date].append(order)

    closed_by_date = {
        cd.date: cd for cd in ClosedDate.query.filter(ClosedDate.date >= start_date, ClosedDate.date < end_date)
    }

    staff_capacity = None
    if staff_user_id is not None:
        staff = db.session.get(User, staff_user_id)
        if staff is not None and staff.daily_capacity_minutes is not None:
            staff_capacity = staff.daily_capacity_minutes

    days = []
    for offset in range(num_days):
        day = start_date + timedelta(days=offset)
        day_orders = by_day.get(day, [])
        minutes = sum(o.total_estimated_minutes for o in day_orders)
        shop_capacity = effective_capacity_minutes(day, settings, closed_by_date)
        if staff_capacity is not None and shop_capacity > 0:
            capacity = staff_capacity
        else:
            capacity = shop_capacity
        days.append(
            {
                "date": day,
                "orders": day_orders,
                "minutes": minutes,
                "capacity": capacity,
                "load_pct": min(round(minutes / capacity * 100), 999) if capacity else 0,
                "level": load_level(minutes, capacity),
            }
        )
    return days


def validate_appointment_slot(day, start_time, duration_minutes, settings, staff_user_id=None, exclude_id=None):
    """Return an error msgid (English source string) if the slot cannot be
    booked, else None. Checks closed/zero-capacity days, shop hours
    (09:00–18:00), and overlapping appointments (same staff when assigned,
    otherwise any shop appointment)."""
    closed_by_date = {
        cd.date: cd for cd in ClosedDate.query.filter(ClosedDate.date == day).all()
    }
    capacity = effective_capacity_minutes(day, settings, closed_by_date)
    if capacity <= 0:
        return "The shop is closed or has no capacity on that day."

    start_dt = datetime.combine(day, start_time)
    end_dt = start_dt + timedelta(minutes=duration_minutes)
    day_start = datetime.combine(day, _SLOT_DAY_START)
    day_end = datetime.combine(day, _SLOT_DAY_END)
    if start_dt < day_start or end_dt > day_end:
        return "Appointment must fall within shop hours (09:00–18:00)."

    query = Appointment.query.filter_by(date=day)
    if exclude_id is not None:
        query = query.filter(Appointment.id != exclude_id)
    if staff_user_id is not None:
        query = query.filter(Appointment.staff_user_id == staff_user_id)
    for appt in query.all():
        appt_start = datetime.combine(day, appt.start_time)
        appt_end = appt_start + timedelta(minutes=appt.duration_minutes)
        if start_dt < appt_end and end_dt > appt_start:
            return "That time overlaps an existing appointment."
    return None


def get_time_slots(day, settings, granularity_minutes=30):
    """List of {time, available, appointment} for ``day`` at the given
    granularity. Slots span a fixed 09:00–18:00 window. A slot is unavailable
    when the shop is closed that day (capacity 0) or an appointment overlaps
    it; ``appointment`` is the overlapping row when one exists."""
    closed_by_date = {
        cd.date: cd for cd in ClosedDate.query.filter(ClosedDate.date == day).all()
    }
    capacity = effective_capacity_minutes(day, settings, closed_by_date)
    appointments = (
        Appointment.query.filter_by(date=day).order_by(Appointment.start_time).all()
    )

    slots = []
    cursor = datetime.combine(day, _SLOT_DAY_START)
    day_end = datetime.combine(day, _SLOT_DAY_END)
    step = timedelta(minutes=granularity_minutes)

    while cursor + step <= day_end:
        slot_start = cursor.time()
        slot_end_dt = cursor + step
        slot_end = slot_end_dt.time()
        overlapping = None
        for appt in appointments:
            appt_end = (
                datetime.combine(day, appt.start_time)
                + timedelta(minutes=appt.duration_minutes)
            ).time()
            if slot_start < appt_end and slot_end > appt.start_time:
                overlapping = appt
                break
        slots.append(
            {
                "time": slot_start,
                "available": capacity > 0 and overlapping is None,
                "appointment": overlapping,
            }
        )
        cursor = slot_end_dt
    return slots


def suggest_work_day(order, settings, window_days=14):
    """The best day to actually work on ``order``, i.e. the day in the
    candidate window with the most headroom relative to its capacity once
    this order's own estimated minutes are added. Closed days (capacity 0,
    whether from the weekday pattern or a one-off ClosedDate) are never
    suggested. Returns None if every day in the window is closed.

    The window runs from today up to order.promised_date (no point
    suggesting work after the client's due date) — or window_days out if no
    promised_date is set. An already-overdue promised_date collapses the
    window to just today, as a best-effort suggestion."""
    today = date.today()
    if order.promised_date and order.promised_date >= today:
        num_days = (order.promised_date - today).days + 1
    else:
        num_days = window_days

    days = get_daily_loads(today, num_days, settings)

    best_date = None
    best_score = None
    for day in days:
        if day["capacity"] <= 0:
            continue
        minutes = day["minutes"]
        if day["date"] == order.planning_date:
            minutes -= order.total_estimated_minutes
        score = (minutes + order.total_estimated_minutes) / day["capacity"]
        if best_score is None or score < best_score:
            best_score = score
            best_date = day["date"]
    return best_date
