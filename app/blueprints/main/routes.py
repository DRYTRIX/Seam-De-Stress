from datetime import date, timedelta

from flask import (
    Blueprint,
    Response,
    current_app,
    g,
    json,
    render_template,
    request,
    send_from_directory,
)
from flask_babel import gettext as _
from flask_babel import ngettext
from flask_login import current_user, login_required
from sqlalchemy.orm import selectinload

from app.constants import ACTIVE_ORDER_STATUSES, next_order_status
from app.extensions import db, limiter
from app.models.client import Client
from app.models.order import Garment, Order, OrderStatusLog
from app.models.settings import Settings
from app.models.stored_file import StoredFile
from app.services.planning import get_daily_loads
from app.utils.labels import day_label, duration_label, sentence_start

bp = Blueprint("main", __name__)


def _parse_order_code(q):
    cleaned = q.strip().upper().replace("SDS-", "").replace("SDS", "")
    try:
        return int(cleaned)
    except ValueError:
        return None


def _bench_summary(to_finish, to_collect):
    return ", ".join(
        [
            ngettext("%(num)s order to finish", "%(num)s orders to finish", to_finish),
            ngettext("%(num)s waiting to be collected", "%(num)s waiting to be collected", to_collect),
        ]
    )


def _week_overview(today, settings):
    """This week's open (or booked) days, plus a warning for the first day from
    today on that holds more work than fits."""
    monday = today - timedelta(days=today.weekday())
    days = [
        day for day in get_daily_loads(monday, 7, settings) if day["capacity"] or day["minutes"]
    ]
    for day in days:
        if day["date"] < today or day["minutes"] <= day["capacity"]:
            continue
        name = sentence_start(day_label(day["date"], "weekday"))
        if not day["capacity"]:
            return days, _(
                "%(day)s has %(time)s of work, but you are closed",
                day=name,
                time=duration_label(day["minutes"]),
            )
        return days, _(
            "%(day)s is %(over)s over your %(capacity)s",
            day=name,
            over=duration_label(day["minutes"] - day["capacity"]),
            capacity=duration_label(day["capacity"]),
        )
    return days, None


@bp.route("/")
@login_required
def dashboard():
    today = date.today()
    due_soon_until = today + timedelta(days=3)

    _order_load = (
        selectinload(Order.client),
        selectinload(Order.garments).selectinload(Garment.lines),
    )
    # Ready orders are finished work: they belong in "Ready to collect" only.
    bench = (
        Order.query.options(*_order_load)
        .filter(
            Order.status.in_([s for s in ACTIVE_ORDER_STATUSES if s != "ready"]),
            Order.deleted_at.is_(None),
            db.or_(
                Order.status == "in_progress",
                Order.promised_date <= due_soon_until,
                Order.scheduled_date <= today,
            ),
        )
        .all()
    )
    bench.sort(key=lambda o: (o.promised_date or o.scheduled_date or date.max, not o.express, o.id))
    ready_query = Order.query.filter(Order.status == "ready", Order.deleted_at.is_(None))
    ready_count = ready_query.count()
    ready_for_pickup = (
        ready_query.options(*_order_load).order_by(Order.updated_at.asc()).limit(25).all()
    )
    unpaid_picked_up = (
        Order.query.options(*_order_load)
        .filter(
            Order.status == "picked_up",
            Order.deleted_at.is_(None),
            Order.payment_status.in_(("unpaid", "partially_paid")),
        )
        .order_by(Order.updated_at.desc())
        .limit(25)
        .all()
    )
    recent_activity = (
        OrderStatusLog.query.options(
            selectinload(OrderStatusLog.order).selectinload(Order.client),
            selectinload(OrderStatusLog.user),
        )
        .order_by(OrderStatusLog.created_at.desc())
        .limit(8)
        .all()
    )

    next_status_map = {o.id: next_order_status(o.status) for o in bench + ready_for_pickup}
    settings = Settings.get_solo()
    week, week_warning = _week_overview(today, settings)

    setup_steps = None
    if current_user.is_admin:
        from app.services.onboarding import setup_incomplete
        from app.services.onboarding import setup_steps as _setup_steps

        if setup_incomplete(settings):
            setup_steps = _setup_steps(settings)

    admin_kpis = None
    if current_user.is_admin:
        from app.services.revenue import dashboard_kpis

        admin_kpis = dashboard_kpis(today)

    return render_template(
        "main/dashboard.html",
        today=today,
        summary=_bench_summary(len(bench), ready_count),
        week=week,
        week_warning=week_warning,
        bench=bench,
        ready_count=ready_count,
        ready_for_pickup=ready_for_pickup,
        unpaid_picked_up=unpaid_picked_up,
        recent_activity=recent_activity,
        next_status_map=next_status_map,
        setup_steps=setup_steps,
        admin_kpis=admin_kpis,
    )


