from calendar import monthrange
from datetime import date, datetime, timezone
from decimal import Decimal

from sqlalchemy import func

from app.extensions import db
from app.models.invoice import Invoice
from app.models.order import Order, OrderPayment


def monthly_revenue(months=6):
    """Last ``months`` months (oldest first, including the current one):
    [{"year", "month", "invoiced", "paid", "avg_invoice_value"}]. Credit notes
    subtract from invoiced totals."""
    today = date.today()
    periods = []
    year, month = today.year, today.month
    for _ in range(months):
        periods.append((year, month))
        month -= 1
        if month == 0:
            month = 12
            year -= 1
    periods.reverse()

    if not periods:
        return []

    start_year, start_month = periods[0]
    start = date(start_year, start_month, 1)
    end_year, end_month = periods[-1]
    end_day = monthrange(end_year, end_month)[1]
    end = date(end_year, end_month, end_day)

    invoices = Invoice.query.filter(
        Invoice.issue_date >= start, Invoice.issue_date <= end
    ).all()
    results = []
    for year, month in periods:
        in_period = [
            inv for inv in invoices if inv.issue_date.year == year and inv.issue_date.month == month
        ]
        invoiced = Decimal("0.00")
        paid = Decimal("0.00")
        regular_count = 0
        regular_total = Decimal("0.00")
        for inv in in_period:
            if getattr(inv, "invoice_type", "invoice") == "credit_note":
                invoiced -= abs(inv.total)
            else:
                invoiced += inv.total
                regular_count += 1
                regular_total += inv.total
                if inv.status == "paid":
                    paid += inv.total
        avg = (
            (regular_total / regular_count).quantize(Decimal("0.01"))
            if regular_count
            else Decimal("0.00")
        )
        results.append(
            {
                "year": year,
                "month": month,
                "invoiced": invoiced,
                "paid": paid,
                "avg_invoice_value": avg,
            }
        )
    return results


def dashboard_kpis(today=None):
    """Admin KPI row for the staff dashboard (SQL aggregates)."""
    today = today or date.today()
    month_start = date(today.year, today.month, 1)
    month_start_dt = datetime(
        today.year, today.month, 1, tzinfo=timezone.utc
    )

    money_received = (
        db.session.query(func.coalesce(func.sum(OrderPayment.amount), 0))
        .filter(OrderPayment.paid_at >= month_start_dt)
        .scalar()
    )
    money_received = Decimal(str(money_received or 0)).quantize(Decimal("0.01"))

    orders_this_month = Order.query.filter(
        Order.intake_date >= month_start,
        Order.deleted_at.is_(None),
        Order.status != "cancelled",
    ).count()

    avg_ticket = (
        db.session.query(func.avg(Order.amount_paid))
        .filter(
            Order.intake_date >= month_start,
            Order.deleted_at.is_(None),
            Order.status == "picked_up",
        )
        .scalar()
    )
    # Prefer true order totals when we can; amount_paid is a proxy for finished work.
    order_totals = (
        Order.query.filter(
            Order.intake_date >= month_start,
            Order.deleted_at.is_(None),
            Order.status != "cancelled",
        )
        .limit(500)
        .all()
    )
    if order_totals:
        totals = [o.total for o in order_totals]
        avg_order_value = (sum(totals, Decimal("0.00")) / len(totals)).quantize(
            Decimal("0.01")
        )
    else:
        avg_order_value = Decimal("0.00")

    client_order_counts = (
        db.session.query(Order.client_id, func.count(Order.id))
        .filter(Order.deleted_at.is_(None), Order.status != "cancelled")
        .group_by(Order.client_id)
        .all()
    )
    total_clients = len(client_order_counts)
    repeat_clients = sum(1 for _, count in client_order_counts if count >= 2)
    repeat_share = (
        Decimal(repeat_clients * 100) / Decimal(total_clients)
        if total_clients
        else Decimal("0.00")
    ).quantize(Decimal("0.1"))

    return {
        "money_received": money_received,
        "orders_this_month": orders_this_month,
        "avg_order_value": avg_order_value,
        "repeat_client_pct": repeat_share,
        "avg_ticket_proxy": (
            Decimal(str(avg_ticket or 0)).quantize(Decimal("0.01"))
            if avg_ticket is not None
            else Decimal("0.00")
        ),
    }
