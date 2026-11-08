from datetime import date
from decimal import Decimal, InvalidOperation
from functools import wraps

from flask import Blueprint, g, jsonify, request

from app.constants import ORDER_STATUSES
from app.extensions import db, limiter
from app.models.catalog import ServiceCatalogItem
from app.models.client import Client
from app.models.inventory import InventoryItem
from app.models.mixins import utcnow
from app.models.order import Garment, Order, OrderLine, OrderStatusLog
from app.models.platform import ApiKey
from app.services.inventory import InsufficientStockError, reserve_order_line
from app.services.orders import change_order_status

bp = Blueprint("api_v1", __name__, url_prefix="/api/v1")


def require_api_key(*required_scopes):
    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            auth = request.headers.get("Authorization", "")
            raw = None
            if auth.startswith("Bearer "):
                raw = auth[7:].strip()
            if not raw:
                raw = request.headers.get("X-API-Key", "").strip()
            if not raw:
                return jsonify(error="Missing API key"), 401
            key_hash = ApiKey.hash_key(raw)
            api_key = ApiKey.query.filter_by(key_hash=key_hash, is_active=True).first()
            if api_key is None:
                return jsonify(error="Invalid API key"), 401
            scopes = api_key.scopes_list()
            for scope in required_scopes:
                if scope not in scopes and "admin" not in scopes:
                    return jsonify(error="Insufficient scope"), 403
            api_key.last_used_at = utcnow()
            db.session.commit()
            g.api_key = api_key
            g.api_user = api_key.user
            return view(*args, **kwargs)

        return wrapped

    return decorator


@bp.route("/docs")
@require_api_key("read")
def docs():
    spec = {
        "openapi": "3.0.0",
        "info": {"title": "Seam(De)Stress API", "version": "1.1.0"},
        "paths": {
            "/api/v1/clients": {
                "get": {"summary": "List clients"},
                "post": {"summary": "Create client (write)"},
            },
            "/api/v1/orders": {
                "get": {"summary": "List orders"},
                "post": {"summary": "Create order (write)"},
            },
            "/api/v1/orders/{id}": {"get": {"summary": "Get order"}},
            "/api/v1/orders/{id}/status": {"post": {"summary": "Change order status (write)"}},
            "/api/v1/orders/{id}/payments": {"post": {"summary": "Record payment (write)"}},
            "/api/v1/inventory": {"get": {"summary": "List inventory"}},
        },
        "components": {
            "securitySchemes": {
                "ApiKeyAuth": {"type": "apiKey", "in": "header", "name": "X-API-Key"}
            }
        },
    }
    return jsonify(spec)


@bp.route("/clients")
@limiter.limit("60 per minute")
@require_api_key("read")
def list_clients():
    clients = Client.query.filter_by(is_active=True).order_by(Client.name).limit(200).all()
    return jsonify(
        [
            {
                "id": c.id,
                "name": c.name,
                "phone": c.phone,
                "email": c.email,
                "preferred_language": c.preferred_language,
                "is_business": c.is_business,
                "vat_number": c.vat_number,
            }
            for c in clients
        ]
    )


@bp.route("/clients", methods=["POST"])
@limiter.limit("30 per minute")
@require_api_key("write")
def create_client():
    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "").strip()
    if not name:
        return jsonify(error="name is required"), 422
    client = Client(
        name=name,
        phone=(data.get("phone") or None),
        email=(data.get("email") or None),
        address=(data.get("address") or None),
        preferred_language=data.get("preferred_language") or "nl",
        notes=data.get("notes"),
        consent_notifications=bool(data.get("consent_notifications", True)),
        is_business=bool(data.get("is_business", False)),
        vat_number=data.get("vat_number"),
        peppol_id=data.get("peppol_id"),
    )
    db.session.add(client)
    db.session.commit()
    return jsonify({"id": client.id, "name": client.name}), 201


@bp.route("/orders")
@limiter.limit("60 per minute")
@require_api_key("read")
def list_orders():
    orders = Order.query.filter(Order.deleted_at.is_(None)).order_by(Order.id.desc()).limit(200).all()
    return jsonify(
        [
            {
                "id": o.id,
                "code": o.code,
                "status": o.status,
                "client_id": o.client_id,
                "total": str(o.total),
                "payment_status": o.payment_status,
            }
            for o in orders
        ]
    )


@bp.route("/orders/<int:order_id>")
@limiter.limit("60 per minute")
@require_api_key("read")
def get_order(order_id):
    order = db.get_or_404(Order, order_id)
    if order.deleted_at is not None:
        return jsonify(error="Not found"), 404
    return jsonify(
        {
            "id": order.id,
            "code": order.code,
            "status": order.status,
            "client_id": order.client_id,
            "total": str(order.total),
            "amount_paid": str(order.amount_paid or 0),
            "balance_due": str(order.balance_due),
            "payment_status": order.payment_status,
            "garments": [
                {
                    "id": g.id,
                    "type": g.garment_type,
                    "lines": [
                        {
                            "description": line.description,
                            "quantity": line.quantity,
                            "unit_price": str(line.unit_price),
                        }
                        for line in g.lines
                    ],
                }
                for g in order.garments
            ],
        }
    )


def _parse_date(value):
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        return None