@bp.route("/onboarding/dismiss", methods=["POST"])
@login_required
def dismiss_onboarding():
    from flask import flash, redirect, url_for

    if not current_user.is_admin:
        flash(_("Only admins can dismiss the setup checklist."), "warning")
        return redirect(url_for("main.dashboard"))
    settings = Settings.get_solo()
    settings.onboarding_dismissed = True
    db.session.commit()
    flash(_("Setup checklist hidden."), "success")
    return redirect(url_for("main.dashboard"))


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


@bp.route("/files/<int:file_id>")
# A photo-heavy page fetches dozens of thumbnails; login-gated anyway.
@limiter.exempt
def stored_file(file_id):
    """Serve a StoredFile. Login required unless the file is the shop logo
    (needed by the unauthenticated client portal)."""
    stored = db.get_or_404(StoredFile, file_id)
    settings = Settings.get_solo()
    is_logo = settings.logo_file_id == stored.id
    if not is_logo and not current_user.is_authenticated:
        return current_app.login_manager.unauthorized()

    # Locked SaaS tenants may only fetch the logo (billing/auth letterhead);
    # garment photos stay behind the billing wall.
    tenant = getattr(g, "tenant", None)
    if tenant is not None and getattr(tenant, "is_locked", False) and not is_logo:
        from flask import render_template

        return render_template("saas/billing_wall.html", tenant=tenant), 402

    if stored.sha256 and request.if_none_match.contains(stored.sha256):
        # Answer revalidations from the DB row alone: no object-storage read.
        not_modified = Response(status=304)
        not_modified.set_etag(stored.sha256)
        not_modified.headers["Cache-Control"] = "private, max-age=86400"
        return not_modified

    response = Response(stored.read_bytes(), mimetype=stored.content_type or "application/octet-stream")
    response.headers["Cache-Control"] = "private, max-age=86400"
    response.headers["X-Content-Type-Options"] = "nosniff"
    safe_name = (stored.original_name or "file").replace('"', "").replace("\r", "").replace("\n", "")
    response.headers["Content-Disposition"] = f'inline; filename="{safe_name}"'
    response.set_etag(stored.sha256)
    response.make_conditional(request)
    return response


# Kept for any bookmarks / old templates; redirects to the new id-based route
# are not possible without a filename→id map, so this returns 410.
@bp.route("/uploads/<path:filename>")
@login_required
def uploaded_file(filename):
    return Response("Uploads are now served from /files/<id>.", status=410)


@bp.route("/healthz")
# Polled by the platform health check from a fixed set of IPs.
@limiter.exempt
def healthz():
    try:
        db.session.execute(db.text("SELECT 1"))
        db_ok = True
    except Exception:
        db_ok = False
    status = 200 if db_ok else 503
    return {"status": "ok" if db_ok else "degraded", "database": db_ok}, status


@bp.route("/manifest.webmanifest")
@limiter.exempt
def web_manifest():
    name = current_app.config["APP_NAME"]
    root = (request.script_root or "").rstrip("/")
    scope = f"{root}/" if root else "/"
    static_prefix = f"{root}/static" if root else "/static"
    payload = {
        "name": name,
        "short_name": "Seam(De)Stress",
        "description": "Order management for alterations and repairs",
        "start_url": scope,
        "scope": scope,
        "display": "standalone",
        "orientation": "any",
        "background_color": "#ffffff",
        "theme_color": "#4a1f45",
        "icons": [
            {
                "src": f"{static_prefix}/images/pwa/icon-192.png",
                "sizes": "192x192",
                "type": "image/png",
                "purpose": "any",
            },
            {
                "src": f"{static_prefix}/images/pwa/icon-512.png",
                "sizes": "512x512",
                "type": "image/png",
                "purpose": "any",
            },
            {
                "src": f"{static_prefix}/images/pwa/icon-maskable-512.png",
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
@limiter.exempt
def service_worker():
    response = send_from_directory(
        current_app.static_folder, "sw.js", mimetype="application/javascript"
    )
    root = (request.script_root or "").rstrip("/")
    response.headers["Service-Worker-Allowed"] = f"{root}/" if root else "/"
    response.headers["Cache-Control"] = "no-cache"
    return response
