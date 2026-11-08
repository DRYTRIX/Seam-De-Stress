from datetime import date, timedelta

from flask import (
    Blueprint,
    Response,
    current_app,
    json,
    render_template,
    request,
    send_from_directory,
)
from flask_login import login_required
from sqlalchemy.orm import selectinload

from app.constants import ACTIVE_ORDER_STATUSES, next_order_status
from app.extensions import db
from app.models.client import Client
from app.models.order import Garment, Order, OrderStatusLog

bp = Blueprint("main", __name__)


def _parse_order_code(q):
    cleaned = q.strip().upper().replace("SDS-", "").replace("SDS", "")
    try:
        return int(cleaned)
    except ValueError:
        return None


@bp.route("/")
@login_required
def dashboard():
    today = date.today()
    due_soon_until = today + timedelta(days=3)

    _order_load = selectinload(Order.client)
    today_pickups = (
        Order.query.options(_order_load)
        .filter(
            Order.promised_date == today,
            Order.status.in_(ACTIVE_ORDER_STATUSES),
            Order.deleted_at.is_(None),
        )
        .order_by(Order.id)
        .all()
    )
    due_soon = (
        Order.query.options(_order_load)
        .filter(
            Order.promised_date > today,
            Order.promised_date <= due_soon_until,
            Order.status.in_(ACTIVE_ORDER_STATUSES),
            Order.deleted_at.is_(None),
        )
        .order_by(Order.promised_date)
        .all()
    )
    overdue = (
        Order.query.options(_order_load)
        .filter(
            Order.promised_date < today,
            Order.status.in_(ACTIVE_ORDER_STATUSES),
            Order.deleted_at.is_(None),
        )
        .order_by(Order.promised_date)
        .all()
    )
    in_progress_count = Order.query.filter(
        Order.status == "in_progress", Order.deleted_at.is_(None)
    ).count()
    recent_activity = (
        OrderStatusLog.query.options(
            selectinload(OrderStatusLog.order).selectinload(Order.client),
            selectinload(OrderStatusLog.user),
        )
        .order_by(OrderStatusLog.created_at.desc())
        .limit(8)
        .all()
    )

    quick_action_orders = today_pickups + due_soon + overdue
    next_status_map = {o.id: next_order_status(o.status) for o in quick_action_orders}

    return render_template(
        "main/dashboard.html",
        today_pickups=today_pickups,
        due_soon=due_soon,
        overdue=overdue,
        in_progress_count=in_progress_count,
        recent_activity=recent_activity,
        next_status_map=next_status_map,
    )


@bp.route("/search")
@login_required
def search():
    q = request.args.get("q", "").strip()
    clients, orders, garments = [], [], []

    if q:
        like = f"%{q}%"

        clients = (
            Client.query.filter(
                db.or_(Client.name.ilike(like), Client.phone.ilike(like), Client.email.ilike(like))
            )
            .order_by(Client.name)
            .limit(20)
            .all()
        )

        order_query = Order.query.join(Client).filter(Order.deleted_at.is_(None))
        order_id = _parse_order_code(q)
        if order_id is not None:
            order_query = order_query.filter(Order.id == order_id)
        else:
            order_query = order_query.filter(Client.name.ilike(like))
        orders = order_query.order_by(Order.intake_date.desc()).limit(20).all()

        garments = (
            Garment.query.join(Order)
            .filter(
                Order.deleted_at.is_(None),
                db.or_(
                    Garment.description.ilike(like),
                    Garment.brand.ilike(like),
                    Garment.color.ilike(like),
                ),
            )
            .order_by(Garment.id.desc())
            .limit(20)
            .all()
        )

    return render_template("main/search.html", q=q, clients=clients, orders=orders, garments=garments)


@bp.route("/scan")
@login_required
def scan():
    return render_template("main/scan.html")


@bp.route("/uploads/<path:filename>")
@login_required
def uploaded_file(filename):
    return send_from_directory(current_app.config["UPLOAD_FOLDER"], filename)


@bp.route("/healthz")
def healthz():
    try:
        db.session.execute(db.text("SELECT 1"))
        db_ok = True
    except Exception:
        db_ok = False
    status = 200 if db_ok else 503
    return {"status": "ok" if db_ok else "degraded", "database": db_ok}, status


@bp.route("/manifest.webmanifest")
def web_manifest():
    name = current_app.config["APP_NAME"]
    payload = {
        "name": name,
        "short_name": "Seam(De)Stress",
        "description": "Order management for alterations and repairs",
        "start_url": "/",
        "scope": "/",
        "display": "standalone",
        "orientation": "any",
        "background_color": "#f8fafc",
        "theme_color": "#4f46e5",
        "icons": [
            {
                "src": "/static/images/pwa/icon-192.png",
                "sizes": "192x192",
                "type": "image/png",
                "purpose": "any",
            },
            {
                "src": "/static/images/pwa/icon-512.png",
                "sizes": "512x512",
                "type": "image/png",
                "purpose": "any",
            },
            {
                "src": "/static/images/pwa/icon-512.png",
                "sizes": "512x512",
                "type": "image/png",
                "purpose": "maskable",
            },
        ],
    }
    return Response(
        json.dumps(payload),
        mimetype="application/manifest+json",
    )


@bp.route("/sw.js")
def service_worker():
    response = send_from_directory(
        current_app.static_folder, "sw.js", mimetype="application/javascript"
    )
    response.headers["Service-Worker-Allowed"] = "/"
    response.headers["Cache-Control"] = "no-cache"
    return response
