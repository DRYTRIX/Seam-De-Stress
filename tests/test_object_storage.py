"""StoredFile bytes in S3-compatible object storage (R2), via an in-memory fake."""

import io
import zipfile

import pytest

from app.extensions import db
from app.models.stored_file import StoredFile
from app.services import object_storage
from app.services.export import export_zip_tempfile


class FakeS3:
    def __init__(self):
        self.objects = {}
        self.gets = 0

    def put_object(self, Bucket, Key, Body, ContentType):
        self.objects[Key] = bytes(Body)

    def get_object(self, Bucket, Key):
        self.gets += 1
        return {"Body": io.BytesIO(self.objects[Key])}

    def delete_objects(self, Bucket, Delete):
        for obj in Delete["Objects"]:
            self.objects.pop(obj["Key"], None)

    def get_paginator(self, name):
        fake = self

        class _Paginator:
            def paginate(self, Bucket, Prefix):
                keys = [k for k in fake.objects if k.startswith(Prefix)]
                yield {"Contents": [{"Key": k} for k in keys]}

        return _Paginator()


@pytest.fixture()
def s3(app, monkeypatch):
    fake = FakeS3()
    app.config["OBJECT_STORAGE_BUCKET"] = "test-bucket"
    monkeypatch.setattr(object_storage, "_client", lambda: fake)
    return fake


def test_from_bytes_uploads_and_keeps_db_row_small(s3):
    stored = StoredFile.from_bytes(b"photo-bytes", "image/jpeg", "p.jpg")
    db.session.add(stored)
    db.session.commit()

    assert stored.data is None
    assert stored.storage_key.startswith("selfhosted/")
    assert s3.objects[stored.storage_key] == b"photo-bytes"
    assert stored.read_bytes() == b"photo-bytes"


def test_files_route_serves_object_and_revalidates_without_fetch(client, staff_user, login, s3):
    stored = StoredFile.from_bytes(b"hello", "text/plain", "x.txt")
    db.session.add(stored)
    db.session.commit()
    login(staff_user)

    resp = client.get(f"/files/{stored.id}")
    assert resp.status_code == 200
    assert resp.data == b"hello"
    gets = s3.gets

    again = client.get(f"/files/{stored.id}", headers={"If-None-Match": f'"{stored.sha256}"'})
    assert again.status_code == 304
    assert s3.gets == gets


def test_object_deleted_only_after_commit(s3):
    stored = StoredFile.from_bytes(b"x", "image/jpeg")
    db.session.add(stored)
    db.session.commit()
    key = stored.storage_key

    db.session.delete(stored)
    db.session.flush()
    db.session.rollback()
    assert key in s3.objects

    db.session.delete(db.session.get(StoredFile, stored.id))
    db.session.commit()
    assert key not in s3.objects


def test_upload_discarded_when_transaction_rolls_back(s3):
    stored = StoredFile.from_bytes(b"never-saved", "image/jpeg")
    db.session.add(stored)
    db.session.flush()
    assert stored.storage_key in s3.objects

    db.session.rollback()
    assert s3.objects == {}


def test_storage_offload_moves_inline_rows(app, runner, monkeypatch):
    # Written before object storage is configured → inline legacy row.
    inline = StoredFile.from_bytes(b"legacy", "image/png", "old.png")
    db.session.add(inline)
    db.session.commit()
    assert inline.data == b"legacy"

    fake = FakeS3()
    app.config["OBJECT_STORAGE_BUCKET"] = "test-bucket"
    monkeypatch.setattr(object_storage, "_client", lambda: fake)

    result = runner.invoke(args=["storage-offload"])
    assert result.exit_code == 0, result.output
    assert "Offloaded 1 file(s)." in result.output
    db.session.expire_all()
    row = db.session.get(StoredFile, inline.id)
    assert row.data is None
    assert fake.objects[row.storage_key] == b"legacy"


def test_export_includes_offloaded_file_bytes(s3):
    stored = StoredFile.from_bytes(b"in-r2", "image/jpeg", "r2.jpg")
    db.session.add(stored)
    db.session.commit()

    fileobj, _name = export_zip_tempfile()
    with zipfile.ZipFile(fileobj) as zf:
        assert zf.read(f"files/{stored.id}_r2.jpg") == b"in-r2"
        assert "storage_key" not in zf.read("stored_files_meta.json").decode()


def test_delete_prefix_removes_only_that_store(s3):
    s3.objects.update({"t_a/1": b"", "t_a/2": b"", "t_ab/3": b""})
    object_storage.delete_prefix("t_a")
    assert set(s3.objects) == {"t_ab/3"}
