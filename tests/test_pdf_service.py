from app.extensions import db
from app.models.stored_file import StoredFile
from app.services.pdf import file_data_uri


def test_file_data_uri_returns_none_for_empty(app):
    assert file_data_uri(None) is None


def test_file_data_uri_encodes_stored_file(app):
    stored = StoredFile.from_bytes(b"\x89PNG\r\n\x1a\nfake-png-bytes", "image/png", "logo.png")
    db.session.add(stored)
    db.session.commit()

    uri = file_data_uri(stored)
    assert uri.startswith("data:image/png;base64,")


def test_file_data_uri_falls_back_to_octet_stream(app):
    stored = StoredFile.from_bytes(b"data", "application/octet-stream", "file.xyz")
    db.session.add(stored)
    db.session.commit()

    uri = file_data_uri(stored)
    assert uri.startswith("data:application/octet-stream;base64,")
