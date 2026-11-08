import csv
import io
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from flask import Blueprint, Response, render_template, request
from sqlalchemy import func

from app.constants import ACTIVE_ORDER_STATUSES, ROLE_ADMIN
from app.extensions import db
from app.models.catalog import ServiceCatalogItem
from app.models.invoice import Invoice
from app.models.order import Order, OrderLine, OrderStatusLog
from app.models.user import User
from app.utils.decorators import roles_required
from app.utils.security_text import csv_safe

bp = Blueprint("reports", __name__, url_prefix="/reports")


def _csv_response(filename, header, rows):
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(header)
    for row in rows:
        writer.writerow([csv_safe(cell) for cell in row])
    return Response(
        buf.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


def _parse_date(value):
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


@bp.route("/")
@roles_required(ROLE_ADMIN)
def hub():
    return render_template("reports/hub.html")


@bp.route("/turnaround")
@roles_required(ROLE_ADMIN)
def turnaround():
    """Average days from intake to picked_up, grouped by week."""
    from sqlalchemy.orm import selectinload

    logs = (
        OrderStatusLog.query.options(selectinload(OrderStatusLog.order))
        .filter_by(to_status="picked_up")
        .order_by(OrderStatusLog.created_at)
        .all()
    )
    by_week = defaultdict(list)
    for log in logs:
        order = log.order
        if order is None or order.deleted_at is not None:
            continue
        days = (log.created_at.date() - order.intake_date).days
        if days < 0:
            continue
        week_start = log.created_at.date() - timedelta(days=log.created_at.date().weekday())
        by_week[week_start].append(days)

    rows = []
    for week_start in sorted(by_week.keys())[-12:]:
        values = by_week[week_start]
        avg = sum(values) / len(values)
        rows.append(
            {
                "week": week_start,
                "count": len(values),
                "avg_days": round(avg, 1),
            }
        )
    if request.args.get("format") == "csv":
        return _csv_response(
            "turnaround.csv",
            ["week_start", "orders", "avg_days"],
            [[r["week"].isoformat(), r["count"], r["avg_days"]] for r in rows],
        )
    return render_template("reports/turnaround.html", rows=rows)


@bp.route("/catalog-usage")
@roles_required(ROLE_ADMIN)
def catalog_usage():
    start = _parse_date(request.args.get("start", "")) or (date.today() - timedelta(days=90))
    end = _parse_date(request.args.get("end", "")) or date.today()

    lines = (
        db.session.query(
            OrderLine.catalog_item_id,
            func.count(OrderLine.id),
            func.sum(OrderLine.unit_price * OrderLine.quantity),
        )
        .join(OrderLine.garment)
        .join(Order)
        .filter(
            OrderLine.catalog_item_id.isnot(None),
            Order.intake_date >= start,
            Order.intake_date <= end,
            Order.deleted_at.is_(None),
        )
        .group_by(OrderLine.catalog_item_id)
        .all()
    )
    items_by_id = {i.id: i for i in ServiceCatalogItem.query.all()}
    top = []
    used_ids = set()
    for catalog_id, count, revenue in lines:
        item = items_by_id.get(catalog_id)
        if not item:
            continue
        used_ids.add(catalog_id)
        top.append(
            {
                "item": item,
                "count": count,
                "revenue": Decimal(revenue or 0).quantize(Decimal("0.01")),
            }
        )
    top.sort(key=lambda r: r["revenue"], reverse=True)

    unused = [
        i
        for i in items_by_id.values()
        if i.active and i.id not in used_ids
    ]
    unused.sort(key=lambda i: i.name)

    top = top[:30]
    if request.args.get("format") == "csv":
        return _csv_response(
            "catalog-usage.csv",
            ["item", "category", "count", "revenue"],
            [[r["item"].name, r["item"].category, r["count"], str(r["revenue"])] for r in top],
        )
    return render_template(
        "reports/catalog_usage.html",
        top=top,
        unused=unused,
        start=start,
        end=end,
    )


def _aging_bucket(days):
    if days <= 7:
        return "0-7"
    if days <= 30:
        return "8-30"
    if days <= 60:
        return "31-60"
    return "60+"


@bp.route("/unpaid-aging")
@roles_required(ROLE_ADMIN)
def unpaid_aging():
    today = date.today()
    from sqlalchemy.orm import selectinload

    order_buckets = defaultdict(list)
    for order in (
        Order.query.options(selectinload(Order.client))
        .filter(
            Order.status.in_(ACTIVE_ORDER_STATUSES),
            Order.deleted_at.is_(None),
            Order.payment_status != "paid",
            Order.promised_date.isnot(None),
        )
        .all()
    ):
        days = (today - order.promised_date).days
        if days < 0:
            continue
        order_buckets[_aging_bucket(days)].append(order)

    invoice_buckets = defaultdict(list)
    for inv in Invoice.query.filter(
        Invoice.status.in_(("sent", "overdue")),
        Invoice.invoice_type == "invoice",
    ).all():
        due = inv.due_date or inv.issue_date
        days = (today - due).days
        if days < 0:
            continue
        invoice_buckets[_aging_bucket(days)].append(inv)

    bucket_order = ["0-7", "8-30", "31-60", "60+"]
    if request.args.get("format") == "csv":
        rows = []
        for bucket in bucket_order:
            for order in order_buckets.get(bucket, []):
                rows.append(["order", bucket, order.code, str(order.balance_due)])
            for inv in invoice_buckets.get(bucket, []):
                rows.append(["invoice", bucket, inv.invoice_number, str(inv.balance_due)])
        return _csv_response(
            "unpaid-aging.csv",
            ["kind", "bucket", "reference", "balance_due"],
            rows,
        )
    return render_template(
        "reports/unpaid_aging.html",
        bucket_order=bucket_order,
        order_buckets=order_buckets,
        invoice_buckets=invoice_buckets,
    )


@bp.route("/staff-productivity")
@roles_required(ROLE_ADMIN)
def staff_productivity():
    has_assignments = Order.query.filter(Order.assigned_staff_id.isnot(None)).first() is not None
    if not has_assignments:
        return render_template("reports/staff_productivity.html", rows=[], has_assignments=False)

    week_start = date.today() - timedelta(days=date.today().weekday())
    weeks = [week_start - timedelta(days=7 * i) for i in range(7, -1, -1)]

    staff = User.query.filter(User.is_active_flag.is_(True)).order_by(User.full_name).all()
    rows = []
    for user in staff:
        completed = (
            OrderStatusLog.query.join(Order)
            .filter(
                OrderStatusLog.to_status == "picked_up",
                Order.assigned_staff_id == user.id,
                Order.deleted_at.is_(None),
            )
            .all()
        )
        by_week = {w: 0 for w in weeks}
        for log in completed:
            ws = log.created_at.date() - timedelta(days=log.created_at.date().weekday())
            if ws in by_week:
                by_week[ws] += 1
        if any(by_week.values()) or Order.query.filter_by(assigned_staff_id=user.id).first():
            rows.append({"user": user, "by_week": by_week})

    if request.args.get("format") == "csv":
        header = ["staff"] + [w.isoformat() for w in weeks]
        csv_rows = [
            [r["user"].full_name or r["user"].username]
            + [r["by_week"][w] for w in weeks]
            for r in rows
        ]
        return _csv_response("staff-productivity.csv", header, csv_rows)
    return render_template(
        "reports/staff_productivity.html",
        rows=rows,
        weeks=weeks,
        has_assignments=True,
    )
