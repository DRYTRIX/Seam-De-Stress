from collections import defaultdict
from datetime import date, timedelta

from sqlalchemy import func

from app.models.closed_date import ClosedDate
from app.models.order import Order

_WEEKDAY_CAPACITY_ATTRS = [
    "capacity_monday",
    "capacity_tuesday",
    "capacity_wednesday",
    "capacity_thursday",
    "capacity_friday",
    "capacity_saturday",
    "capacity_sunday",
]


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


def get_daily_loads(start_date, num_days, settings):
    """List of {date, orders, minutes, capacity, load_pct, level} for each of
    ``num_days`` starting at ``start_date``. Cancelled orders don't count
    against a day's load; everything else charged to its planning_date does
    (scheduled_date if set, else promised_date), since the point is "how much
    is committed for this day," not "how much is still outstanding" — a
    picked-up order was still worked (and done) that day. Capacity is
    resolved per day via effective_capacity_minutes, so a weekday pattern or
    a one-off closed date can reduce or zero out any given day."""
    end_date = start_date + timedelta(days=num_days)
    planning_date_expr = func.coalesce(Order.scheduled_date, Order.promised_date)
    orders = (
        Order.query.filter(
            planning_date_expr >= start_date,
            planning_date_expr < end_date,
            Order.status != "cancelled",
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

    days = []
    for offset in range(num_days):
        day = start_date + timedelta(days=offset)
        day_orders = by_day.get(day, [])
        minutes = sum(o.total_estimated_minutes for o in day_orders)
        capacity = effective_capacity_minutes(day, settings, closed_by_date)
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
