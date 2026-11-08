from app.extensions import db
from app.models.order import Order
from app.models.platform import ApiKey


def test_api_requires_key(client):
    resp = client.get("/api/v1/clients")
    assert resp.status_code == 401


def test_api_rejects_invalid_key(client):
    resp = client.get("/api/v1/clients", headers={"X-API-Key": "sds_not_real"})
    assert resp.status_code == 401


def test_api_lists_clients_with_read_scope(client, admin_user, demo_client, app):
    key, raw = ApiKey.generate(admin_user.id, description="test", scopes=["read"])
    db.session.add(key)
    db.session.commit()

    resp = client.get("/api/v1/clients", headers={"X-API-Key": raw})
    assert resp.status_code == 200
    payload = resp.get_json()
    assert any(row["name"] == demo_client.name for row in payload)


def test_api_docs_require_key(client, admin_user, app):
    resp = client.get("/api/v1/docs")
    assert resp.status_code == 401

    key, raw = ApiKey.generate(admin_user.id, description="docs", scopes=["read"])
    db.session.add(key)
    db.session.commit()
    resp = client.get("/api/v1/docs", headers={"X-API-Key": raw})
    assert resp.status_code == 200
    assert resp.get_json()["openapi"] == "3.0.0"


def test_api_write_requires_write_scope(client, admin_user, demo_client, app):
    key, raw = ApiKey.generate(admin_user.id, description="ro", scopes=["read"])
    db.session.add(key)
    db.session.commit()
    resp = client.post(
        "/api/v1/orders",
        headers={"X-API-Key": raw, "Content-Type": "application/json"},
        json={"client_id": demo_client.id},
    )
    assert resp.status_code == 403


def test_api_create_order_and_status(client, admin_user, demo_client, catalog_item, app):
    key, raw = ApiKey.generate(admin_user.id, description="rw", scopes=["read", "write"])
    db.session.add(key)
    db.session.commit()
    headers = {"X-API-Key": raw, "Content-Type": "application/json"}
    resp = client.post(
        "/api/v1/orders",
        headers=headers,
        json={
            "client_id": demo_client.id,
            "garments": [
                {
                    "type": "trousers",
                    "lines": [{"catalog_item_id": catalog_item.id, "quantity": 1}],
                }
            ],
        },
    )
    assert resp.status_code == 201
    order_id = resp.get_json()["id"]
    bad = client.post(
        f"/api/v1/orders/{order_id}/status",
        headers=headers,
        json={"status": "picked_up"},
    )
    assert bad.status_code == 409
    ok = client.post(
        f"/api/v1/orders/{order_id}/status",
        headers=headers,
        json={"status": "in_progress"},
    )
    assert ok.status_code == 200
    assert db.session.get(Order, order_id).status == "in_progress"


def test_api_record_payment(client, admin_user, demo_client, catalog_item, app):
    key, raw = ApiKey.generate(admin_user.id, scopes=["write", "read"])
    db.session.add(key)
    db.session.commit()
    headers = {"X-API-Key": raw, "Content-Type": "application/json"}
    create = client.post(
        "/api/v1/orders",
        headers=headers,
        json={
            "client_id": demo_client.id,
            "garments": [{"type": "other", "lines": [{"catalog_item_id": catalog_item.id}]}],
        },
    )
    order_id = create.get_json()["id"]
    resp = client.post(
        f"/api/v1/orders/{order_id}/payments",
        headers=headers,
        json={"amount": "5.00"},
    )
    assert resp.status_code == 200
    assert resp.get_json()["payment_status"] in ("partially_paid", "paid")
