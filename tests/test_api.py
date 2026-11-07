from app.extensions import db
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


def test_api_docs_are_public(client):
    resp = client.get("/api/v1/docs")
    assert resp.status_code == 200
    assert resp.get_json()["openapi"] == "3.0.0"
