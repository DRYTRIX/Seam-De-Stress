import io

from app.extensions import db
from app.models.order import Garment, Order
from app.utils.uploads import save_garment_photo


def test_non_image_upload_rejected_on_garment(client, staff_user, login, demo_client, app):
    order = Order(client_id=demo_client.id)
    db.session.add(order)
    db.session.flush()
    garment = Garment(order_id=order.id, garment_type="trousers")
    db.session.add(garment)
    db.session.commit()
    login(staff_user)
    resp = client.post(
        f"/orders/{order.id}/garments/{garment.id}/edit",
        data={
            "garment_type": "trousers",
            "color": "blue",
            "photo": (io.BytesIO(b"not-an-image"), "evil.txt"),
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert garment.photos == [] or len(list(garment.photos)) == 0


def test_path_traversal_on_uploads_route(client, staff_user, login, app):
    login(staff_user)
    resp = client.get("/uploads/../.env")
    assert resp.status_code in (404, 400)


def test_oversize_upload_returns_413(client, staff_user, login, demo_client, app):
    app.config["MAX_CONTENT_LENGTH"] = 1024
    order = Order(client_id=demo_client.id)
    db.session.add(order)
    db.session.flush()
    garment = Garment(order_id=order.id, garment_type="other")
    db.session.add(garment)
    db.session.commit()
    login(staff_user)
    big = io.BytesIO(b"x" * 2048)
    resp = client.post(
        f"/orders/{order.id}/garments/{garment.id}/edit",
        data={
            "garment_type": "other",
            "photo": (big, "big.jpg"),
        },
        content_type="multipart/form-data",
    )
    assert resp.status_code == 413


def test_save_garment_photo_rejects_wrong_bytes(app, tmp_path):
    app.config["UPLOAD_FOLDER"] = str(tmp_path)
    class FakeStorage:
        filename = "x.png"
        stream = io.BytesIO(b"not-png-data")

    try:
        save_garment_photo(FakeStorage(), str(tmp_path), order_id=1, garment_id=1)
        raised = False
    except Exception:
        raised = True
    assert raised