@bp.route("/orders", methods=["POST"])
@limiter.limit("30 per minute")
@require_api_key("write")
def create_order():
    data = request.get_json(silent=True) or {}
    client_id = data.get("client_id")
    client = db.session.get(Client, client_id) if client_id else None
    if client is None:
        return jsonify(error="client_id is required and must exist"), 422

    order = Order(
        client_id=client.id,
        promised_date=_parse_date(data.get("promised_date")),
        scheduled_date=_parse_date(data.get("scheduled_date")),
        express=bool(data.get("express", False)),
        internal_notes=data.get("notes") or data.get("internal_notes"),
    )
    db.session.add(order)
    db.session.flush()
    db.session.add(
        OrderStatusLog(
            order_id=order.id,
            user_id=g.api_user.id if g.api_user else None,
            from_status=None,
            to_status=order.status,
        )
    )

    for g_data in data.get("garments") or []:
        garment = Garment(
            order_id=order.id,
            garment_type=g_data.get("type") or g_data.get("garment_type") or "other",
            color=g_data.get("color"),
            brand=g_data.get("brand"),
            description=g_data.get("description"),
        )
        db.session.add(garment)
        db.session.flush()
        for line_data in g_data.get("lines") or []:
            catalog_item = None
            inventory_item = None
            if line_data.get("catalog_item_id"):
                catalog_item = db.session.get(ServiceCatalogItem, line_data["catalog_item_id"])
            if line_data.get("inventory_item_id"):
                inventory_item = db.session.get(InventoryItem, line_data["inventory_item_id"])
            if catalog_item and inventory_item:
                db.session.rollback()
                return jsonify(error="line cannot reference both catalog and inventory"), 422
            try:
                qty = int(line_data.get("quantity") or 1)
            except (TypeError, ValueError):
                db.session.rollback()
                return jsonify(error="invalid quantity"), 422
            if catalog_item:
                description = catalog_item.name
                unit_price = catalog_item.default_price
                vat_rate = catalog_item.default_vat_rate
                catalog_id = catalog_item.id
                inventory_id = None
            elif inventory_item:
                description = inventory_item.name
                unit_price = inventory_item.default_price or Decimal("0.00")
                vat_rate = inventory_item.default_vat_rate or Decimal("21.00")
                catalog_id = None
                inventory_id = inventory_item.id
            else:
                description = (line_data.get("description") or "").strip()
                if not description:
                    db.session.rollback()
                    return jsonify(error="custom line needs description"), 422
                try:
                    unit_price = Decimal(str(line_data.get("unit_price", "0")))
                    vat_rate = Decimal(str(line_data.get("vat_rate", "21")))
                except (InvalidOperation, TypeError, ValueError):
                    db.session.rollback()
                    return jsonify(error="invalid price or vat_rate"), 422
                catalog_id = None
                inventory_id = None
            line = OrderLine(
                garment_id=garment.id,
                catalog_item_id=catalog_id,
                inventory_item_id=inventory_id,
                description=description,
                quantity=qty,
                unit_price=unit_price,
                vat_rate=vat_rate,
            )
            db.session.add(line)
            db.session.flush()
            if inventory_id:
                try:
                    reserve_order_line(line, g.api_user)
                except InsufficientStockError as exc:
                    db.session.rollback()
                    return jsonify(error=str(exc)), 422

    db.session.commit()
    return jsonify({"id": order.id, "code": order.code, "status": order.status}), 201


@bp.route("/orders/<int:order_id>/status", methods=["POST"])
@limiter.limit("30 per minute")
@require_api_key("write")
def update_order_status(order_id):
    order = db.get_or_404(Order, order_id)
    if order.deleted_at is not None:
        return jsonify(error="Not found"), 404
    data = request.get_json(silent=True) or {}
    new_status = data.get("status")
    if new_status not in dict(ORDER_STATUSES):
        return jsonify(error="invalid status"), 422
    ok, detail = change_order_status(order, new_status, g.api_user)
    if not ok:
        return jsonify(error=detail or "transition_not_allowed"), 409
    return jsonify({"id": order.id, "status": order.status})


@bp.route("/orders/<int:order_id>/payments", methods=["POST"])
@limiter.limit("30 per minute")
@require_api_key("write")
def record_order_payment(order_id):
    order = db.get_or_404(Order, order_id)
    if order.deleted_at is not None:
        return jsonify(error="Not found"), 404
    data = request.get_json(silent=True) or {}
    try:
        amount = Decimal(str(data.get("amount", "")))
    except (InvalidOperation, TypeError, ValueError):
        return jsonify(error="amount is required"), 422
    if amount <= 0:
        return jsonify(error="amount must be positive"), 422
    order.record_payment(amount)
    db.session.commit()
    return jsonify(
        {
            "id": order.id,
            "amount_paid": str(order.amount_paid),
            "balance_due": str(order.balance_due),
            "payment_status": order.payment_status,
        }
    )


@bp.route("/inventory")
@limiter.limit("60 per minute")
@require_api_key("read")
def list_inventory():
    items = InventoryItem.query.filter_by(active=True).order_by(InventoryItem.name).all()
    return jsonify(
        [
            {
                "id": i.id,
                "name": i.name,
                "sku": i.sku,
                "quantity_on_hand": str(i.quantity_on_hand),
                "unit": i.unit,
            }
            for i in items
        ]
    )
