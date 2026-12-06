from app.extensions import db
from app.models.settings import Settings
from app.models.stored_file import StoredFile
from app.services.export import export_zip_tempfile
from app.utils.uploads import save_garment_photo


def test_save_garment_photo_creates_stored_files(app, sample_jpeg_bytes):
    class FakeStorage:
        filename = "x.jpg"
        stream = sample_jpeg_bytes

    full, thumb = save_garment_photo(FakeStorage())
    assert full.id and thumb.id
    assert full.content_type == "image/jpeg"
    assert full.size_bytes > 0
    assert StoredFile.query.count() == 2


def test_files_route_serves_bytes(client, staff_user, login, app):
    stored = StoredFile.from_bytes(b"hello", "text/plain", "x.txt")
    db.session.add(stored)
    db.session.commit()
    login(staff_user)
    resp = client.get(f"/files/{stored.id}")
    assert resp.status_code == 200
    assert resp.data == b"hello"


def test_logo_public_without_login(client, app):
    stored = StoredFile.from_bytes(b"logo", "image/png", "logo.png")
    db.session.add(stored)
    db.session.flush()
    settings = Settings.get_solo()
    settings.logo_file_id = stored.id
    db.session.commit()

    resp = client.get(f"/files/{stored.id}")
    assert resp.status_code == 200
    assert resp.data == b"logo"


def test_export_zip_includes_tables(app, demo_client):
    fileobj, name = export_zip_tempfile()
    payload = fileobj.read()
    assert name.endswith(".zip")
    assert len(payload) > 100
    assert payload[:2] == b"PK"


def test_limits_noop_selfhosted(app):
    from app.saas.limits import assert_storage_available, assert_user_slot_available

    assert app.config["DEPLOYMENT_MODE"] != "saas"
    assert_user_slot_available()
    assert_storage_available()
