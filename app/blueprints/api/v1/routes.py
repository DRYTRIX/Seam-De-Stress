from functools import wraps

from flask import Blueprint, g, jsonify, request

from app.extensions import db, limiter
from app.models.client import Client
from app.models.inventory import InventoryItem
from app.models.mixins import utcnow
from app.models.order import Order
from app.models.platform import ApiKey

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
def docs():
    spec = {
        "openapi": "3.0.0",
        "info": {"title": "Seam(De)Stress API", "version": "1.0.0"},
        "paths": {
            "/api/v1/clients": {"get": {"summary": "List clients"}},
            "/api/v1/orders": {"get": {"summary": "List orders"}},
            "/api/v1/orders/{id}": {"get": {"summary": "Get order"}},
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
            }
            for c in clients
        ]
    )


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
