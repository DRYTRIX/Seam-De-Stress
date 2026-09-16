from app.extensions import db
from app.models.client import Client
from app.models.order import Order


def test_deactivate_and_reactivate_client(client, staff_user, login, demo_client):
    login(staff_user)
    resp = client.post(f"/clients/{demo_client.id}/deactivate", follow_redirects=True)
    assert resp.status_code == 200
    assert db.session.get(Client, demo_client.id).is_active is False

    resp = client.post(f"/clients/{demo_client.id}/reactivate", follow_redirects=True)
    assert resp.status_code == 200
    assert db.session.get(Client, demo_client.id).is_active is True


def test_anonymize_requires_admin(client, staff_user, login, demo_client):
    login(staff_user)
    resp = client.post(f"/clients/{demo_client.id}/anonymize")
    assert resp.status_code == 403


def test_anonymize_client(client, admin_user, login, demo_client):
    login(admin_user)
    resp = client.post(f"/clients/{demo_client.id}/anonymize", follow_redirects=True)
    assert resp.status_code == 200
    anonymized = db.session.get(Client, demo_client.id)
    assert anonymized.name == "[Anonymized]"
    assert anonymized.phone is None
    assert anonymized.email is None
    assert anonymized.is_anonymized
    assert anonymized.is_active is False
    assert anonymized.consent_notifications is False


def test_merge_clients_moves_orders(client, admin_user, login, app):
    from app.models.order import Order

    with app.app_context():
        primary = Client(name="Keep Me", preferred_language="nl")
        duplicate = Client(name="Dup Me", preferred_language="nl")
        db.session.add_all([primary, duplicate])
        db.session.flush()
        order = Order(client_id=duplicate.id, status="received", payment_status="unpaid")
        db.session.add(order)
        db.session.commit()
        primary_id, duplicate_id, order_id = primary.id, duplicate.id, order.id

    login(admin_user)
    resp = client.post(
        "/clients/merge",
        data={"primary_id": primary_id, "duplicate_id": duplicate_id},
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert db.session.get(Client, duplicate_id) is None
    assert db.session.get(Order, order_id).client_id == primary_id


def test_duplicate_warning_on_create(client, staff_user, login, demo_client):
    login(staff_user)
    resp = client.post(
        "/clients/new",
        data={
            "name": "Another Sofie",
            "phone": demo_client.phone,
            "preferred_language": "nl",
            "consent_notifications": "y",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert b"Possible duplicates" in resp.data


def test_status_transition_rejected(client, staff_user, login, demo_client, app):
    with app.app_context():
        order = Order(client_id=demo_client.id, status="received", payment_status="unpaid")
        db.session.add(order)
        db.session.commit()
        order_id = order.id

    login(staff_user)
    resp = client.post(
        f"/orders/{order_id}/status",
        data={"status": "picked_up"},
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert db.session.get(Order, order_id).status == "received"
    assert b"not allowed" in resp.data


def test_soft_delete_cancelled_uninvoiced_order(client, admin_user, login, demo_client, app):
    with app.app_context():
        order = Order(client_id=demo_client.id, status="cancelled", payment_status="unpaid")
        db.session.add(order)
        db.session.commit()
        order_id = order.id

    login(admin_user)
    resp = client.post(f"/orders/{order_id}/delete", follow_redirects=True)
    assert resp.status_code == 200
    assert db.session.get(Order, order_id).deleted_at is not None

    resp = client.get(f"/orders/{order_id}")
    assert resp.status_code == 404


def test_cannot_delete_active_order(client, admin_user, login, demo_client, app):
    with app.app_context():
        order = Order(client_id=demo_client.id, status="received", payment_status="unpaid")
        db.session.add(order)
        db.session.commit()
        order_id = order.id

    login(admin_user)
    resp = client.post(f"/orders/{order_id}/delete", follow_redirects=True)
    assert resp.status_code == 200
    assert db.session.get(Order, order_id).deleted_at is None
